"""Batches and confirmation gates (M7).

A batch is one folder, `batches/<name>/` (layout.py), with its photos in `photos/`. It is registered in work/state.db (stage `batch`)
with its photos and the short IDs given at the identify gate: `P001…` for photos (by time taken, then
file name) and `B001…` for books (catalogue order). IDs are never renumbered; new photos and books are
appended. The batch's book list is cached under stage `books`, item `batch:<name>`.

Gates record what the owner confirmed (stage `gate`, item `<batch>:<gate>`): the time, the counts and a
fingerprint of the confirmed content. A later command recomputes the fingerprint; if it differs (a book
changed after the confirmation, an offer was redone), the gate is `stale` and must be confirmed again.
Nothing is deleted when a gate goes stale."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from ..models import Book, Photo, PriceVerdict, SiteAttempt
from ..store import Store

STAGE, VERSION = "batch", 1
GATE_STAGE, GATE_VERSION = "gate", 1
BOOKS_STAGE, BOOKS_VERSION = "books", 1
GATES = ("identify", "capture", "report")
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp"}
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class GateError(Exception):
    """A command was started before the gate it depends on was confirmed (or the gate went stale)."""


def check_name(name: str) -> str:
    if not NAME_RE.match(name):
        raise ValueError(f"batch name {name!r}: use letters, digits, '.', '_' or '-' (no spaces, max 64)")
    return name


def photo_files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in PHOTO_EXT)


def file_id(path: Path) -> str:
    """The photo id used everywhere in the cache: sha256 of the file bytes, 12 hex (stages/ingest.py)."""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


# --- registry ---------------------------------------------------------------------------------------

def registry(store: Store, name: str) -> dict | None:
    return store.get_json(name, STAGE, VERSION)


def register(store: Store, name: str, folder: Path) -> dict:
    """Create the batch record (idempotent). The photos themselves are read from `folder` each run."""
    reg = registry(store, name)
    if reg is None:
        reg = {"name": check_name(name), "folder": str(folder), "photos": {}, "books": {},
               "created_at": datetime.now(timezone.utc).isoformat()}
        store.put_json(name, STAGE, VERSION, reg)
    return reg


def all_batches(store: Store) -> list[dict]:
    rows = store.db.execute("SELECT data FROM results WHERE stage=? AND version=? AND status='ok'",
                            (STAGE, VERSION)).fetchall()
    return sorted((json.loads(d) for (d,) in rows), key=lambda r: r.get("created_at", ""))


def save_books(store: Store, name: str, books: list[Book]) -> None:
    store.put_json(f"batch:{name}", BOOKS_STAGE, BOOKS_VERSION, [b.model_dump(mode="json") for b in books])


def load_books(store: Store, name: str) -> list[Book] | None:
    data = store.get_json(f"batch:{name}", BOOKS_STAGE, BOOKS_VERSION)
    return None if data is None else [Book.model_validate(d) for d in data]


def known_books(store: Store) -> list[Book]:
    """Every book of every registered batch, then the legacy `_all` list, de-duplicated, in that order.
    Used where one batch must not disturb another's files (screenshot names, the screens/ folder)."""
    seen, out = set(), []
    lists = [load_books(store, r["name"]) or [] for r in all_batches(store)]
    legacy = store.get_json("_all", BOOKS_STAGE, BOOKS_VERSION) or []
    for books in [*lists, [Book.model_validate(d) for d in legacy]]:
        for b in books:
            if b.id not in seen:
                seen.add(b.id)
                out.append(b)
    return out


def batch_of(store: Store) -> dict[str, str]:
    """book id -> the batch it belongs to (a book is in one batch: its id comes from its photos' bytes)."""
    out: dict[str, str] = {}
    for r in all_batches(store):
        for b in load_books(store, r["name"]) or []:
            out.setdefault(b.id, r["name"])
    return out


def assign_ids(store: Store, name: str, photos: list[Photo], books: list[Book]) -> dict:
    """Give every new photo a `P###` and every new book a `B###`; existing IDs never change."""
    reg = registry(store, name)
    if reg is None:
        raise GateError(f"batch {name!r} is not registered")
    pmap, bmap = reg.setdefault("photos", {}), reg.setdefault("books", {})
    n = max((int(v["id"][1:]) for v in pmap.values()), default=0)
    for p in sorted(photos, key=lambda p: (p.taken_at is None, p.taken_at or datetime.min, p.name)):
        if p.id not in pmap:
            n += 1
            pmap[p.id] = {"id": f"P{n:03d}", "name": p.name}
    n = max((int(v[1:]) for v in bmap.values()), default=0)
    for b in books:
        if b.id not in bmap:
            n += 1
            bmap[b.id] = f"B{n:03d}"
    store.put_json(name, STAGE, VERSION, reg)
    return reg


# --- fingerprints -----------------------------------------------------------------------------------

def _digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def identify_fingerprint(books: list[Book]) -> str:
    """What the owner confirms at gate 2.1: every book's identity, status and photos."""
    return _digest(sorted([b.id, b.status, b.author, b.title, b.volumes, b.language, b.publisher,
                           b.year, b.quantity, b.isbn, sorted(b.photo_ids)] for b in books))


def file_sha256(path: str | Path) -> str:
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""


def capture_fingerprint(store: Store, books: list[Book], sites: list[str], want: int) -> str:
    """What the owner confirms at gate 2.2: every priced book's attempts in use (price, offer, screenshot
    bytes) and the verdicts on them."""
    from .index import book_attempts
    from .offers import PRICED_STATUSES, VERDICT_PREFIX, VERDICT_VERSION
    rows = []
    for b in books:
        if b.status not in PRICED_STATUSES:
            continue
        for site, a, role in book_attempts(store, b, sites, want):
            if a is None:
                rows.append([b.id, site, role])
                continue
            v = store.get_any(b.id, VERDICT_PREFIX + site, VERDICT_VERSION, PriceVerdict)
            rows.append([b.id, site, role, a.status, a.price, a.currency, a.url,
                         file_sha256(a.screenshot) if role == "used" else "",
                         v.verdict if v else "", (v.price, v.currency, v.url) if v else None])
    return _digest(rows)


def used_attempts(store: Store, books: list[Book], sites: list[str], want: int) -> list[tuple[Book, SiteAttempt]]:
    from .index import book_attempts
    from .offers import PRICED_STATUSES
    return [(b, a) for b in books if b.status in PRICED_STATUSES
            for _, a, role in book_attempts(store, b, sites, want) if role == "used"]


# --- gates ------------------------------------------------------------------------------------------

def gate(store: Store, name: str, which: str) -> dict | None:
    return store.get_json(f"{name}:{which}", GATE_STAGE, GATE_VERSION)


def gate_state(store: Store, name: str, which: str, fingerprint: str) -> str:
    g = gate(store, name, which)
    if g is None:
        return "pending"
    return "done" if g["fingerprint"] == fingerprint else "stale"


def record_gate(store: Store, name: str, which: str, fingerprint: str, counts: dict) -> dict:
    g = {"gate": which, "confirmed_at": datetime.now(timezone.utc).isoformat(), "fingerprint": fingerprint,
         "counts": counts}
    store.put_json(f"{name}:{which}", GATE_STAGE, GATE_VERSION, g)
    return g


def require(store: Store, name: str, which: str, fingerprint: str, how: str) -> dict:
    """Raise GateError unless the gate is confirmed and still matches the current content."""
    state = gate_state(store, name, which, fingerprint)
    if state == "pending":
        raise GateError(f"gate '{which}' of batch {name!r} is not confirmed yet: run `{how}`")
    if state == "stale":
        raise GateError(f"gate '{which}' of batch {name!r} was confirmed on "
                        f"{gate(store, name, which)['confirmed_at'][:16]} but the content changed since: "
                        f"check it and run `{how}` again")
    return gate(store, name, which)
