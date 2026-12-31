import hashlib
import math
import os
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache


def _categories(name, default):
    """Prowlarr category ids a release must carry for a kind (7030 is the standard Books/Comics category)."""
    raw = os.environ.get(name, "")
    return {int(c) for c in raw.replace(" ", "").split(",") if c.isdigit()} or default


def _id_langs(name):
    """'17:fr,5:en' style mapping from an id (indexer or category) to a release language."""
    pairs = (pair.split(":", 1) for pair in os.environ.get(name, "").replace(" ", "").split(",") if ":" in pair)
    return {int(k): v for k, v in pairs if k.isdigit() and v in LANGS}


MANGA_CATEGORIES = _categories("MANGA_CATEGORIES", {7030})
COMICS_CATEGORIES = _categories("COMICS_CATEGORIES", {7030})
# Books, audiobooks and magazines (kinds.py): categories accepted, then categories searched. Their own parsers
# read these sets; manga and comics analysis below never does.
BOOK_CATEGORIES = _categories("BOOK_CATEGORIES", {7000, 7020})  # Books, Books/EBook
BOOK_SEARCH = _categories("BOOK_SEARCH_CATEGORIES", {7000})
AUDIOBOOK_CATEGORIES = _categories("AUDIOBOOK_CATEGORIES", {3030})  # Audio/Audiobook
AUDIOBOOK_SEARCH = _categories("AUDIOBOOK_SEARCH_CATEGORIES", {3030})
MAGAZINE_CATEGORIES = _categories("MAGAZINE_CATEGORIES", {7010})  # Books/Mags
MAGAZINE_SEARCH = _categories("MAGAZINE_SEARCH_CATEGORIES", {7010})

# Release languages Lire can fetch. Explicit tags in the title win; otherwise the indexer's language
# (INDEXER_LANGS, Prowlarr indexer ids), then the category's (CATEGORY_LANGS), then RELEASE_LANG.
LANGS = ("fr", "en", "ja", "es", "it", "de")
DEFAULT_LANG = os.environ.get("RELEASE_LANG", "fr") if os.environ.get("RELEASE_LANG", "fr") in LANGS else "fr"
INDEXER_LANGS = _id_langs("INDEXER_LANGS")
CATEGORY_LANGS = _id_langs("CATEGORY_LANGS")
LANG_WORDS = {
    "fr": {"fr", "vf", "vff", "vfi", "french", "francais", "vostfr"},
    "en": {"english", "eng", "anglais"},
    "es": {"espanol", "spanish", "castellano", "esp"},
    "it": {"italiano", "italian", "ita"},
    "de": {"deutsch", "german", "ger", "allemand"},
    "ja": {"raw", "raws", "japonais", "japanese", "jpn"},
}
# Uppercase-only tags: their lowercase forms are ordinary words ("en", "de", "it", "es").
LANG_TAGS = {
    "fr": re.compile(r"(?<![A-Za-z])(?:FRE|FRA)(?![A-Za-z])"),
    "en": re.compile(r"(?<![A-Za-z])(?:EN|ENG|US|UK)(?![A-Za-z])"),
    "es": re.compile(r"(?<![A-Za-z])(?:ES|ESP|SPA)(?![A-Za-z])"),
    "it": re.compile(r"(?<![A-Za-z])(?:IT|ITA)(?![A-Za-z])"),
    "de": re.compile(r"(?<![A-Za-z])(?:DE|GER|DEU)(?![A-Za-z])"),
    "ja": re.compile(r"(?<![A-Za-z])(?:JP|JAP|RAW|VO)(?![A-Za-z])"),
}
# Languages Lire has no shelf for: a release marked with one belongs to none (other_language). In English, in their own
# name, then as French, German, Spanish and Italian releases write them.
OTHER_LANG_WORDS = {
    "arabic", "brazilian", "bulgarian", "catalan", "chinese", "croatian", "czech", "danish", "dansk", "dutch", "estonian",
    "finnish", "flemish", "greek", "hebrew", "hindi", "hungarian", "icelandic", "indonesia", "indonesian", "korean", "latvian",
    "lithuanian", "magyar", "nederlands", "norsk", "norwegian", "polish", "polski", "portugues", "portuguese", "romanian",
    "russian", "serbian", "slovak", "slovenian", "suomi", "svenska", "swedish", "thai", "turkish", "ukrainian",
    "vietnamese",
    "afrikaans", "albanian", "armenian", "bahasa", "basque", "bengali", "bosnian", "burmese", "cantonese", "esperanto",
    "farsi", "filipino", "gaelic", "galician", "georgian", "irish", "khmer", "latin", "macedonian", "malay", "malayalam",
    "mandarin", "marathi", "mongolian", "nepali", "persian", "punjabi", "swahili", "tagalog", "tamil", "telugu", "urdu",
    "welsh", "yiddish",
    "catala", "cesky", "cestina", "eesti", "euskara", "galego", "hrvatski", "lietuviu", "shqip", "slovencina",
    "slovenscina", "srpski", "svensk", "turkce",
    "bresilien", "bulgare", "chinois", "coreen", "croate", "danois", "finnois", "grec", "hebreu", "hongrois", "indonesien",
    "neerlandais", "norvegien", "polonais", "portugais", "roumain", "russe", "serbe", "suedois", "tcheque", "turc",
    "ukrainien", "vietnamien",
    "chinesisch", "danisch", "finnisch", "griechisch", "hollandisch", "koreanisch", "niederlandisch", "norwegisch",
    "polnisch", "portugiesisch", "russisch", "schwedisch", "tschechisch", "turkisch", "ungarisch",
    "chino", "coreano", "holandes", "neerlandes", "ruso", "cinese", "olandese", "portoghese", "svedese",
}
# Names of Lire's own languages that are too close to ordinary words or surnames ("un jardin italien") to count
# anywhere in a name: marks only, like OTHER_LANG_WORDS.
SHELF_MARKS = {
    "francaise": "fr", "frances": "fr", "francese": "fr", "franzosisch": "fr", "franzoesisch": "fr", "truefrench": "fr",
    "americain": "en", "englisch": "en", "ingles": "en", "inglese": "en",
    "espagnol": "es", "latam": "es", "latino": "es", "spagnolo": "es", "spanisch": "es",
    "italiana": "it", "italien": "it", "italienisch": "it",
    "aleman": "de", "tedesco": "de",
    "giapponese": "ja", "japanisch": "ja", "japones": "ja",
}
# ISO codes, "" for a language without a shelf. In any case when they are alone in a bracket ("[pl]"), in capitals
# between two separators ("T01 PL [CBZ]").
CODES = {
    "en": "en", "es": "es", "it": "it", "de": "de", "ja": "ja", "jp": "ja",
    **dict.fromkeys(("ar", "bg", "cn", "cs", "cz", "gr", "hu", "kr", "lt", "lv", "nl", "pl", "pt", "ptbr", "ro", "ru", "sk",
                     "sv", "th", "tr", "tw", "ua", "vn", "zh", "ara", "chi", "cze", "dut", "heb", "hin", "hun", "kor",
                     "nld", "nor", "pol", "por", "ron", "rus", "swe", "tha", "tur", "ukr", "zho"), ""),
}
WORD_CODES = {"no", "da", "fi", "id", "is"}  # ordinary words too: only "[NO]", in capitals and with nothing else

ARTICLES = {"l", "le", "la", "les", "the", "a"}
NOISE = {
    "fr", "vf", "vff", "vfi", "french", "francais", "cbz", "cbr", "cb7", "pdf", "epub", "manga", "mangas",
    "scan", "scans", "scantrad", "scantrads", "ebook", "ebooks", "officiel", "officiels", "officielle", "hq",
    "repack", "proper", "corrige", "corriges", "correction", "compresse", "integrale", "integral", "complete",
    "originale", "original", "edition", "digital", "hybrid", "internal", "et", "vo", "version", "papier",
    "omnibus", "official",
} | set().union(*LANG_WORDS.values())
VARIANTS = {
    "vizbig": "VIZBIG", "massiv": "Massiv",
    "couleur": "Couleur", "couleurs": "Couleur", "color": "Couleur", "colour": "Couleur", "colored": "Couleur",
    "chromatique": "Couleur", "colossale": "Colossale", "perfect": "Perfect", "hokage": "Hokage",
    "luxe": "Luxe", "deluxe": "Luxe", "kanzenban": "Kanzenban", "ultimate": "Ultimate", "prestige": "Prestige",
    "ultime": "Ultime", "double": "Double", "collector": "Collector", "omnibus": "Omnibus",
}
# Words that make an edition of its own only next to "edition": "(Master Edition)", "Édition anniversaire".
EDITIONS = {
    "anniversaire": "Anniversary", "anniversary": "Anniversary", "black": "Black", "colossal": "Colossale",
    "complete": "Complete", "definitive": "Definitive", "eternal": "Eternal", "fullmetal": "Fullmetal", "library": "Library",
    "master": "Master",
}
REMAINDER_FILLER = {"en", "de", "du", "des", "d", "v", "version", "s"}  # "s": English possessive (Collector's)
LONE_S_RE = re.compile(r"(?<![A-Za-z0-9'\u2018\u2019\u00b4`\u02bc\u2032])S(?![A-Za-z0-9])")  # a capital, no possessive: "Fairy Tail S"
EXTRAS = {
    "artbook", "art", "guide", "anthologie", "anthology", "databook", "fanbook", "roman", "romans", "novel",
    "illustration", "illustrations", "bonus", "characters", "doujinshi", "calendrier", "coloriage",
}
OFFICIAL = {
    "officiel", "officiels", "officielle", "official", "digital", "kana", "glenat", "pika", "kioon", "crunchyroll",
    "kurokawa", "delcourt", "tonkam", "kaze", "akata", "hybrid",
}
UNOFFICIAL = {"scantrad", "scantrads", "scan", "scans", "team", "webtoon", "fan", "fansub"}
FORMATS = {"cbz": "cbz", "cbr": "cbr", "cb7": "cb7", "pdf": "pdf", "epub": "epub", "mobi": "mobi", "azw3": "azw3",
           "azw": "azw3", "jpg": "jpg", "jpeg": "jpg", "m4b": "m4b", "mp3": "mp3", "flac": "flac", "opus": "opus"}
AUDIO = {"m4b", "mp3", "flac", "opus"}  # audiobook formats: a manga or comics release never counts them
READABLE = {"cbz", "cbr", "cb7", "pdf", "epub"}
FORMAT_WEIGHT = {"cbz": 1.0, "cbr": 0.95, "cb7": 0.9, "pdf": 0.8, "epub": 0.8, None: 0.9}

MARKER = r"(?:\bt|\btomes?|\btomos?|\bband|\bbaende|\bbande|\bvol(?:ume|umi)?s?|\bv)"
NUM = r"#?0*(\d{1,3})"
SEP = r"(?:a|au|al|bis|-|>|to|~)"
END = r"(?![\d\0])"  # after a whole number: _spaced writes "12.5" as "12\0" + "5", which is no volume
RANGE_RE = re.compile(rf"{MARKER}\s*{NUM}(\s*{SEP}\s*(?:{MARKER})?)\s*{NUM}(?!\d)")
PAREN_RANGE_RE = re.compile(rf"\(\s*{NUM}\s*-\s*{NUM}\s*(?:\+[^)]*)?\)")
BARE_TAIL_RE = re.compile(rf"^[\s\W]*?(?:(?:n|no|nr|num|numero)(?![a-z])[\s\W]*?)?{NUM}{END}"
                          rf"((?:\s*(?:{SEP}|&|et|,)\s*0*\d{{1,3}}(?!\d))*)")
LIST_RE = re.compile(rf"{MARKER}\s*{NUM}((?:\s*(?:&|et|,|\s)\s*(?:{MARKER})?\s*0*\d{{1,3}}{END})+)")
SINGLE_RE = re.compile(rf"{MARKER}\s*{NUM}{END}")
DOT_PAIR_RE = re.compile(r"(?<=[\[(])\s*(t\d{1,3})\.(t\d{1,3})\s*(?=[\])])")
GLUED_RE = re.compile(r"(?<![a-z0-9])(t\d{1,3})((?:t\d{1,3})+)(?![a-z0-9])", re.I)  # "T01T02"
COUNTED = r"\s+(?:tomes|tomos|volumes|volumi|vols|baende|bande)\b"
COUNT_RE = re.compile(rf"(?:integrale\s+)?(\d{{1,3}}){COUNTED}(?!\s+(?:in|en)\s+(?:1|one|un)\b)")
# "T05 v2", "v05v2", "05 - The Title v2": the second upload of volume 5. "v1 v2 v3" is a list: all numbers are written
# the same way.
REUPLOAD_RE = re.compile(r"((?:\b(?:t|tomes?|vol(?:ume)?s?)\s*0*\d{1,3}|\bv(?:0\d{1,2}|[1-9]\d{1,2})|\b0\d(?!\d))"
                         rf"(?:\s*{SEP}\s*[tv]?\d{{1,3}})?(?!\s*{SEP}\s*v)(?:(?:[^\d+&,]|\b(?:19|20)\d\d\b){{0,80}}"
                         r"[^a-z\d+&,])?)v[2-9]\b")
MEASURE_RE = re.compile(r"\b\d+(?:[\0,]\d+)?\s*(?:dpi|ppi|px|pages|mo|mb|go|gb)\b")
# Single issues in English naming, read after the series name: "002 (2019)", "#2", "No. 2", then "v2 001" and
# "Vol. 2 #3" (issue 3 of the second run). Volumes write "v02" or "Vol. 2", French albums "02" or "T02".
BARE_ISSUE_RE = re.compile(rf"^[\s\W]*?(?:#\s*\d|no?(?![a-z])[\s\W]*?\d|\d{{3}}(?!\d|{COUNTED}))")
RUN_ISSUE_RE = re.compile(rf"{MARKER}\s*\d{{1,3}}\s*,?\s*(?:#\s*\d|\d{{3}}(?!\d))")
CHAPTER_RE = re.compile(r"\b(?:chapitres?|chapters?|chap|chp|ch|c(?=\d{2}))\s*\.?\s*0*\d{1,4}"
                        r"(?:\s*(?:a|au|-|>|to)\s*0*\d{1,4})?")
PART_RE = re.compile(r"\bpart\s*\d+(?:\s*-\s*\d+)?")
IN_ONE_RE = re.compile(r"\b\d\s*-?\s*in\s*-?\s*1\b")  # "3-in-1": an omnibus edition, never a volume number
# Untagged titles in English naming style ("v01", "c001", "(Digital)", "Fan translation", "3-in-1") are English
# unless INDEXER_LANGS or CATEGORY_LANGS say otherwise; French releases write "T01" and "[Digital-1920]".
ENGLISH_STYLE_RE = re.compile(r"\bv\d{2,3}\b|\bc\d{3}\b|\(digital\)|\bfan[\s_.-]*translat|\b\d\s*-?\s*in\s*-?\s*1\b")
JUNK_RES = [
    IN_ONE_RE, MEASURE_RE,
    re.compile(r"\d{3,4}\s*x\s*\d{3,4}"), re.compile(r"(?:digital|officiel)\s*-\s*\d+\w?"), re.compile(r"\b\d{3,4}p\b"),
    re.compile(r"\b[xh]\.?26[45]\b"), re.compile(r"\b\d+\s*bits?\b"), re.compile(r"\b\d+\s*kb(?:ps|/s)?\b"),
    re.compile(r"\b\d\.\d\b"), re.compile(r"\(\s*\d+\s*/\s*\d+\s*\)"), re.compile(r"\b(?:19|20)\d\d\b"),
    re.compile(r"\bmp3\b|\bm4b\b"), re.compile(r"[\[(]\s*v\d\s*[\])]"),  # "[V3]": third upload, not volume 3
]


# Letters and signs NFKD leaves alone, as releases write them in ASCII: dropping them would join or cut words.
LETTERS = str.maketrans({
    **dict.fromkeys("\u2018\u2019\u201b\u02bc\u2032", "'"), **dict.fromkeys("\u201c\u201d\u201e\u00ab\u00bb", '"'),
    **dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-"), "\u00d7": " x ",
    "\u0153": "oe", "\u0152": "OE", "\u00e6": "ae", "\u00c6": "AE", "\u00f8": "o", "\u00d8": "O", "\u0142": "l", "\u0141": "L",
    "\u00df": "ss", "\u1e9e": "SS", "\u0111": "d", "\u0110": "D", "\u00f0": "d", "\u00d0": "D", "\u00fe": "th", "\u00de": "Th",
    "\u0131": "i",
})


def _ascii(text):
    return unicodedata.normalize("NFKD", text.translate(LETTERS)).encode("ascii", "ignore").decode()


def fold(text):
    return _ascii(text).lower()


def tokens(text):
    text = fold(text).replace("t0me", "tome")
    return re.findall(r"[a-z0-9]+", text)


JOINERS = {"and", "et", "und"}  # ways to write the "&" of a title, besides leaving it out
ENDINGS = {"s", "t", "ll", "re", "ve"}  # "It's" and "Don't" are also written "Its" and "Dont"


def _units(toks):
    """[(word, start, end)]: tokens with the end of a contraction joined to the word before it."""
    out = []
    for i, t in enumerate(toks):
        if t in ENDINGS and out:
            out[-1] = (out[-1][0] + t, out[-1][1], i + 1)
        else:
            out.append((t, i, i + 1))
    return out


def spelled(alias, toks):
    """A title (`alias`, tokens) as the name `toks` writes it, when only an "&" or an apostrophe differs: "Salt & Iron"
    is "Salt and Iron", "Don't" is "Dont". `alias` itself when the name does not hold it."""
    n = len(alias)
    if any(list(toks[i:i + n]) == list(alias) for i in range(len(toks) - n + 1)):
        return alias
    words = [w for w, _, _ in _units(alias)]
    want = [w for i, w in enumerate(words) if w not in JOINERS or i in (0, len(words) - 1)]
    units = _units(toks) if want else []
    for i in range(len(units)):
        j = i
        for w in want:
            if j > i and j < len(units) and units[j][0] in JOINERS and units[j][0] != w:
                j += 1
            if j >= len(units) or units[j][0] != w:
                break
            j += 1
        else:
            return type(alias)(toks[units[i][1]:units[j - 1][2]])
    return alias


@lru_cache(4096)
def _name_re(words):
    """The words of a title (a tuple) in a text, whatever stands between them."""
    return re.compile(r"\b" + r"[^a-z0-9]+".join(map(re.escape, words)) + r"\b", re.I)


def alias_tokens(alias):
    toks = tokens(re.sub(r"\([^)]*\)", " ", alias))
    while toks and toks[0] in ARTICLES and len(toks) > 1:
        toks = toks[1:]
    return toks


@dataclass
class Release:
    title: str
    seeders: int
    size: int
    info_hash: str | None
    indexer_id: int | None
    categories: set
    raw: dict = field(default_factory=dict, repr=False)
    volumes: set = field(default_factory=set)
    has_extras_after_range: bool = False
    chapters_only: bool = False
    fmt: str | None = None
    formats: set = field(default_factory=set)
    official: bool = False
    unofficial: bool = False
    variant: str = "Standard"
    reject: str | None = None  # machine code, translated by the UI
    langs: set = field(default_factory=set)
    loose: bool = False  # matched only a short form of the title (colon prefix or the reader's search words)
    protocol: str = "torrent"  # or "usenet" (newznab indexers): no seeders there, the release is always there

    @property
    def alive(self):
        """Can be downloaded now: a seeded torrent, or any usenet release."""
        return self.protocol == "usenet" or self.seeders > 0

    @property
    def seed_score(self):
        """0.35 (no seeder) to 1.0 (15 and more); a usenet release counts as well seeded."""
        if self.protocol == "usenet":
            return 0.95
        return min(1.0, 0.35 + 0.2 * math.log2(1 + max(self.seeders, 0)))

    @property
    def quality(self):
        seed = self.seed_score
        fmt = FORMAT_WEIGHT.get(self.fmt, 0.9)
        origin = 1.0 if self.official else (0.72 if self.unofficial else 0.9)
        return seed * fmt * origin * (0.85 if self.loose else 1.0)


def _span_free(spans, a, b):
    return all(b <= s or a >= e for s, e in spans)


def _spaced(s):
    """A folded name with its dots and underscores as spaces. A decimal ("Tome 12.5", ".5" alone in a dotted name) keeps
    a mark (END): it is no volume, neither 12 nor 5."""
    s = re.sub(r"\bbd\.\s?(?=\d)", "band ", s)  # German "Bd. 3"
    s = re.sub(r"(?<=\d)\.(?=\d(?!\d))" if " " in s else r"(?<=\d)\.(?=5(?!\d))", "\0", s)
    return re.sub(r"[._]", " ", s)


PLAIN_AFTER = NOISE | VARIANTS.keys() | REMAINDER_FILLER | OFFICIAL | UNOFFICIAL | FORMATS.keys() | {
    "a", "au", "to", "and", "of", "sur", "by", "par", "hs", "tome", "tomes", "tomo", "tomos", "band", "vol", "vols", "volume",
    "volumes", "volumi"}


def glued_volumes(name) -> tuple:
    """(1, 2) for "Iron Petals T01T02"; () when the name holds no such marker, or one that does not go up."""
    m = GLUED_RE.search(name)
    numbers = tuple(int(n) for n in re.findall(r"\d+", m[0])) if m else ()
    return numbers if all(a < b for a, b in zip(numbers, numbers[1:])) else ()


def _unglued(s):
    """A folded name with "T01T02" and "T01T02T03" written as ranges, "T01T03T05" as a list."""
    n = glued_volumes(s)
    if not n:
        return s
    return GLUED_RE.sub(f"t{n[0]}-t{n[-1]}" if len(n) == 2 or n[-1] - n[0] == len(n) - 1 else ", ".join(f"t{x}" for x in n), s, 1)


def lone_s(name, rest) -> bool:
    """The `rest` of a name after its series starts with an S that is a word of the title: "Fairy Tail S T01". Not the
    one of "Collector's", whatever became of its apostrophe ("Fairy.Tail.s.T01")."""
    return bool(re.match(r"[^a-z0-9]*s(?![a-z0-9])", rest or "") and LONE_S_RE.search(name))


def _worded(s, end, names=frozenset()):
    """True when the number ending at `end` starts a phrase ("48 heures", "48h"): it belongs to a title. Words a
    release adds and `names` (the authors') do not count."""
    word = re.match(r"\s*([a-z]+)", s[end:end + 40])
    return bool(word) and word.group(1) not in PLAIN_AFTER and word.group(1) not in names


def parse_volumes(title, names=frozenset()):
    """(volumes, chapters only, extras after a range). `names`: words of the authors, which may follow a range."""
    s = fold(title).replace("t0me", "tome")
    s = _unglued(DOT_PAIR_RE.sub(r"\1-\2", s))  # "[T01.T08]" is a range, not volumes 1 and 8
    s = REUPLOAD_RE.sub(lambda m: ("v" if m.group(1)[0] == "0" else "") + m.group(1) + " ", _spaced(s))
    chapters = bool(CHAPTER_RE.search(s))
    s = CHAPTER_RE.sub(" ", s)
    s = PART_RE.sub(" ", s)
    for rx in JUNK_RES:
        s = rx.sub(" ", s)
    vols, spans, extras = set(), [], False

    def add_range(a, b):
        a, b = int(a), int(b)
        if a <= b <= 300 and b - a < 250:
            vols.update(range(a, b + 1))
            return True
        return False

    for m in RANGE_RE.finditer(s):
        if re.fullmatch(r"\s+-\s*", m.group(2)) and _worded(s, m.end(), names):
            continue  # "Tome 2 - 48 heures": volume 2 and its title
        if add_range(m.group(1), m.group(3)):
            spans.append(m.span())
            extras |= s[m.end():m.end() + 2].strip().startswith("+")
    for m in PAREN_RANGE_RE.finditer(s):
        if _span_free(spans, *m.span()) and add_range(m.group(1), m.group(2)):
            spans.append(m.span())
            extras |= "+" in m.group(0)
    for m in LIST_RE.finditer(s):
        if not _span_free(spans, *m.span()):
            continue
        nums = [int(m.group(1))] + [int(x) for x in re.findall(r"\d{1,3}", m.group(2))]
        if re.search(r"\d\s+\d+$", m.group(0)) and _worded(s, m.end(), names):
            nums.pop()  # "T02 48 heures"
        if all(n <= 300 for n in nums):
            vols.update(nums)
            spans.append(m.span())
    for m in SINGLE_RE.finditer(s):
        if _span_free(spans, *m.span()) and int(m.group(1)) <= 300:
            vols.add(int(m.group(1)))
            spans.append(m.span())
    if not vols:
        m = COUNT_RE.search(s)
        if m and 0 < int(m.group(1)) <= 300:
            vols.update(range(1, int(m.group(1)) + 1))
    return vols, chapters and not vols, extras


def _tail(title, alias):
    """The folded name after the series name, None when it is not there."""
    text = _spaced(fold(title))
    for rx in (IN_ONE_RE, MEASURE_RE):
        text = rx.sub(" ", text)
    m = _name_re(tuple(spelled(alias, tokens(text)))).search(text)
    return text[m.end():] if m else None


def _bare_volumes(title, alias, names=frozenset()):
    """Volumes written right after the series name without a tome marker, e.g. 'Hunter X Hunter 25 à 36'."""
    rest = _tail(title, alias)
    tail = BARE_TAIL_RE.match(rest) if rest else None
    if not tail or re.match(COUNTED, rest[tail.end():]):
        return set()
    vols, prev = set(), int(tail.group(1))
    vols.add(prev)
    more = re.findall(rf"(\s*)({SEP}|&|et|,)\s*0*(\d{{1,3}})", tail.group(2))
    if more and more[-1][0] and more[-1][1] == "-" and _worded(rest, tail.end(), names):
        more.pop()  # "02 - 48 heures"
    for _, sep, num in more:
        num = int(num)
        if sep not in {"&", "et", ","} and prev <= num <= 300:
            vols.update(range(prev, num + 1))
        elif num <= 300:
            vols.add(num)
        prev = num
    return vols


def _single_issues(title, alias, bare):
    """True when an English name counts comic issues or chapters; `bare`: no volume marker was found."""
    rest = _tail(title, alias) or ""
    return bool(RUN_ISSUE_RE.search(rest) or (bare and BARE_ISSUE_RE.match(rest)))


def _keep_volume_parens(match):
    inner = match.group(1)
    if re.search(r"\b(?:t|tome|tomes|vol)\s*\.?\s*\d|\d+\s*-\s*\d+", fold(inner)):
        return " " + inner + " "
    return " "


def _strip_meta(title):
    body = re.sub(r"(?<=[\])}])\s*-\s*\w+\s*$", " ", title)  # release group glued after the last tag: "[CBZ]-Group"
    body = re.sub(r"\[[^\]]*\]|\{[^}]*\}|\[[^\]]*\}", " ", body)
    body = re.sub(r"\(([^)]*)\)", _keep_volume_parens, body)
    return body


STOP_TOKENS = {"t", "tome", "tomes", "tomo", "tomos", "band", "vol", "vols", "volume", "volumes", "chap", "chapitre", "chapitres",
               "chapter", "chapters", "ch", "chp", "part", "volumi"}
NUMBER_WORDS = {"n", "no", "nr", "num", "numero", "baende", "bande"}  # volume words only when a number follows ("Nº 3")


def _subtitle(toks, known):
    """Words after the volume marker that name something else, e.g. a BD album title after 'T01'."""
    return [t for t in toks if not (t in NOISE or t in ARTICLES or t in REMAINDER_FILLER or t in STOP_TOKENS
                                    or t in VARIANTS or (t in FORMATS and FORMATS[t] not in AUDIO) or t in known
                                    or t.isdigit()
                                    or re.fullmatch(r"(?:[tv]\d{1,3}(?:v\d)?|c\d{2,4}|a|al|au|bis|to|hs)", t))]


def _umlauts(toks):
    """German names written without umlauts: "fuer" and "fur" (what "für" folds to) are the same word."""
    return [re.sub(r"([aou])e", r"\1", t) for t in toks]


def _edition(toks, i):
    """The edition (r.variant) the word `i` of a name stands for, None for an ordinary word."""
    tok = toks[i]
    if tok in EDITIONS and (toks[i + 1:i + 2] in (["edition"], ["editions"])
                            or (tok != "complete" and i and toks[i - 1] == "edition")):  # "Édition complète": all of it
        return EDITIONS[tok]
    return VARIANTS.get(tok)


def _volume_at(toks, i):
    """True when a volume number is written at `i`: "t01", "tome 1"."""
    if re.fullmatch(r"[tv]\d{1,3}(?:v\d)?", toks[i]):
        return True
    return toks[i] in STOP_TOKENS and i + 1 < len(toks) and bool(re.fullmatch(r"\d{1,3}", toks[i + 1]))


def _sequel(rest, authors):
    """True when the words after the series name start with a number that belongs to a title: words or a volume marker
    come after it ("Iron Petals 2 v01", "Iron Petals 100 Years Later T01"). `rest` starts at that number."""
    if rest[:1] == ["part"] or (rest and rest[0] in NUMBER_WORDS):
        rest = rest[1:]
    elif rest and rest[0][0] == "n":
        rest = [rest[0].lstrip("no"), *rest[1:]]  # "n°8"
    if not rest or not re.fullmatch(r"\d{1,3}", rest[0]):
        return False
    if rest[1:2] and rest[1] in STOP_TOKENS and not _volume_at(rest, 1):  # "72 tomes T01 à T72"
        return False
    if rest[1:2] and rest[1] in {"a", "au", "to"}:  # "01 à T72"
        return False
    worded = False
    for i, tok in enumerate(rest[1:], 1):
        if _volume_at(rest, i):  # "02 - The Title v2" is volume 2 uploaded twice
            return not (rest[0][0] == "0" and re.fullmatch(r"v[2-9]", tok))
        if tok.isdigit() and len(tok) < 4 and not worded:
            return False  # "01 a 34 (T01 a T34)": a range
        worded |= not (tok.isdigit() or tok in PLAIN_AFTER or tok in authors)
    return False


def match_series(title, aliases, loose=frozenset(), authors=frozenset(), numbered=False):
    """Return (matched, variant, reason, alias) for the first alias found at the start of the title.

    `loose` aliases are short forms ("Eden" for "Eden: It's an Endless World!"): a release matching only one of
    them must not carry extra title words after its volume marker, or it is another work sharing the short name.
    `authors` are name tokens a release may add before or after the title ("Eden It's an Endless World - Hiroki Endo").
    `numbered`: read "Iron Petals Nº 3" as volume 3, for a release; the name of a series may be "Yokai No. 8"."""
    body = re.sub(r"\bbd\.\s?(?=\d)", "band ", IN_ONE_RE.sub(" ", _unglued(fold(_strip_meta(title)))))
    known = {t for alias in aliases for t in alias} | set(authors)
    segments = re.split(r"\s[/|]\s|\s\|\s", body)
    best_reason = "other_title"
    readings = [list] + ([_umlauts] if LANG_WORDS["de"] & set(tokens(title)) else [])
    for segment, read in ((s, r) for s in segments for r in readings):
        colon_parts = segment.split(":")
        toks_full = read(tokens(segment))
        for alias in aliases:
            if not alias:
                continue
            want = spelled(read(alias), toks_full)
            n = len(want)
            for i in range(len(toks_full) - n + 1):
                if toks_full[i:i + n] != want:
                    continue
                prefix = toks_full[:i]
                author_prefix = (len(colon_parts) > 1 and alias[0] in tokens(":".join(colon_parts[1:]))[:3]) or (
                    any(t in authors for t in prefix)  # "J. Vernay - Iron Petals T01"
                    and all(t in authors or t in NOISE or len(t) < 3 for t in prefix))
                if prefix and not author_prefix and not all(t in NOISE or t in ARTICLES or t == "bd" for t in prefix):
                    best_reason = "other_series"
                    continue
                variant, leftover, rest = "Standard", [], []
                after = toks_full[i + n:]
                for j, tok in enumerate(after):
                    if (re.fullmatch(r"[tv]\d{1,3}(?:v\d)?|c\d{2,4}", tok) or tok in STOP_TOKENS or tok.isdigit()
                            or (numbered and (re.fullmatch(r"no?\d{1,3}", tok)
                                              or (tok in NUMBER_WORDS and "".join(after[j + 1:j + 2]).isdigit())))):
                        rest = after[j:]
                        break
                    if edition := _edition(after, j):
                        variant = edition
                    elif tok in EXTRAS:
                        return False, variant, "spin_off", alias
                    elif tok not in NOISE and tok not in ARTICLES and tok not in REMAINDER_FILLER and tok not in authors:
                        leftover.append(tok)
                if (leftover or _sequel(rest, authors) or (tuple(alias) in loose and _subtitle(rest, known))
                        or (after[:1] == ["s"] and lone_s(title, _tail(segment, alias)))):
                    best_reason = "other_series"
                    continue
                return True, variant, None, alias
    return False, "Standard", best_reason, None


# A mark is one or more language words between separators or words such as a year or a format: "2025.SWEDiSH.RETAiL",
# "[Brazilian Portuguese]". In a phrase ("a Greek myth") or after a comma ("Czech, Brian") it is none, except in a
# bracket that holds nothing else ("[Dutch, Flemish]").
MARK_WORDS = OTHER_LANG_WORDS | SHELF_MARKS.keys() | {"simplified", "traditional", "language", "bokmal", "br"}
MARK_SIDES = NOISE | set(FORMATS) | {"abridged", "audiobook", "kepub", "retail", "translation", "unabridged", "web"}
_WORD, _SIDE = (f"(?:{'|'.join(sorted(words))})" for words in (MARK_WORDS, MARK_SIDES))
_EDGE = r"[\[\](){}|/+]|\s-\s"
MARK_RE = re.compile(rf"(?:^|{_EDGE}|\b(?:{_SIDE}|novel|[tv]?\d+)\s)\s*({_WORD}(?:\s+{_WORD})*)"
                     rf"(?=\s*(?:$|{_EDGE}|\s(?:{_SIDE}|[tv]?\d+)\b))")
ANY_MARK = OTHER_LANG_WORDS | SHELF_MARKS.keys() | CODES.keys() | WORD_CODES
BRACKET_RE = re.compile(r"[\[({]([^\[\](){}|]*)[\])}]")
CODE_RE = re.compile(r"(?<![A-Za-z0-9])(?:PT[- ]BR|[A-Z]{2,4})(?![A-Za-z0-9])")


def _without(title, titles, authors=frozenset()):
    """The name with the titles (token lists) and authors (tokens) looked for replaced by "|": their words say nothing
    of the release ("The Danish Girl", "Perfect Garden"). A word alone in a bracket stays: "It T01 [IT]"."""
    text, toks = re.sub(r"[._]", " ", _ascii(title)), tokens(title)
    names = [tuple(spelled(t, toks)) for t in titles if t]
    for words in sorted([*names, *((a,) for a in authors)], key=len, reverse=True):
        text = _name_re(words).sub(lambda m, one=len(words) == 1: m.group(0) if one and _bracketed(m) else "|", text)
    return text


def _bracketed(m):
    return m.string[:m.start()].rstrip()[-1:] in tuple("[({") and m.string[m.end():].lstrip()[:1] in tuple("])}")


def _shouted(title):
    """True for a name in capitals ("LE TEMPS DE L'OMBRE T01"): its "DE" and "IT" are words unless they stand apart."""
    words = [w for w in re.findall(r"[^\W\d_]{2,}", re.sub(r"[\[({][^\])}]*[\])}]", " ", _ascii(title)))
             if w.lower() not in MARK_SIDES and w.lower() not in STOP_TOKENS]
    return bool(words) and all(w.isupper() for w in words)


def _stands_apart(m):
    """True when a word is a mark by its place: after a separator, a number or a word a release adds ("T01", "CBZ"),
    and before a separator, the end or such a word, but no number ("PT 2")."""
    before, after = m.string[max(0, m.start() - 40):m.start()], m.string[m.end():m.end() + 40]
    left = re.search(r"(?:^|[\[\](){}|/+,]|\s-)\s*$|([A-Za-z0-9]+)\s+$", before)
    right = re.match(r"\s*(?:$|[\[\](){}|/+,]|-)|\s+([A-Za-z]+)", after)
    if not left or not right:
        return False
    left, right = (left.group(1) or "").lower(), (right.group(1) or "").lower()
    return ((not left or left in MARK_SIDES or bool(re.fullmatch(r"[tv]?\d+", left)))
            and (not right or right in MARK_SIDES))


def _marks(title, titles, authors) -> set:
    """Languages a name is marked with by the place of a word (MARK_RE, a bracket of its own, a code in capitals), ""
    for one without a shelf. The titles and authors looked for are set aside first."""
    if ANY_MARK.isdisjoint(tokens(title)):
        return set()
    text = _without(title, titles, authors)
    lower = re.sub(r"(?<!- )\b([a-z0-9]+)-[a-z0-9]+$", r"\1", text.lower())  # the group of "SWEDiSH-GROUP", not "- Greek-Fire"
    found = {w for m in MARK_RE.findall(lower) for w in m.split()}
    codes = set()
    for inside in BRACKET_RE.findall(text):
        if inside.strip() in {w.upper() for w in WORD_CODES}:
            codes.add("")
        words = {w for w in tokens(inside) if not w.isdigit()}
        if words <= MARK_WORDS | MARK_SIDES | CODES.keys():
            found |= words
            if not re.search(r"\d", inside):  # "(1 de 3)", "[pt 2]"
                codes |= {CODES[w] for w in words & CODES.keys()}
    if not _shouted(title):
        apart = {re.sub(r"\W", "", m.group(0)).lower() for m in CODE_RE.finditer(text) if _stands_apart(m)}
        codes |= {CODES[w] for w in apart & CODES.keys()}
    return codes | {SHELF_MARKS[w] for w in found & SHELF_MARKS.keys()} | ({""} if found & OTHER_LANG_WORDS else set())


def marked_langs(title, titles, authors) -> set:
    """Lire's languages among the marks of a name that LANG_WORDS and LANG_TAGS do not know ("[Italien]", "[en]")."""
    return _marks(title, titles, authors) - {""}


def other_language(title, titles, authors) -> bool:
    """True when the name is marked with a language Lire has no shelf for. `titles` (token lists) and `authors` (tokens)
    are those looked for: they are set aside first, so their words are never a mark ("The Danish Girl")."""
    return "" in _marks(title, titles, authors)


def release_langs(title, toks, indexer_id, categories, default=frozenset({DEFAULT_LANG}), titles=(),
                  authors=frozenset()):
    """`titles`, `authors` (other_language): their words are not read as a language; without titles, marks are not looked
    for and `toks` are the words of the whole name."""
    text = _without(title, titles, authors) if titles else title
    toks = set(tokens(text)) if titles else toks
    shouted = _shouted(title)
    explicit = {lang for lang, words in LANG_WORDS.items() if toks & words}
    explicit |= {lang for lang, rx in LANG_TAGS.items() if any(not shouted or _stands_apart(m) for m in rx.finditer(text))}
    if titles:
        explicit |= marked_langs(title, titles, authors)
    if explicit:
        return explicit
    if titles and other_language(title, titles, authors):
        return set()
    if indexer_id in INDEXER_LANGS:
        return {INDEXER_LANGS[indexer_id]}
    by_category = {CATEGORY_LANGS[c] for c in categories if c in CATEGORY_LANGS}
    if by_category:
        return by_category
    if ENGLISH_STYLE_RE.search(fold(title)):
        return {"en"}
    return set(default)


SAMPLE_WORDS = {"sample", "preview", "excerpt", "extract", "extrait", "extraits"}
NOVEL_WORDS = {"novel", "novels", "roman", "romans", "ln", "wn"}


def _is_novel(text):
    """True when a name (without the title, _without) says it is the prose version of a manga: "(Light Novel)", "[LN]",
    "T01 - Roman". "(Russian Novel)", "- A Novel" and "Graphic Novel" say something else."""
    text = fold(text)
    if re.search(r"\b(?:light|web)\s*-?\s*novels?\b", text):
        return True
    text = re.sub(r"\b[tv]?\d+\s*(?:a|au|-)\s*[tv]?\d+\b", " ", text)
    for part in re.split(r"[\[\](){}|:]|\s-\s", text):
        words = {t for t in tokens(part) if not re.fullmatch(r"[tv]?\d+", t)} - (MARK_SIDES - NOVEL_WORDS) - STOP_TOKENS
        if words and words <= NOVEL_WORDS:
            return True
    return False


def usenet_hash(raw) -> str:
    """Lire's id of a usenet release (they have no info hash): 40 hex characters like a torrent's, so the queue,
    the grab history and the blocklist treat both alike."""
    return hashlib.sha1(f"usenet:{raw.get('guid') or raw.get('downloadUrl') or raw.get('title')}".encode()).hexdigest()


KNOWN_HASHES: dict[str, str] = {}  # {release_id: info hash read in its .torrent}, filled by main.learn_hash


def release_id(raw) -> str:
    """What tells one release of an indexer from the others, search after search. Hashed: a guid may hold a passkey."""
    guid = raw.get("guid") or f"{raw.get('title')}|{raw.get('size')}"
    return hashlib.sha1(f"{raw.get('indexerId')}|{guid}".encode()).hexdigest()


def release_hash(raw) -> str | None:
    """The hash a release is followed by. Many private indexers give none: the one Lire read when it last fetched the
    release then stands for it. A v2 hash is cut to 40 characters, as the clients do."""
    if raw.get("protocol") == "usenet":
        return usenet_hash(raw)
    return KNOWN_HASHES.get(release_id(raw)) or (raw.get("infoHash") or "").lower()[:40] or None


def analyse(raw, aliases, categories=MANGA_CATEGORIES, lang=DEFAULT_LANG, loose=frozenset(), authors=frozenset(),
            complete=None):
    """`complete`: volume count of a finished series, so a bare "intégrale" release means all of them."""
    usenet = raw.get("protocol") == "usenet"
    r = Release(
        title=raw["title"], seeders=int(raw.get("seeders") or 0), size=int(raw.get("size") or 0),
        info_hash=release_hash(raw),
        indexer_id=raw.get("indexerId"), protocol="usenet" if usenet else "torrent",
        categories={c["id"] if isinstance(c, dict) else c for c in raw.get("categories", [])}, raw=raw,
    )
    if categories and not (r.categories & categories):
        r.reject = "wrong_category"
        return r
    ok, variant, reason, alias = match_series(r.title, aliases, loose, authors, numbered=True)
    r.variant, r.loose = variant, tuple(alias or ()) in loose
    if not ok:
        r.reject = reason
        return r
    # the title is set aside: its words are no edition, format or origin ("Perfect Garden", "The Digital Fan")
    own = _without(r.title, [alias])
    words = tokens(own)
    plain = [t for t in alias if t not in VARIANTS and t not in {"full", "edition"}]
    if plain != alias and plain and plain in aliases:
        words = tokens(r.title)  # "X Full Color" next to "X": here the edition is the difference
    toks = set(words)
    if toks & SAMPLE_WORDS:
        r.reject = "sample"
        return r
    if _is_novel(own):
        r.reject = "spin_off"
        return r
    if "couleur" in toks or "couleurs" in toks or "color" in toks or "chromatique" in toks:
        r.variant = "Couleur"
    else:
        for tok, variant_name in VARIANTS.items():
            if tok in toks:
                r.variant = variant_name
        if r.variant == "Standard":
            r.variant = next(filter(None, (_edition(words, i) for i in range(len(words)))), "Standard")
        if IN_ONE_RE.search(fold(r.title)):
            r.variant = "Omnibus"
    r.formats = {FORMATS[t] for t in toks if t in FORMATS and FORMATS[t] not in AUDIO}
    readable = r.formats & READABLE
    if r.formats and not readable:
        r.reject = "unreadable_format"
        return r
    r.fmt = min(readable, key=lambda f: -FORMAT_WEIGHT[f]) if readable else None
    r.langs = release_langs(r.title, toks, r.indexer_id, r.categories, titles=aliases, authors=authors)
    if lang is not None and lang not in r.langs:
        r.reject = "wrong_language"
        return r
    folded = fold(r.title)
    fan_translation = "fan" in toks and bool(toks & {"translation", "translated", "tl"})
    r.official = bool(toks & OFFICIAL) and "non officiel" not in folded and not fan_translation
    r.unofficial = bool(toks & UNOFFICIAL) and not ("scan" in toks and "officiel" in toks)
    if r.official and r.fmt is None:
        r.fmt = "cbz"
    vols, chapters_only, extras = parse_volumes(r.title, authors)
    r.volumes = vols or _bare_volumes(r.title, alias, authors)
    if r.langs == {"en"} and not chapters_only and _single_issues(r.title, alias, bare=not vols):
        r.volumes, r.reject = set(), "single_issue"
        return r
    if not r.volumes and complete and toks & {"integrale", "integral", "complete"}:
        r.volumes = set(range(1, complete + 1))
    r.has_extras_after_range = extras
    r.chapters_only = chapters_only and not r.volumes
    if r.chapters_only:
        r.reject = "chapters_only"
    elif not r.volumes:
        r.reject = "no_volumes"
    return r


def fmt_volumes(vols):
    if not vols:
        return ""
    out, run = [], []
    for v in sorted(vols):
        if run and v == run[-1] + 1:
            run.append(v)
        else:
            if run:
                out.append(run)
            run = [v]
    out.append(run)
    return ", ".join(str(r[0]) if len(r) == 1 else f"{r[0]}-{r[-1]}" for r in out)
