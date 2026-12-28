"""Book releases: does a release name this work, in which format and language, and why is it refused.

parse.py stays manga only; this module reuses its Release (so plans, quality profiles, the interactive search and
the grab path treat both alike), its tokens and its language rules. One work is one volume (number 1).

A release names the work when the tokens of one of its titles (original title, edition title of each language,
the part before a colon) appear in order in the release name, with nothing glued before or after that would make it
another title ('Children of Dune', 'Dune Messiah' for 'Dune'). A title of fewer than three significant words
('Dune', 'Ravage') also needs the author's surname somewhere in the release: short titles collide.

Refusals (`reject`, translated by the interface as reject.<code>):
- wrong_category: not in the kind's accepted indexer categories;
- other_title: the title is not there, or it is another book (a longer title, another number of the series);
- wrong_author: the release names another author, or a short title comes without the author's surname;
- wrong_medium: an audiobook for an ebook (or the reverse), a comic or graphic adaptation;
- abridged: an abridged audiobook (audiobooks only);
- wrong_language: the release language is not the shelf's;
- sample: an extract, a preview, or a file too small to be a book.
A box set or a collection ('integrale', 'tomes 1 a 3', 'trilogy') is not refused: `collection` is set, automatic
grabs leave it (monitor.acceptable) and the interactive search offers it. So is a release that may be another book or
another author's, without anything to tell (`doubt`).

The first book of a series often bears its name, and every other book of the series says that name too. The number
beside the title, and the known titles of the series and the author (Work.others), tell them apart: 'The Lantern Road 02',
'A Crown of Reeds (The Lantern Road)' are not 'The Lantern Road'. The part before a colon ('Shadow Creed' for 'Shadow
Creed: Renaissance') is a series name in the same way.

Marks (languages, formats, 'sample', 'collection', numbers) are read outside the title, the series and the author's name
(mask): 'The French Orchard', 'The Sample Room' or a Mrs French mark nothing.

The release language comes first from explicit tags (none of Lire's when the tag is another language, 'SWEDiSH'),
then from the title it matched (an edition title belongs to one language), then from parse's usual order (indexer,
category, RELEASE_LANG)."""
import re
import unicodedata
from dataclasses import dataclass, field

from parse import BOOK_CATEGORIES, CATEGORY_LANGS, DEFAULT_LANG, INDEXER_LANGS, LANG_TAGS, LANG_WORDS, Release, \
    fold, marked_langs, other_language, parse_volumes, tokens, usenet_hash

EBOOK_FORMATS = {"epub": "epub", "kepub": "epub", "azw3": "azw3", "azw": "azw3", "kf8": "azw3", "mobi": "mobi",
                 "pdf": "pdf"}
AUDIO_FORMATS = {"m4b": "m4b", "mp3": "mp3", "flac": "flac", "opus": "opus"}
EBOOK_ORDER = ("epub", "azw3", "mobi", "pdf")  # without a profile: the best format of a multi-format release
AUDIO_ORDER = ("m4b", "mp3", "flac", "opus")
EBOOK, AUDIO = "ebook", "audio"

STOP = {"l", "le", "la", "les", "the", "a", "an", "un", "une", "de", "du", "des", "d", "of", "and", "et", "en", "to",
        "in", "au", "aux", "on", "s"}
AUDIO_WORDS = {"audiobook", "audiobooks", "audiolivre", "audiolivres", "narrated", "narrator", "unabridged",
               "abridged", "hoerbuch", "horbuch", "hoerspiel", "horspiel", "lesung", "ungekurzt", "ungekurzte",
               "ungekuerzt", "ungekuerzte", "gekurzt", "gekurzte", "gekuerzt", "gekuerzte", "audiolibro", "kbps"}
AUDIO_PHRASES = ("livre audio", "livres audio", "lu par", "read by", "audio book", "audio cd")
# A release cut on several discs ('2CD', 'CD1', 'Disc 1', 'Disque 2'): an audiobook, whatever else it says.
DISC_RE = re.compile(r"\b(?:\d{1,2}\s*cds?|cds?\s*\d{1,2}|dis[ckq]u?e?\s*\d{1,2})\b")
BITRATE_RE = re.compile(r"\b(\d{2,3})\s*(?:kbps|kbits?|kbs|kb s|k)\b")  # '64kbps', '125 kb/s', 'MP3 64k'
COMIC_WORDS = {"cbz", "cbr", "cb7", "bd", "comic", "comics", "manga", "mangas", "webtoon"}
COMIC_PHRASES = ("graphic novel", "roman graphique", "bande dessinee")
COLLECTION_WORDS = {"collection", "integrale", "integral", "coffret", "boxset", "omnibus", "trilogie", "trilogy",
                    "trilogia", "duology", "quartet", "tetralogy", "tetralogie", "pentalogy", "pentalogie", "anthology",
                    "anthologie", "collected", "compilation", "pack"}
COLLECTION_PHRASES = ("box set", "boxed set", "oeuvres completes", "complete works", "complete series",
                      "complete collection", "the complete")
COUNT_RE = re.compile(r"\b\d{1,3}\s+(?:romans|livres|books|novels|tomes|volumes)\b"
                      r"|(?<!\bbook )(?<!\btome )(?<!\blivre )(?<!\bvol )(?<!\bvolume )"  # 'Book 2 eBooks' is one book
                      r"\b\d{1,3}\s+(?:ebooks|book\s+(?:series|saga|set|bundle))\b")
RANGE_RE = re.compile(r"\b(?:tomes?|t|books?|vol(?:ume)?s?|livres?)\s*0*(\d{1,3})\s*(?:a|au|-|to|>|~|et|&)\s*"
                      r"(?:tomes?|t|books?|vol(?:ume)?s?|livres?)?\s*0*(\d{1,3})\b")
SAMPLE_WORDS = {"sample", "sampler", "extrait", "extraits", "extract", "preview", "excerpt", "teaser", "apercu",
                "leseprobe", "anteprima"}
RETAIL_WORDS = {"retail"}
SIDE_WORDS = {"summary", "resume", "guide", "workbook", "analysis", "analyse", "companion", "cliffsnotes",
              "sparknotes", "notes", "coffret", "boxset", "collection", "integrale", "omnibus", "sampler", "extrait",
              "excerpt", "quiz", "commentary", "commentaire"}
SIDE_PHRASES = ("study guide", "box set", "boxed set", "fiche de lecture", "fiches de lecture", "reading guide",
                "book summary", "the complete", "books 1", "tomes 1")
# Words a release adds around a title without naming another book: formats, languages, edition words.
NOISE = ({"ebook", "ebooks", "epub", "kepub", "pdf", "mobi", "azw", "azw3", "kf8", "retail", "edition", "editions",
          "ed", "roman", "romans", "novel", "poche", "pocket", "broche", "illustre", "illustrated", "nouvelle",
          "new", "revised", "revisee", "annotated", "annote", "texte", "version", "complet", "complete", "vf", "vo",
          "fr", "french", "francais", "english", "eng", "multi", "repack", "proper", "web", "digital", "scan",
          "hq", "isbn", "livre", "book", "tome", "t", "vol", "volume", "n", "no", "num", "numero", "unabridged",
          "intl", "us", "uk"} | set().union(*LANG_WORDS.values()))
# 'Deluxe Edition', '10th Anniversary Edition': the same book, when these words lead to 'edition'
EDITION_WORDS = {"anniversary", "deluxe", "special", "collector", "collectors", "limited", "expanded", "updated",
                 "definitive", "international", "movie", "film", "tie", "in", "reissue", "first", "second", "third",
                 "large", "print"}
EDITION_RE = re.compile(r"(?:edition|ed|ausgabe|edicion|edizione)$")
HARD_SEP = re.compile(r"\s[-|/]\s|[\[\](){}:,;]|\s[\u2013\u2014]\s|\sby\s|\spar\s|\sde\s(?=[A-Z])")
NAME_RE = re.compile(r"^(?:[A-Z][\w'À-ſ]*\.?|[A-Z]\.(?:[A-Z]\.)*)(?:[\s-]+(?:[A-Z][\w'À-ſ]*\.?|"
                     r"[A-Z]\.(?:[A-Z]\.)*|de|du|le|la|van|von|der|d'|da)){0,4},?(?:\s+(?:[A-Z][\w'À-ſ]*\.?|"
                     r"[A-Z]\.(?:[A-Z]\.)*))*$")
MIN_BYTES = 20 * 1024  # smaller than any real book: an extract or a cover
STUDY_WORDS = {"summary", "workbook", "analysis", "cliffsnotes", "sparknotes", "supersummary", "resume", "quiz",
               "commentaire"}
STUDY_PHRASES = ("study guide", "fiche de lecture", "fiches de lecture", "reading guide", "book summary",
                 "conversation starters", "key takeaways", "key insights", "trivia on books", "teachers guide",
                 "teacher guide", "guide for book clubs", "book club guide", "official cookbook", "coloring book",
                 "colouring book", "livre de coloriage", "guide de lecture", "dossier pedagogique", "analyse de l oeuvre")
# A play made from the book, not the book read aloud.
DRAMA_RE = re.compile(r"\b(?:dramati[sz]ed|dramati[sz]ation|hoe?rspiel|graphic ?audio|radio (?:play|drama)|audio drama|"
                      r"full cast drama)\b")
ABRIDGED_RE = re.compile(r"\b(?:abridged|abregee?|geku?e?rzte?)\b")
UNABRIDGED_RE = re.compile(r"\b(?:unabridged|integral|ungeku?e?rzte?|(?:version|lecture|edition) integrale)\b")
BY_WORDS = {"by", "par"}  # 'Title by Author': the word after the title is the author's introduction
# Words that qualify a release rather than name another book: they may stand right after the title.
QUALIFIERS = NOISE | BY_WORDS | SAMPLE_WORDS | AUDIO_WORDS | COMIC_WORDS | COLLECTION_WORDS | STUDY_WORDS | {
    "inclus", "included", "grp", "box", "set", "boxed", "lu", "read", "audio", "graphic", "graphique", "abridged",
    "cd", "cds", "disc", "disk", "disque", "kb", "kbs", "kbit", "mp3", "m4b", "flac", "opus", "audible"}
# A number of a series beside a name ('The Lantern Road 02', ', Book Two', ' #1-3'), read on masked text.
SIZES = r"(?:series|serie|saga|cycle|trilog(?:y|ie|ia)|duology|quartet|tetralog(?:y|ie|ia)|pentalog(?:y|ie|ia))"
MARKERS = r"(?:books?|tomes?|t|vol(?:ume)?s?|livres?|band|bd|libro|n|no|nr|num(?:ero|ber)?)"
UNITS = (r"(?:cds?|dis[ckq]\w*|kbps|kbits?|kbs?|k|[mg][bo]|min(?:utes?)?|h|hours?|heures|files?|fichiers?|pages?|pp?|parts?|"
         r"chapters?|tracks?|books|ebooks|livres|romans|novels|tomes|volumes|in|(?:mp3|m4b|m4a|epub)\s+files?)")
RATE = r"(?:32|48|56|64|80|96|112|128|160|192|256|320)\s*(?:mp3|m4b|m4a)\b"  # 'Title 64 MP3'; 'Title 2 MP3' is book 2
SPAN = r"(?:\s*(?:-|~|>|,|&|\+|\bto|\bau?|\band|\bet|\bbis)\s*)"
NEAR = (rf"(?:\W{{1,3}}{SIZES}\b)?(?P<gap>\W{{0,4}})(?P<mark>\b{MARKERS}\W{{0,2}})?(?!{RATE})(?P<n>\d{{1,3}})(?P<half>\.\d)?"
        rf"(?![a-z0-9])(?!\s*/\s*\d|\.\d+\s*[mg][bo]\b)(?![\s-]{{0,2}}{UNITS}\b)"
        rf"(?:(?P<sep>{SPAN})#?(?:{MARKERS}\W{{0,2}})?0*(?P<to>\d{{1,3}})(?![a-z0-9])(?![\s-]{{0,2}}{UNITS}\b))?")
# 'Trilogy #2', 'Book 1 of the Reed Trilogy': one book of a trilogy, not the trilogy
ONE_OF_RES = [re.compile(rf"\b{SIZES}(?=\W{{1,3}}(?:{MARKERS}\W{{0,2}})?\d{{1,3}}(?![a-z0-9])(?![\s-]{{0,2}}{UNITS}\b)"
                         rf"(?!{SPAN}#?\d))"),
              re.compile(rf"(?P<keep>\b{MARKERS}\W{{0,2}}\d{{1,3}}\W{{1,3}}(?:of|in|de|du|von)\s(?:\w+\W+){{0,5}}?){SIZES}\b")]
NUMERALS = {w: str(n) for n, ws in enumerate((
    "one un une i", "two deux ii", "three trois iii", "four quatre iv", "five cinq v", "six vi", "seven sept vii",
    "eight huit viii", "nine neuf ix", "ten dix x"), 1) for w in ws.split()}
NUMERAL_RE = re.compile(rf"(?P<mark>\b(?:books?|tomes?|vol(?:ume)?s?|livres?)\W{{1,2}})(?P<a>{'|'.join(NUMERALS)})\b"
                        rf"(?:(?P<sep>{SPAN})(?P<b>{'|'.join(NUMERALS)})\b)?")
OF_COUNT_RE = re.compile(r"\b(\d{1,3})\s+(?:of|sur|von)\s+\d{1,3}\b")  # 'Book 1 of 3'
PIECE_RE = re.compile(r"\b(?:part|pt|partie|teil)\s*\d{1,2}\s*(?:of|sur|von|/)\s*\d{1,2}\b")  # half of the book
FILE_VERSION_RE = re.compile(r"[\[(]\s*v\d{1,2}(?:\.\d+)*\b[^\])]*[\])]|\bv\d{1,2}\.\d{1,2}\b", re.I)  # '(v5.0)', 'v1.1'
TITLE_MARK, SERIES_MARK, AUTHOR_MARK = "xtitlex", "xseriesx", "xauthorx"  # what mask puts in place of a name
MASKS = {TITLE_MARK, SERIES_MARK, AUTHOR_MARK}
NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "phd", "md"}
# Titles that are also a mark of any release ('Us', 'It', '1987')
TAG_TITLES = {"en", "us", "uk", "es", "it", "de", "fr", "vo", "jp", "ita", "eng", "ger", "raw", "new", "retail"}
NUMBER_RE = re.compile(r"\b(?:tomes?|t|books?|vol(?:ume)?|livre|n|no|numero)\s*0*(\d{1,3})(?!\d)")
TRAILING_NUMBER_RE = re.compile(r"\(([^()]*[^\W\d][^()]*?)\s+#?0*(\d{1,3})\)")  # '(Les Veilleurs 2)'


@dataclass
class BookRelease(Release):
    medium: str = EBOOK  # what the release is: EBOOK or AUDIO
    collection: bool = False  # a box set or several books in one release: never grabbed automatically
    retail: bool = False
    abridged: bool | None = None  # audiobooks: True abridged, False unabridged, None unsaid
    bitrate: int | None = None  # audiobooks: kbps when the name says it
    discs: int | None = None  # audiobooks: how many CDs the name says it holds ('2CD', 'CD1 CD2'), None unsaid
    alias_lang: str | None = None  # language of the title it matched, when that title belongs to one language
    doubt: bool = False  # may be another book, or another author's: offered, never grabbed automatically

    @property
    def by_hand(self) -> bool:
        return self.collection or self.doubt


@dataclass
class Work:
    """What a release is matched against: titles as (text, language or None for the original one), authors."""
    titles: list
    authors: list
    position: str | None = None  # number in its series, when it has one ('2', '1.5')
    others: tuple = ()  # titles of the author's other books: a release naming one of them is not this work
    series: str = ""  # name of its series
    memo: dict = field(default_factory=dict, repr=False, compare=False)  # what every release needs again (prepared)


def significant(toks) -> list:
    return [t for t in toks if t not in STOP]


def norm(toks) -> list:
    """Tokens with a lone 's' joined to the word before: "Keeper's" and "Keepers" read alike. So do 'and', 'et', 'und'."""
    out = []
    for t in toks:
        if t == "s" and out:
            out[-1] += "s"
        else:
            out.append("and" if t in ("et", "und") else t)
    return out


def words_of(text) -> list:
    """The words of a name as titles are compared: norm, and '&' reads 'and'."""
    return norm(tokens((text or "").replace("&", " and ")))


def bare(toks) -> list:
    """Without the articles in front."""
    toks = list(toks)
    while toks and toks[0] in {"l", "le", "la", "les", "the", "a", "an"} and len(toks) > 1:
        toks = toks[1:]
    return toks


def clean(title) -> str:
    """The separators of names without spaces, as in the others: 'Title_-_Author', 'Title.-.Author'."""
    title = title.replace("_", " ")
    if re.search(r"\.-\.", title):
        title = re.sub(r"\.-\.", " - ", title)
        if not re.search(r"[^\s-]\s[^\s-]", title):
            title = title.replace(".", " ")
    return title


def is_short(alias) -> bool:
    """A title too common to trust alone ('Sel', 'Glass', 'Tide Code'): it needs the author's surname."""
    words = significant(alias)
    return len(words) < 2 or sum(len(w) for w in words) < 10


def title_aliases(work: Work) -> list:
    """[(tokens, language)] to look for, longest first; a title before its colon too ('Dune: Messiah' and 'Dune')."""
    out, seen = [], set()
    for text, lang in work.titles:
        text = text or ""
        for part in dict.fromkeys([text, text.split(":")[0], re.split(r"\s+[-\u2013\u2014(]\s*", text)[0]]):
            toks = bare(words_of(part))
            if not toks:
                continue
            key = tuple(toks)
            if key in seen:  # the same words in two languages say nothing of the language; the original title
                # (lang None) spelled like one edition is that edition's
                out = [(k, (lg or lang) if k == key and (lg is None or lang is None or lg == lang) else
                        None if k == key else lg) for k, lg in out]
                continue
            seen.add(key)
            out.append((key, lang))
    return sorted(out, key=lambda a: -len(a[0]))


def author_tokens(authors) -> set:
    return {t for name in authors for t in tokens(name) if len(t) > 1}


def surnames(authors) -> set:
    """Last names: the last word of 'First Last', the first of 'Last, First'."""
    out = set()
    for name in authors:
        name = name or ""
        part = name.split(",")[0] if "," in name else name
        toks = [t for t in tokens(part) if len(t) > 1]
        toks = [t for t in toks if t not in NAME_SUFFIXES] or toks
        if toks:
            out.add(toks[0] if "," in name else toks[-1])
    return out


def _find(seq, sub):
    n = len(sub)
    return [i for i in range(len(seq) - n + 1) if tuple(seq[i:i + n]) == sub]


def _flat(text):
    """(the text folded, the position in `text` of each of its characters): a letter may fold to two ('\u0153')."""
    out, at = [], []
    for i, c in enumerate(text):
        folded = fold(c) or ("" if unicodedata.combining(c) else " ")
        out.append(folded)
        at += [i] * len(folded)
    return "".join(out), [*at, len(text)]


def _pattern(toks) -> str:
    """The words of a title in a folded name, whatever stands between them; "keepers" is "keeper's" too."""
    out = ""
    for i, t in enumerate(toks):
        if t == "and" and 0 < i < len(toks) - 1:
            out += r"(?:[^a-z0-9]+(?:and|et|und)[^a-z0-9]+|\s*&\s*)"
            continue
        out += (r"[^a-z0-9]+" if i and not (toks[i - 1] == "and" and i > 1) else "") + (
            re.escape(t[:-1]) + "[^a-z0-9]?s" if len(t) > 2 and t.endswith("s") else re.escape(t))
    return rf"(?<![a-z0-9]){out}(?![a-z0-9])"


def _name_pattern(name) -> str | None:
    """An author's surname with the first names and initials around it, in any order."""
    last = next(iter(surnames([name])), None)
    if not last:
        return None
    others = "|".join(sorted({re.escape(t) for t in tokens(name) if t != last} | {"[a-z]"}, key=len, reverse=True))
    last = re.escape(last)
    return (rf"(?<![a-z0-9])(?:(?:{others})[ .,'-]+|[a-z]{{2}}[ .]+(?={last}))*{last}"  # 'JR Halden': two initials
            rf"(?:[ .,]+(?:{others}))*(?![a-z0-9])")


def prepared(work: Work) -> dict:
    """What every release is read with, made once for a work: the patterns of its names (mask) and its other titles."""
    if work.memo:
        return work.memo
    series = series_words(work.series)
    names = [(re.compile(_pattern(a)), TITLE_MARK, len(a) == 1) for a, _ in title_aliases(work)]
    if series:
        names.append((re.compile(_pattern(series)), SERIES_MARK, False))
        names.sort(key=lambda n: -len(n[0].pattern))
    heads = {tuple(bare(words_of((t or "").split(":")[0]))) for t, _ in work.titles if ":" in (t or "")} | {tuple(series)}
    others = []
    for text in work.others:
        head, _, tail = text.partition(":")
        for t in [text, *([tail] if tuple(bare(words_of(head))) in heads else [])]:  # 'Shadow Creed: Brotherhood'
            toks = bare(words_of(t))
            if set(toks) - author_tokens(work.authors) - QUALIFIERS - STOP and any(not x.isdigit() for x in toks):
                others.append(tuple(toks))
    work.memo = {"names": names, "authors": [re.compile(p) for a in work.authors if (p := _name_pattern(a))],
                 "series": series, "others": list(dict.fromkeys(others))}
    return work.memo


def series_words(name) -> list:
    """'The Lantern Road Trilogy' is the series 'lantern road'."""
    toks = bare(words_of(name))
    while len(toks) > 1 and re.fullmatch(SIZES, toks[-1]):
        toks.pop()
    return toks


def names_series(alias, work: Work) -> bool:
    """A title that is the series' name too. When one of the work's titles is, its translations are: 'La Route des
    lanternes' names the French series, whose name the catalogue gives in English."""
    series = prepared(work)["series"]
    return bool(series) and (set(alias) <= set(series) or any(bare(words_of(t)) == series for t, _ in work.titles))


def same_work(title, work: Work) -> bool:
    """A title of the catalogue that is this work again: 'The Lantern Road: A Novel', 'A Crown of Reeds (The Lantern Road,
    #2)'. Nothing but edition words, its series and its number stands beside its title."""
    toks, series = words_of(title), set(series_words(work.series))
    for text, _ in work.titles:
        own = tuple(bare(words_of(text)))
        for i in _find(toks, own) if own else ():
            rest = [t for t in toks[:i] + toks[i + len(own):] if t not in STOP and t not in NOISE]
            around = set() if set(own) <= series else series  # book 1's title is the series': twice is not once more
            if all(t in around or (t.isdigit() and int(t) == (_own_number(work.position) or 1)) for t in rest):
                return True
    return False


def pick_work(title, works) -> Work | None:
    """The work a title of a list or of a folder stands for: the one that bears it, else the first one it names, never
    by the name of the series alone ('Shadow Creed: Brotherhood' is not 'Shadow Creed: Renaissance')."""
    exact = tuple(bare(words_of(title)))
    for work in works:
        if any(tuple(bare(words_of(t))) == exact for t, _ in work.titles):
            return work
    found = []
    for work in works:
        alias, _, _ = match_title(title, work)
        others = tuple(t for w in works for t, _ in w.titles if not same_work(t, work))
        asked = Work(work.titles, work.authors, work.position, others, work.series)
        rest = mask(clean(title), asked)
        if alias and another_book(alias, asked, rest, said(rest), set(words_of(rest))) == (None, False):
            found.append(work)
    return found[0] if found else None


def mask(text, work: Work) -> str:
    """The name with the work's titles, its series and its authors replaced by a mark: what is left is what the release
    says about itself. Of a one-word title only the first is taken, of an author's name the fullest form: in 'Tessa French -
    The Hollow Wood [FRENCH]' the last word stays."""
    known = prepared(work)
    flat, at = _flat(text)
    spans = []

    def take(hits, mark):
        for m in hits:
            if all(m.end() <= a or m.start() >= b for a, b, _ in spans):
                spans.append((m.start(), m.end(), mark))
    for rx, mark, once in known["names"]:
        hits = list(rx.finditer(flat))
        take(hits[:1] if once else hits, mark)
    for rx in known["authors"]:
        hits = [m for m in rx.finditer(flat) if all(m.end() <= a or m.start() >= b for a, b, _ in spans)]
        full = [m for m in hits if len(tokens(m.group())) > 1]
        take(full or hits[:1], AUTHOR_MARK)
    out, pos = [], 0
    for a, b, mark in sorted(spans):
        out += [text[pos:at[a]], mark]
        pos = at[b]
    return "".join(out) + text[pos:]


def numbers_beside(flat, mark) -> list:
    """[(number, last number of a range or None, marker?, in brackets?)] beside each `mark` of a masked, folded name."""
    out = []
    for m in re.finditer(mark + NEAR, flat):
        n, to, after = float(m["n"] + (m["half"] or "")), m["to"], flat[m.end():]
        word = re.match(r"\s+([a-z]+)", after)
        plain = bool(word) and word[1] not in QUALIFIERS | STOP | MASKS
        if to and plain and m["sep"] != m["sep"].strip() and not re.search("[a-z]", m["sep"]):
            to = None  # '01 - 12 Lost Rules': the next title starts with a number
        if not to and not m["mark"] and plain and re.search(r":|\s-\s", m["gap"]) and not m["n"].startswith("0"):
            continue  # 'Title - 48 Lost Hours': a subtitle
        opened = flat[:m.start()].rstrip().endswith(("(", "["))
        out.append((n, int(to) if to and int(to) > n else None, bool(m["mark"]), opened))
    return out


def _word(word) -> str:
    """One word of words_of in a folded name."""
    return r"(?:(?<![a-z0-9])(?:and|et|und)(?![a-z0-9])|&)" if word == "and" else _pattern([word])


def _separated(text, left, right) -> bool:
    """True when a hard separator (' - ', a bracket, a colon, 'by') stands between two words of the raw name.
    A word that is not found counts as separated: the title match decides alone."""
    folded, at = _flat(text)
    after = [m.start() for m in re.finditer(_word(right), folded)]
    for m in re.finditer(_word(left), folded):
        b = next((x for x in after if x >= m.end()), None)
        if b is None:
            return True
        between = text[at[m.end()]:at[b]]
        if not re.search(r"[^\W_]{2,}", fold(between)):  # the two words are neighbours here
            return bool(HARD_SEP.search(" " + between + " "))
    return True


def _glued(word, author_toks) -> bool:
    """A word next to the title that may make it another title: not a qualifier, not a year, not the author."""
    return not (word in QUALIFIERS or word in author_toks or word.isdigit()
                or re.fullmatch(r"[tv]\d{1,3}|\d{1,4}p?|x\d+|\d{2,3}(?:kbps|k)|cd\d{1,2}|\d{1,2}cds?", word))


def _neighbour(words):
    """The first word that counts on one side of a title (articles and 'of', 'de' skipped), with the skipped ones."""
    skipped = []
    for w in words:
        if w in STOP:
            skipped.append(w)
            continue
        return w, skipped
    return None, skipped


def _edition(after) -> bool:
    """'Deluxe Edition', '10th Anniversary Edition', 'Movie Tie-In' right after a title: the same book."""
    for i, w in enumerate(after[:5]):
        if i and EDITION_RE.match(w) or after[:i + 1] == ["movie", "tie", "in"]:
            return True
        if not (w in EDITION_WORDS or w in NOISE or re.fullmatch(r"\d{1,3}(?:st|nd|rd|th)?", w)):
            return False
    return False


def _beside_series(toks, series) -> bool:
    """The series' name, then its number or nothing: what may stand before a title without a separator."""
    toks = list(toks)
    while toks and toks[-len(series):] != series and (toks[-1].isdigit() or toks[-1] in NOISE | STOP):
        toks.pop()
    return bool(series) and toks[-len(series):] == series


def match_title(text, work: Work, author_toks=None):
    """(alias, language, reason): the title a release names, or (None, None, reason) when it names none.
    A word stuck to the title, even past 'de' or 'of' ('Sel de mer', 'Ashes of Empire', 'Retour a la Maison'),
    makes it another book unless a separator stands between them."""
    author_toks = author_tokens(work.authors) if author_toks is None else author_toks
    text = clean(text)
    toks = words_of(text)
    series = prepared(work)["series"]
    for alias, lang in title_aliases(work):
        named = series if tuple(series) != alias else []
        for i in _find(toks, alias):
            before, after = toks[:i], toks[i + len(alias):]
            word, skipped = _neighbour(reversed(before))
            if word is not None and _glued(word, author_toks) and not _beside_series(before, named) \
                    and not _separated(text, word, [*skipped[::-1], *alias][0]):
                continue
            word, skipped = _neighbour(after)
            if word is not None and _glued(word, author_toks) and not _edition(after) \
                    and not _separated(text, alias[-1], [*skipped, word][0]):
                continue
            return alias, lang, None
    return None, None, "other_title"


def named_authors(text) -> list:
    """Segments of a release name that read like a person's name ('Frank Herbert', 'Tolkien, J.R.R.')."""
    parts = re.split(r"\s+[-|]\s+|\s+[\u2013\u2014]\s+|[\[\]()]", text)
    by = re.findall(r"\b(?:by|par)\s+([A-Z][^\[\]()\-|]{2,40})", text)
    out = []
    for p in [*parts, *by]:
        p = re.sub(r"\.(epub|pdf|mobi|azw3?)$", "", p.strip(), flags=re.I).strip(" .")
        words = tokens(p)
        if 2 <= len(words) <= 5 and NAME_RE.match(p) and not set(words) & (NOISE | COLLECTION_WORDS):
            out.append(p)
    return out


def is_side_book(title, own_titles=()) -> bool:
    """A summary, study guide, box set or collection of an author's books rather than a book (author follow)."""
    folded = " ".join(tokens(title))
    own = " ".join(" ".join(tokens(t)) for t in own_titles)
    words = set(folded.split())
    hit = (words & SIDE_WORDS) - set(own.split())
    return bool(hit) or any(p in folded and p not in own for p in SIDE_PHRASES) or bool(COUNT_RE.search(folded))


def _tagged(rest, shout) -> set:
    """Languages of the uppercase tags ('EN', 'DE'). In a name all in capitals a tag beside another word is a word."""
    out = set()
    for lang, rx in LANG_TAGS.items():
        for m in rx.finditer(rest):
            near = [re.search(r"([^\W\d_]{2,})[\s.']*$", rest[:m.start()]), re.match(r"[\s.']*([^\W\d_]{2,})", rest[m.end():])]
            if not (shout and any(n and _glued(fold(n[1]), MASKS) for n in near)):
                out.add(lang)
    return out


def langs_of(title, alias_lang, indexer_id, categories, work: Work, rest=None) -> set:
    """`rest`: the name already masked, when the caller has it."""
    rest = mask(clean(title), work) if rest is None else rest
    toks = tokens(rest)
    shout = not re.search(r"[a-z]", re.sub(r"[\[(][^\])]*[\])]|\.[a-z0-9]+$", "", title))
    explicit = {lang for lang, words in LANG_WORDS.items() if set(toks) & words} | _tagged(rest, shout)
    explicit |= marked_langs(title, [a for a, _ in title_aliases(work)], author_tokens(work.authors))
    if explicit:
        return explicit
    if other_language(title, [a for a, _ in title_aliases(work)], author_tokens(work.authors)):
        return set()
    if alias_lang:
        return {alias_lang}
    if indexer_id in INDEXER_LANGS:
        return {INDEXER_LANGS[indexer_id]}
    by_category = {CATEGORY_LANGS[c] for c in categories if c in CATEGORY_LANGS}
    return by_category or {DEFAULT_LANG}


def series_numbers(title, folded) -> set:
    """Numbers in a series the name gives ('T02', 'Tome 2', 'Book 3', '(Les Veilleurs 2)'); years are not numbers."""
    found = {int(m.group(1)) for m in NUMBER_RE.finditer(folded)}
    found |= {int(m.group(2)) for m in TRAILING_NUMBER_RE.finditer(title)}
    return found | parse_volumes(title)[0]


def _number(position):
    try:
        value = float(position)
    except (TypeError, ValueError):
        return None
    return int(value) if value.is_integer() else None


def said(rest) -> str:
    """A masked name ready for its numbers: folded, 'Book Two' as 'book 2', without '1 of 3' or '(v5.0)', and
    'Trilogy #2' without its 'trilogy'."""
    flat = _flat(re.sub("[\u2013\u2014]", "-", FILE_VERSION_RE.sub(" ", rest)))[0]
    flat = NUMERAL_RE.sub(lambda m: m["mark"] + NUMERALS[m["a"]] + (m["sep"] + NUMERALS[m["b"]] if m["b"] else ""), flat)
    flat = OF_COUNT_RE.sub(r"\1", flat)
    for rx in ONE_OF_RES:
        flat = rx.sub(lambda m: m.groupdict().get("keep") or "", flat)
    return flat


def _own_number(position):
    try:
        return float(position)
    except (TypeError, ValueError):
        return None


def _plain(text) -> list:
    """Words of a piece of a masked name that nothing explains: not a mark, a format, a qualifier, a number."""
    return [w for w in words_of(text) if w not in STOP and _glued(w, MASKS)]


def only_a_mark(rest) -> bool:
    """For a title that any release may carry as a mark ('1987', 'Us'): it is one here, beside another title."""
    rest = re.sub(r"-[A-Za-z0-9]+$", "", re.sub(r"\.(?:epub|pdf|mobi|azw3?)$", "", rest.strip(), flags=re.I))
    open_part = re.sub(r"[\[(][^\])]*[\])]", " ", rest)
    before, found, after = open_part.partition(TITLE_MARK)
    return bool(_plain(before) or (found and not after.lstrip().startswith(":") and _plain(after)))


def another_book(alias, work: Work, rest, flat, words) -> tuple[str | None, bool]:
    """(refusal, doubt) of a masked name that says one of the work's titles. The series' name and the part of a title
    before its colon do not name this book when something else beside them names another."""
    known = prepared(work)
    full = [tuple(bare(words_of(t))) for t, _ in work.titles]
    full += [tuple(bare(words_of(re.sub(r"\s*\(.*", "", t or "")))) for t, _ in work.titles]
    tails = [set(f[len(alias):]) - STOP - QUALIFIERS for f in full if f[:len(alias)] == alias and len(f) > len(alias)]
    loose = alias not in full  # 'Shadow Creed' of 'Shadow Creed: Renaissance'
    if loose and any(tail & words for tail in tails):
        return None, False
    is_series = loose or names_series(alias, work)
    own = _own_number(work.position)
    beside = numbers_beside(flat, TITLE_MARK)
    hits = [o for o in known["others"] if set(o) <= words and match_title(
        rest, Work([(" ".join(o), None)], []), author_tokens(work.authors) | MASKS)[0]]
    for n, _, marker, opened in beside:
        if n != (own or 1) and (own or is_series or opened or hits or not marker):
            return "other_title", False
        if n != (own or 1):  # 'Seven Doors, Book 2': its number, or another book's, in a series the catalogue does not know
            return None, True
    if hits and is_series:
        return "other_title", False
    if any(len(o) > 1 and not re.search(re.escape(o[-1]) + NEAR, flat) for o in hits):
        return None, True  # two books named, and nothing says which one is the series
    if loose:
        near = re.search(TITLE_MARK + r"\s*(?:[:,(\[]|-\s)\s*([^:,()\[\]]*?)(?:\s-\s|[:,()\[\]]|$)", flat)
        twins = any(o[:len(alias)] == alias for o in known["others"])
        return None, twins or bool(near and _plain(near[1]))
    return None, False


def analyse(raw, work: Work, categories=BOOK_CATEGORIES, lang=None, medium=EBOOK) -> BookRelease:
    """One indexer release against one work. `lang` None keeps every language (the page filters per shelf)."""
    usenet = raw.get("protocol") == "usenet"
    r = BookRelease(
        title=raw["title"], seeders=int(raw.get("seeders") or 0), size=int(raw.get("size") or 0),
        info_hash=usenet_hash(raw) if usenet else (raw.get("infoHash") or "").lower() or None,
        indexer_id=raw.get("indexerId"), protocol="usenet" if usenet else "torrent",
        categories={c["id"] if isinstance(c, dict) else c for c in raw.get("categories", [])}, raw=raw,
        volumes={1}, medium=medium)
    title = clean(r.title)
    rest = mask(title, work)  # the marks are read here: no word of the title or the author is one
    words = set(tokens(rest)) - MASKS
    folded = " ".join(tokens(rest))
    spoken = " ".join(words_of(rest))
    author_toks = author_tokens(work.authors)
    r.langs = langs_of(title, None, r.indexer_id, r.categories, work, rest)  # refusals count per shelf too
    if categories and not (r.categories & categories):
        r.reject = "wrong_category"
        return r
    ebook = {EBOOK_FORMATS[t] for t in words if t in EBOOK_FORMATS}
    audio = {AUDIO_FORMATS[t] for t in words if t in AUDIO_FORMATS}
    said_audio = bool(audio or words & AUDIO_WORDS or any(p in folded for p in AUDIO_PHRASES) or DISC_RE.search(folded))
    r.medium = AUDIO if said_audio and not (medium == EBOOK and ebook and not audio) else EBOOK if ebook else medium
    r.formats = audio if medium == AUDIO else ebook
    order = AUDIO_ORDER if medium == AUDIO else EBOOK_ORDER
    r.fmt = next((f for f in order if f in r.formats), None)
    r.retail = bool(words & RETAIL_WORDS)
    r.official = r.retail
    if medium == AUDIO:
        whole = bool(UNABRIDGED_RE.search(folded))
        r.abridged = False if whole else True if ABRIDGED_RE.search(folded) else None
        kbps = BITRATE_RE.search(folded)
        r.bitrate = int(kbps.group(1)) if kbps else None
        r.discs = len({int(n) for n in re.findall(r"\b(?:cds?|dis[ckq]u?e?)\s*(\d{1,2})\b", folded)}) or (
            int(m.group(1)) if (m := re.search(r"\b(\d{1,2})\s*cds?\b", folded)) else None)
    alias, alias_lang, reason = match_title(title, work, author_toks)
    if alias is None:
        r.reject = reason
        return r
    r.alias_lang = alias_lang
    r.langs = langs_of(title, alias_lang, r.indexer_id, r.categories, work, rest)
    toks = words_of(title)
    for other in work.others:  # a longer title of the same author that holds this one ('Dune Messiah')
        other_toks = tuple(t for t in words_of(other) if t not in {"l", "le", "la", "les", "the", "a", "an"})
        if len(other_toks) > len(alias) and set(alias) <= set(other_toks) and _find(toks, other_toks):
            r.reject = "other_title"
            return r
    if len(alias) == 1 and (re.fullmatch(r"1\d{3}|20\d\d", alias[0]) or alias[0] in TAG_TITLES) and only_a_mark(rest):
        r.reject = "other_title"  # 'The Long Fall (1987)' is not the book '1987'
        return r
    own_words, last_names = set(tokens(title)), surnames(work.authors)
    known = set(alias) | STOP | set(prepared(work)["series"]) | {w for a in title_aliases(work) for w in a[0]}
    strangers = [n for n in named_authors(title) if not set(words_of(n)) <= known and not (
        set(tokens(n)) & author_toks and all(len(w) < 3 or w in author_toks for w in tokens(n)))]
    if author_toks and strangers and not own_words & last_names:
        r.reject = "wrong_author"  # 'Claire Dupont' is not Claire Vautrin
        return r
    if is_short(alias) and author_toks and not own_words & last_names:
        r.reject = "wrong_author"  # a short title alone could be any book of that name
        return r
    if not author_toks:  # an author in another alphabet, or none: nothing says whose book it is
        r.doubt = not any(a.casefold() in title.casefold() for a in work.authors if a) and (
            bool(work.authors) or is_short(alias))
    comic = bool(words & COMIC_WORDS or any(p in folded for p in COMIC_PHRASES))
    if comic or (medium == EBOOK and r.medium == AUDIO) or (medium == AUDIO and not said_audio and ebook) \
            or (medium == AUDIO and DRAMA_RE.search(folded)):
        r.reject = "wrong_medium"
        return r
    if medium == AUDIO and r.abridged:
        r.reject = "abridged"
        return r
    if words & STUDY_WORDS or any(p in spoken for p in STUDY_PHRASES):
        r.reject = "other_title"  # a summary or a study guide of the book is another book
        return r
    flat = said(rest)
    counted = " ".join(tokens(flat))
    numbers = series_numbers(flat, counted)
    ranged = RANGE_RE.search(counted)
    is_series = names_series(alias, work)
    sets = set(tokens(flat)) & COLLECTION_WORDS
    if re.search(r"\b(?:texte integral|(?:version|lecture|edition) integrale)\b", folded) or (
            medium == AUDIO and (not is_series or UNABRIDGED_RE.search(folded))):
        sets -= {"integral", "integrale"}  # 'texte integral': the whole text of one book
    r.collection = bool(sets or any(p in folded for p in COLLECTION_PHRASES) or COUNT_RE.search(folded)
                        or (ranged and ranged.group(1) != ranged.group(2)) or len(numbers) > 1
                        or any(to for mark in (TITLE_MARK, SERIES_MARK) for _, to, *_ in numbers_beside(flat, mark))
                        or re.search(rf"{TITLE_MARK}\W{{1,3}}(?:series|saga|serie)\b(?!\W{{1,3}}\d)", flat))
    own = _number(work.position)
    if own and len(numbers) == 1 and next(iter(numbers)) != own and not r.collection:
        r.reject = "other_title"  # another book of the series ('Tome 3' for book 2)
        return r
    if not r.collection:
        r.reject, doubt = another_book(alias, work, rest, flat, set(words_of(rest)))
        r.doubt = r.doubt or doubt or bool(PIECE_RE.search(folded))
        if r.reject:
            return r
    if lang is not None and lang not in r.langs:
        r.reject = "wrong_language"
        return r
    if words & SAMPLE_WORDS or (0 < r.size < MIN_BYTES):
        r.reject = "sample"
        return r
    return r


def best_format(names, formats) -> str | None:
    """The file to keep among the formats of one book ('x.epub', 'x.mobi'): the first of `formats` present."""
    found = {n: (n.rsplit(".", 1)[-1].lower() if "." in n else "") for n in names}
    for fmt in formats:
        hit = next((n for n, ext in found.items() if EBOOK_FORMATS.get(ext) == fmt or AUDIO_FORMATS.get(ext) == fmt),
                   None)
        if hit:
            return hit
    return None
