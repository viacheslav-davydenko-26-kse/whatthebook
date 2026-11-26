"""Claim extractors: turn Lens output (AI Overview + match titles) into a Claim.

Several interchangeable methods are compared in M1 (see output/spikes/m1/report.md):
- rules:   free, deterministic patterns (this module)
- aimode:  free, Google AI Mode follow-up question (stages/lens.py collects the answer)
- haiku:   paid (very cheap), Claude Haiku reads the same text (llm/claude.py)
"""

from __future__ import annotations

import re
from collections import Counter

from .models import Claim, LensResult
from .textutil import clean_match_title, detect_language, fold, surname, title_sim, years_in

# ---------------------------------------------------------------- AI Overview cleanup

END_MARKERS = ("AI can make mistakes", "Web results", "Visual matches", "Exact matches",
               "Результати веб-пошуку", "Результаты поиска", "Would you like", "Are you looking",
               "Do you want", "Similar editions")


def overview_core(ai: str) -> tuple[str, list[str]]:
    """Lead sentence(s) and `Key: value` lines; drops source chips and web-result spill-over."""
    for m in END_MARKERS:
        if m in ai:
            ai = ai.split(m, 1)[0]
    lines = [l.strip() for l in ai.split("\n") if l.strip()]
    lead = lines[0] if lines else ""
    kv = []
    for l in lines[1:]:
        # "Key: value" (English) or "Key. value" (Google's Ukrainian/Polish bibliographic blocks)
        m = re.match(r"^([A-ZА-ЯІЇЄҐ][\w &/()'-]{1,40}?)(?::|\.)\s+(\S.*)$", l)
        if m and any(k in ALL_KEYS for k in re.split(r"\s*(?:&|/|,| and | та | і )\s*", m.group(1).strip().lower())):
            kv.append(f"{m.group(1).strip()}: {m.group(2)}")
        elif re.match(r"^[A-Z][\w &/()-]{1,40}:\s+\S", l):
            kv.append(l)
    return lead, kv


KEY_ALIASES = {
    "title": ("title", "book title", "full title", "назва", "повна назва", "оригінальна назва", "tytuł"),
    "author": ("author", "author(s)", "written by", "автор", "autor"),
    "authors": ("authors", "contributing authors", "contributors", "автори", "autorzy"),
    "editor": ("editor", "editors", "edited by", "compiled by", "coordinator", "scientific coordinator",
               "general editor", "compiler", "редактор", "упорядник", "науковий координатор", "координатор",
               "redakcja"),
    "publisher": ("publisher", "publishing house", "imprint", "видавництво", "видавець", "wydawnictwo"),
    "year": ("year", "publication year", "published", "publication date", "date", "edition year",
             "рік видання", "рік", "rok wydania", "rok"),
    "language": ("language", "мова", "język"),
    "volumes": ("volumes", "volume", "set", "volume & contents", "томи", "том", "tomy"),
    "isbn": ("isbn",),
}
ALL_KEYS = {a for aliases in KEY_ALIASES.values() for a in aliases}


def parse_kv(lines: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in lines:
        key, val = line.split(":", 1)
        val = val.strip()
        parts = re.split(r"\s*(?:&|/|,| and | та | і | i )\s*", key.strip().lower())
        for k in parts:
            for canon, aliases in KEY_ALIASES.items():
                if k in aliases and canon not in out:
                    out[canon] = val
                    if len(parts) > 1:
                        out.setdefault("_combined_" + canon, val)
    return out


# ---------------------------------------------------------------- names

HONORIFICS = re.compile(r"\b(?:Prof|Univ|Dr|Mr|Mrs|Ms|Sir|Hon|Rev|Acad|PhD)\.?\s+", re.I)
PARTICLES = {"von", "van", "de", "der", "den", "da", "di", "du", "la", "le", "zu", "y", "of"}


def _is_name_token(tok: str) -> bool:
    t = tok.strip(",;")
    return bool(t) and (t[0].isupper() or t.lower() in PARTICLES or re.fullmatch(r"(?:[A-Z]\.)+", t) is not None)


def name_tail(s: str) -> str:
    """'British historian A. J. P. Taylor' -> 'A. J. P. Taylor' (trailing run of name tokens)."""
    s = HONORIFICS.sub("", re.sub(r"\s*\([^)]*\)?", "", s)).strip(" ,.;:")
    toks = s.split()
    out: list[str] = []
    for tok in reversed(toks):
        if _is_name_token(tok):
            out.insert(0, tok)
        else:
            break
    while out and out[0].lower() in PARTICLES:
        out.pop(0)
    name = " ".join(out).strip(" ,.;:")
    return name if 1 <= len(name.split()) <= 6 else ""


def split_names(s: str) -> list[str]:
    s = HONORIFICS.sub("", re.sub(r"\([^)]*\)", "", s))
    parts = re.split(r",\s*(?:and\s+)?|\s+and\s+|;\s*|&", s)
    return [p.strip(" .") for p in parts if p.strip(" .")]


# ---------------------------------------------------------------- lead sentence

VERB = r"\b(?:is|are|shows?|depicts|features|appears to (?:be|show)|seems to be)\b"
CONTAINER = (r"(?:(?:the|a|an)\s+)?(?:[\w-]+\s+){0,4}?"
             r"(?:title page|front cover|cover|spines?|copy|volume|edition|set|book|novel|work|works|"
             r"collection|printing|issue|dust jacket|hardcover|paperback|region|image|photo)"
             r"(?:\s*\([^)]*\))?\s+(?:of|from|for)\s+")
TITLE_STOP = re.compile(r"\s+by\s+|\s*\(|,\s(?!(?:Vol|Volume|Band|Part|Book)\b)|(?<![A-Z])\.\s|\.$|\s+published\b|\s+featuring\b|\s+specifically\b|"
                        r"\s+which\b|\s+containing\b|\s+translated\b")


def parse_lead(lead: str) -> dict[str, str]:
    out: dict[str, str] = {}
    m = re.search(VERB + r"\s+(?P<rest>.+)$", lead)
    rest = m.group("rest") if m else lead
    # container phrases: "the title page of", "a 1954 edition of", "a four-volume set of works"
    while True:
        cm = re.match(CONTAINER, rest, re.I)
        if not cm:
            break
        y = years_in(cm.group(0))
        if y:
            out["year"] = str(y[0])
        rest = rest[cm.end():]
    rest = re.sub(r"^(?:the|a|an)\s+", "", rest)
    # possessive author: "Tadeusz Konwicki's political satire novel A Minor Apocalypse (..."
    pm = re.match(r"(?P<author>(?:[A-Z][\w.\-]*\s+){0,3}[A-Z][\w.\-]*)['’]s\s+(?P<rest>.+)$", rest)
    if pm:
        out["author"] = pm.group("author")
        rest = re.sub(r"^(?:[a-z][\w-]*\s+)+", "", pm.group("rest"))  # drop lowercase descriptors
    if not rest.lower().startswith(("works ", "by ")):
        t = TITLE_STOP.split(rest, maxsplit=1)[0].strip(" ,.;:")
        if t and t[0].isupper() and len(t) > 2:
            out["title"] = t
    title = out.get("title", "")
    after = rest[len(title):] if title and rest.startswith(title) else rest
    bm = re.match(r"\s*,?\s*(?:by|edited by|compiled by)\s+(?P<who>.+?)(?=\s*\(|,|;|(?<![A-Z])\.\s|\.$|\s+published\b|\s+specifically\b|$)", after)
    if bm and "author" not in out:
        who = name_tail(bm.group("who"))
        if who:
            out["author"] = who
    # "E. T. A. Hoffmann Werke": a leading author name inside the title
    if out.get("author") and title and fold(title).startswith(fold(out["author"]) + " "):
        out["title"] = title[len(out["author"]):].strip(" ,:-")
    pub = re.search(r"published\b(?:\s+in\s+(?:\d{4}|[A-Z][\w]+))*\s+by\s+(?:the\s+)?(?P<p>[^,;(]+?)"
                    r"(?=\s+in\s+\d{4}|\s+as\b|\s+around\b|\s*\(|,|;|\.\s|\.$|$)", lead)
    if pub:
        out["publisher"] = pub.group("p").strip()
    yr = re.search(r"\b(?:published|printed|released|issued)\b[^.;]{0,50}?\b(1[5-9]\d\d|20[0-2]\d)\b", lead)
    if yr and "year" not in out:
        out["year"] = yr.group(1)
    return out


# ---------------------------------------------------------------- match titles

NAME = r"[A-ZÀ-Ž][\w'’.-]+(?:\s[A-ZÀ-Ž][\w'’.-]+){1,3}"
NON_BOOK_SOURCES = ("wikimedia", "wikipedia", "commons", "flickr", "pinterest", "facebook", "instagram",
                    "youtube", "reddit", "tiktok", "x.com", "twitter")


def split_match_title(t: str) -> tuple[str, str]:
    """('title', 'author') from shop-style titles: 'Title: Sub : Surname, First', 'Title von X',
    'Title by X', 'Title - First Last', 'Title - Surname, First'."""
    raw = re.sub(r"\[[^\]]*\]|„|”|“|\"", "", t).strip()
    author = ""
    pats = [
        r"\s:\s(?P<s>[A-ZÀ-Ž][\w'’-]+),\s*(?P<f>[A-ZÀ-Ž][\w.\s'’-]+?)(?::|$|\s[-–|])",
        r"\s[-–]\s(?P<s>[A-ZÀ-Ž][\w'’-]+),\s*(?P<f>[A-ZÀ-Ž][\w'’.-]+)",
        r"\s(?:by|von)\s+(?P<s>[A-ZÀ-Ž][\w'’-]+),\s*(?P<f>[A-ZÀ-Ž][\w'’.-]+(?:\s[A-ZÀ-Ž][\w'’.-]+)?)",
    ]
    for p in pats:
        m = re.search(p, raw)
        if m:
            author = f"{m.group('f').strip(' .…')} {m.group('s')}"
            raw = raw[:m.start()]
            break
    if not author:
        m = re.search(r"\s(?:by|von)\s+(?P<a>" + NAME + r")", raw)
        if m:
            author = m.group("a").strip()
            raw = raw[:m.start()]
    if not author:
        m = re.search(r"\s[-–]\s(?P<a>" + NAME + r")(?=\s[-–|:]|\s*$|\s*\.\.\.|\s*…)", raw)
        if m:
            author = m.group("a").strip()
            raw = raw[:m.start()]
    title = clean_match_title(raw.split(" : ")[0])
    title = re.split(r"\s[-–|•]\s", title)[0].strip()
    title = re.split(r"(?<![A-Z])\.\s", title)[0]
    title = re.sub(r",\s+[a-ząćęłńóśźżäöüß].*$", "", title)  # ", tania książka" shop noise
    title = re.sub(r"\s+(?:by|von)\s*$", "", title).strip(" ,.:;")
    return title, author


def _strip_author(title: str, author: str) -> str:
    if not author:
        return title
    toks = {fold(x) for x in author.replace(".", " ").split() if x}
    words = title.split()

    def is_author_word(w: str) -> bool:
        pieces = fold(w).split()  # "E.T.A." -> ["e", "t", "a"]
        return bool(pieces) and all(p in toks for p in pieces)
    i = 0
    while i < len(words) and is_author_word(words[i]):
        i += 1
    j = len(words)
    while j > i and is_author_word(words[j - 1]):
        j -= 1
    out = " ".join(words[i:j]).strip(" ,:-–")
    return re.sub(r"\s+(?:by|von|de)$", "", out)


def matches_claim(lens: LensResult, author_hint: str = "") -> tuple[str, str, int]:
    pairs = []
    authors: Counter[str] = Counter()
    full: dict[str, str] = {}
    for m in lens.matches:
        if any(x in m.source.lower() for x in NON_BOOK_SOURCES):
            continue
        t, a = split_match_title(m.title)
        pairs.append((t, m))
        if a and surname(a):
            authors[surname(a)] += 1
            full.setdefault(surname(a), a)
    blob = " ".join(fold(m.title) for _, m in pairs)
    for sn in list(authors):  # a surname seen anywhere in the match texts counts too
        authors[sn] += len(re.findall(r"\b" + re.escape(sn) + r"\b", blob))
    if author_hint and surname(author_hint):
        authors[surname(author_hint)] += 1000
        full[surname(author_hint)] = author_hint
    top = authors.most_common(1)[0][0] if authors else ""
    author = full.get(top, "")
    titles = [_strip_author(t, author) for t, _ in pairs]
    titles = [t for t in titles if len(fold(t)) >= 3 and fold(t) != fold(author)]

    def agrees(a: str, b: str) -> bool:
        la, lb = len(fold(a).split()), len(fold(b).split())
        return min(la, lb) >= max(la, lb) / 2 and title_sim(a, b) >= 85
    best, best_score, best_support = "", -1.0, 0
    for rank, t in enumerate(titles):
        if top and fold(t) in (fold(author), top):
            continue
        support = sum(1 for u in titles if agrees(t, u))
        score = support + 2.0 / (1 + rank)  # Lens ranks the closest matches first
        if score > best_score:
            best, best_score, best_support = t, score, support
    # prefer a shorter variant that is a token-subset of the winner with at least the same support
    # ("Mała apokalipsa" over "Mała apokalipsa Nowy"), unless it looks truncated ("...Age of")
    STOP = {"of", "the", "and", "in", "a", "an", "to", "for", "der", "die", "das", "und", "w", "i", "z"}
    bt = set(fold(best).split())
    for t in titles:
        tt = fold(t).split()
        if tt and set(tt) < bt and tt[-1] not in STOP and len(tt) >= 2:
            sup = sum(1 for u in titles if agrees(t, u))
            if sup >= 0.8 * best_support and len(t) < len(best):
                best, best_support = t, sup
                bt = set(tt)
    return best, author, best_support


# ---------------------------------------------------------------- combine

def vote_language(title: str, context: list[str], author: str = "") -> str:
    """Diacritics in the title win; otherwise a clear majority of per-string detections, with
    author-name tokens removed (names bias detectors). Ties or no votes -> '' (unknown)."""
    from .textutil import _diacritic_lang
    hint = _diacritic_lang(title)
    if hint:
        return hint
    names = {fold(x) for x in author.replace(".", " ").split()} if author else set()
    def strip(x: str) -> str:
        return " ".join(w for w in x.split() if fold(w.strip(",.:")) not in names)
    votes = Counter(l for l in (detect_language(strip(x)) for x in [title, title, *context]) if l)
    top = votes.most_common(2)
    if not top or (len(top) == 2 and top[0][1] == top[1][1]):
        return ""
    return top[0][0]


SET_HINT = re.compile(r"\b(?:\d+[- ]volume|volumes|vols?\.|Bände|Bänden|Bde\.|set of|spines|tomów|tomy)\b", re.I)
GERMAN_POSSESSIVE_WORKS = re.compile(r"^(?P<name>(?:[A-Z][\w.]+\s){0,3}[A-Z][\w]+?)s\s+(?:sämtliche|gesammelte|"
                                     r"ausgewählte)?\s*Werke\b", re.I)


CYRILLIC = re.compile(r"[А-Яа-яІіЇїЄєҐґ]")


def _original_script(author: str, context: str, match_author: str) -> str:
    """Overviews in Ukrainian transliterate names ("Фредрік Джеймсон (Fredric Jameson)").
    Catalogues and shops use the original script, so prefer it when available."""
    if not author or not CYRILLIC.search(author):
        return author
    m = re.search(re.escape(author) + r"\s*\(([^)]+)\)", context)
    if m and not CYRILLIC.search(m.group(1)):
        return m.group(1).strip()
    m = re.search(r"\(([A-ZÀ-Ž][^)]{2,60})\)", context)
    if m and not CYRILLIC.search(m.group(1)) and len(m.group(1).split()) <= 5:
        return m.group(1).strip()
    return match_author or author


# "Werke [or Werke in vier Bänden]": Google offers alternative titles; keep the first one
TITLE_ALTERNATIVE = re.compile(r"\s*\[\s*(?:or|oder|ou|lub|або|чи|или)\b[^\]]*\]", re.I)


def strip_title_alternatives(title: str) -> str:
    """Drop parenthetical notes and bracketed "[or …]" alternatives from an overview title field."""
    return TITLE_ALTERNATIVE.sub("", re.sub(r"\s*\([^)]*\)", "", title)).strip()


ANTHOLOGY_AUTHOR = re.compile(r"\s*(?:various|multiple|several|many|anonymous|unknown)\b", re.I)
EDITOR_IN_AUTHOR = re.compile(r"(?:selected|edited|compiled|introduced|chosen)(?:\s+and\s+\w+)?\s+by\s+"
                              r"([A-ZÀ-Ž][\w.'’-]*(?:\s+[A-ZÀ-Ž][\w.'’-]*){1,3})")


def rules_claim(lens: LensResult) -> Claim:
    c = Claim(sources=["rules"])
    lead, kv_lines = overview_core(lens.ai_overview or "")
    kv = parse_kv(kv_lines)
    ld = parse_lead(lead) if lead and not CYRILLIC.search(lead) else {}
    hint = kv.get("author") or ld.get("author", "")
    mt, ma, support = matches_claim(lens, name_tail(hint) if hint else "")

    quoted = re.search(r"[«„“\"]([^»”\"]{3,150})[»”\"]", lead)  # Ukrainian/Polish overviews quote the title
    lead_title = ld.get("title", "")
    if CYRILLIC.search(lead):  # the English lead patterns don't apply; use the quoted title
        lead_title = quoted.group(1) if quoted else ""
    c.title = (strip_title_alternatives(kv.get("title", "")) or lead_title
               or (quoted.group(1) if quoted else "") or mt).strip(" .«»„“”\"")
    # author priority: single Author key > lead > editor/coordinator if many authors > matches
    authors_list = split_names(kv.get("authors", ""))
    if kv.get("author") and ANTHOLOGY_AUTHOR.match(kv["author"]):
        # "Various Romanian authors (...); selected and introduced by Olivia Manning": an anthology;
        # the editor is the name to catalogue under, never "Various" (seen in M3: it ate "Romanian" from the title)
        em = EDITOR_IN_AUTHOR.search(kv["author"])
        c.author = name_tail(em.group(1)) if em else ""
    elif kv.get("author"):
        c.author = name_tail(split_names(kv["author"])[0]) or split_names(kv["author"])[0]
    elif ld.get("author"):
        c.author = ld["author"]
    elif kv.get("editor") and (len(authors_list) > 3 or not authors_list):
        c.author = name_tail(split_names(kv["editor"])[0])
    elif authors_list:
        c.author = name_tail(authors_list[0])
    if not c.author:
        gm = GERMAN_POSSESSIVE_WORKS.match(c.title or "")
        c.author = gm.group("name") if gm else ma
    c.author = _original_script(c.author, kv.get("author", "") + " " + lead, ma)
    if CYRILLIC.search(c.title or ""):
        # Ukrainian overviews translate titles; the original is usually in parentheses or in the
        # shop listings. A translated title is never used (a translation is a different book).
        m = re.search(re.escape(c.title) + r"[»”\"]?\s*\(([^)]+)\)", lead)
        alts = [a.strip() for a in re.split(r",\s*(?:ориг\.|оригінал:?|orig\.)?\s*", m.group(1))] if m else []
        alts = [a for a in alts if a and not CYRILLIC.search(a)]
        orig = re.search(r"(?:ориг\.|оригінал[^:]*:?)\s*([^,;)]+)", lead)
        if orig and not CYRILLIC.search(orig.group(1)) and c.language and c.language != "en":
            c.title = orig.group(1).strip(" .«»„“”\"")
        elif alts:
            c.title = alts[-1] if (mt and title_sim(alts[-1], mt) >= title_sim(alts[0], mt)) else alts[0]
        elif mt and not CYRILLIC.search(mt):
            c.title = mt
        else:
            c.title = ""
    pub = kv.get("publisher") or ld.get("publisher", "")
    pub = re.split(r"\s*\(|,\s*(?=[A-Z][\w]+,?\s*\d{4})|,\s*\d{4}", pub)[0].strip(" .")
    c.publisher = re.sub(r"^the\s+", "", pub, flags=re.I)[:100]
    c.publisher = " ".join(w for w in c.publisher.split() if not CYRILLIC.search(w)).strip(" ,;")
    years = years_in(kv.get("year", "")) or years_in(kv.get("_combined_publisher", "")) or years_in(ld.get("year", ""))
    c.year = (years[-1] if kv.get("_combined_publisher") and not kv.get("year") else years[0]) if years else None
    lang = kv.get("language", "")
    c.language = {"german": "de", "english": "en", "polish": "pl", "romanian": "ro", "french": "fr",
                  "німецька": "de", "англійська": "en", "польська": "pl", "румунська": "ro",
                  "французька": "fr", "українська": "uk"}.get(lang.split()[0].lower().strip(".,"), "") if lang else ""
    c.language_explicit = bool(c.language)
    if c.year and re.search(r"title page|title-page|imprint|printed", lead, re.I) and str(c.year) in lead:
        c.year_printed = True  # e.g. "This title page ... 1954 ... Clarendon Press"
    if not c.language and c.title:
        agreeing = [split_match_title(m.title)[0] for m in lens.matches if title_sim(m.title, c.title) >= 85][:8]
        c.language = vote_language(c.title, agreeing, c.author)
    c.title = c.title.strip(" .«»„“”\"")
    if c.author and c.title:
        stripped = _strip_author(c.title, c.author)
        c.title = (mt if fold(stripped) == fold(c.author) else stripped).strip(" .«»„“”\"")
    set_hits = sum(1 for m in lens.matches[:20] if SET_HINT.search(m.title)) + (2 if SET_HINT.search(lead) else 0)
    vm = re.search(r"(\d+)[- ]volume|in (\w+) (?:Bänden|volumes)", lead + " " + kv.get("volumes", ""))
    if vm:
        c.volumes = vm.group(1) or vm.group(2)
    c.multi_object = set_hits >= 2  # several volumes / spines: a human checks they all belong
    c.sources.append(f"matches:{support}")
    return c


# ---------------------------------------------------------------- Google AI Mode answer

AIMODE_FIELD = re.compile(r"^\s*(TITLE|AUTHOR|PUBLISHER|YEAR|LANGUAGE|VOLUMES)\s*:\s*(.*)$", re.I | re.M)
UNKNOWN = {"", "unknown", "not visible", "n/a", "none", "unclear", "not shown"}


def parse_aimode_blocks(answer: str) -> list[dict[str, str]]:
    blocks: list[dict[str, str]] = []
    cur: dict[str, str] = {}
    for m in AIMODE_FIELD.finditer(answer.split("AI can make mistakes")[0]):
        k, v = m.group(1).lower(), m.group(2).strip().strip("*").strip()
        if k == "title" and cur:
            blocks.append(cur)
            cur = {}
        cur[k] = "" if v.lower() in UNKNOWN else v
    if cur:
        blocks.append(cur)
    return [b for b in blocks if b.get("title")]


def _block_claim(b: dict[str, str]) -> Claim:
    lang_word = (b.get("language", "").split() or [""])[0].lower()
    years = years_in(b.get("year", ""))
    return Claim(title=b.get("title", ""), author=name_tail(b.get("author", "")) or b.get("author", ""),
                 publisher=b.get("publisher", ""), year=years[0] if years else None,
                 language={"german": "de", "english": "en", "polish": "pl", "romanian": "ro", "french": "fr",
                           "russian": "ru", "ukrainian": "uk"}.get(lang_word, ""),
                 volumes=b.get("volumes", ""), sources=["aimode"])


def aimode_claim(lens: LensResult) -> Claim:
    """One Claim per distinct work in the AI Mode answer; extra works go to `others`.
    Volumes of the same work (several spines) are merged; a different author is a different book."""
    blocks = [_block_claim(b) for b in parse_aimode_blocks(lens.aimode_answer or "")]
    if not blocks:
        c = rules_claim(lens)  # no answer: fall back to the free rules extractor
        c.sources.append("aimode-missing")
        return c
    works: list[Claim] = []
    for b in blocks:
        for w in works:
            same_author = (not b.author and not w.author) or (b.author and w.author and surname(b.author) == surname(w.author))
            if same_author and title_sim(b.title, w.title) >= 85:
                if b.volumes and b.volumes not in w.volumes:
                    w.volumes = f"{w.volumes}, {b.volumes}".strip(", ")
                for f in ("publisher", "year", "language"):
                    if not getattr(w, f) and getattr(b, f):
                        setattr(w, f, getattr(b, f))
                break
        else:
            works.append(b)
    # the main work: most volumes / first listed
    main = max(works, key=lambda w: (len([v for v in w.volumes.split(",") if v.strip()]), -works.index(w)))
    main = main.model_copy(deep=True)
    main.others = [w for w in works if not (w.title == main.title and w.author == main.author)]
    main.multi_object = len(blocks) > 1  # several spines/volumes or several works: human check
    if main.author and main.title:
        main.title = _strip_author(main.title, main.author) or main.title
    rc = rules_claim(lens)  # fill gaps (publisher/year) from the AI Overview when AI Mode has none
    for f in ("publisher", "year"):
        if not getattr(main, f) and getattr(rc, f) and title_sim(rc.title, main.title) >= 85:
            setattr(main, f, getattr(rc, f))
    return main
