"""Retrieve passages from open JATS articles for a specific reading question."""
from collections import Counter
from functools import lru_cache
from math import log1p
import re
from urllib.error import HTTPError
from urllib.parse import urlencode

from .plant_sources import PMC, doi_value, read


def plain(node):
    return " ".join("".join(node.itertext()).split()) if node is not None else ""


def passages(root):
    """Keep headings, captions and table column labels with the text they describe."""
    def walk(node, heading, anchor):
        anchor = node.get("id") or anchor
        tag = node.tag
        if tag == "sec":
            heading = plain(node.find("title")) or heading
        if tag in {"table-wrap", "fig"}:
            label = plain(node.find("label"))
            caption = plain(node.find("caption"))
            heading = " · ".join(filter(None, (heading, label)))
            if caption:
                yield heading, anchor, caption
            if tag == "table-wrap":
                headers = [" | ".join(plain(c) for c in row) for row in node.findall(".//thead/tr")]
                for row in node.findall(".//tbody/tr"):
                    cells = [plain(c) for c in row if c.tag in {"th", "td"}]
                    if cells:
                        yield heading, anchor, "\n".join([*headers, " | ".join(cells)])
                foot = plain(node.find("table-wrap-foot"))
                if foot:
                    yield heading, anchor, foot
            return
        if tag == "p":
            # Floats embedded inside a paragraph are indexed independently.
            parts = [node.text or ""]
            for child in node:
                if child.tag in {"fig", "table-wrap"}:
                    yield from walk(child, heading, anchor)
                else:
                    parts.extend(child.itertext())
                parts.append(child.tail or "")
            text = " ".join("".join(parts).split())
            if text:
                yield heading, anchor, text
            return
        for child in node:
            if child.tag not in {"ref-list", "sub-article", "supplementary-material"}:
                yield from walk(child, heading, anchor)

    for part in ("body", "floats-group"):
        parent = root.find(part)
        if parent is not None:
            yield from walk(parent, "Article", "")


@lru_cache(maxsize=4)
def article(doi):
    result = read(PMC + "/search?" + urlencode({"query": f'DOI:"{doi}"', "format": "json"}))
    pmcid = next((r["pmcid"] for r in result["resultList"]["result"]
                  if (r.get("doi") or "").casefold() == doi.casefold() and r.get("pmcid")), "")
    if not re.fullmatch(r"PMC\d+", pmcid):
        return "", ()
    root = read(f"{PMC}/{pmcid}/fullTextXML", xml=True)
    if root.tag != "article":
        raise ValueError("Europe PMC returned no JATS article")
    # Break long paragraphs into overlapping windows before ranking, so a value
    # near the end can be found without sending an entire article to the model.
    rows = []
    for heading, anchor, text in passages(root):
        start = 0
        while start < len(text):
            end = min(start + 1600, len(text))
            if end < len(text):
                end = max(text.rfind(" ", start + 1200, end), start + 1200)
            rows.append((heading, anchor, text[start:end]))
            if end == len(text):
                break
            boundary = text.find(" ", end - 200, end)
            start = boundary + 1 if boundary >= 0 else end
    return pmcid, tuple(rows)


def terms(text):
    return re.findall(r"\d+(?:\.\d+)?%?|[^\W\d_]+", re.sub(r"(?<=\d),(?=\d{3}\b)", "", text.casefold()))


def paper_passages(doi, focus=""):
    doi = doi_value(doi)
    if len(focus) > 600:
        raise ValueError("Use at most 600 characters for the passage search.")
    record = {"doi": doi, "url": "https://doi.org/" + doi, "focus": focus, "sections": []}
    try:
        pmcid, rows = article(doi)
    except HTTPError as exc:
        if exc.code in (403, 404):
            return {**record, "status": "Full text unavailable from Europe PMC"}
        raise
    if not rows:
        return {**record, "status": "No readable indexed article text for this DOI"}
    url = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/"
    if focus.strip():
        keywords = set(terms(focus)) - {"a", "an", "and", "at", "by", "for", "from", "in", "is", "of", "on", "or", "the", "to", "with"}
        counts = [Counter(terms(heading + " " + text)) for heading, _, text in rows]
        frequency = {k: sum(k in c for c in counts) for k in keywords}
        weights = {k: log1p((len(rows) - n + 0.5) / (n + 0.5)) for k, n in frequency.items()}
        scores = [sum(weights[k] * min(c[k], 2) for k in keywords) for c in counts]
        ranked = sorted((i for i, score in enumerate(scores) if score), key=scores.__getitem__, reverse=True)
        selected = ranked[:8]
    else:
        headings = {}
        for i, (heading, _, _) in enumerate(rows):
            headings.setdefault(heading, i)
        selected = list(headings.values())[:12]
    sections = [{"heading": rows[i][0], "excerpt": rows[i][2], "url": url + ("#" + rows[i][1] if rows[i][1] else "")}
                for i in selected]
    return {**record, "url": url, "sections": sections, "passage_count": len(rows),
            "status": ("Selected matching passages" if focus.strip() else "Section overview") if sections
                      else "No matching passages; try other terms, the reported number or a figure/table label"}
