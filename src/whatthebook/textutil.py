"""Text helpers: normalisation, ISBNs, title cleaning, language detection, fuzzy matching."""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

from rapidfuzz import fuzz

# ---------- normalisation ----------

def fold(s: str) -> str:
    """Lowercase, strip accents and punctuation, collapse spaces."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("ß", "ss").replace("ł", "l").replace("Ł", "l")
    s = re.sub(r"[^\w\s]", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def title_sim(a: str, b: str) -> float:
    """0-100; token_set handles subtitles present on one side only."""
    fa, fb = fold(a), fold(b)
    if not fa or not fb:
        return 0.0
    return float(fuzz.token_set_ratio(fa, fb))


def title_exact_sim(a: str, b: str) -> float:
    """0-100; stricter: penalises extra/missing words (lookalike titles)."""
    return float(fuzz.ratio(fold(a), fold(b)))


def surname(name: str) -> str:
    parts = fold(name).replace(" jr", "").split()
    return parts[-1] if parts else ""


def author_match(a: str, b: str) -> bool:
    """True if surnames match (accent-insensitive) or one full name fuzzy-contains the other."""
    if not a or not b:
        return False
    if surname(a) and surname(a) == surname(b):
        return True
    return fuzz.partial_ratio(fold(a), fold(b)) >= 90


# ---------- publishers ----------

PUB_NOISE = {"inc", "ltd", "llc", "gmbh", "co", "company", "publisher", "publishers", "publishing",
             "verlag", "verlagsbuchhandlung", "books", "book", "editura", "wydawnictwo", "wydawnictwa", "the"}


def _pub_core(p: str) -> str:
    words = fold(p.replace("&", " and ")).split()
    return " ".join(w for w in words if w not in PUB_NOISE)


def _initials(p: str) -> str:
    return "".join(w[0] for w in fold(p.replace("&", " ")).split() if w not in {"and", "the", "of"})


def publisher_match(a: str, b: str) -> bool:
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
    return any(fuzz.partial_ratio(fa, part.strip()) >= 85 for part in fb.split(";")) or \
        fuzz.partial_ratio(fa, fb) >= 85


# ---------- ISBNs ----------

def _isbn10_ok(s: str) -> bool:
    if not re.fullmatch(r"\d{9}[\dX]", s):
        return False
    total = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(s))
    return total % 11 == 0


def _isbn13_ok(s: str) -> bool:
    if not re.fullmatch(r"97[89]\d{10}", s):
        return False
    total = sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(s[:12]))
    return (10 - total % 10) % 10 == int(s[12])


def to_isbn13(s: str) -> str:
    s = s.upper().replace("-", "")
    if _isbn13_ok(s):
        return s
    if _isbn10_ok(s):
        core = "978" + s[:9]
        total = sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(core))
        return core + str((10 - total % 10) % 10)
    return ""


def isbns_in_url(url: str) -> list[str]:
    """ISBNs that appear as whole path/query tokens of a bookseller URL (checksum-validated)."""
    out = []
    for tok in re.findall(r"(?<![\dA-Z])(97[89]\d{10}|\d{9}[\dXx])(?![\dA-Za-z])", url):
        i13 = to_isbn13(tok)
        if i13 and i13 not in out:
            out.append(i13)
    return out


# ---------- Lens match titles ----------

NOISE_PATTERNS = [
    r"\.\.\.$", r"…$", r"\beBook\b.*$", r"\bKindle Edition\b.*$", r"\bPaperback\b.*$",
    r"\bHardcover\b.*$", r"\b(?:Used|New|Nowa|Nowy|Używana|Używany|Neu|Gebraucht|Neuwertig|Nou|Nouă)\b.*$", r"\bISBN[\s:]*[\dX-]+", r"\b97[89]\d{10}\b",
    r"\|.*$", r"\s-\s(?:Goodreads|Amazon.*|eBay|AbeBooks|ThriftBooks|World of Books).*$",
    r"\bbook by\b.*$", r"\bfor sale online\b.*$", r"\bonline kaufen\b.*$", r"\bkaufen\b.*$",
]


def clean_match_title(t: str) -> str:
    t = t.strip()
    for p in NOISE_PATTERNS:
        t = re.sub(p, "", t, flags=re.IGNORECASE).strip(" -,:;.")
    # "Title by Author" -> "Title"
    t = re.sub(r"\s+by\s+[A-Z][\w.\- ]+$", "", t).strip()
    return re.sub(r"\s+", " ", t)


# ---------- language ----------

@lru_cache(maxsize=1)
def _detector():
    from lingua import Language, LanguageDetectorBuilder
    langs = [Language.ENGLISH, Language.GERMAN, Language.POLISH, Language.ROMANIAN, Language.FRENCH,
             Language.RUSSIAN, Language.UKRAINIAN, Language.SPANISH, Language.ITALIAN, Language.HUNGARIAN]
    return LanguageDetectorBuilder.from_languages(*langs).build()


def detect_language(text: str, context: list[str] | None = None) -> str:
    """ISO 639-1 code, or '' when unsure. Diacritics *in the text itself* are strong hints;
    context strings (e.g. agreeing match titles) only feed the statistical detector."""
    if not text or len(text) < 3:
        return ""
    if context:
        hint = _diacritic_lang(text)
        return hint or detect_language(". ".join([text, *context]).translate(_DIACRITIC_STRIP))
    hint = _diacritic_lang(text)
    if hint:
        return hint
    lang = _detector().detect_language_of(text)
    if lang is None:
        return ""
    conf = _detector().compute_language_confidence(text, lang)
    return lang.iso_code_639_1.name.lower() if conf >= 0.35 else ""


def _diacritic_lang(text: str) -> str:
    if re.search(r"[ąćęłńśźż]", text, re.I):
        return "pl"
    if re.search(r"[ăâîșşțţ]", text, re.I):
        return "ro"
    if re.search(r"[äöüß]", text, re.I):
        return "de"
    return ""


_DIACRITIC_STRIP = str.maketrans("ąćęłńśźżĄĆĘŁŃŚŹŻ", "acelnszzACELNSZZ")


LANG_NAMES = {"english": "en", "german": "de", "polish": "pl", "romanian": "ro", "french": "fr",
              "russian": "ru", "ukrainian": "uk", "spanish": "es", "italian": "it", "hungarian": "hu",
              "eng": "en", "ger": "de", "deu": "de", "pol": "pl", "rum": "ro", "ron": "ro", "fre": "fr",
              "fra": "fr", "rus": "ru", "ukr": "uk", "spa": "es", "ita": "it", "hun": "hu"}


def norm_lang(code: str) -> str:
    c = (code or "").strip().lower()
    return LANG_NAMES.get(c, c if len(c) == 2 else "")


YEAR_RE = re.compile(r"\b(1[5-9]\d\d|20[0-2]\d)\b")


def years_in(text: str) -> list[int]:
    return [int(y) for y in YEAR_RE.findall(text or "")]


def to_isbn10(isbn13: str) -> str:
    """978-prefixed ISBN-13 -> ISBN-10 (Amazon product pages use it); '' for 979 or invalid."""
    s = re.sub(r"\D", "", isbn13 or "")
    if not (_isbn13_ok(s) and s.startswith("978")):
        return ""
    core = s[3:12]
    check = (11 - sum((10 - i) * int(c) for i, c in enumerate(core)) % 11) % 11
    return core + ("X" if check == 10 else str(check))
