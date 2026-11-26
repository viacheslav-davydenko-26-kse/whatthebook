"""Pydantic data models shared by all stages. See docs/data-model.md."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["ok", "blocked", "failed"]


class Photo(BaseModel):
    id: str  # sha256(file bytes)[:12]
    path: str
    name: str
    taken_at: datetime | None = None
    width: int
    height: int
    phash: str
    norm_path: str


class LensMatch(BaseModel):
    source: str  # site label as shown by Lens, e.g. "AbeBooks"
    title: str
    tab: str  # "all" | "exact"
    extra: str = ""  # e.g. a date shown under exact matches


class LensResult(BaseModel):
    photo_id: str
    status: Status = "ok"
    ai_overview: str = ""
    matches: list[LensMatch] = Field(default_factory=list)
    isbns: list[str] = Field(default_factory=list)  # from real result URLs
    urls: list[str] = Field(default_factory=list)  # real bookseller URLs found in the page
    raw_paths: dict[str, str] = Field(default_factory=dict)
    screenshot_path: str = ""
    seconds: float = 0.0
    captchas: int = 0
    error: str = ""
    aimode_answer: str = ""  # filled in from the aimode stage when that method is used


class AiModeResult(BaseModel):
    photo_id: str
    status: Status = "ok"
    question: str = ""
    answer: str = ""
    raw_text_path: str = ""
    screenshot_path: str = ""
    seconds: float = 0.0
    captchas: int = 0
    error: str = ""


class Candidate(BaseModel):
    source: Literal["openlibrary", "googlebooks", "lens"]
    title: str
    subtitle: str = ""
    authors: list[str] = Field(default_factory=list)
    publisher: str = ""
    year: int | None = None
    language: str = ""  # ISO 639-1 where known
    isbns: list[str] = Field(default_factory=list)
    work_key: str = ""
    edition_key: str = ""
    via: str = ""  # query or ISBN that found it


class Claim(BaseModel):
    """What the photo-side evidence (Lens) says about the book."""

    title: str = ""
    author: str = ""
    publisher: str = ""
    year: int | None = None
    volumes: str = ""
    language: str = ""
    language_explicit: bool = False  # stated by the source (e.g. "Language: German"), not guessed from the title
    year_printed: bool = False  # the source says the year is printed in the photo (e.g. on a title page)
    multi_object: bool = False
    sources: list[str] = Field(default_factory=list)
    others: list["Claim"] = Field(default_factory=list)  # other distinct works in the same photo


class PhotoIdentification(BaseModel):
    photo_id: str
    claim: Claim
    candidates: list[Candidate] = Field(default_factory=list)


class Book(BaseModel):
    id: str
    photo_ids: list[str]
    photo_names: list[str] = Field(default_factory=list)
    author: str = ""
    title: str = ""
    volumes: str = ""
    language: str = ""
    publisher: str = ""
    year: int | None = None
    year_certain: bool = False
    isbn: str = ""
    edition_evidence: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    reasons: list[str] = Field(default_factory=list)
    status: Literal["auto", "auto_flagged", "pending_review", "accepted", "rejected", "exception"] = "pending_review"
    quantity: int = 1


class ReviewDecision(BaseModel):
    """A human decision on a book from the review queue (work/review.xlsx)."""

    book_id: str
    # add: a book the pipeline missed (stray volume); exception: kept out of pricing for research by hand
    # or more photos later (owner, 2026-11-26); on a row without book_id it adds the book as an exception
    action: Literal["accept", "override", "reject", "add", "exception"]
    photos: list[str] = Field(default_factory=list)  # for "add": photo file names showing the book
    overrides: dict[str, str | int | bool | None] = Field(default_factory=dict)
    note: str = ""
    decided_at: datetime
