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
grabs leave it (monitor.acceptable) and the interactive search offers it.

The release language comes first from explicit tags (none of Lire's when the tag is another language, 'SWEDiSH'),
then from the title it matched (an edition title belongs to one language), then from parse's usual order (indexer,
category, RELEASE_LANG)."""
import re
from dataclasses import dataclass

from parse import BOOK_CATEGORIES, CATEGORY_LANGS, DEFAULT_LANG, INDEXER_LANGS, LANG_TAGS, LANG_WORDS, Release, \
    fold, marked_langs, other_language, parse_volumes, spelled, tokens, usenet_hash

EBOOK_FORMATS = {"epub": "epub", "kepub": "epub", "azw3": "azw3", "azw": "azw3", "kf8": "azw3", "mobi": "mobi",
                 "pdf": "pdf"}
AUDIO_FORMATS = {"m4b": "m4b", "mp3": "mp3", "flac": "flac", "opus": "opus"}
EBOOK_ORDER = ("epub", "azw3", "mobi", "pdf")  # without a profile: the best format of a multi-format release
AUDIO_ORDER = ("m4b", "mp3", "flac", "opus")
EBOOK, AUDIO = "ebook", "audio"

STOP = {"l", "le", "la", "les", "the", "a", "an", "un", "une", "de", "du", "des", "d", "of", "and", "et", "en", "to",
        "in", "au", "aux", "on", "s"}
AUDIO_WORDS = {"audiobook", "audiobooks", "audiolivre", "audiolivres", "narrated", "narrator", "unabridged",
               "abridged", "hoerbuch", "audiolibro", "kbps"}
AUDIO_PHRASES = ("livre audio", "livres audio", "lu par", "read by", "audio book", "audio cd")
# A release cut on several discs ('2CD', 'CD1', 'Disc 1', 'Disque 2'): an audiobook, whatever else it says.
DISC_RE = re.compile(r"\b(?:\d{1,2}\s*cds?|cds?\s*\d{1,2}|dis[ckq]u?e?\s*\d{1,2})\b")
BITRATE_RE = re.compile(r"\b(\d{2,3})\s*(?:kbps|kbits?|kbs|kb s|k)\b")  # '64kbps', '125 kb/s', 'MP3 64k'
COMIC_WORDS = {"cbz", "cbr", "cb7", "bd", "comic", "comics", "manga", "mangas", "webtoon"}
COMIC_PHRASES = ("graphic novel", "roman graphique", "bande dessinee")
COLLECTION_WORDS = {"collection", "integrale", "integral", "coffret", "boxset", "omnibus", "trilogie", "trilogy",
                    "tetralogie", "pentalogie", "anthology", "anthologie", "collected", "compilation", "pack"}
COLLECTION_PHRASES = ("box set", "boxed set", "oeuvres completes", "complete works", "complete series",
                      "complete collection", "the complete")
COUNT_RE = re.compile(r"\b\d{1,3}\s+(?:romans|livres|books|novels|tomes|volumes)\b"
                      r"|(?<!\bbook )(?<!\btome )(?<!\blivre )(?<!\bvol )(?<!\bvolume )"  # 'Book 2 eBooks' is one book
                      r"\b\d{1,3}\s+(?:ebooks|book\s+(?:series|saga|set|bundle))\b")
RANGE_RE = re.compile(r"\b(?:tomes?|t|books?|vol(?:ume)?s?|livres?)\s*0*(\d{1,3})\s*(?:a|au|-|to|>|~|et|&)\s*"
                      r"(?:tomes?|t|books?|vol(?:ume)?s?|livres?)?\s*0*(\d{1,3})\b")
SAMPLE_WORDS = {"sample", "extrait", "extraits", "preview", "excerpt", "teaser", "apercu"}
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
HARD_SEP = re.compile(r"\s[-|/]\s|[\[\](){}:,;]|\s\u2013\s|\sby\s|\spar\s|\sde\s(?=[A-Z])")
NAME_RE = re.compile(r"^(?:[A-Z][\w'À-ſ]*\.?|[A-Z]\.(?:[A-Z]\.)*)(?:[\s-]+(?:[A-Z][\w'À-ſ]*\.?|"
                     r"[A-Z]\.(?:[A-Z]\.)*|de|du|le|la|van|von|der|d'|da)){0,4},?(?:\s+(?:[A-Z][\w'À-ſ]*\.?|"
                     r"[A-Z]\.(?:[A-Z]\.)*))*$")
MIN_BYTES = 20 * 1024  # smaller than any real book: an extract or a cover
STUDY_WORDS = {"summary", "workbook", "analysis", "cliffsnotes", "sparknotes", "quiz", "commentaire"}
STUDY_PHRASES = ("study guide", "fiche de lecture", "fiches de lecture", "reading guide", "book summary")
BY_WORDS = {"by", "par"}  # 'Title by Author': the word after the title is the author's introduction
# Words that qualify a release rather than name another book: they may stand right after the title.
QUALIFIERS = NOISE | BY_WORDS | SAMPLE_WORDS | AUDIO_WORDS | COMIC_WORDS | COLLECTION_WORDS | STUDY_WORDS | {
    "inclus", "included", "grp", "box", "set", "boxed", "lu", "read", "audio", "graphic", "graphique", "abridged",
    "cd", "cds", "disc", "disk", "disque", "kb", "kbs", "kbit", "mp3", "m4b", "flac", "opus", "audible"}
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


@dataclass
class Work:
    """What a release is matched against: titles as (text, language or None for the original one), authors."""
    titles: list
    authors: list
    position: str | None = None  # number in its series, when it has one ('2', '1.5')
    others: tuple = ()  # titles of the author's other books: a release naming one of them is not this work


def significant(toks) -> list:
    return [t for t in toks if t not in STOP]


def norm(toks) -> list:
    """Tokens with a lone 's' joined to the word before: "Keeper's" and "Keepers" read alike."""
    out = []
    for t in toks:
        if t == "s" and out:
            out[-1] += "s"
        else:
            out.append(t)
    return out


def is_short(alias) -> bool:
    """A title too common to trust alone ('Sel', 'Glass', 'Tide Code'): it needs the author's surname."""
    words = significant(alias)
    return len(words) < 2 or sum(len(w) for w in words) < 10


def title_aliases(work: Work) -> list:
    """[(tokens, language)] to look for, longest first; a title before its colon too ('Dune: Messiah' and 'Dune')."""
    out, seen = [], set()
    for text, lang in work.titles:
        for part in dict.fromkeys([text or "", (text or "").split(":")[0], re.split(r"\s+[-\u2013(]\s*", text or "")[0]]):
            toks = norm(tokens(part))
            while toks and toks[0] in {"l", "le", "la", "les", "the", "a", "an"} and len(toks) > 1:
                toks = toks[1:]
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
        if toks:
            out.add(toks[0] if "," in name else toks[-1])
    return out


def _find(seq, sub):
    n = len(sub)
    return [i for i in range(len(seq) - n + 1) if tuple(seq[i:i + n]) == sub]


def _word_at(folded, word, start=0, last_before=None) -> int:
    """Position of `word` as a whole word in the folded name: the first from `start`, or the last before a point."""
    hits = [m.start() for m in re.finditer(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", folded)]
    if last_before is not None:
        hits = [h for h in hits if h < last_before]
        return hits[-1] if hits else -1
    return next((h for h in hits if h >= start), -1)


def _separated(text, left, right) -> bool:
    """True when a hard separator (' - ', a bracket, a colon, 'by') stands between two words of the raw name.
    A word not found as such (a joined "Keeper's") counts as separated: the title match decides alone."""
    folded = "".join(fold(c) or " " for c in text)  # one character for one: positions stay those of `text`
    start = 0
    while (a := _word_at(folded, left, start)) >= 0:
        b = _word_at(folded, right, a + len(left))
        if b < 0:
            return True
        between = text[a + len(left):b]
        if not re.search(r"[^\W_]{2,}", fold(between)):  # the two words are neighbours here
            return bool(HARD_SEP.search(" " + between + " "))
        start = a + 1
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


def match_title(text, work: Work, author_toks=None):
    """(alias, language, reason): the title a release names, or (None, None, reason) when it names none.
    A word stuck to the title, even past 'de' or 'of' ('Sel de mer', 'Ashes of Empire', 'Retour a la Maison'),
    makes it another book unless a separator stands between them."""
    author_toks = author_tokens(work.authors) if author_toks is None else author_toks
    toks = norm(tokens(text))
    for alias, lang in title_aliases(work):
        alias = spelled(alias, toks)  # "&" or "and"
        for i in _find(toks, alias):
            before, after = toks[:i], toks[i + len(alias):]
            word, skipped = _neighbour(reversed(before))
            if word is not None and _glued(word, author_toks) and not _separated(text, word, [*skipped[::-1], *alias][0]):
                continue
            word, skipped = _neighbour(after)
            if word is not None and _glued(word, author_toks) and not _separated(text, alias[-1], [*skipped, word][0]):
                continue
            return alias, lang, None
    return None, None, "other_title"


def named_authors(text) -> list:
    """Segments of a release name that read like a person's name ('Frank Herbert', 'Tolkien, J.R.R.')."""
    parts = re.split(r"\s+[-|]\s+|\s+\u2013\s+|[\[\]()]", text)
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


def langs_of(title, toks, alias_lang, indexer_id, categories, titles, authors) -> set:
    explicit = {lang for lang, words in LANG_WORDS.items() if set(toks) & words}
    explicit |= {lang for lang, rx in LANG_TAGS.items() if rx.search(title)} | marked_langs(title, titles, authors)
    if explicit:
        return explicit
    if other_language(title, titles, authors):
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


def analyse(raw, work: Work, categories=BOOK_CATEGORIES, lang=None, medium=EBOOK) -> BookRelease:
    """One indexer release against one work. `lang` None keeps every language (the page filters per shelf)."""
    usenet = raw.get("protocol") == "usenet"
    r = BookRelease(
        title=raw["title"], seeders=int(raw.get("seeders") or 0), size=int(raw.get("size") or 0),
        info_hash=usenet_hash(raw) if usenet else (raw.get("infoHash") or "").lower() or None,
        indexer_id=raw.get("indexerId"), protocol="usenet" if usenet else "torrent",
        categories={c["id"] if isinstance(c, dict) else c for c in raw.get("categories", [])}, raw=raw,
        volumes={1}, medium=medium)
    title = r.title
    toks = tokens(title)
    words = set(toks)
    folded = " ".join(toks)
    titles, author_toks = [a for a, _ in title_aliases(work)], author_tokens(work.authors)
    r.langs = langs_of(title, toks, None, r.indexer_id, r.categories, titles, author_toks)  # refusals count per shelf too
    if categories and not (r.categories & categories):
        r.reject = "wrong_category"
        return r
    ebook = {EBOOK_FORMATS[t] for t in toks if t in EBOOK_FORMATS}
    audio = {AUDIO_FORMATS[t] for t in toks if t in AUDIO_FORMATS}
    said_audio = bool(audio or words & AUDIO_WORDS or any(p in folded for p in AUDIO_PHRASES) or DISC_RE.search(folded))
    r.medium = AUDIO if said_audio and not (medium == EBOOK and ebook and not audio) else EBOOK if ebook else medium
    r.formats = audio if medium == AUDIO else ebook
    order = AUDIO_ORDER if medium == AUDIO else EBOOK_ORDER
    r.fmt = next((f for f in order if f in r.formats), None)
    r.retail = bool(words & RETAIL_WORDS)
    r.official = r.retail
    if medium == AUDIO:
        r.abridged = True if re.search(r"\b(?:abridged|abrege)\b", folded) and "unabridged" not in words else (
            False if words & {"unabridged", "integral"} or "version integrale" in folded else None)
        kbps = BITRATE_RE.search(folded)
        r.bitrate = int(kbps.group(1)) if kbps else None
        r.discs = len({int(n) for n in re.findall(r"\b(?:cds?|dis[ckq]u?e?)\s*(\d{1,2})\b", folded)}) or (
            int(m.group(1)) if (m := re.search(r"\b(\d{1,2})\s*cds?\b", folded)) else None)
    alias, alias_lang, reason = match_title(title, work, author_toks)
    if alias is None:
        r.reject = reason
        return r
    r.alias_lang = alias_lang
    r.langs = langs_of(title, toks, alias_lang, r.indexer_id, r.categories, titles, author_toks)
    for other in work.others:  # a longer title of the same author that holds this one ('Dune Messiah')
        other_toks = tuple(t for t in tokens(other) if t not in {"l", "le", "la", "les", "the", "a", "an"})
        if len(other_toks) > len(alias) and set(alias) <= set(other_toks) and _find(toks, other_toks):
            r.reject = "other_title"
            return r
    named = named_authors(title)
    alias_words = set(alias)
    known = alias_words | STOP | {w for a in title_aliases(work) for w in a[0]}
    strangers = [n for n in named if not (set(norm(tokens(n))) & author_toks) and not set(norm(tokens(n))) <= known]
    if author_toks and strangers and not words & author_toks:
        r.reject = "wrong_author"
        return r
    if is_short(alias) and author_toks and not words & surnames(work.authors):
        r.reject = "wrong_author"  # a short title alone could be any book of that name
        return r
    comic = bool(words & COMIC_WORDS - alias_words or any(p in folded for p in COMIC_PHRASES))
    if comic or (medium == EBOOK and r.medium == AUDIO) or (medium == AUDIO and not said_audio and ebook):
        r.reject = "wrong_medium"
        return r
    if medium == AUDIO and r.abridged:
        r.reject = "abridged"
        return r
    if (words & STUDY_WORDS) - alias_words or any(p in folded for p in STUDY_PHRASES):
        r.reject = "other_title"  # a summary or a study guide of the book is another book
        return r
    numbers = series_numbers(title, folded)
    ranged = RANGE_RE.search(folded)
    r.collection = bool((words & COLLECTION_WORDS) - alias_words
                        or any(p in folded for p in COLLECTION_PHRASES) or COUNT_RE.search(folded)
                        or (ranged and ranged.group(1) != ranged.group(2)) or len(numbers) > 1)
    own = _number(work.position)
    if own and len(numbers) == 1 and next(iter(numbers)) != own and not r.collection:
        r.reject = "other_title"  # another book of the series ('Tome 3' for book 2)
        return r
    r.langs = langs_of(title, toks, alias_lang, r.indexer_id, r.categories, titles, author_toks)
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
