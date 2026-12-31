"""Download DOI-verified PMC tables and compare published identifiers with identify outputs."""
import csv
from functools import lru_cache
from html.parser import HTMLParser
from html import escape
import json
from pathlib import Path
import re
import tempfile
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from .plant_sources import PMC, doi_value, read


class Tables(HTMLParser):
    """Read PMC table cells, dropping linked footnote markers and expanding spans."""

    def __init__(self):
        super().__init__()
        self.dois, self.tables, self.sections = [], [], []
        self.table = self.row = self.cell = None
        self.in_head = self.footnote = self.in_sup = self.internal_link = False

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "meta" and attr.get("name") == "citation_doi":
            self.dois.append(attr.get("content", "").casefold())
        if tag == "section":
            self.sections.append(attr.get("id", ""))
        if tag == "table":
            anchor = next((s for s in reversed(self.sections) if s), "")
            self.table = {"id": f"table-{len(self.tables)+1}", "anchor": anchor, "columns": [], "rows": []}
            self.tables.append(self.table)
            self.spans, self.headers = {}, []
        if self.table is None:
            return
        if tag == "thead":
            self.in_head = True
        elif tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
            self.row.append((tag, self.cell, int(attr.get("rowspan", 1)), int(attr.get("colspan", 1))))
        elif tag == "sup":
            self.in_sup = True
            self.footnote |= self.internal_link
        elif tag == "a" and attr.get("href", "").startswith("#") and self.cell is not None:
            self.internal_link = True
            self.footnote = self.in_sup or bool(re.search(r"fn|foot", attr["href"], re.I) or "fn" in attr.get("class", "").split())
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_data(self, data):
        if self.cell is not None and not self.footnote:
            self.cell.append(data)

    def finish_row(self):
        grid = {i: value for i, (left, value) in self.spans.items()}
        self.spans = {i: (left-1, value) for i, (left, value) in self.spans.items() if left > 1}
        column = 0
        for _, parts, height, width in self.row:
            while column in grid:
                column += 1
            if not (1 <= width <= 256 and 1 <= height <= 10000):
                raise ValueError("Unsupported span in PMC table")
            value = " ".join("".join(parts).split())
            for i in range(column, column + width):
                grid[i] = value
                if height > 1:
                    self.spans[i] = (height-1, value)
            column += width
        values = [grid.get(i, "") for i in range(max(grid, default=-1)+1)]
        if self.in_head or (not self.table["rows"] and all(c[0] == "th" for c in self.row)):
            self.headers.append(values)
        else:
            self.table["rows"].append(values)

    def handle_endtag(self, tag):
        if tag == "section" and self.sections:
            self.sections.pop()
        if self.table is None:
            return
        if tag == "a":
            self.footnote = self.internal_link = False
        elif tag == "sup":
            self.in_sup = False
        elif tag in ("td", "th"):
            self.cell = None
            self.footnote = False
        elif tag == "tr" and self.row is not None:
            self.finish_row()
            self.row = None
        elif tag == "thead":
            self.in_head = False
        elif tag == "table":
            width = max((len(r) for r in self.headers + self.table["rows"]), default=0)
            self.table["columns"] = [" / ".join(dict.fromkeys(row[i] for row in self.headers if i < len(row) and row[i])) or f"Column {i+1}" for i in range(width)]
            self.table = None
            self.in_head = False


def jats_tables(raw, doi, pmcid, url):
    """Parse a DOI-verified JATS article if HTML has no usable table markup."""
    root = ElementTree.fromstring(raw)
    ids = root.findall("./front/article-meta/article-id[@pub-id-type='doi']")
    if root.tag != "article" or doi.casefold() not in {(n.text or "").strip().casefold() for n in ids}:
        raise ValueError("Europe PMC article DOI mismatch")
    tables = []
    for wrap in root.findall(".//table-wrap"):
        for table in wrap.findall(".//table"):
            # JATS uses xref rather than HTML anchors. Keep the tail, which
            # may contain the rest of a locus name or additional cell text.
            for ref in table.iter("xref"):
                if ref.get("ref-type") in {"fn", "table-fn"}:
                    tail = ref.tail
                    ref.clear()
                    ref.tail = tail
            parser = Tables()
            parser.feed(ElementTree.tostring(table, encoding="unicode"))
            parser.close()
            for item in parser.tables:
                if item["rows"]:
                    item.update(id=f"table-{len(tables)+1}", anchor=wrap.get("id", ""))
                    tables.append(item)
    if not tables:
        raise ValueError("No readable article tables in PMC HTML or Europe PMC XML for " + doi)
    return {"doi": doi, "pmcid": pmcid, "url": url, "source_format": "jats", "tables": tables}


def table_preview(data):
    lines = ['<!doctype html><meta charset="utf-8"><title>Article tables</title>',
             "<p>Table preview from Europe PMC XML · " + escape(data["doi"]) + "</p>"]
    for table in data["tables"]:
        lines.append("<h2>" + escape(table["id"]) + "</h2><table>")
        for row in [table["columns"], *table["rows"]]:
            lines.append("<tr>" + "".join("<td>" + escape(value) + "</td>" for value in row) + "</tr>")
        lines.append("</table>")
    return "\n".join(lines).encode()


@lru_cache(maxsize=1)
def get_tables(doi):
    records = read("https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/?" + urlencode({"ids":doi, "format":"json"}))
    pmcid = next((r.get("pmcid", "") for r in records.get("records", []) if r.get("doi", "").casefold() == doi.casefold()), "")
    if not re.fullmatch(r"PMC\d+", pmcid):
        raise ValueError("No matching PMC article for this DOI")
    url = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/"
    with urlopen(Request(url, headers={"User-Agent":"oggi article table reader"}), timeout=30) as src:
        raw = src.read(16_000_001)
    if len(raw) > 16_000_000:
        raise ValueError("Article exceeds the 16 MB limit")
    page = Tables()
    page.feed(raw.decode("utf-8"))
    page.close()
    if page.dois and doi.casefold() not in page.dois:
        raise ValueError("PMC article DOI mismatch")
    if not page.dois or not page.tables:
        xml_url = f"{PMC}/{pmcid}/fullTextXML"
        with urlopen(Request(xml_url, headers={"User-Agent": "oggi article table reader"}), timeout=120) as src:
            xml = src.read(16_000_001)
        if len(xml) > 16_000_000:
            raise ValueError("Article exceeds the 16 MB limit")
        return xml, jats_tables(xml, doi, pmcid, xml_url)
    return raw, {"doi":doi, "pmcid":pmcid, "url":url, "tables":page.tables}


MISSING = {"", "-", "–", "—", "na", "n/a"}


def catalog(data):
    tables = []
    for t in data["tables"]:
        rows = t["rows"]
        filled = [sum(i < len(row) and row[i].strip().casefold() not in MISSING for row in rows)
                  for i in range(len(t["columns"]))]
        examples = [row for row in rows if row and row[0].strip().casefold() in MISSING]
        tables.append({**t, "rows":len(rows), "nonempty_by_column":filled,
                       "sample":rows[:2], "sample_without_first_column":examples[:2]})
    return {**data, "tables":tables}


def save_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def download(args):
    dest = Path(args.output)
    if dest.exists():
        raise ValueError(f"Output already exists: {dest}")
    raw, data = get_tables(doi_value(args.doi))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "article"
        stage.mkdir()
        if data.get("source_format") == "jats":
            (stage/"article.xml").write_bytes(raw)
            (stage/"article.html").write_bytes(table_preview(data))
        else:
            (stage/"article.html").write_bytes(raw)
        save_json(stage/"catalog.json", catalog(data))
        save_json(stage/"tables.json", data)
        stage.rename(dest)


def compare(args):
    data = json.loads(Path(args.tables).read_text(encoding="utf-8"))
    matches = [t for t in data["tables"] if args.table in (t["id"], t["anchor"])]
    if len(matches) != 1:
        raise ValueError("Select one table by its ID from catalog.json")
    table = matches[0]
    if table["columns"].count(args.column) != 1:
        raise ValueError(f"Select a unique column from {table['columns']}")
    col = table["columns"].index(args.column)
    pattern = re.compile(args.id_pattern, re.I) if args.id_pattern else None
    member_col = None
    if args.member_column:
        if table["columns"].count(args.member_column) != 1:
            raise ValueError("Select a unique membership column from catalog.json")
        member_col = table["columns"].index(args.member_column)
    if args.member_pattern and member_col is None:
        raise ValueError("--member-pattern requires --member-column")
    member_pattern = re.compile(args.member_pattern, re.I) if args.member_pattern else None
    excluded = []
    excluded_ids = set()
    paper, missing, duplicates = set(), [], []
    for number, row in enumerate(table["rows"], 1):
        value = row[col].strip() if col < len(row) else ""
        identifiers = [m.group() for m in pattern.finditer(value)] if pattern else [value]
        valid_id = len(identifiers) == 1 and identifiers[0].casefold() not in MISSING
        if member_col is not None:
            marker = row[member_col].strip() if member_col < len(row) else ""
            if marker.casefold() in MISSING or (member_pattern and not member_pattern.search(marker)):
                excluded.append({"row":number, "cells":row})
                if valid_id:
                    excluded_ids.add(identifiers[0].upper())
                continue
        if not valid_id:
            missing.append({"row":number, "cells":row})
            continue
        key = identifiers[0].upper()
        if key in paper:
            duplicates.append({"row":number, "id":key})
        paper.add(key)

    folder = Path(args.identify)
    with (folder/"locus_evidence.tsv").open(encoding="utf-8", newline="") as src:
        reader = csv.DictReader(src, delimiter="\t")
        samples = set()
        evidence = {}
        rules = set()
        output_names = {}
        for r in reader:
            samples.add(r["assembly"])
            if args.assembly and r["assembly"] != args.assembly:
                continue
            key = (r.get("input_locus") or r["locus"]).upper()
            output_names[r["locus"]] = key
            if key in evidence:
                raise ValueError("Repeated locus ID; choose one assembly and verify identifier uniqueness")
            evidence[key] = (int(r["profile_pass"]), int(r["reference_files_hit"]), int(r["selected"]))
            rules.add(r["rule"])
    if len(samples) > 1 and not args.assembly:
        raise ValueError("Select one assembly with --assembly")
    if not evidence or len(rules) != 1:
        raise ValueError("No consistent identification evidence for the requested assembly")
    with (folder/"gene_to_assembly.tsv").open(encoding="utf-8") as src:
        selected = {output_names[gene] for gene, asm in csv.reader(src, delimiter="\t") if not args.assembly or asm == args.assembly}
    if selected != {k for k,v in evidence.items() if v[2]}:
        raise ValueError("Final member file disagrees with locus evidence")
    domain = {k for k,v in evidence.items() if v[0]}
    supported = {k for k,v in evidence.items() if v[1]}
    sets = dict(shared=selected & paper, paper_only=paper-selected, run_only=selected-paper,
                run_only_listed_outside_paper_members=(selected-paper)&excluded_ids, paper_missing_from_input=paper-evidence.keys(), paper_profile_only=(paper & domain)-supported,
                paper_reference_only=(paper & supported)-domain, paper_in_input_neither=(paper & evidence.keys())-domain-supported)
    report = dict(doi=data["doi"], url=data["url"]+("#"+table["anchor"] if table["anchor"] else ""),
                  table=table["id"], column=args.column, id_pattern=args.id_pattern, rule=rules.pop(),
                  member_column=args.member_column, member_pattern=args.member_pattern,
                  included_rows=len(table["rows"])-len(excluded), excluded_rows=len(excluded),
                  assembly=args.assembly or next(iter(samples)), table_rows=len(table["rows"]), distinct_paper_ids=len(paper),
                  unassigned_rows=len(missing), duplicate_rows=len(duplicates), assessed_loci=len(evidence), selected=len(selected),
                  profile_pass=len(domain), reference_supported=len(supported), both_searches=len(domain & supported),
                  counts={k:len(v) for k,v in sets.items()}, examples={k:sorted(v)[:5] for k,v in sets.items()},
                  unassigned=missing, duplicates=duplicates, excluded=excluded, loci={k:sorted(v) for k,v in sets.items()})
    path = Path(args.output)
    if path.exists():
        raise ValueError(f"Output already exists: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        file = Path(tmp)/"comparison.json"
        save_json(file, report)
        file.rename(path)


def add_tables(sp):
    p = sp.add_parser("paper-tables", help="download original PMC HTML, catalog.json and tables.json")
    p.add_argument("--doi", required=True)
    p.add_argument("-o", "--output", required=True, help="new article directory")
    p.set_defaults(func=download)
    return p


def add_compare(sp):
    p = sp.add_parser("compare-loci", help="compare a published table column to identified loci and search evidence")
    p.add_argument("--tables", required=True, help="tables.json from paper-tables")
    p.add_argument("--table", required=True, help="table ID or anchor from catalog")
    p.add_argument("--column", required=True, help="exact locus ID column header from catalog")
    p.add_argument("--member-column", help="require a populated member name or status column to restrict to the author-defined subset")
    p.add_argument("--member-pattern", help="optional regex on that column to select a particular group or status")
    p.add_argument("--id-pattern", help="optional regex matching one entire locus identifier within each cell; ambiguous or unmatched rows are retained")
    p.add_argument("--identify", required=True, help="identify output directory containing locus_evidence.tsv and gene_to_assembly.tsv")
    p.add_argument("--assembly", help="assembly name, required for multiple assemblies")
    p.add_argument("-o", "--output", required=True, help="new comparison JSON file")
    p.set_defaults(func=compare)
    return p
