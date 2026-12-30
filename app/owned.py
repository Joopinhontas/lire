"""Books found under another name than the one Lire gives them: another program filled the shelf.

A wanted book is looked for in its own folder ('<Author>/<Title>') first. This module looks at the rest of the shelf:

    Claire Vautrin/La Maison des Brumes (2025)/any.epub        a year, or Calibre's number ('Title (12)')
    Vautrin, Claire/la maison des brumes/any.epub              the author reversed, another case, accents in two parts
    Claire Vautrin/Les Veilleurs/La Maison des Brumes/x.epub   a series folder without numbers
    Claire Vautrin/La Maison des Brumes.epub                   a single file
    Claire Vautrin - La Maison des Brumes.epub                 at the root of the shelf

Only a sure match counts: the whole title and nothing it does not explain (another word, a number that is not the
book's in its series, another language), and the author, somewhere in the path. A file two books could claim belongs to
neither, a file of another book's folder stays that book's (book_packs.py looks into packs), and a file a client is
still fetching is not there yet. In doubt the book stays wanted.

The shelf is walked once for all its books (shelf_index), in a thread, and read again only when that costs little.
Nothing is written on the disk: the row alone remembers the file and, when a whole folder is the book's, the folder."""
import asyncio
import logging
import re
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import httpx

import book_packs
import book_tidy
import disk
import monitor
import parse_book as pb
import tidy
from parse import ARTICLES, LANG_WORDS, fold, tokens

log = logging.getLogger("lire")
KIND, AUDIO = "book", "audiobook"
AGE = 100  # an index serves this many times longer than it took to read: one percent of the time at most
AGE_MAX = 3600
BRACKETS = re.compile(r"[(\[{]([^()\[\]{}]*)[)\]}]")
SERIES_TAG = re.compile(r"^(.*[^\W\d_].*?)[\s,]*#\s*(\d{1,3})(?:\.\d+)?$")  # 'Les Veilleurs #2', 'Les Veilleurs, #2'
LEADING = re.compile(r"^\s*\d{1,3}(?:\.\d+)?\s*[-._)]+\s")  # '02 - Title': an order on the shelf
DATED = re.compile(r"\b\d{4}\s*[-.]\s")  # '2019 - Title'
NUMBER_WORDS = {"book", "tome", "t", "vol", "volume", "livre", "band", "libro", "volumen", "deel"}
# '2', '1-3', '1 a 3'
TO_NUMBER = r"0*(\d{1,3})(?!\w)(?:\s*(?:-|&|a|\u00e0|to)\s*(?:tome|vol\.?|t)?\s*0*(\d{1,3})(?!\w))?"
VOLUME = re.compile(rf"(?<![\w'\u2019])(?:{'|'.join(sorted(NUMBER_WORDS - {'t'}, key=len, reverse=True))})[\s.-]*"
                    rf"{TO_NUMBER}", re.I)
VOLUME_MARK = re.compile(rf"(?:(?<![\w'\u2019])t[\s.]?|#\s?){TO_NUMBER}", re.I)  # 'T02', '#2': a track, for an audio file
VOLUME_ORDER = re.compile(r"(?:^|\s[-\u2013]\s*)0*(\d{1,3})(?:\.\d+)?\s*[-.)\u2013]+\s")  # '02 - Title', 'Series - 02 - Title'
BY = {"by", "par", "de", "von", "di", "por"}
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "phd", "md"}
# What may stand after a title, or in brackets, without making it another title. Narrower than parse_book.NOISE, which
# reads release names: 'New Moon', 'The Book of Salt' or 'Salt (Complete)' are not 'Moon' or 'Salt'.
NOTES = {"ebook", "ebooks", "epub", "kepub", "pdf", "mobi", "azw", "azw3", "kf8", "retail", "edition", "ed", "roman",
         "novel", "poche", "pocket", "broche", "illustrated", "illustre", "annotated", "annote", "revised", "unabridged",
         "integral", "audiobook", "audiolivre", "m4b", "mp3", "flac", "opus", "repack", "proper"}.union(*LANG_WORDS.values())
WARNINGS = book_packs.PART_WORDS | pb.SIDE_WORDS | pb.COLLECTION_WORDS | pb.STUDY_WORDS | {"abridged", "abrege"}


# ---------- Reading a name ----------

def flat(text) -> str:
    """A name without case, spaces, punctuation or a choice of accent form; the only reading of a Japanese title."""
    return "".join(c for c in unicodedata.normalize("NFKC", text or "").casefold() if c.isalnum())


def foreign(text) -> bool:
    """True when the tokens lose a part of the name (Japanese, Greek, Cyrillic...): they must not decide alone."""
    return not (text or "").isascii() and any(c.isalnum() and not fold(c) and not unicodedata.name(c, "").startswith("LATIN")
                                              for c in unicodedata.normalize("NFC", text or ""))


def bare(words) -> tuple:
    """Tokens of a title without its first article."""
    words = pb.norm(words)
    while len(words) > 1 and words[0] in ARTICLES | {"an"}:
        words = words[1:]
    return tuple(words)


@dataclass
class Wanted:
    """What the names on the disk are compared with, for one book."""
    titles: list  # token tuples
    names: set  # flat titles, for the scripts tokens cannot read
    authors: list
    series: tuple
    position: int | None
    year: str
    lang: str
    work: pb.Work
    series_name: str = ""
    folder: tuple = ()  # its own folder, whatever the case and the form of the accents
    words: set = field(default_factory=set)  # every word of its titles

    @property
    def like_series(self) -> bool:
        """A book named like its series: a number next to the title may then be another book's."""
        return self.series in self.titles


def wanted(s, card) -> Wanted:
    card = card or {}
    texts = list(dict.fromkeys(t for t in (card.get("title"), (card.get("editions") or {}).get(s["lang"]), s["title"]) if t))
    titles, names = [], set()
    for text in texts:
        names.add(flat(text))
        if foreign(text):
            continue
        titles.append(bare(pb.words_of(text)))
        for part in (text.split(":")[0], re.split(r"\s+[-(]\s*", text)[0]):  # 'Glass: A Novel' is 'Glass'
            left = set(tokens(text)) - set(tokens(part)) - pb.STOP
            if left and left <= NOTES:
                titles.append(bare(pb.words_of(part)))
    series = (card.get("series") or {}).get("name") or ""
    titles = [t for t in dict.fromkeys(titles) if t]
    return Wanted(titles=titles, names=names - {""}, authors=[a for a in card.get("authors") or [] if a],
                  series=bare(pb.words_of(series)), position=pb._number(card.get("position")), year=str(card.get("year") or ""),
                  lang=s["lang"], work=pb.Work(titles=[(t, None) for t in texts], authors=card.get("authors") or [],
                                               position=card.get("position")),
                  series_name=series, folder=tuple(flat_part(p) for p in (s["folder"] or "").split("/") if p),
                  words={w for t in titles for w in t})


def flat_part(name) -> str:
    """One folder name whatever the case and the accent form ('É' in one character or two)."""
    return unicodedata.normalize("NFC", name).casefold()


def by_author(text, authors, loose=False) -> bool:
    """The name is one of the authors': 'Claire Vautrin', 'Vautrin, Claire', 'C. Vautrin', 'Vautrin'. `loose`: others may
    be named with them ('Claire Vautrin & Paul Ravel')."""
    words = tokens(text)
    for name in authors:
        if foreign(name) or foreign(text):
            if flat(text) == flat(name):
                return True
            continue
        name = " ".join(w for w in re.split(r"\s+", name) if not set(tokens(w)) & SUFFIXES).strip(" ,")
        surname = next(iter(pb.surnames([name])), None)
        if not surname or surname not in words:
            continue
        first = [t for t in tokens(name) if t != surname]
        said = [t for t in words if t != surname and t not in SUFFIXES]
        known = {t for t in first if len(t) > 1} & set(said)
        strangers = [t for t in said if len(t) > 1 and t not in first]
        letters = "".join(t[0] for t in first)
        if not said or not first and not strangers:
            return True
        if known and (not strangers or loose and not set(strangers) & WARNINGS):
            return True
        if not known and first and said[0][0] == letters[0]:
            spelled = all(len(t) == 1 for t in first)  # only one side writes the first name in full
            if (not strangers or strangers == ["".join(said)] and letters.startswith(strangers[0])
                    or spelled and len(strangers) == 1):
                return True
    return False


def language_ok(words, lang) -> bool:
    said = {lg for lg, marks in LANG_WORDS.items() if marks & set(words)}
    return not said or lang in said


def without(words, part) -> list:
    """Words without a run of them (the series' name), article included."""
    for i in pb._find(words, part) if part else ():
        start = i - 1 if i and words[i - 1] in ARTICLES else i
        return [*words[:start], *words[i + len(part):]]
    return list(words)


def numbered(words) -> tuple[list, set, set]:
    """(other words, short numbers, years) of the words beside a title; 'tome 2' and 'book 2' are numbers."""
    left, short, years = [], set(), set()
    for i, w in enumerate(words):
        if re.fullmatch(r"[tv]?\d+", w):  # 'T02' too
            (short if len(w) < 4 else years).add(int(w.lstrip("tv")))
        elif not (w in NUMBER_WORDS and i + 1 < len(words) and words[i + 1].isdigit()):
            left.append(w)
    return left, short, years


def note(text, w: Wanted, stray) -> bool | None:
    """What brackets say: None for something the title does not explain, True when they name the author. `stray`: a lone
    number is Calibre's, not the book's."""
    words = pb.words_of(text)
    if foreign(text):
        return None
    if by_author(text, w.authors):
        return True
    if tag := SERIES_TAG.match(text.strip()):
        fits = not w.like_series or int(tag.group(2)) == w.position
        return False if fits and not set(tokens(tag.group(1))) & WARNINGS else None
    left, short, years = numbered(without(words, w.series))
    if len(words) == 1 and short and stray:
        return False
    if short - {w.position} or any(not 1000 < y < 2100 for y in years) or set(left) - NOTES or not language_ok(left, w.lang):
        return None
    return False


def says(text, w: Wanted, stray=False) -> bool | None:
    """None when a name is not this book's title, or says more than it: another book, perhaps. Otherwise whether it
    names the author too."""
    text = unicodedata.normalize("NFC", text).replace("_", " ")
    text = text if " " in text.strip() else text.replace(".", " ")
    inside = [note(g, w, stray) for g in BRACKETS.findall(text)]
    body = BRACKETS.sub(" ", text) if None not in inside else text
    for author in ("", *w.authors):
        if flat(body) in {part for name in w.names for part in (flat(author) + name, name + flat(author))}:
            return bool(author) or any(inside)
    if foreign(text):
        return None
    hit = plain(text, w)
    if hit is None and inside and None not in inside:
        hit = plain(body, w)
        hit = hit if hit is None else hit or any(inside)
    return hit


def plain(text, w: Wanted) -> bool | None:
    """says(), for a name read as one run of words."""
    words = pb.words_of(text)
    for title in w.titles:
        for i in pb._find(words, title):
            before, after = words[:i], words[i + len(title):]
            edge = title[0]
            while before and before[-1] in ARTICLES | {"an"}:
                edge = before.pop()
            left, short, years = numbered(without(before, w.series))
            wrong = short - {w.position}
            if wrong and (w.like_series or len(wrong) > 1 or not LEADING.match(text)):
                continue
            if any(str(y) != w.year and not (1000 < y < 2100 and DATED.search(text)) for y in years):
                continue
            if left and not signed(text, left, edge, w, before=True):
                continue
            rest, short, late = numbered(without(after, w.series))
            if short - {w.position} or any(str(y) != w.year for y in late):
                continue
            name = [x for x in rest if x not in NOTES]
            if len(name) < len(rest):
                name = [x for x in name if x not in {"a", "un", "une"}]  # 'Glass, a novel'
            if not language_ok(rest, w.lang):
                continue
            while name and name[0] in BY and len(name) > 1:
                name = name[1:]
            if name and not signed(text, name, title[-1], w, before=False):
                continue
            return bool(left or name)
    return None


def signed(text, words, neighbour, w: Wanted, *, before) -> bool:
    """The words on one side of a title are the author's name: the whole name, or a part of it set apart
    ('Vautrin - Salt'; 'Vautrin Salt' may be a title)."""
    if not by_author(" ".join(words), w.authors):
        return False
    if len([x for x in words if len(x) > 1]) > 1:
        return True
    return pb._separated(text, words[-1], neighbour) if before else pb._separated(text, neighbour, words[0])


def fits(stem, w: Wanted) -> bool:
    """A name inside a folder that says the title may be cut, be a release's or say nothing ('Maison.Brumes', 'book'), as
    long as it says no other book."""
    words = pb.words_of(stem)
    if foreign(stem):
        return flat(stem) in w.names
    extra = set(words) - w.words
    if extra & WARNINGS or pb.series_numbers(stem, " ".join(words)) - {w.position}:
        return False
    if {int(x) for x in extra if x.isdigit() and len(x) < 4} - {w.position}:
        return False
    if not language_ok(extra, w.lang):
        return False
    known = pb.author_tokens(w.authors) | set(w.series) | pb.NOISE | pb.QUALIFIERS | pb.STOP
    return not {x for x in extra - known if len(x) > 1 and not x.isdigit()} or pb.match_title(stem, w.work)[0] is not None


def volumes_said(name, track=False) -> set:
    """The numbers a name gives in a form that is a volume's; `track`: the name of an audio file, whose bare numbers are
    tracks."""
    name, found = name.replace("_", " "), set()
    for m in [m for form in ((VOLUME,) if track else (VOLUME, VOLUME_MARK)) for m in form.finditer(name)]:
        first, last = int(m[1]), int(m[2] or m[1])
        found |= set(range(first, last + 1)) or {first, last}
    return found if track else found | {int(m[1]) for m in VOLUME_ORDER.finditer(name)}


def says_another(path, w: Wanted, kind=KIND) -> bool:
    """True when a file of the book's own folder (its path in it) is clearly another book: a folder named like the book
    may be its series'. It takes the number of another volume, and nothing that says this book; the title right before
    that number ('Les Veilleurs - Tome 2') is the series' name. Any other name is left to the book."""
    names = [d for d in PurePosixPath(path).parts[:-1] if not book_tidy.PART_DIR.match(d)]
    stem = PurePosixPath(path).stem
    said = volumes_said(stem, kind == AUDIO).union(*map(volumes_said, names))
    if kind != AUDIO:  # 'Les Veilleurs 02 - Title'
        said |= {int(n) for t in w.titles for n in re.findall(r"\b" + r"\W+".join(t) + r"\W+0*(\d{1,3})\s+-\s", fold(stem))}
    said -= {int(x) for x in w.words if x.isdigit()}
    own = {w.position} if w.position is not None else volumes_said(w.folder[-1] if w.folder else "")
    if not said or said & (own or {1}) or w.position is None and w.work.position not in (None, ""):
        return False
    telling = {x for x in w.words - pb.STOP - NUMBER_WORDS if not x.isdigit()} or w.words
    for name in (*names, stem):
        if any(n in flat(name) for n in w.names) and foreign(name):
            return False
        words = pb.words_of(name)
        for title in w.titles:
            for i in reversed(list(pb._find(words, title))):
                j = i + len(title)
                while j < len(words) and words[j] in NUMBER_WORDS:
                    j += 1
                if j < len(words) and re.fullmatch(r"t?\d+", words[j]) and int(words[j].lstrip("t")) in said:
                    del words[i:j]
        if telling & set(words):
            return False
    return True


# ---------- What a shelf holds ----------

@dataclass(slots=True)
class Unit:
    """A thing that may be a book: an ebook file, a folder of audio files, or a single audio file."""
    kind: str
    dirs: tuple
    file: str  # relative to the shelf; the first track of a folder of audio files
    single: bool  # its own name counts


@dataclass
class Hit:
    file: Path
    folder: str | None  # the whole folder is the book's: '<Author>/<Title (2025)>'
    unit: Unit | None = None


class Shelf:
    """The books of one shelf, read once: the files of each folder, and the words of each path."""

    def __init__(self, root):
        start = time.monotonic()
        self.root = Path(root)
        self.units: list[Unit] = []
        self.inside = {KIND: {}, AUDIO: {}}  # {folder: its files, those of its own folders included}
        self.by_word: dict[str, list[int]] = {}
        self.by_name: dict[str, list[int]] = {}
        said: dict[str, set] = {}
        tracks = set()
        for path in sorted(disk.walk(root)):
            kind = KIND if book_tidy.is_book(path) else AUDIO if book_tidy.is_audio(path) else None
            if not kind:
                continue
            dirs = tuple(path.split("/")[:-1])
            for n in range(1, len(dirs) + 1):
                self.inside[kind].setdefault("/".join(dirs[:n]), []).append(path)
            if kind == KIND or len(dirs) < 2 or path.lower().endswith(".m4b"):
                self.add(Unit(kind, dirs, path, True), said)
            if kind == AUDIO and dirs and dirs not in tracks:
                tracks.add(dirs)
                self.add(Unit(kind, dirs, path, False), said)
        self.took = time.monotonic() - start
        self.at = time.monotonic()

    def add(self, unit, said):
        n = len(self.units)
        self.units.append(unit)
        names = [*unit.dirs, *([PurePosixPath(unit.file).stem] if unit.single else [])]
        for name in names:
            if name not in said:
                said[name] = set(pb.words_of(name))
        for word in set().union(*(said[name] for name in names)):
            self.by_word.setdefault(word, []).append(n)
        for name in names:
            if foreign(name):
                for key in {flat(name), flat(BRACKETS.sub(" ", name))}:
                    self.by_name.setdefault(key, []).append(n)
        own = "/".join(flat_part(d) for d in unit.dirs)
        for n_dirs in (2, 3):
            if len(unit.dirs) >= n_dirs:
                self.by_name.setdefault("/".join(own.split("/")[:n_dirs]), []).append(n)

    def fresh(self) -> bool:
        return time.monotonic() - self.at < min(AGE_MAX, AGE * self.took)

    def near(self, w: Wanted, kind) -> list[Unit]:
        """The units whose path holds every word of one of the titles, or the title itself in another script."""
        found = set()
        for title in w.titles:
            lists = sorted((self.by_word.get(x, []) for x in set(title)), key=len)
            if lists and lists[0]:
                found |= set(lists[0]).intersection(*lists[1:])
        for name in (*w.names, *(flat(a) + n for a in w.authors for n in w.names), "/".join(w.folder)):
            found |= set(self.by_name.get(name, ()))
        return [self.units[n] for n in sorted(found) if self.units[n].kind == kind]

    def claim(self, unit: Unit, w: Wanted) -> Hit | None:
        """The book this unit is for one wanted book, None when it is not or not surely."""
        dirs, name = unit.dirs, PurePosixPath(unit.file).stem
        depth = len(w.folder)
        if depth and tuple(flat_part(d) for d in dirs[:depth]) == w.folder:  # its own folder, spelled another way
            return self.whole("/".join(dirs[:depth]), unit, w, sure=True)
        if any(by_warning(d, w) for d in dirs):
            return None
        signs = [by_author(d, w.authors, loose=True) for d in dirs]
        stem = says(name, w) if unit.single else None
        for n in range(len(dirs) - 1, -1, -1):
            if n == 0 and len(dirs) > 1 and by_author(dirs[0], w.authors):  # even when a book has the author's name
                break
            folder = "/".join(dirs[:n + 1])
            hit = says(dirs[n], w)
            if hit is None and (stem is not None or (self.root / folder / "metadata.opf").is_file()):
                hit = says(dirs[n], w, stray=True)
            if hit is None or not (hit or stem or any(signs[:n]) or any(signs[n + 1:])):
                continue
            return self.whole(folder, unit, w)
        if stem is not None and (stem or any(signs)):
            return Hit(self.root / unit.file, None, unit)
        return None

    def whole(self, folder, unit, w: Wanted, sure=False) -> Hit | None:
        """The file of the book in a folder that says its title: the best format of the only book there, or of the one
        that says the title among several."""
        files = self.inside[unit.kind].get(folder, [])
        if sure:
            files = [f for f in files if not says_another(f[len(folder) + 1:], w, unit.kind)]
        inner = [d for d in unit.dirs[folder.count("/") + 1:] if not book_tidy.PART_DIR.match(d)]
        if not sure and not all(says(d, w) is not None or fits(d, w) for d in inner):
            return None
        if unit.kind == AUDIO:
            files = [f for f in files if PurePosixPath(f).parent == PurePosixPath(unit.file).parent]
            best = pb.best_format([PurePosixPath(f).name for f in files], pb.AUDIO_ORDER)
        else:
            books: dict[str, list] = {}
            for f in files:
                if sure or not any(by_warning(d, w) for d in PurePosixPath(f).parts[:-1]):
                    books.setdefault(book_tidy.stem_of(f), []).append(f)
            named = [f for fs in books.values() if says(PurePosixPath(fs[0]).stem, w) is not None for f in fs]
            only = next(iter(books.values())) if len(books) == 1 else []
            if not sure and not named and not (only and fits(PurePosixPath(only[0]).stem, w)):
                return None
            files = named or only or files
            best = pb.best_format([PurePosixPath(f).name for f in files], pb.EBOOK_ORDER)
        found = next((f for f in files if PurePosixPath(f).name == best), None)
        return Hit(self.root / found, folder if "/" in folder else None, unit) if found else None


def by_warning(name, w: Wanted) -> bool:
    """A folder of samples, of guides or of another language, said outside the title and the series."""
    words = set(pb.words_of(name)) - w.words - set(w.series) - pb.author_tokens(w.authors)
    return bool(words & (book_packs.PART_WORDS | pb.STUDY_WORDS)) or not language_ok(words, w.lang)


# ---------- From the shelf to the rows ----------

_shelves: dict[str, Shelf] = {}


async def shelf_index(root) -> Shelf:
    """The shelf as it is now, or as it was a moment ago when reading it takes long."""
    have = _shelves.get(str(root))
    if not have or not have.fresh():
        have = _shelves[str(root)] = await asyncio.to_thread(Shelf, root)
    return have


def shelf_root(lang) -> Path:
    return Path(monitor.core().shelf(KIND, lang)["local"])


class Rows:
    """The other books of a shelf: their folders, their files, and what they would claim."""

    def __init__(self, lang):
        self.rows = monitor.series_rows("WHERE kind IN (?, ?) AND lang = ?", (KIND, AUDIO, lang))
        self.by_folder: dict[str, set] = {}
        for s in self.rows:
            if s["folder"]:
                self.by_folder.setdefault("/".join(map(flat_part, s["folder"].split("/"))), set()).add(s["ref"])
        with monitor.db() as con:
            self.files = {(kind, file): ref for kind, file, ref in con.execute(
                "SELECT s.kind, v.file, s.ref FROM series_monitor s JOIN series_volumes v ON v.series_id = s.id WHERE "
                "v.has_file = 1 AND v.file IS NOT NULL AND s.lang = ? AND s.kind IN (?, ?)", (lang, KIND, AUDIO))}
        self.busy: set | None = None  # the files still being downloaded, asked once for all the books of a pass
        self.by_word: dict[str, list] = {}  # {one word of a title: (title, row, its Wanted)}; '' for the unreadable ones
        for s in self.rows:
            w = wanted(s, s["card"])
            for title in w.titles or [()]:
                self.by_word.setdefault(max(title, key=len, default=""), []).append((set(title), s, w))

    def free(self, shelf: Shelf, hit: Hit, s) -> bool:
        """True when nothing says the file is another book's."""
        if self.files.get((s["kind"], str(hit.file)), s["ref"]) != s["ref"]:
            return False
        dirs = [flat_part(d) for d in hit.unit.dirs]
        for n in range(1, len(dirs) + 1):
            if self.by_folder.get("/".join(dirs[:n]), set()) - {s["ref"]}:
                # Another book's folder: a pack, unless it is a series' folder with one folder per book in it
                if n != 2 or hit.folder is None or hit.folder.count("/") != n:
                    return False
        words = set().union(*(pb.words_of(d) for d in PurePosixPath(hit.unit.file).with_suffix("").parts))
        return not any(o["kind"] == s["kind"] and o["ref"] != s["ref"] and title <= words and shelf.claim(hit.unit, w)
                       for word in ("", *words) for title, o, w in self.by_word.get(word, ()))


async def arriving(root) -> set[Path]:
    """The files of this shelf a download client is still fetching."""
    m, busy = monitor.core(), set()
    for t in await m.svc.qbit.torrents():
        if t.get("progress", 0) >= 1 and not str(t.get("state", "")).startswith(("moving", "checking")):
            continue
        save = None if t.get("apart") else tidy.to_local(t.get("save_path"))
        if save and (save == root or root in save.parents or save in root.parents):
            busy |= {save / f["name"] for f in await m.svc.qbit.files(t["hash"])}
    return busy


def in_own_folder(s, path) -> bool:
    """The file lies in the folder of this row, however that is spelled: books.disk_file and claim() judge it anew."""
    own = [flat_part(d) for d in (s["folder"] or "").split("/") if d]
    try:
        return bool(own) and [flat_part(d) for d in Path(path).relative_to(shelf_root(s["lang"])).parts[:len(own)]] == own
    except ValueError:
        return False


def whole_file(path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


async def find(s, card, *, rows=None, now=True) -> Hit | None:
    """Where a book without a file sits on its shelf, None when nothing surely is it. `now` False: only from a shelf
    already read (a page must not wait for the disk)."""
    root = shelf_root(s["lang"])
    shelf = await shelf_index(root) if now else _shelves.get(str(root))
    if not shelf:
        return None

    def look():
        w, own = wanted(s, card), f"{s['folder']}/"
        hits = [h for u in shelf.near(w, s["kind"]) if not u.file.startswith(own) and (h := shelf.claim(u, w))
                and whole_file(h.file)]
        if not hits:
            return None
        others = rows or Rows(s["lang"])
        return next((h for h in sorted(hits, key=lambda h: (h.folder is None, str(h.file))) if others.free(shelf, h, s)), None)
    hit = await asyncio.to_thread(look)
    if hit:
        try:
            busy = rows.busy if rows and rows.busy is not None else await arriving(root)
            if rows:
                rows.busy = busy
            if hit.file in busy:
                return None
        except (httpx.HTTPError, RuntimeError, OSError) as exc:  # nobody can say whether the file is complete
            log.info("%s: found on the disk, but the download client is not answering (%r)", s["title"], exc)
            return None
    return hit


def keep(*found: tuple[dict, Hit]):
    """Remember where books were found, all at once: writing them one by one takes far longer than finding them."""
    import profiles
    with monitor.db() as con:
        for s, hit in found:
            con.execute("UPDATE series_volumes SET has_file = 1, file = ?, fmt = ? WHERE series_id = ?",
                        (str(hit.file), profiles.file_format(hit.file.name), s["id"]))
            if hit.folder:
                con.execute("UPDATE series_monitor SET folder = ? WHERE id = ?", (hit.folder, s["id"]))
    for s, hit in found:
        log.info("%s: found on the shelf in %s", s["title"], hit.file.relative_to(shelf_root(s["lang"])))


async def attach_all(lang):
    """Give their file to all the books of a shelf that have none, the shelf and the rows read once."""
    with monitor.db() as con:
        bare_ids = {r[0] for r in con.execute(
            "SELECT s.id FROM series_monitor s JOIN series_volumes v ON v.series_id = s.id WHERE v.has_file = 0 AND "
            "s.lang = ? AND s.kind IN (?, ?)", (lang, KIND, AUDIO))}
    if not bare_ids:
        return
    rows, found = await asyncio.to_thread(Rows, lang), []
    for s in [r for r in rows.rows if r["id"] in bare_ids]:
        if hit := await find(s, s["card"], rows=rows):
            found.append((s, hit))
            rows.files[(s["kind"], str(hit.file))] = s["ref"]
    keep(*found)
