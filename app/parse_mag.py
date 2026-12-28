"""Magazine issues in release, feed and file names, in French and English. Pure: names in, issues out.

A magazine is numbered one of three ways (`card.numbering`), and an issue is one integer in each:
- "number": the issue number printed on the cover ('N°130', 'No 130', 'n130', '#130', 'Issue 130', 'Numéro 130').
  'Vol 42 No 3' (journals restarting their numbers each volume) is issue 4203: volume * 100 + number;
- "date": YYYYMM of the cover month, for magazines without issue numbers ('Mars-Avril 2026' is 202603, the first
  month of a double issue, so 'Décembre-Janvier 2026' is 202512; 'Spring 2026' is 202603: Spring 03, Summer 06,
  Autumn 09, Winter 12; '2026-03', '03.2026');
- "day": YYYYMMDD of the cover day, for weeklies without issue numbers ('17 au 23 Décembre 2026' is 20261217).
Hors-série issues ('HS 25', 'HS n°25', 'Hors-Série 25', 'Special 25') are numbered on their own track.
Packs name several issues: 'N°120 à 130', '#120-130', a double issue 'N°130 & 131' ('HS 25-26'), and whole
years ('2025 complete', 'Collection 2025', 'Année 2025', 'January-December 2025'), which only mean the issues of that
year Lire already knows the dates of.

Magazine families share words ('Kernel Pratique' and 'GNU/Kernel Magazine'): a release names a magazine only when
every word of its title is there, in order, after nothing but noise, when no other title word stands between it and
the issue ('Kernel et Jardin N°12' is not 'Kernel'), and when it does not name a longer known title (a sibling) as
well. Fixtures use made-up titles only."""
import math
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from parse import ARTICLES, AUDIO, DEFAULT_LANG, FORMATS, LANG_WORDS, MAGAZINE_CATEGORIES, NOISE, Release, fold, release_langs, \
    spelled, tokens, usenet_hash

NUMBER, DATE, DAY = "number", "date", "day"
DAY_KEY = 10_000_000  # keys from here on are days (YYYYMMDD); from MONTH_KEY on, months (YYYYMM)
MONTH_KEY = 100_000
MONTHS = {
    "janvier": 1, "janv": 1, "jan": 1, "january": 1, "fevrier": 2, "fevr": 2, "fev": 2, "feb": 2, "february": 2,
    "mars": 3, "mar": 3, "march": 3, "avril": 4, "avr": 4, "apr": 4, "april": 4, "mai": 5, "may": 5,
    "juin": 6, "jun": 6, "june": 6, "juillet": 7, "juil": 7, "jul": 7, "july": 7, "aout": 8, "aug": 8, "august": 8,
    "septembre": 9, "sept": 9, "sep": 9, "september": 9, "octobre": 10, "oct": 10, "october": 10,
    "novembre": 11, "nov": 11, "november": 11, "decembre": 12, "dec": 12, "december": 12,
}
# the months only one of the two languages writes that way, and what says an edition (a release rarely says more)
SAID = {
    "fr": {"janvier", "janv", "fevrier", "fevr", "fev", "mars", "avril", "avr", "mai", "juin", "juillet", "juil", "aout",
           "septembre", "octobre", "novembre", "decembre", "france"} | LANG_WORDS["fr"],
    "en": {"january", "february", "feb", "march", "april", "apr", "may", "june", "july", "august", "aug", "september",
           "october", "november", "december", "usa", "uk"} | LANG_WORDS["en"],
}
COUNTRIES = {"france", "usa", "us", "uk"}  # the home edition of a language, not another magazine
UNSAID = frozenset({"fr", "en", DEFAULT_LANG})  # 'Kernel Weekly 313': good for whichever edition is asked for
SEASONS = {"spring": 3, "printemps": 3, "summer": 6, "ete": 6, "autumn": 9, "fall": 9, "automne": 9, "winter": 12,
           "hiver": 12}
CADENCES = (7, 14, 30, 61, 91, 182)  # a week, two weeks, a month, two, three and six months, in days
MONTH_WORD = "|".join(sorted(MONTHS, key=len, reverse=True))
SEASON_WORD = "|".join(SEASONS)
YEAR = r"((?:19|20)\d\d)"
MARK = r"(?:#|\bn(?:o|um|umero|r)?\.?|\bissues?|\bnumeros?|\bnumber)"  # 'N°' folds to 'n'
NUM_RE = re.compile(rf"{MARK}\s*0*(\d{{1,4}})(?!\d)")
RANGE_RE = re.compile(rf"{MARK}\s*0*(\d{{1,4}})(\s*(?:a|au|-|to|~|>)\s*(?:{MARK})?)\s*0*(\d{{1,4}})(?!\d)")
# the number after another one, when it follows it: 'N°130-131', '130 & 131', '130_131', '120, 121, 122'
ALSO_RE = re.compile(rf"(?:\s*(-|/|&|\+|,|\bet\b|\band\b)\s*(?:{MARK})?\s*| )0*(\d{{1,4}})(?!\w)")
AGES = re.compile(r"\s*(?:ans|years?|mois|months?)\b")  # 'Spécial 6-7 ans' is no pair of issues
HS_RE = re.compile(r"\b(?:hs|hors\s*-?\s*series?|specials?|speciale)\b\s*(?:(?:n(?:o|umero)?\.?|#|issue)\s*)?0*(\d{1,4})?(?!\d)")
VOL_RE = re.compile(r"\bv(?:ol(?:ume)?)?\.?\s*0*(\d{1,3})\s*[,-]?\s*(?:no|n|nr|issue|numero|number|#)\.?\s*0*(\d{1,3})(?!\d)")
MONTH_RE = re.compile(rf"\b({MONTH_WORD})\.?\s*,?\s*{YEAR}\b")
# 'Mars-Avril 2026', 'December 2025/January 2026', 'Jan-Feb-Mar 2026', 'Janvier à Mars 2026'
MONTH_SPAN_RE = re.compile(rf"\b({MONTH_WORD})\.?(?:\s*,?\s*{YEAR})?"
                           rf"((?:\s*(?:-|/|&|\bet\b|\band\b|\ba\b|\bau\b|\bto\b|\s)\s*(?:{MONTH_WORD})\b\.?)+)\s*,?\s*{YEAR}\b")
YEAR_MONTH_RE = re.compile(rf"\b{YEAR}\s*,?\s*({MONTH_WORD})\b")  # '2026 March'
NTH = r"(?:er|st|nd|rd|th)?"
# '17 Décembre 2026', '17 au 23 Décembre 2026', '23 24 Décembre 2026'; the first of two numbers may be the issue's
DAY_MONTH_RE = re.compile(rf"(?<!\d)(\d{{1,2}}){NTH}(?:(\s*(?:au|a|to|et|and|-|/|&)\s*|\s+)(\d{{1,2}}){NTH})?"
                          rf"\s*({MONTH_WORD})\.?\s*,?\s*{YEAR}\b")
# '28 Novembre au 4 Décembre 2026': the day the issue came out
DAY_SPAN_RE = re.compile(rf"(?<!\d)(\d{{1,2}}){NTH}\s*({MONTH_WORD})\.?\s*(?:au|a|to|et|and|-|&)\s*\d{{1,2}}{NTH}"
                         rf"\s*({MONTH_WORD})\.?\s*,?\s*{YEAR}\b")
# 'March 28 - April 3, 2026'
MONTH_DAY_SPAN_RE = re.compile(rf"\b({MONTH_WORD})\.?\s+(\d{{1,2}}){NTH}\s*(?:au|a|to|et|and|-|/|&)\s*({MONTH_WORD})\.?\s+\d{{1,2}}{NTH}"
                               rf"\s*,?\s*{YEAR}\b")
MONTH_DAY_RE = re.compile(rf"\b({MONTH_WORD})\.?\s+(\d{{1,2}}){NTH}(?:\s*(?:-|to|and|&)\s*\d{{1,2}}{NTH})?\s*,?\s+{YEAR}\b")
# '12 (313) 2026': the month, the issue number in parentheses, the year
MONTH_NUMBER_RE = re.compile(rf"(?<!\d)(?<!\d[-/])(0?[1-9]|1[0-2])(?:\s*[-/]\s*\d{{1,2}})?\s*\(\s*0*(\d{{1,4}})\s*\)\s*,?\s*{YEAR}\b")
SEASON_RE = re.compile(rf"\b({SEASON_WORD})\s*,?\s*{YEAR}\b")
YM_RE = re.compile(rf"(?<!\d){YEAR}[-.](0[1-9]|1[0-2])(?:[-.](0[1-9]|[12]\d|3[01]))?(?!\d)")
YMD_RE = re.compile(rf"(?<!\d){YEAR}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)")  # '20260314'
# '2026 03'; from October on, only when no other word follows ('2025 10 idées' is no date)
Y_M_RE = re.compile(rf"(?<!\d){YEAR}\s+(0[1-9]|1[0-2](?!\s*(?!(?:{'|'.join(sorted(NOISE))})\b)[a-z\d]))(?!\d)")
DMY_RE = re.compile(rf"(?<!\d)(0?[1-9]|[12]\d|3[01])[-./](0[1-9]|1[0-2])[-./]{YEAR}(?!\d)")
MY_RE = re.compile(rf"(?<!\d)(0[1-9]|1[0-2])[-./]{YEAR}(?!\d)")
YEAR_PACK_RE = re.compile(rf"\b(?:collection|annee|year|integrale|complete|full\s+year)\s+{YEAR}\b"
                          rf"|\b{YEAR}[\s(]+(?:complete|complet|completes|integrale|full\s+year|collection)\b")
# what turns the number after it into an issue number, never a day ('N°12 Décembre 2026', 'HS 3 Mars 2026')
MARKED_RE = re.compile(rf"(?:{MARK}|\bhs|\bhors\s*-?\s*series?|\bspecials?|\bspeciale|\bvol(?:ume)?\.?)\s*0*$")
BARE_RE = re.compile(r"^[\s\W]*0*(\d{1,4})(?!\d)")
EXTRA_NOISE = {"magazine", "mag", "revue", "journal", "pdf", "cbz", "epub", "true", "retail", "hq", "web"}


@dataclass
class Issue:
    """What one name says about issues: numbers, cover months (YYYYMM) and days (YYYYMMDD), whole years, the
    hors-série track."""
    numbers: set = field(default_factory=set)
    months: list = field(default_factory=list)
    days: list = field(default_factory=list)
    years: set = field(default_factory=set)
    hs: bool = False

    @property
    def pack(self) -> bool:
        return len(self.numbers) > 1 or bool(self.years)

    @property
    def double(self) -> bool:
        """One issue with two numbers ('N°130-131')."""
        return len(self.numbers) == 2 and max(self.numbers) - min(self.numbers) == 1 and not self.years


def months_between(a: int, b: int) -> int:
    """Months from YYYYMM a to YYYYMM b."""
    return (b // 100 - a // 100) * 12 + (b % 100 - a % 100)


def add_months(yyyymm: int, n: int) -> int:
    y, m = divmod((yyyymm // 100) * 12 + (yyyymm % 100 - 1) + n, 12)
    return y * 100 + m + 1


def month_of(iso: str | None) -> int | None:
    """YYYYMM of an ISO date ('2026-03-01')."""
    found = re.match(r"^((?:19|20)\d\d)-(\d\d)", iso or "")
    return int(found.group(1)) * 100 + int(found.group(2)) if found else None


def day_key(year, month, day) -> int | None:
    """YYYYMMDD, None when there is no such day."""
    try:
        date(int(year), int(month), int(day))
    except ValueError:
        return None
    return int(year) * 10000 + int(month) * 100 + int(day)


def first_day(key: int) -> str:
    """The ISO date of a cover month (its first day) or of a cover day."""
    month, day = divmod(key, 100) if key >= DAY_KEY else (key, 1)
    return f"{month // 100:04d}-{month % 100:02d}-{day:02d}"


def cover_month(key: int) -> int:
    """YYYYMM of a cover month or a cover day."""
    return key // 100 if key >= DAY_KEY else key


def order(key: int) -> int:
    """Sorts issue keys by date when a magazine has both kinds: a month comes after all of its days."""
    return key * 100 + 99 if MONTH_KEY <= key < DAY_KEY else key


def following(s: str, at: int, last: int) -> list:
    """The issue numbers written after number `last`, which ends at `at`: only 131 after 130, then 132... Never a
    year, nor the count of something ('N°12, 13 recettes')."""
    out = []
    while (m := ALSO_RE.match(s, at)) and int(m.group(2)) == last + 1 and not 2000 <= last + 1 <= date.today().year + 1:
        word = re.match(r"\s*([a-z]+)", s[m.end():])
        if AGES.match(s, m.end()) or (m.group(1) in (None, ",") and not out and word and _other_title_word(word.group(1))):
            break
        last, at = last + 1, m.end()
        out.append(last)
    return out


def issue_of(text: str) -> Issue:
    """The issues a name (or what is left of it once the magazine title is taken off) speaks of."""
    s = fold(text)
    out = Issue()
    def dated(year, month, day=None):
        out.months.append(int(year) * 100 + int(month))
        if day and (key := day_key(year, month, day)):
            out.days.append(key)

    for rx in (YMD_RE, YM_RE, DMY_RE, MY_RE):  # numeric dates first: they use the dots and dashes the rest treats as spaces
        for m in rx.finditer(s):
            g = m.groups()
            dated(*(g if rx in (YMD_RE, YM_RE) else reversed(g)))
        s = rx.sub(" ", s)
    s = re.sub(r"[._]+", " ", s)
    for m in MONTH_NUMBER_RE.finditer(s):
        dated(m.group(3), m.group(1))
        out.numbers.add(int(m.group(2)))
    s = MONTH_NUMBER_RE.sub(" ", s)
    s = _cover_days(s, dated)
    for m in MONTH_SPAN_RE.finditer(s):
        first, last = MONTHS[m.group(1)], MONTHS[re.findall(rf"\b(?:{MONTH_WORD})\b", m.group(3))[-1]]
        year = int(m.group(2) or int(m.group(4)) - (first > last))  # 'Décembre-Janvier 2026' came out in 2025
        dated(year, first)
        if (first, last, year) == (1, 12, int(m.group(4))):
            out.years.add(year)
    s = MONTH_SPAN_RE.sub(" ", s)
    for rx in (MONTH_RE, YEAR_MONTH_RE):
        for m in rx.finditer(s):
            month, year = m.groups() if rx is MONTH_RE else reversed(m.groups())
            dated(year, MONTHS[month])
        s = rx.sub(" ", s)
    for m in SEASON_RE.finditer(s):
        out.months.append(int(m.group(2)) * 100 + SEASONS[m.group(1)])
    s = SEASON_RE.sub(" ", s)
    for m in YEAR_PACK_RE.finditer(s):
        out.years.add(int(m.group(1) or m.group(2)))
    s = YEAR_PACK_RE.sub(" ", s)
    for m in Y_M_RE.finditer(s):
        dated(*m.groups())
    s = Y_M_RE.sub(" ", s)
    hs = HS_RE.search(s)
    if hs:
        out.hs = True
        if hs.group(1):
            out.numbers.update([int(hs.group(1)), *following(s, hs.end(), int(hs.group(1)))])
        s = s[:hs.start()] + " " + s[hs.end():]
    for m in VOL_RE.finditer(s):
        out.numbers.update(int(m.group(1)) * 100 + n for n in
                           [int(m.group(2)), *following(s, m.end(), int(m.group(2)))])
    s = VOL_RE.sub(" ", s)

    def pack(m):
        a, b = int(m.group(1)), int(m.group(3))
        # 'N°130 - 2026' and 'N°1990 - 2026' are one issue and its year; 'N°1990-2010' is a pack
        year = 2000 <= b <= date.today().year + 1 and re.fullmatch(r"\s+-\s+", m.group(2))
        if a < b <= a + 400 and not year:
            out.numbers.update([*range(a, b + 1), *following(m.string, m.end(), b)])
            return " "
        return m.group(0)
    s = RANGE_RE.sub(pack, s)
    out.days = sorted(set(out.days))
    if not out.numbers or not out.hs:
        for m in NUM_RE.finditer(s):
            out.numbers.update([int(m.group(1)), *following(s, m.end(), int(m.group(1)))])
    out.months = sorted(dict.fromkeys(m for m in out.months if 1 <= m % 100 <= 12))
    return out


def _cover_days(s: str, dated) -> str:
    """Hand the cover days written in words to `dated(year, month, day)`; the text without them. A number that is
    the issue's ('N°12 Décembre 2026') stays, and so does its month."""
    def span(m):
        year = int(m.group(4)) - (MONTHS[m.group(2)] > MONTHS[m.group(3)])  # '30 Décembre au 5 Janvier 2027'
        if not day_key(year, MONTHS[m.group(2)], m.group(1)):
            return m.group(0)
        dated(year, MONTHS[m.group(2)], m.group(1))
        return " "

    def day_first(m):
        first, between, second, month, year = m.groups()
        marked = MARKED_RE.search(m.string[:m.start()])
        day, left = first, ""
        if marked or (second and not between.strip() and int(first) >= int(second)):  # 'N°12 - 17 Décembre 2026'
            day, left = second, first
        if not day or not day_key(year, MONTHS[month], day):
            return m.group(0)
        dated(year, MONTHS[month], day)
        return f"{left} "

    def month_first_span(m):
        year = int(m.group(4)) - (MONTHS[m.group(1)] > MONTHS[m.group(3)])
        if not day_key(year, MONTHS[m.group(1)], m.group(2)):
            return m.group(0)
        dated(year, MONTHS[m.group(1)], m.group(2))
        return " "

    def month_first(m):
        if not day_key(m.group(3), MONTHS[m.group(1)], m.group(2)):
            return m.group(0)
        dated(m.group(3), MONTHS[m.group(1)], m.group(2))
        return " "

    s = MONTH_DAY_SPAN_RE.sub(month_first_span, DAY_SPAN_RE.sub(span, s))
    return MONTH_DAY_RE.sub(month_first, DAY_MONTH_RE.sub(day_first, s))


def bare_numbers(rest: str) -> set:
    """The number written right after the title without a marker ('Kernel Pratique 130 Mars 2026'), never a year; both
    numbers of a double issue ('Kernel Pratique 130-131')."""
    s = re.sub(r"[._]+", " ", fold(rest))
    found = BARE_RE.match(s)
    if not found:
        return set()
    n = int(found.group(1))
    return set() if 1900 <= n <= 2099 and len(found.group(1)) == 4 else {n, *following(s, found.end(), n)}


# ---------- Title matching, siblings ----------

def _clean(title: str) -> str:
    """Release title without bracketed tags and braces ('[PDF]', '{group}'); parentheses stay (they hold dates)."""
    return re.sub(r"\[[^\]]*\]|\{[^}]*\}", " ", title)


def _find(toks, alias):
    """Index just past `alias` in `toks` when it appears after nothing but noise, else None."""
    n = len(alias)
    for i in range(len(toks) - n + 1):
        if toks[i:i + n] == alias:
            if all(t in NOISE or t in ARTICLES or t in EXTRA_NOISE for t in toks[:i]):
                return i + n
            return None
    return None


EXTRA_MARKS = {"hs", "hors", "special", "specials", "speciale"}  # a theme may follow: 'Hors-Série Cuisine N°4'
AFTER_TITLE = {"n", "no", "nr", "num", "numero", "numeros", "number", "issue", "issues", "serie", "series",
               "vol", "volume", "collection", "annee", "year", "integrale", "complete", "full", "edition", "the", "and",
               "et"} | EXTRA_MARKS | COUNTRIES
# what leads to a date, and only there: 'Samedi 14 mars', never 'Byte Notes Dimanche N°12'
DATE_LEAD = {"du", "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche", "lun", "mer", "jeu", "ven", "sam",
            "dim", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "mon", "tue", "tues",
            "wed", "thu", "thur", "thurs", "fri", "sat", "sun"}


def _other_title_word(tok: str) -> bool:
    """True for a word after the title that makes it another title ('Byte Notes Pro', 'Byte Notes 3D'): one that is
    none of the issue, date, language, format or noise words a release puts there."""
    if not tok.isalpha():
        return bool(re.fullmatch(rf"\d+(?!(?:er|ere|st|nd|rd|th|e|eme|{MONTH_WORD}))[a-z][a-z0-9]*", tok))
    return (len(tok) > 1 and tok not in AFTER_TITLE and tok not in MONTHS and tok not in SEASONS
            and tok not in NOISE and tok not in ARTICLES and tok not in EXTRA_NOISE
            and tok not in FORMATS and not any(tok in words for words in LANG_WORDS.values()))


def _longer_title(toks) -> bool:
    """True when the words after the title make it another, unknown one: 'Byte Notes et Jardin N°12'. Read up to the
    first number, month or hors-série mark: past it, a word is the theme of the issue."""
    for i, tok in enumerate(toks):
        after = toks[i + 1] if i + 1 < len(toks) else ""
        if tok in DATE_LEAD and (after[:1].isdigit() or after in MONTHS or after in DATE_LEAD):
            continue
        if tok == "double" and i and toks[i - 1] in ("numero", "issue"):
            continue
        if _other_title_word(tok):
            return True
        if any(c.isdigit() for c in tok) or tok in MONTHS or tok in SEASONS or tok in EXTRA_MARKS:
            return False
    return False


def match_title(title: str, aliases, siblings=()):
    """(matched, reason, rest): `rest` is the name after the title words. `aliases` and `siblings` are token lists;
    a sibling is another known magazine: a release naming a longer one that contains ours is that one's."""
    text = fold(_clean(title))
    toks = tokens(text)
    for alias in aliases:
        if not alias:
            continue
        alias = spelled(list(alias), toks)  # "&" or "and"
        end = _find(toks, alias)
        if end is None:
            continue
        for other in siblings:
            other = list(other)
            if len(other) > len(alias) and other != list(alias) and _find(toks, other) is not None:
                return False, "other_title", ""
        if _longer_title(toks[end:]):  # never ours
            return False, "other_title", ""
        # the text after the last title word: find it again in the folded text to keep its punctuation
        pattern = r"[^a-z0-9]+".join(map(re.escape, alias))
        found = list(re.finditer(rf"(?<![a-z0-9]){pattern}(?![a-z0-9])", text))
        return True, None, text[found[0].end():] if found else " ".join(toks[end:])
    return False, "other_title", ""


# ---------- Issue keys ----------

def keys(issue: Issue, numbering: str | None, known: dict | None = None) -> set:
    """The issue keys a name stands for in a numbering scheme. `known` maps keys to their cover month (YYYYMM) or
    day (YYYYMMDD), so a date names a numbered issue, and a year pack the issues of that year."""
    known = known or {}
    if numbering == DAY:  # a month alone does not say which week
        return set(issue.days[:1]) | {k for k in known if cover_month(k) // 100 in issue.years}
    if numbering == DATE:  # a whole year is its twelve months (those known, when some are)
        out = set(issue.months[:1])
        for year in issue.years:
            of_year = {k for k in known if k // 100 == year}
            out |= of_year or {year * 100 + m for m in range(1, 13)}
        return out
    out = set(issue.numbers)
    if not out and issue.months:
        same_day = [k for k, at in known.items() if at and at in issue.days]
        same_month = same_day or [k for k, at in known.items() if at and cover_month(at) == issue.months[0]]
        if len(same_month) == 1:  # several issues that month: the name does not say which
            out.update(same_month)
        elif numbering is None:
            out.add(issue.months[0])
    out |= {k for k, at in known.items() if at and cover_month(at) // 100 in issue.years}
    return out


def analyse(raw, aliases, siblings=(), categories=MAGAZINE_CATEGORIES, hs=False, numbering=None, known=None):
    """A parse.Release whose volumes are issue keys, for the main track (`hs` False) or the hors-série one. Its
    `issue` attribute keeps what the name said (numbers, months, years)."""
    usenet = raw.get("protocol") == "usenet"
    r = Release(title=raw["title"], seeders=int(raw.get("seeders") or 0), size=int(raw.get("size") or 0),
                info_hash=usenet_hash(raw) if usenet else (raw.get("infoHash") or "").lower() or None,
                indexer_id=raw.get("indexerId"), protocol="usenet" if usenet else "torrent",
                categories={c["id"] if isinstance(c, dict) else c for c in raw.get("categories", [])}, raw=raw)
    r.issue = Issue()
    if categories and not (r.categories & categories):
        r.reject = "wrong_category"
        return r
    ok, reason, rest = match_title(r.title, aliases, siblings)
    if not ok:
        r.reject = reason
        return r
    r.issue = issue = issue_of(rest)
    if not issue.numbers and not issue.months and not issue.years:
        issue.numbers |= bare_numbers(rest)
    toks = set(tokens(r.title))
    named = {FORMATS[t] for t in toks if t in FORMATS}  # an audio edition ('MP3') names a format too
    r.formats = {f for f in named if f not in AUDIO}
    readable = r.formats & {"pdf", "cbz", "cbr", "epub"}
    if named and not readable:
        r.reject = "unreadable_format"
        return r
    r.fmt = "pdf" if "pdf" in readable else next(iter(sorted(readable)), None)
    r.langs = said_langs(toks) or release_langs(r.title, toks, r.indexer_id, r.categories, UNSAID)
    if issue.hs != hs:
        r.reject = "other_track"
        return r
    r.volumes = keys(issue, numbering, known)
    if not r.volumes:
        r.reject = "no_volumes"
    return r


# ---------- What a magazine looks like from its issues ----------

def snap(days: float) -> int:
    """The usual cadence closest to a gap in days."""
    return min(CADENCES, key=lambda c: abs(math.log(max(days, 1) / c)))


def median(values):
    values = sorted(values)
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


def cadence(dated: dict, numbering: str = NUMBER) -> int | None:
    """Days between two issues from {key: ISO date}: the median gap between consecutive dated issues, per issue
    when numbered keys skip some, snapped to a usual cadence. None with fewer than two dates."""
    points = sorted((k, date.fromisoformat(d)) for k, d in dated.items() if d)
    gaps = []
    for (k1, d1), (k2, d2) in zip(points, points[1:]):
        days = (d2 - d1).days
        if days <= 0:
            continue
        steps = k2 - k1 if numbering == NUMBER else 1  # dated keys: one issue per date
        gaps.append(days / max(steps, 1))
    if numbering != NUMBER and len(gaps) > 2 and snap(gaps[-1]) == snap(gaps[-2]):
        return snap(gaps[-1])  # dates do not tell a missing issue from a slow magazine: the latest three do
    return snap(median(gaps)) if gaps else None


def said_langs(toks) -> set:
    """The language of an issue as its name tells it: a tag ('French', 'USA') wins over the month as it is written
    ('Mars 2026', 'March 2026'), which wins over the habits of the indexer; empty when it says nothing."""
    toks = set(toks)
    tagged = {lang for lang, words in LANG_WORDS.items() if toks & words}
    said = {lang for lang, words in SAID.items() if toks & words}
    return tagged or (said if len(said) == 1 else set())


def infer(releases, wikidata_cadence=None, default_lang="fr") -> dict:
    """Numbering, cadence, language and hors-série track of a magazine from its parsed releases (or feed items):
    'number' when at least 60% of the single issues carry a number, else 'date', or 'day' when most of them name
    their day and a month had several; the cadence from the dates seen
    (Wikidata's publication interval wins); the language most releases are in."""
    usable = [r for r in releases if not r.reject or r.reject in ("other_track", "no_volumes")]
    main = [r for r in usable if not r.issue.hs]
    singles = [r for r in main if not r.issue.pack or r.issue.double] or main
    numbered = sum(1 for r in singles if r.issue.numbers)
    numbering = NUMBER if singles and numbered >= 0.6 * len(singles) else DATE
    if numbering == DATE and several_a_month(singles):
        numbering = DAY
    known = known_dates(main, numbering)
    langs: dict[str, int] = {}
    for r in main:
        for lang in r.langs or ():
            langs[lang] = langs.get(lang, 0) + 1
    return {"numbering": numbering, "known": known,
            "cadence_days": wikidata_cadence or cadence({k: first_day(m) for k, m in known.items() if m}, numbering),
            "cadence_source": "wikidata" if wikidata_cadence else "issues",
            "lang": max(langs, key=lambda k: (langs[k], k == default_lang)) if langs else default_lang,
            "hs": any(r.issue.hs and r.issue.numbers for r in usable)}


def several_a_month(releases) -> bool:
    """True for a weekly or a fortnightly: most dated issues name their day, and one month at least had several."""
    dated = [r.issue for r in releases if r.issue.months]
    days = {i.days[0] for i in dated if i.days}
    return (sum(1 for i in dated if i.days) >= 0.6 * len(dated) > 0
            and len({cover_month(d) for d in days}) < len(days))


def known_dates(releases, numbering) -> dict:
    """{issue key: cover day (YYYYMMDD), else month (YYYYMM), or None} of every single issue the releases name."""
    out: dict[int, int | None] = {}
    for r in releases:
        issue = r.issue
        if issue.hs:  # the hors-série track has its own keys
            continue
        if issue.pack and not issue.double:
            if numbering == NUMBER:
                for n in issue.numbers:
                    out.setdefault(n, None)
            continue
        if numbering in (DATE, DAY):
            for key in (issue.days if numbering == DAY else issue.months)[:1]:
                out[key] = key
        for n in issue.numbers if numbering not in (DATE, DAY) else ():
            if issue.months:
                out[n] = max(out.get(n) or 0, (issue.days or issue.months)[0])  # a day says more than a month
            else:
                out.setdefault(n, None)
    return out


def summary(keys_dates: dict, numbering: str, cadence_days, lang) -> dict:
    """The one line the add page shows: {count, first, last, cadence_days, lang, numbering}."""
    ks = sorted(keys_dates)
    return {"count": len(ks), "first": ks[0] if ks else None, "last": ks[-1] if ks else None,
            "cadence_days": cadence_days, "lang": lang, "numbering": numbering}


def next_issue(dated: dict, numbering: str, cadence_days) -> dict | None:
    """The issue expected after the last dated one: {key, date, missing_from} (ISO dates). It turns missing only
    half a cadence after its expected date, so nobody searches too early."""
    points = sorted((k, d) for k, d in dated.items() if d)
    if not points or not cadence_days:
        return None
    last, day = points[-1]
    expected = date.fromisoformat(day) + timedelta(days=cadence_days)
    if numbering == DAY:
        key = int(expected.strftime("%Y%m%d"))
    else:
        key = last + 1 if numbering == NUMBER else month_of(expected.isoformat())
    if numbering == DATE and key <= last:
        key = add_months(last, 1)
    return {"key": key, "date": expected.isoformat(),
            "missing_from": (expected + timedelta(days=max(cadence_days // 2, 3))).isoformat()}


# ---------- File names ----------

def width(numbers) -> int:
    """Digits of the '#' numbers of one series: three, four once an issue reaches 1000, six for YYYYMM and YYMMDD; the
    same for every issue of the series, so the readers' name order is the issue order."""
    top = max(numbers, default=0)
    return 6 if top >= MONTH_KEY else max(3, len(str(top)))


def track_title(title: str, hs: bool, lang: str) -> str:
    """The series name of a track: the hors-série issues are a series of their own in the readers."""
    return f"{title} {'Hors-série' if lang == 'fr' else 'Special'}" if hs else title


def file_name(series: str, key: int, digits: int, ext: str, day: str | None = None, last: int | None = None) -> str:
    """'<Series> #130 (2026-03).pdf': Kavita's comic parser reads '#130' as the issue (ComicChapterRegex
    `^(?<Series>.+?)(?:\\s|_)#(?<Chapter>-?\\d+)`) and the name before it as the series (ComicSeriesRegex
    `^(?<Series>.*)(?: |_)#-?\\d+`); the cover month in parentheses is dropped from the series by CleanTitle.
    A weekly is '<Series> #261217 (2026-12-17).pdf': the readers keep issue numbers as 32-bit floats, which only hold
    whole numbers up to 16,777,216, so 20261217 would become its neighbour. The full date is in the parentheses.
    One file with several issues, `last` being its last number, keeps them all: '<Series> #130-131 (2026-07).pdf'."""
    if key >= DAY_KEY:
        return f"{series} #{key % 1_000_000:06d} ({first_day(key)}){ext}"
    month = f" ({day[:7]})" if day and re.match(r"^\d{4}-\d\d", day) else ""
    if not month and key >= MONTH_KEY:
        month = f" ({key // 100:04d}-{key % 100:02d})"
    upto = f"-{last:0{digits}d}" if last and last != key else ""
    return f"{series} #{key:0{digits}d}{upto}{month}{ext}"


NAME_RE = re.compile(r"^(?P<series>.+?) #(?P<key>\d{1,6})(?:-(?P<last>\d{1,4}))?(?: \((?P<date>\d{4}-\d\d(?:-\d\d)?)\))?(?:\+\d+)?$")


def parse_name(stem: str):
    """(series, key) of a name Lire gave, None otherwise; the first key when the file holds several issues."""
    found = parse_names(stem)
    return found and (found[0], found[1][0])


def parse_names(stem: str):
    """(series, keys) of a name Lire gave, None otherwise ('#130-2026' is no name of Lire's)."""
    found = NAME_RE.match(stem)
    if not found:
        return None
    day, key = found.group("date") or "", int(found.group("key"))
    last = int(found.group("last") or key)
    if last != key and not key < last <= key + 400:
        return None
    return found.group("series"), (int(day.replace("-", "")),) if len(day) == 10 else tuple(range(key, last + 1))


def issue_label(numbering: str | None, key: int) -> dict:
    """How the interface writes an issue: {'kind': 'number'|'date'|'day', 'n', 'year', 'month', 'day'}."""
    if key >= DAY_KEY:
        return {"kind": DAY, "n": key, "year": key // 10000, "month": key // 100 % 100, "day": key % 100}
    if numbering in (DATE, DAY) or key >= MONTH_KEY:
        return {"kind": DATE, "n": key, "year": key // 100, "month": key % 100}
    return {"kind": NUMBER, "n": key}
