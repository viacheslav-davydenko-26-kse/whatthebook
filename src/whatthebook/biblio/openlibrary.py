"""Open Library client (free). https://openlibrary.org/developers/api"""

from __future__ import annotations

import re
from urllib.parse import urlencode

from ..models import Candidate
from ..textutil import norm_lang, years_in
from .http import CachedJSON

BASE = "https://openlibrary.org"
SEARCH_FIELDS = "key,title,subtitle,author_name,first_publish_year,publish_year,language,publisher,isbn,edition_count"


class OpenLibrary:
    def __init__(self, http: CachedJSON):
        self.http = http

    def search(self, title: str, author: str = "", limit: int = 5) -> list[Candidate]:
        params = {"title": title, "limit": limit, "fields": SEARCH_FIELDS}
        if author:
            params["author"] = author
        data = self.http.get(f"{BASE}/search.json?{urlencode(params)}") or {}
        out = []
        for d in data.get("docs", []):
            langs = [norm_lang(x) for x in d.get("language", [])]
            out.append(Candidate(
                source="openlibrary", title=d.get("title", ""), subtitle=d.get("subtitle", ""),
                authors=d.get("author_name", [])[:3],
                publisher="; ".join(d.get("publisher", [])[:6]),
                year=d.get("first_publish_year"),
                language=langs[0] if len(set(langs)) == 1 else "",
                isbns=[i for i in d.get("isbn", []) if len(i) == 13][:20],
                work_key=d.get("key", ""), via=f"search:{title}|{author}"))
        return out

    def by_isbn(self, isbn: str) -> Candidate | None:
        d = self.http.get(f"{BASE}/isbn/{isbn}.json")
        if not d or "title" not in d:
            return None
        langs = [norm_lang(x.get("key", "").rsplit("/", 1)[-1]) for x in d.get("languages", [])]
        ys = years_in(d.get("publish_date", ""))
        authors = []
        for a in d.get("authors", [])[:3]:
            ad = self.http.get(f"{BASE}{a['key']}.json") if a.get("key") else None
            if ad and ad.get("name"):
                authors.append(ad["name"])
        if not authors and d.get("by_statement"):
            authors = [re.sub(r"^by\s+", "", d["by_statement"]).strip(" .")]
        works = d.get("works", [])
        return Candidate(
            source="openlibrary", title=d.get("title", ""), subtitle=d.get("subtitle", ""),
            authors=authors, publisher="; ".join(d.get("publishers", [])),
            year=ys[0] if ys else None, language=langs[0] if langs else "",
            isbns=[isbn], work_key=works[0]["key"] if works else "", edition_key=d.get("key", ""),
            via=f"isbn:{isbn}")
