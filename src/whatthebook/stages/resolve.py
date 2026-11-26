"""Stage 3: score evidence, group photos into books, choose edition, assign confidence.

Deterministic and free. See docs/stages/identification.md for the rules."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from ..models import Book, Candidate, Claim, LensResult, Photo, PhotoIdentification
from ..textutil import (author_match, detect_language, fold, title_exact_sim, title_sim)

STAGE, VERSION = "resolve", 1


@dataclass
class PhotoEvidence:
    photo: Photo
    lens: LensResult
    ident: PhotoIdentification
    support: int = 0  # Lens matches agreeing with the claim title
    best: Candidate | None = None  # best catalogue candidate for the work
    best_score: float = 0.0
    notes: list[str] = field(default_factory=list)


def _cand_title(c: Candidate) -> str:
    return f"{c.title} {c.subtitle}".strip()


def score_candidate(c: Candidate, claim: Claim) -> float:
    """0-1 agreement between a catalogue record and the photo-side claim."""
    if not claim.title:
        return 0.0
    t = title_sim(_cand_title(c), claim.title) / 100
    a = 1.0 if (claim.author and any(author_match(x, claim.author) for x in c.authors)) else (
        0.5 if not claim.author else 0.0)
    lang_ok = 1.0
    if c.language and claim.language and c.language != claim.language:
        lang_ok = 0.0
    return round(0.55 * t + 0.30 * a + 0.15 * lang_ok, 3)


def evaluate_photo(photo: Photo, lens: LensResult, ident: PhotoIdentification) -> PhotoEvidence:
    ev = PhotoEvidence(photo=photo, lens=lens, ident=ident)
    claim = ident.claim
    if claim.title:
        from .candidates import match_consensus
        _, _, titles = match_consensus(lens)
        ev.support = sum(1 for t in titles if title_sim(t, claim.title) >= 85)
    for c in ident.candidates:
        s = score_candidate(c, claim)
        if s > ev.best_score:
            ev.best, ev.best_score = c, s
    return ev


VOLUME_RE = re.compile(
    r"\b(?:erster|zweiter|dritter|vierter|fünfter|\d+\.?)\s+band\b|\bband\s+\d+\b|\bvol(?:ume)?\.?\s*\d+\b|"
    r"\b\d+\s+b(?:ä|ae)nde\s+in\s+\d+\s+b(?:ä|ae)nden\b|\bin\s+(?:\w+)\s+b(?:ä|ae)nden\b|"
    r"\b\d+\s+vols?\.?(?:\s+in\s+\d+)?\b|\btom\s+\d+\b", re.I)


def core_title(t: str) -> str:
    """Title without volume designators, bracketed notes or contents after a dash/colon-volume:
    'Werke — Erster Band: Fantasiestücke ...' -> 'Werke'; 'Werke [or Werke in vier Bänden]' -> 'Werke'."""
    t = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", t or "")
    t = re.split(r"\s[—–]\s|\.\s+(?:Erster|Zweiter|Band|Volume|Vol|Inhalt|Mit)\b", t)[0]
    t = VOLUME_RE.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip(" .,:;")


def _same_book(a: PhotoEvidence, b: PhotoEvidence, window_s: int) -> bool:
    ca, cb = a.ident.claim, b.ident.claim
    if not (ca.title and cb.title):
        return False
    ta, tb = a.photo.taken_at, b.photo.taken_at
    if not (ta and tb) or abs((ta - tb).total_seconds()) > window_s:
        return False
    if ca.language and cb.language and ca.language != cb.language:
        return False
    if ca.author and cb.author and not author_match(ca.author, cb.author):
        return False
    if not (ca.author or cb.author):
        return False
    # token_set lets "Werke" match "Werke, Erster Band"; the exact ratio guards lookalike titles
    # such as "...Age of Revolution" vs "...Age of Emancipation" (both share most tokens).
    ta_, tb_ = core_title(ca.title), core_title(cb.title)
    if title_sim(ta_, tb_) < 85:
        return False
    fa, fb = set(fold(ta_).split()), set(fold(tb_).split())
    small, big = (fa, fb) if len(fa) <= len(fb) else (fb, fa)
    if small and small <= big:  # one core title's tokens contained in the other's ("Werke" ⊂ "Werke Erster Band")
        return True
    return title_exact_sim(ta_, tb_) >= 92


def group_photos(evs: list[PhotoEvidence], window_s: int) -> list[list[PhotoEvidence]]:
    groups: list[list[PhotoEvidence]] = []
    for ev in sorted(evs, key=lambda e: e.photo.taken_at or datetime.min):
        for g in groups:
            if any(_same_book(ev, other, window_s) for other in g):
                g.append(ev)
                break
        else:
            groups.append([ev])
    return groups


def _pick_claim(g: list[PhotoEvidence]) -> Claim:
    """Prefer the claim with the most filled fields; fill gaps from the others."""
    claims = sorted((e.ident.claim for e in g),
                    key=lambda c: sum(bool(x) for x in (c.title, c.author, c.publisher, c.year, c.volumes)),
                    reverse=True)
    merged = claims[0].model_copy(deep=True)
    for c in claims[1:]:
        for f in ("author", "publisher", "year", "volumes", "language"):
            if not getattr(merged, f) and getattr(c, f):
                setattr(merged, f, getattr(c, f))
        merged.multi_object = merged.multi_object or c.multi_object
    return merged


PUB_NOISE = {"inc", "ltd", "llc", "gmbh", "co", "company", "publisher", "publishers", "publishing",
             "verlag", "verlagsbuchhandlung", "books", "book", "editura", "wydawnictwo", "wydawnictwa", "the"}


def _pub_core(p: str) -> str:
    words = fold(p.replace("&", " and ")).split()
    return " ".join(w for w in words if w not in PUB_NOISE)


def _initials(p: str) -> str:
    return "".join(w[0] for w in fold(p.replace("&", " ")).split() if w not in {"and", "the", "of"})


def _publisher_match(a: str, b: str) -> bool:
    if not a or not b:
        return False
    for x, y in ((a, b), (b, a)):  # acronyms: "AKPE" = "Andy Kilpatrick Publishing Empire"
        xs = re.sub(r"[^A-Za-z]", "", x)
        if 2 <= len(xs) <= 6 and xs.isupper() and _initials(y).startswith(xs.lower()):
            return True
    fa, fb = _pub_core(a), _pub_core(b)
    if not fa or not fb:
        return False
    aliases = [("oxford university press", "clarendon"), ("oup", "oxford")]
    for x, y in aliases:
        if (x in fa or y in fa) and (x in fb or y in fb):
            return True
    from rapidfuzz import fuzz
    return any(fuzz.partial_ratio(fa, part.strip()) >= 85 for part in fb.split(";")) or \
        fuzz.partial_ratio(fa, fb) >= 85


def resolve_group(g: list[PhotoEvidence], cfg_identify: dict) -> Book:
    claim = _pick_claim(g)
    reasons: list[str] = []
    evidence: list[str] = []
    best = max((e for e in g), key=lambda e: e.best_score)
    cand = best.best
    all_cands = [c for e in g for c in e.ident.candidates]

    # ---- work identity ----
    title = claim.title or (cand.title if cand else "")
    no_overview = not any(e.lens.ai_overview for e in g)
    if no_overview and cand and title:
        # Without an AI overview the claim title comes from shop match titles and can be a fragment of
        # another listing ("Central Europe /" for "Revolution in Central Europe, 1918-1919", M3). Use the
        # catalogue title when it contains the fragment, the author agrees and Lens matches support it.
        full = _cand_title(cand)
        frag, whole = set(fold(title).split()), set(fold(full).split())
        supported = sum(1 for e in g for m in e.lens.matches if title_exact_sim(m.title, full) >= 80)
        if frag and frag < whole and claim.author and any(author_match(a, claim.author) for a in cand.authors) \
                and supported >= 2:
            reasons.append(f"title from catalogue (Lens title was a fragment: {title!r})")
            title = full
            author = cand.authors[0] if cand.authors else claim.author
            claim = claim.model_copy(update={"title": full, "author": author})
    author = claim.author or (cand.authors[0] if cand and cand.authors else "")
    # An explicit language (stated by Lens) wins; otherwise a matching catalogue record's language beats
    # a guess from the title ("Lectures on Rhetoric and Belles Lettres" is not French).
    cat_lang = cand.language if (cand and best.best_score >= 0.8) else ""
    if not cat_lang:  # the best record may lack a language (OL work-level hits); vote over the matching ones
        langs = Counter(c.language for e in g for c in e.ident.candidates
                        if c.language and score_candidate(c, e.ident.claim) >= 0.8)
        if langs and (len(langs) == 1 or langs.most_common(2)[0][1] > langs.most_common(2)[1][1]):
            cat_lang = langs.most_common(1)[0][0]
    if claim.language_explicit:
        language = claim.language
    else:
        language = cat_lang or claim.language or detect_language(title)
    if not language and title:  # short titles are ambiguous alone; add the agreeing Lens match titles
        from .candidates import match_consensus
        ctx = [t for e in g for t in match_consensus(e.lens)[2] if title_sim(t, title) >= 85][:6]
        language = detect_language(title, ctx) if ctx else ""
    support = max(e.support for e in g)

    # ---- edition: publisher / year / isbn ----
    isbn_cands = [c for c in all_cands if c.via.startswith("lens-isbn:")]
    publisher, year, isbn = claim.publisher, None, ""
    year_sources: list[tuple[str, int]] = []
    if claim.publisher:
        evidence.append(f"publisher from Lens overview: {claim.publisher}")
    if claim.year:
        year_sources.append(("lens overview", claim.year))
    for c in isbn_cands:
        if score_candidate(c, claim) < 0.75:
            continue
        # A Lens result URL may show a *different* edition of the same work (seen in M1: the
        # Routledge ISBN for a University of Minnesota Press title page). Only an ISBN whose
        # publisher agrees with the photo-side publisher counts as edition evidence.
        if not (claim.publisher and c.publisher and _publisher_match(claim.publisher, c.publisher)):
            reasons.append(f"other edition seen: {c.publisher or '?'} {c.year or ''} (ISBN {c.isbns[0]}), not used")
            continue
        evidence.append(f"ISBN {c.isbns[0]} from a Lens result, publisher agrees")
        if c.year:
            year_sources.append((f"isbn {c.isbns[0]}", c.year))
        isbn = isbn or c.isbns[0]
    if not claim.publisher and not isbn:
        # No publisher stated anywhere: take the edition whose ISBN appears in the most Lens result URLs
        # (a unique maximum only). Still Google's choice from the photo, so the year stays uncertain.
        from ..textutil import isbns_in_url
        hits: dict[str, tuple[int, Candidate]] = {}
        for c in isbn_cands:
            if score_candidate(c, claim) < 0.75:
                continue
            i = c.via.split(":", 1)[1]
            n = sum(1 for e in g for u in e.lens.urls if i in isbns_in_url(u))
            hits[i] = (n, c)
        ranked = sorted(hits.values(), key=lambda x: -x[0])
        if ranked and ranked[0][0] >= 2 and (len(ranked) == 1 or ranked[0][0] > ranked[1][0]):
            n, c = ranked[0]
            isbn, publisher = c.isbns[0], c.publisher
            if c.year:
                year_sources.append((f"isbn {isbn}", c.year))
            evidence.append(f"ISBN {isbn} seen in {n} Lens result URLs (most frequent edition): {c.publisher}")
            reasons[:] = [r for r in reasons if f"(ISBN {isbn})" not in r]
    for c in all_cands:
        if c.via.startswith("lens-isbn:") or not c.year or score_candidate(c, claim) < 0.8:
            continue
        if publisher and c.publisher and _publisher_match(publisher, c.publisher) and c.source == "googlebooks":
            year_sources.append((f"googlebooks {c.edition_key}", c.year))
    if year_sources:
        counts: dict[int, int] = {}
        for _, y in year_sources:
            counts[y] = counts.get(y, 0) + 1
        year = max(counts, key=lambda y: (counts[y], -y))
        agreeing = {src for src, y in year_sources if abs(y - year) <= 1}
        # Google's overview and ISBNs from Google results are NOT independent: they reflect Google's
        # choice of edition from the cover. The year is certain only if it is printed in the photo
        # (as reported by the source) and nothing contradicts it.
        year_certain = claim.year_printed and claim.year == year and len(counts) == 1
        evidence.append(f"year {year} from {', '.join(sorted(agreeing))}"
                        + ("" if year_certain else " (edition chosen by Google from the cover; verify)"))
    else:
        year_certain = False

    # ---- confidence ----
    c_claim = 1.0 if (claim.title and claim.author) else (0.5 if claim.title else 0.0)
    c_support = min(1.0, support / 4)
    c_biblio = best.best_score
    c_lang = 1.0
    if cand and cand.language and language and cand.language != language and claim.language_explicit:
        c_lang = 0.0
        reasons.append(f"language conflict: photo {language} vs catalogue {cand.language}")
    conf = 0.30 * c_claim + 0.25 * c_support + 0.30 * c_biblio + 0.15 * c_lang
    reasons.append(f"claim={c_claim:.2f} lens_support={support} catalogue={c_biblio:.2f} lang={c_lang:.0f}")
    if not author:
        conf = min(conf, 0.6)
        reasons.append("no author")
    if claim.multi_object:
        conf = min(conf, 0.5)
        reasons.append("several volumes/spines: a human checks every volume belongs to this set")
    if c_biblio < 0.6 and support < 2:
        conf = min(conf, 0.5)
        reasons.append("no independent confirmation")
    conf = round(conf, 3)

    auto_t = float(cfg_identify.get("auto_threshold", 0.8))
    flag_t = float(cfg_identify.get("flag_threshold", 0.55))
    if not (publisher or year_sources or isbn):
        status = "pending_review"
        reasons.append("no edition evidence")
    elif not language:  # a different language is a different book: never price an unknown one
        status = "pending_review"
        reasons.append("language unknown")
    elif conf >= auto_t and year_certain:
        status = "auto"
    elif conf >= auto_t:
        status = "auto_flagged"  # work is certain, edition is Google's best guess: priced, with a note
        reasons.append("edition not independently confirmed")
    elif conf >= flag_t:
        status = "auto_flagged"
    else:
        status = "pending_review"

    photo_ids = [e.photo.id for e in g]
    return Book(
        id=hashlib.sha256("|".join(sorted(photo_ids)).encode()).hexdigest()[:12],
        photo_ids=photo_ids, photo_names=[e.photo.name for e in g],
        author=author, title=title, volumes=claim.volumes, language=language,
        publisher=publisher, year=year, year_certain=year_certain, isbn=isbn,
        edition_evidence=evidence, confidence=conf, reasons=reasons, status=status)


def resolve_groups(evs: list[PhotoEvidence], cfg_identify: dict) -> list[tuple[Book, list[PhotoEvidence]]]:
    """Group photos into books and resolve each; keeps the evidence for the review queue."""
    window = int(cfg_identify.get("group_window_s", 180))
    out = []
    for g in group_photos(evs, window):
        b = resolve_group(g, cfg_identify)
        failed = [e.photo.name for e in g if e.lens.status != "ok"]
        if failed:  # a photo Lens could not read is never dropped: it goes to a human
            b.status = "pending_review"
            b.reasons.append(f"Lens {g[0].lens.status} for {', '.join(failed)}: {g[0].lens.error}".strip(": "))
        out.append((b, g))
    return out


def resolve_all(evs: list[PhotoEvidence], cfg_identify: dict) -> list[Book]:
    return [b for b, _ in resolve_groups(evs, cfg_identify)]
