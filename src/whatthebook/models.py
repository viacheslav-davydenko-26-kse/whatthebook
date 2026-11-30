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


class SiteAttempt(BaseModel):
    """Stages 5-6 for one book on one site: the search, the kept offer and its screenshot.
    Cached per (book_id, "offers:<site>"); `blocked` and `error` are retried on the next run,
    `none` means the site was searched and nothing qualified (or no qualifying offer passed capture)."""

    book_id: str
    site: str  # module name, e.g. "abebooks"
    # exception: an ok offer the visual audit rejected (e.g. wrong edition); never priced, never retried
    status: Literal["ok", "none", "blocked", "error", "exception"] = "error"
    pinned_isbn: str = ""  # the search was by this ISBN (edition pinned); "" = title + author search
    offers_seen: int = 0
    offers_ok: int = 0
    rejected: list[str] = Field(default_factory=list)  # examples: "12.00 not used (New)"
    # kept offer (status ok)
    price: str = ""  # Decimal as text, as shown on the page
    currency: str = ""
    condition: str = ""
    url: str = ""
    offer_title: str = ""
    offer_publisher: str = ""
    offer_year: int | None = None
    # screenshot
    screenshot: str = ""  # path of the passing screenshot (status ok only)
    failed_screenshots: list[str] = Field(default_factory=list)  # kept for the audit, never priced
    visible_price: str = ""  # price text read from the DOM at capture time
    checks: dict[str, bool] = Field(default_factory=dict)
    cover_inliers: int | None = None  # ORB matches between the page's cover image and the book photo
    notes: list[str] = Field(default_factory=list)
    error: str = ""
    captchas: int = 0
    seconds: float = 0.0
    attempted_at: datetime | None = None


ACCEPT_MARKS = ("✓", "✔")
REJECT_MARKS = ("✗", "✘")
ACCEPT_WORDS = {"так", "ok", "accept", "yes", "+"}
REJECT_WORDS = {"x", "х", "ні", "no", "reject", "-"}  # "х" is Cyrillic


def verdict_kind(text: str) -> Literal["accept", "reject"] | None:
    """How a proof-sheet verdict reads: "accept", "reject", or None when it is neither (the import then
    refuses the sheet). Strict on purpose: free text such as "ні" or "x" must never count as accepted."""
    v = text.strip()
    if not v:
        return None
    if v.startswith(REJECT_MARKS):
        return "reject"
    if v.startswith(ACCEPT_MARKS):
        return "accept"
    first = v.split()[0].lower().rstrip(".,:;!")
    if first in REJECT_WORDS:
        return "reject"
    if first in ACCEPT_WORDS and len(v.split()) == 1:
        return "accept"
    return None


def verdict_reason(text: str) -> str:
    """A rejection's reason without its marker: "✗ не та ціна" -> "не та ціна", "ні, інше видання" -> "інше видання"."""
    v = text.strip()
    if v.startswith(REJECT_MARKS):
        return v[1:].strip(" ,.:;-")
    parts = v.split(maxsplit=1)
    return parts[1].strip(" ,.:;-") if len(parts) > 1 else ""


class PriceVerdict(BaseModel):
    """The owner's verdict on one price from the proof sheet (`wtb proof import`). Cached per
    (book_id, "verdict:<site>"); it applies only while the attempt still has the same offer."""

    book_id: str
    site: str
    verdict: str  # as typed; read by verdict_kind(): "✓ так"/"так"/"ok" accept, "✗ ..."/"x"/"ні ..." reject
    comment: str = ""
    price: str = ""
    currency: str = ""
    url: str = ""
    decided_at: datetime

    @property
    def accepted(self) -> bool:
        return verdict_kind(self.verdict) == "accept"


class DriveFile(BaseModel):
    """One screenshot uploaded to Google Drive (stage 7). Cached per (sha256 of the file, "drive"), so a
    re-run never uploads the same bytes twice and a recaptured screenshot gets its own file."""

    screenshot_sha256: str
    file_id: str
    name: str  # file name in Drive
    remote_path: str  # rclone path, e.g. "wtb:WhatTheBook screenshots 2026-11-27/Foo-AbeBooks-1.jpg"
    local_path: str = ""  # where the screenshot was when it was uploaded
    shared: bool = False  # "anyone with the link can view" applied
    uploaded_at: datetime | None = None
    shared_at: datetime | None = None

    @property
    def web_view_link(self) -> str:
        return f"https://drive.google.com/file/d/{self.file_id}/view"
