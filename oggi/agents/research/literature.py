"""Public metadata search. Send only the operator-authorized query."""

import json
import re
from html import unescape
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


def fetch(url):
    req = Request(url, headers={"User-Agent": "oggi.agents.research/0.3 (research metadata)"})
    with urlopen(req, timeout=25) as response:
        return json.loads(response.read(2_000_000))


def clean(value):
    return " ".join(re.sub("<[^>]*>", " ", unescape(value)).split())


def search(query, limit=5):
    if not (isinstance(query, str) and query.strip() and len(query) <= 500 and 1 <= limit <= 10):
        raise ValueError("Expected a short public literature query and 1..10 records")
    params = urlencode(
        {"query.bibliographic": query, "rows": limit, "select": "DOI,title,published,abstract"}
    )
    try:
        records = fetch("https://api.crossref.org/works?" + params)["message"]["items"]
        refs = [
            {
                "doi": item["DOI"].lower(),
                "title": clean(item["title"][0]),
                "year": item.get("published", {}).get("date-parts", [[None]])[0][0],
                "excerpt": clean(item.get("abstract", ""))[:1100],
            }
            for item in records
            if item.get("DOI") and item.get("title")
        ]
    except (OSError, KeyError, ValueError):
        refs = []
    if not refs:
        params = urlencode(
            {"query": query, "format": "json", "pageSize": limit, "resultType": "core"}
        )
        records = fetch("https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + params)[
            "resultList"
        ]["result"]
        refs = [
            {
                "doi": item["doi"].lower(),
                "title": clean(item["title"]),
                "year": item.get("pubYear"),
                "excerpt": clean(item.get("abstractText", ""))[:1100],
            }
            for item in records
            if item.get("doi") and item.get("title")
        ]
    return list({r["doi"]: r for r in refs}.values())


def verify(item):
    doi = item["doi"]
    if not re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        raise ValueError("Invalid DOI")
    data = fetch("https://api.crossref.org/works/" + quote(doi, safe="/"))["message"]

    def normalize(t):
        return "".join(c for c in clean(t).casefold() if c.isalnum())

    return data["DOI"].lower() == doi.lower() and normalize(data["title"][0]) == normalize(
        item["title"]
    )
