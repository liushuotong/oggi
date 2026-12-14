"""Discover publications, linked datasets and deposited files using public metadata APIs."""
from html import unescape
import json
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

CROSSREF = "https://api.crossref.org/works"
DATACITE = "https://api.datacite.org/dois"
PMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
DOI = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)


def read(url, *, xml=False):
    timeout = 30 if xml or url.startswith(PMC + "/search?") else 10
    with urlopen(Request(url, headers={"User-Agent": "oggi plant dataset discovery"}), timeout=timeout) as src:
        body = src.read(8_000_001)
    if len(body) > 8_000_000:
        raise ValueError("Metadata exceeds the size limit")
    return ElementTree.fromstring(body) if xml else json.loads(body)


def doi_value(value):
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip(), flags=re.I)
    if len(value) > 200 or not DOI.fullmatch(value):
        raise ValueError("Enter a valid DOI.")
    return value


def dataset_rows(query):
    data = read(DATACITE + "?" + urlencode({"query": "(" + query + ") AND types.resourceTypeGeneral:Dataset",
                                            "page[size]": 10}))
    rows = []
    for item in data["data"]:
        a = item["attributes"]
        rows.append({"doi": a["doi"], "title": a["titles"][0]["title"], "url": a.get("url"),
                     "relations": a.get("relatedIdentifiers") or []})
    return rows


def search_datasets(query):
    terms = re.findall(r"[\w-]+", query)
    topic = " OR ".join('"' + token + '"' for token in terms[:15])
    # Keep a supplied scientific name together when matching broad queries such as
    # "Genus species genome assembly GFF download".
    name = re.search(r"\b([A-Z][a-z]{2,}) ([a-z]{3,})\b", query)
    if name:
        expression = 'titles.title:"' + name[0] + '" AND titles.title:(' + topic + ')'
        if re.search(r"pan.?genom|accessions?|ecotypes?|multi.?assembly|cultivars?", query, re.I):
            expression += ' AND titles.title:(accessions OR ecotypes OR cultivars OR "pan-genome" OR pangenome OR "pan genome")'
        if re.search(r"genom|assembl|accession|ecotype|annotation", query, re.I):
            expression += ' AND titles.title:(genome OR genomes OR "pan-genome" OR pangenome OR annotation)'
    else:
        expression = "titles.title:(" + " AND ".join('"' + t + '"' for t in terms[:6]) + ")"
    return dataset_rows(expression)


def search_papers(query):
    data = read(CROSSREF + "?" + urlencode({"query.title": query, "rows": 5, "select": "DOI,title"}))
    return [{"doi": r["DOI"], "title": r["title"][0]} for r in data["message"]["items"] if r.get("title")]


def literature(query):
    """Search biomedical titles/abstracts and bibliographic metadata independently."""
    if not query.strip() or len(query) > 600:
        raise ValueError("Supply a literature query of 1 to 600 characters.")
    def europe(term):
        rows = read(PMC + "/search?" + urlencode({"query": term, "format": "json", "pageSize": 8}))
        papers = []
        for item in rows["resultList"]["result"]:
            if not item.get("title"):
                continue
            papers.append({"title": item["title"], "doi": item.get("doi", ""), "year": item.get("pubYear"),
                           "authors": item.get("authorString", ""), "journal": item.get("journalTitle", ""),
                           "url": ("https://doi.org/" + item["doi"] if item.get("doi") else
                                   "https://europepmc.org/article/" + quote(item["source"]) + "/" + quote(item["id"]))})
        return papers

    def crossref(term):
        rows = read(CROSSREF + "?" + urlencode({"query.bibliographic": term, "rows": 8,
                    "filter": "type:journal-article", "select": "title,DOI,author,published,container-title"}))
        papers = []
        for item in rows["message"]["items"]:
            if not item.get("title") or not item.get("DOI"):
                continue
            dates = item.get("published", {}).get("date-parts") or [[]]
            papers.append({"title": item["title"][0], "doi": item["DOI"], "year": next(iter(dates[0]), None),
                           "authors": ", ".join(a.get("family", a.get("name", "")) for a in item.get("author", [])[:4]),
                           "journal": next(iter(item.get("container-title", [])), ""), "url": "https://doi.org/" + item["DOI"]})
        return papers

    records = collect({"Europe PMC": (europe, query), "Crossref": (crossref, query)})
    merged = {}
    for source in ("Europe PMC", "Crossref"):
        for paper in records[source]:
            key = (paper["doi"] or paper["title"].strip()).casefold()
            if key not in merged:
                merged[key] = {**paper, "indexed_by": []}
            merged[key]["indexed_by"].append(source)
    return {"query": query, "papers": list(merged.values()), "errors": records.get("errors", {})}


def pubmed_abstract(doi):
    api = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
    search = read(api + "esearch.fcgi?" + urlencode({"db": "pubmed", "term": f'"{doi}"[AID]',
                                                     "retmode": "json", "retmax": 5, "tool": "oggi"}))
    ids = search["esearchresult"]["idlist"]
    if not ids:
        return "", ""
    records = read(api + "efetch.fcgi?" + urlencode({"db": "pubmed", "id": ",".join(ids), "retmode": "xml",
                                                     "tool": "oggi"}), xml=True)
    for item in records.findall("PubmedArticle"):
        if not any((n.text or "").casefold() == doi.casefold()
                   for n in item.findall("./PubmedData/ArticleIdList/ArticleId[@IdType='doi']")):
            continue
        paper = item.find("./MedlineCitation/Article")
        if paper is None:
            continue
        title = paper.find("ArticleTitle")
        paragraphs = ["".join(p.itertext()) for p in paper.findall("./Abstract/AbstractText")]
        return "".join(title.itertext()) if title is not None else "", " ".join(paragraphs)
    return "", ""


def paper_abstract(doi):
    doi = doi_value(doi)
    title = abstract = ""
    source = "Europe PMC"
    errors = {}
    try:
        result = read(PMC + "/search?" + urlencode({"query": f'DOI:"{doi}"', "resultType": "core", "format": "json"}))
        hit = next((r for r in result["resultList"]["result"] if r.get("doi", "").casefold() == doi.casefold()), {})
        title, abstract = hit.get("title") or "", hit.get("abstractText") or ""
    except (ValueError, OSError, KeyError) as exc:
        errors["Europe PMC"] = str(exc)
    if not abstract:
        try:
            source = "PubMed"
            med_title, abstract = pubmed_abstract(doi)
            title = title or med_title
        except (ValueError, OSError, KeyError, ElementTree.ParseError) as exc:
            errors["PubMed"] = str(exc)
    if not abstract:
        try:
            source = "Crossref"
            hit = read(CROSSREF + "/" + quote(doi, safe="/"))["message"]
            title = title or next(iter(hit.get("title") or []), "")
            abstract = hit.get("abstract") or ""
        except (ValueError, OSError, KeyError) as exc:
            errors["Crossref"] = str(exc)
    text = " ".join(unescape(re.sub(r"<[^>]+>", " ", abstract)).split())
    return {"doi": doi, "url": "https://doi.org/" + doi, "title": title,
            "errors": errors, "abstract_source": source if text else None, "abstract": text[:7500], "abstract_available": bool(text), "truncated": len(text) > 7500}


def availability(doi):
    result = read(PMC + "/search?" + urlencode({"query": f'DOI:"{doi}"', "format": "json"}))
    pmcid = next((x["pmcid"] for x in result["resultList"]["result"] if x.get("pmcid")), "")
    if not re.fullmatch(r"PMC\d+", pmcid):
        return []
    root = read(f"{PMC}/{pmcid}/fullTextXML", xml=True)
    sections = []
    for section in root.iter("sec"):
        label = section.get("sec-type", "") + " " + section.findtext("title", "")
        if not re.search(r"(?:data|code).{0,20}availab|availab.{0,20}data", label, re.I):
            continue
        links = [e.get("{http://www.w3.org/1999/xlink}href") for e in section.iter()]
        sections.append({"text": " ".join("".join(section.itertext()).split())[:2500],
                         "links": [u for u in links if u and u.startswith(("https://", "http://"))][:20]})
    return sections[:3]


def collect(sources):
    result = {}
    with ThreadPoolExecutor(max_workers=len(sources)) as pool:
        jobs = {key: pool.submit(fn, arg) for key, (fn, arg) in sources.items()}
        for key, job in jobs.items():
            try:
                result[key] = job.result()
            except (ValueError, OSError, KeyError, ElementTree.ParseError) as exc:
                result[key] = []
                result.setdefault("errors", {})[key] = str(exc)
    return result


def repository_files(doi):
    fig = re.fullmatch(r"10\.6084/m9\.figshare\.(\d+)(?:\.v(\d+))?", doi, re.I)
    zenodo = re.fullmatch(r"10\.5281/zenodo\.(\d+)", doi, re.I)
    if zenodo:
        data = read("https://zenodo.org/api/records/" + zenodo[1])
        files = [{"name": f["key"], "url": f["links"].get("content") or f["links"].get("self"),
                  "bytes": f.get("size")} for f in data.get("files", [])]
        landing = data["links"]["self_html"]
    elif fig:
        url = "https://api.figshare.com/v2/articles/" + fig[1]
        if fig[2]:
            url += "/versions/" + fig[2]
        data = read(url)
        files = [{"name": f["name"], "url": f["download_url"], "bytes": f.get("size")}
                 for f in data["files"]]
        landing = data.get("url_public_html") or "https://doi.org/" + doi
    else:
        record = read(DATACITE + "/" + quote(doi, safe="/"))["data"]["attributes"]
        landing = record.get("url") or "https://doi.org/" + doi
        if urlsplit(landing).hostname != "edmond.mpg.de":
            return {"doi": doi, "url": landing, "status": "File inventory unavailable for this repository."}
        # The persistentId in Dataverse landing URLs preserves the deposit's capitalization.
        pid = parse_qs(urlsplit(landing).query).get("persistentId", ["doi:" + doi])[0]
        url = "https://edmond.mpg.de/api/datasets/:persistentId/?" + urlencode({"persistentId": pid})
        data = read(url)
        files = []
        for entry in data["data"]["latestVersion"]["files"]:
            f = entry["dataFile"]
            files.append({"name": f["filename"], "bytes": f.get("filesize"),
                          "url": "https://edmond.mpg.de/api/access/datafile/" + str(f["id"]),
                          "restricted": bool(entry.get("restricted"))})
    return {"doi": doi, "url": landing, "file_count": len(files), "files": files[:80]}


def attach_files(rows):
    selected = {}
    for row in rows:
        doi = row["doi"]
        key = re.sub(r"\.v\d+$", "", doi, flags=re.I)
        if key in selected:
            continue
        if doi.lower().startswith(("10.6084/m9.figshare.", "10.5281/zenodo.")) or urlsplit(row.get("url") or "").hostname == "edmond.mpg.de":
            selected[key] = (repository_files, doi)
        if len(selected) == 2:
            break
    if selected:
        records = collect(selected)
        for row in rows:
            key = re.sub(r"\.v\d+$", "", row["doi"], flags=re.I)
            inventory = records.get(key)
            if inventory and inventory["doi"].lower() == row["doi"].lower():
                row["file_count"] = inventory.get("file_count")
                row["files"] = inventory.get("files", [])[:12]


def paper_record(doi):
    paper = read(CROSSREF + "/" + quote(doi, safe="/"))["message"]
    title = (paper.get("title") or [""])[0]
    tokens = re.findall(r"[\w-]+", title)
    if not tokens:
        return []
    return dataset_rows('titles.title:"' + " ".join(tokens[:12]) + '"')


def lookup(source: str, query: str, focus: str = "") -> dict:
    query = query.strip()
    if source == "tables":
        from .paper_tables import get_tables, catalog
        return catalog(get_tables(doi_value(query))[1])
    if source == "references":
        from .plant_reference import reference_candidates
        return reference_candidates(query, focus)
    if source == "literature":
        return literature(query)
    if source == "fulltext":
        from .paper_evidence import paper_passages
        return paper_passages(query, focus)
    if source == "abstract":
        return paper_abstract(query)
    if source == "search":
        terms = re.findall(r"[\w-]+", query)[:15]
        if not terms or len(query) > 300:
            raise ValueError("Supply a short species and dataset search phrase.")
        result = collect({"papers": (search_papers, query),
                          "dataset_candidates": (search_datasets, query)})
        for row in result["dataset_candidates"]:
            row.pop("relations")
        attach_files(result["dataset_candidates"])
        return result
    doi = doi_value(query)
    if source == "dataset":
        return repository_files(doi)
    if source != "paper":
        raise ValueError("Choose literature, abstract, fulltext, search, paper or dataset.")
    paper_suffix = doi.split("/", 1)[1]
    relations_query = '(relatedIdentifiers.relatedIdentifier:"' + doi + '" OR relatedIdentifiers.relatedIdentifier:"' + paper_suffix + '") AND relatedIdentifiers.relationType:(IsSupplementTo OR IsDescribedBy OR IsSourceOf OR IsDocumentedBy)'
    result = collect({"availability": (availability, doi), "related": (dataset_rows, relations_query),
                      "title_candidates": (paper_record, doi)})
    # Some registries store a publisher URL or article path instead of the DOI.
    suffix = doi.split("/", 1)[1].lower()
    links = []
    checked = set()
    for row in result.pop("related") + result.pop("title_candidates"):
        if row["doi"] in checked:
            continue
        checked.add(row["doi"])
        relations = row.pop("relations")
        matches = [r for r in relations if str(r.get("relatedIdentifier", "")).lower().removeprefix("https://doi.org/") == doi.lower()
                   or str(r.get("relatedIdentifier", "")).lower().endswith("/articles/" + suffix)]
        matches = [r for r in matches if r.get("relationType") in
                   {"IsSupplementTo", "IsDescribedBy", "IsSourceOf", "IsDocumentedBy"}]
        if matches:
            links.append({**row, "relations": matches[:4]})
    attach_files(links)
    result.update(paper_doi=doi, linked_dataset_records=links)
    return result
