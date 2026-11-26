"""Stage 2: turn Lens output into a Claim (what the photo says) and bibliographic Candidates.

The AI Overview and the match titles are photo-side evidence from Google; Open Library and
Google Books are independent catalogue evidence. Nothing here decides — resolve.py scores."""

from __future__ import annotations

import re
from collections import Counter

from ..biblio.googlebooks import GoogleBooks
from ..biblio.openlibrary import OpenLibrary
from ..models import Candidate, Claim, LensResult, PhotoIdentification
from ..textutil import (author_match, clean_match_title, detect_language, fold, title_sim,
                        years_in)

STAGE, VERSION = "candidates", 1

KV_RE = re.compile(
    r"^\s*(?P<k>Title|Book Title|Full Title|Author|Authors|Author\(s\)|Editor|Editors|Edited by|Compiled by|"
    r"Coordinator|Scientific Coordinator|General Editor|Translator|Publisher|Publishing House|Year|"
    r"Publication Year|Published|Publication Date|Date|Edition|Language|Volumes?|Series|Set)\s*:\s*(?P<v>.+)$",
    re.I | re.M)

LEAD_RE = re.compile(
    r"(?:This is|These are|The book shown is|The books shown are|This appears to be|This image shows|"
    r"The image shows|This book is|This shows|Shown is|You are looking at)\s+"
    r"(?:a |an |the )?(?:(?:front |back )?(?:cover|title page|spines?|dust jacket|book|volume|copy|"
    r"edition|set|multi-volume set|collection|first volume|hardcover|paperback)\s+(?:of|from|for)\s+)*"
    r"(?:the |a |an )?(?P<rest>[^\n]+)", re.I)

BY_RE = re.compile(r"\s+(?:by|edited by|compiled by|written by|authored by)\s+(?P<author>[^,.;()\n]+?)"
                   r"(?=,|\.|;|\(| who | published | featuring | in \d| from |$)", re.I)

LANG_WORDS = {"german": "de", "polish": "pl", "english": "en", "romanian": "ro", "french": "fr",
              "russian": "ru", "ukrainian": "uk", "hungarian": "hu", "italian": "it", "spanish": "es"}
LANG_PHRASE_RE = re.compile(r"\b(" + "|".join(LANG_WORDS) + r")[- ](?:language|edition|translation|original|novel|text)",
                            re.I)
VOL_RE = re.compile(r"\b(?P<n>\d{1,2}|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)[- ]volumes?\b"
                    r"|\bin (?P<n2>\d{1,2}|zwölf|zwoelf|vier|drei|zwei|twelve|four) (?:volumes|Bänden|Baenden)\b", re.I)
PUB_BY_RE = re.compile(r"\bpublished by\s+(?P<p>[A-Z][^,.;()\n]+)", re.I)


def _kv(ai: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in KV_RE.finditer(ai):
        k = m.group("k").lower()
        out.setdefault(k, m.group("v").strip())
    return out


def _strip_parenthetical(s: str) -> str:
    return re.sub(r"\s*\([^)]*\)", "", s).strip(" .,;:")


def parse_ai_overview(ai: str) -> Claim:
    c = Claim()
    if not ai:
        return c
    kv = _kv(ai)
    first = ai.strip().split("\n", 1)[0]
    m = LEAD_RE.search(first)
    if m:
        rest = m.group("rest")
        bm = BY_RE.search(rest)
        if bm:
            c.title = _strip_parenthetical(rest[:bm.start()])
            c.author = _strip_parenthetical(bm.group("author"))
        else:
            c.title = _strip_parenthetical(re.split(r",| published | which | a comprehensive | a classic ", rest)[0])
    for k in ("title", "book title", "full title"):
        if kv.get(k):
            c.title = _strip_parenthetical(kv[k])
            break
    for k in ("author", "authors", "author(s)", "editor", "editors", "edited by", "compiled by",
              "coordinator", "scientific coordinator", "general editor"):
        if kv.get(k) and not c.author:
            c.author = _strip_parenthetical(re.split(r";| and |,", kv[k])[0])
    pub = kv.get("publisher") or kv.get("publishing house")
    if not pub:
        pm = PUB_BY_RE.search(ai)
        pub = pm.group("p") if pm else ""
    c.publisher = _strip_parenthetical(pub)[:120]
    for k in ("year", "publication year", "published", "publication date", "date"):
        ys = years_in(kv.get(k, ""))
        if ys:
            c.year = ys[0]
            break
    if c.year is None:
        ym = re.search(r"\b(?:published|printed|issued)\b[^.\n]{0,60}?\b(1[5-9]\d\d|20[0-2]\d)\b", ai, re.I)
        if ym:
            c.year = int(ym.group(1))
    lm = LANG_PHRASE_RE.search(ai) or (re.search(r"\b(" + "|".join(LANG_WORDS) + r")\b", kv.get("language", ""), re.I))
    if lm:
        c.language = LANG_WORDS[lm.group(1).lower()]
    vm = VOL_RE.search(ai)
    if vm:
        c.volumes = vm.group("n") or vm.group("n2") or ""
    c.sources.append("ai_overview")
    return c


def match_consensus(lens: LensResult) -> tuple[str, int, list[str]]:
    """Most-supported cleaned match title, its support count, and all cleaned titles."""
    titles = [clean_match_title(m.title) for m in lens.matches]
    titles = [t for t in titles if len(fold(t)) >= 3]
    if not titles:
        return "", 0, []
    best, best_support = "", 0
    for t in titles:
        support = sum(1 for u in titles if title_sim(t, u) >= 85)
        if support > best_support or (support == best_support and len(t) > len(best)):
            best, best_support = t, support
    return best, best_support, titles


def build_claim(lens: LensResult, method: str = "rules") -> Claim:
    if method == "rules":
        from ..claims import rules_claim
        return rules_claim(lens)
    if method == "haiku":
        from ..llm.claude import haiku_claim
        return haiku_claim(lens)
    if method == "aimode":
        from ..claims import aimode_claim
        return aimode_claim(lens)
    # "v1": the original run-1 parser, kept for comparison
    claim = parse_ai_overview(lens.ai_overview)
    consensus, support, titles = match_consensus(lens)
    if consensus:
        claim.sources.append(f"matches:{support}")
        if not claim.title:
            claim.title = consensus
    if not claim.language and claim.title:
        # Short titles are ambiguous on their own; add the agreeing match titles as context.
        agreeing = [t for t in titles if title_sim(t, claim.title) >= 85][:6]
        claim.language = detect_language(". ".join([claim.title, *agreeing]))
    return claim


def gather_candidates(claim: Claim, lens: LensResult, ol: OpenLibrary, gb: GoogleBooks,
                      max_isbns: int = 6) -> list[Candidate]:
    cands: list[Candidate] = []
    if claim.title:
        cands += ol.search(claim.title, claim.author)
        if not cands and claim.author:
            cands += ol.search(claim.title)
        cands += gb.search(claim.title, claim.author)
    # ISBNs seen in Lens result URLs or written in the AI text: resolve those whose catalogue record
    # matches the claimed work (an AI-written ISBN is never trusted without that check).
    from ..textutil import isbns_in_url
    text_isbns = isbns_in_url(re.sub(r"(?<=\d)[-\s](?=\d)", "", lens.ai_overview or ""))
    counted = Counter(text_isbns * 2 + list(lens.isbns))
    for isbn, _ in counted.most_common(max_isbns):
        c = ol.by_isbn(isbn) or gb.by_isbn(isbn)
        if not c:
            continue
        c.via = f"lens-isbn:{isbn}"
        if claim.title and title_sim(c.title + " " + c.subtitle, claim.title) < 70:
            continue  # an unrelated book that happened to be on the results page
        if claim.author and c.authors and not any(author_match(a, claim.author) for a in c.authors):
            continue
        cands.append(c)
    return cands


def identify_photo(lens: LensResult, ol: OpenLibrary, gb: GoogleBooks,
                   method: str = "rules") -> PhotoIdentification:
    claim = build_claim(lens, method)
    return PhotoIdentification(photo_id=lens.photo_id, claim=claim,
                               candidates=gather_candidates(claim, lens, ol, gb))
