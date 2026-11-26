"""Optional, paid: Claude Haiku reads the Lens text (AI Overview + match titles) and returns
structured bibliographic fields. Text only (no image), so it is very cheap. Off unless
ANTHROPIC_API_KEY is set; every call is cached on disk and its token usage logged."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from pydantic import BaseModel

from ..models import Claim, LensResult
from ..textutil import norm_lang

MODEL = "claude-haiku-5-5"
CACHE_DIR = Path(__file__).resolve().parents[3] / "work" / "raw" / "haiku"
USAGE_LOG = CACHE_DIR / "usage.jsonl"

SYSTEM = (
    "You extract library-catalogue data about physical books from Google Lens output for a photo "
    "of a book (cover, title page or spines). Use only the evidence given; never invent. "
    "The AI Overview is usually right about the book but may add background facts (original "
    "publication, other editions); prefer details it says are printed or shown in the photo. "
    "Match titles are shop listings of possibly different editions; use them to confirm the work, "
    "not the edition. A different language or translation is a different book. If several "
    "distinct works are visible (e.g. spines of different authors), list each. If several "
    "volumes of one set are visible, list the set once with the volume numbers."
)


class BookOut(BaseModel):
    title: str
    author: str  # main author; for edited collective works the editor/coordinator
    publisher: str  # "" if not evidenced for THIS copy
    year: int | None  # only if the evidence says it is this copy's edition year
    language: str  # ISO 639-1 of the book's text
    volumes: str  # e.g. "1-4" or "" for a single volume


class LensReading(BaseModel):
    books: list[BookOut]


def _evidence(lens: LensResult) -> str:
    lines = ["AI OVERVIEW:", (lens.ai_overview or "(none)")[:3000], "", "LENS MATCH TITLES (source: title):"]
    for m in lens.matches[:40]:
        lines.append(f"- [{m.tab}] {m.source}: {m.title}" + (f" ({m.extra})" if m.extra else ""))
    return "\n".join(lines)


def available() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def read_lens(lens: LensResult) -> LensReading | None:
    evidence = _evidence(lens)
    key = hashlib.sha256((MODEL + SYSTEM + evidence).encode()).hexdigest()[:20]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / f"{key}.json"
    if cache.exists():
        return LensReading.model_validate_json(cache.read_text())
    if not available():
        return None
    import anthropic
    client = anthropic.Anthropic()
    response = client.messages.parse(
        model=MODEL,
        max_tokens=4000,
        system=SYSTEM,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": evidence}],
        output_format=LensReading,
    )
    with USAGE_LOG.open("a") as f:
        f.write(json.dumps({"photo_id": lens.photo_id, "model": MODEL,
                            "input_tokens": response.usage.input_tokens,
                            "output_tokens": response.usage.output_tokens}) + "\n")
    if response.stop_reason == "refusal" or response.parsed_output is None:
        return None
    cache.write_text(response.parsed_output.model_dump_json())
    return response.parsed_output


def haiku_claim(lens: LensResult) -> Claim:
    from ..claims import _strip_author, rules_claim
    reading = read_lens(lens)
    if not reading or not reading.books:
        c = rules_claim(lens)
        c.sources.append("haiku-unavailable")
        return c
    claims = [Claim(title=b.title, author=b.author, publisher=b.publisher, year=b.year,
                    language=norm_lang(b.language), volumes=b.volumes, sources=["haiku"])
              for b in reading.books]
    main = claims[0]
    main.others = claims[1:]
    main.multi_object = len(claims) > 1 or bool(main.volumes)
    if main.author and main.title:
        main.title = _strip_author(main.title, main.author) or main.title
    return main


def usage_summary() -> dict:
    """Total tokens and cost at Haiku 5.5 list prices ($0.10/M in, $0.50/M out, prompts <100K)."""
    tin = tout = n = 0
    if USAGE_LOG.exists():
        for line in USAGE_LOG.read_text().splitlines():
            d = json.loads(line)
            tin += d["input_tokens"]
            tout += d["output_tokens"]
            n += 1
    return {"calls": n, "input_tokens": tin, "output_tokens": tout,
            "usd": round(tin * 0.10 / 1e6 + tout * 0.50 / 1e6, 5)}
