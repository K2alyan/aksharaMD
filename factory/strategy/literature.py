"""Direct metadata discovery. No URLs from queries or results are followed."""

import json
import re
from http.client import HTTPSConnection
from urllib.parse import urlencode

from factory.policy import require

from .advisor import checked


def papers(query: str, read) -> str:
    query = checked(query, 120)
    require(bool(re.fullmatch("[a-zA-Z][a-zA-Z0-9 -]{2,119}", query)), "Use public topic words only")
    require(
        read(f"Send only these public terms to Crossref: {query} (type search): ").strip() == "search",
        "No search sent",
    )
    connection = HTTPSConnection("api.crossref.org", timeout=8)
    try:
        connection.request(
            "GET", "/works?" + urlencode({"query.bibliographic": query, "rows": 5, "select": "DOI,title"})
        )
        response = connection.getresponse()
        require(response.status == 200, "Crossref unavailable")
        raw = response.read(65537)
        require(len(raw) <= 65536, "Oversized metadata response")
        rows = json.loads(raw)["message"]["items"]
        require(isinstance(rows, list), "Unexpected metadata")
        found = []
        for item in rows[:5]:
            doi = item["DOI"]
            if isinstance(doi, str) and re.fullmatch(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]{1,150}", doi):
                found.append(checked(item["title"][0], 400) + " | DOI " + doi)
        return "Unverified title metadata only. No text retrieved or shared.\n" + "\n".join(found)
    finally:
        connection.close()
