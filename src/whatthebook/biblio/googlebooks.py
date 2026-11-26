"""Google Books client (free; keyless at low rate, optional GOOGLE_BOOKS_API_KEY)."""

from __future__ import annotations

import os
from urllib.parse import urlencode

from ..models import Candidate
from ..textutil import norm_lang, years_in
from .http import CachedJSON

BASE = "https://www.googleapis.com/books/v1/volumes"


class GoogleBooks:
    def __init__(self, http: CachedJSON):
        self.http = http
        self.key = os.environ.get("GOOGLE_BOOKS_API_KEY", "")

    def _query(self, q: str, limit: int) -> list[Candidate]:
        params = {"q": q, "maxResults": limit, "printType": "books"}
        if self.key:
            params["key"] = self.key
        data = self.http.get(f"{BASE}?{urlencode(params)}") or {}
        out = []
        for item in data.get("items", []):
            v = item.get("volumeInfo", {})
            ids = [i["identifier"] for i in v.get("industryIdentifiers", []) if i.get("type") == "ISBN_13"]
            ys = years_in(v.get("publishedDate", ""))
            out.append(Candidate(
                source="googlebooks", title=v.get("title", ""), subtitle=v.get("subtitle", ""),
                authors=v.get("authors", [])[:3], publisher=v.get("publisher", ""),
                year=ys[0] if ys else None, language=norm_lang(v.get("language", "")),
                isbns=ids, edition_key=item.get("id", ""), via=f"q:{q}"))
        return out

    def search(self, title: str, author: str = "", limit: int = 5) -> list[Candidate]:
        q = f'intitle:"{title}"' + (f' inauthor:"{author}"' if author else "")
        res = self._query(q, limit)
        if not res:  # quoted phrase too strict for long / punctuated titles
            res = self._query(f"{title} {author}".strip(), limit)
        return res

    def by_isbn(self, isbn: str) -> Candidate | None:
        res = self._query(f"isbn:{isbn}", 1)
        return res[0] if res else None
