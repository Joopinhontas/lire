"""Library tidy: one folder per series, every volume directly in it under one clean name Kavita parses.

    One-Punch Man/One.Punch.Man.T26.cbz.FR-x/One.Punch.Man.T26.cbz.FR-x.cbz  ->  One-Punch Man/One-Punch Man T26.cbz

Names come from pack.volume_name (the Kavita regexes it relies on are cited there). On top of it:
- a special (guide, artbook...) becomes '<Series> SP01.<ext>': Kavita's SpecialMarkerRegex `SP\\d+` makes it a special,
  MangaSeriesRegex `(?<Series>.*)(\\b|_|-|\\s)(?:sp)\\d` gives the series, and BasicParser.Parse falls back to the
  series folder name (ParseFromFallbackFolders) for a special lying directly in it, so it stays in the same series;
- volume numbers take two digits, three once the series reaches volume 100;
- a second file for the same name is kept as '<name>+2.<ext>': no space after the number, so Kavita's chapter
  rules (which need a separator after a number) still see the same volume and no chapter.

Tidying runs in two ways, both through `run()`: on import for the series folder a download just landed in, when
Settings > Media management has renaming on (importer.py), and for the whole library when an admin applies the plan
they reviewed. It never starts on the whole library by itself.

Files a torrent holds move through qBittorrent (torrents/renameFile accepts a path outside the torrent's root folder
since 4.3 and removes the emptied folder), so seeding goes on; the others are renamed on disk. Nothing is ever deleted
or overwritten; only folders left empty by a move are removed (rmdir). Reading progress is saved per reader before
the move and put back once Kavita has rescanned (a renamed file keeps its chapter when its series and volume do not
change: ProcessSeries.UpdateChapters finds chapters by volume and range; series that merge lose it without this)."""
import asyncio
import errno
import functools
import json
import os
import re
import shutil
import time
import unicodedata
from pathlib import Path, PurePosixPath

import httpx
from fastapi import APIRouter, HTTPException, Request
from dlclients import PLACED_TAG
from i18n import tr
from pack import ARCHIVES, IMAGES, files_under, glued_name, hidden, in_a_title, is_taken, own_copy, put_in_place, unfinished, \
    volume_name, volume_of, writing
from parse import ARTICLES, EXTRAS, FORMATS, GLUED_RE, IN_ONE_RE, MARKER, NOISE, OFFICIAL, REMAINDER_FILLER, \
    STOP_TOKENS, UNOFFICIAL, VARIANTS, _strip_meta, alias_tokens, fold, glued_volumes, lone_s, parse_volumes, tokens
from parse_book import AUDIO_FORMATS, EBOOK_FORMATS, SAMPLE_WORDS
from pydantic import BaseModel, Field

import events
import kinds
import monitor
import settings as conf

router = APIRouter()
SPECIAL_WORDS = EXTRAS | {"hs", "special", "speciale", "speciaux"}
NOT_A_VOLUME = {"artbook", "artbooks", "databook", "databooks", "fanbook", "fanbooks", "guidebook", "guidebooks",
                "sketchbook"}  # wherever they stand in a name; a guide or a bonus only counts before the number
SPECIAL_FIRST = SPECIAL_WORDS | NOT_A_VOLUME | {"sp", "hors", "guides", "specials"}
HORS_SERIE_RE = re.compile(r"(?<![a-z])hors[^a-z0-9]*series?(?![a-z])")  # 'hors' alone may be a word of a title
# What a folder of pages is proven to be, in the languages Lire handles, whatever number it carries.
SIDE_RE = re.compile(
    r"\b(?:(?:art|data|fan|guide|sketch|character|illustration)s? ?books?|hors series?"
    r"|livres? d ?(?:art|illustrations?)|recueils? d ?illustrations?|libros? de (?:arte|ilustraciones)|fuera de serie"
    r"|libr[oi] (?:d ?arte|(?:di |d ?)?illustrazioni)|fuori serie|artbuch(?:er)?|kunstbuch|fanbuch|bildband|sonder(?:band|bande|heft|hefte)"
    r"|gashuu?|irasuto ?shuu?|setteishuu?)\b")
# Short or common words: only right before the number, or as the whole name of a folder.
SIDE_WORDS = {"hs", "sp", "guide", "guides", "guia", "guida"}
SIDE_BETWEEN = {"t", "tome", "tomo", "band", "v", "vol", "volume", "n", "no", "nr", "num", "numero", "officiel", "official", "oficial",
                "ufficiale"}
# Volumes and something else beside them, or an edition of the volumes: 'Integrale + artbook', 'Guide Edition'.
BUNDLE_RE = re.compile(
    r"[+&]|\b(?:integrale?s?|complete?|completa|pack|collection|coleccion|collezione|edition|edicion|edizione|ausgabe|version|inclu[a-z]*|inkl"
    r"|avec|with|bonus|con|mit|et|and|y|e|und|offert)\b")
SP_RE = re.compile(r"[^a-z0-9]*sp\d{1,3}(?:\+\d+)?(?![a-z0-9])")  # right after the series: a special Lire named
CHAPTER_WORDS = {"chapitre", "chapitres", "chapter", "chapters", "chap", "chaps", "ch", "chp"}
# Words between the series name and the number that do not make it another series ('One Piece Edition Originale T01').
FILLER = NOISE | ARTICLES | STOP_TOKENS | REMAINDER_FILLER | OFFICIAL | UNOFFICIAL | set(VARIANTS) | set(FORMATS) | {
    "pack", "collection", "serie", "series", "n", "no", "num", "numero", "nr", "bd", "comic", "comics", "livre"}
BOOK_FORMATS = {*EBOOK_FORMATS, *AUDIO_FORMATS}
PARTIAL = (".!qb", ".part", ".parts")
RESTORE_TTL = 2 * 86400
REPLACED = ".replaced"  # suffix of a file an upgrade replaced: Kavita stops listing it, nothing is deleted
state = {"running": False, "last": None}
_tasks: set = set()


def core():
    import main
    return main


def registry():
    """readers.py, imported on use: the plan functions above stay importable without any service configured."""
    import readers
    return readers


# ---------- Plan (pure: file names in, moves out) ----------

def strip_series(stem: str, series: str) -> str:
    """The file name after the series name (so 'Kaiju No. 8' never reads as volume 8). The name is looked for
    anywhere, so a collection prefix ('100% Marvel - Punisher - 01 - Title') does not hide the volume number."""
    text = fold(_strip_meta(stem)).replace("#", " ")
    name = series_re(series)
    match = name.search(text) if name else None
    return text[match.end():] if match else text


@functools.lru_cache(4096)
def series_re(series: str):
    words = alias_tokens(series)
    name = r"[^a-z0-9]+".join(map(re.escape, words))
    return re.compile(r"(?<![a-z0-9])" + name + r"(?![a-z0-9])") if words else None


def after_series(stem: str, series: str):
    """The file name after the series name, None when it does not name that series: another word glued before it
    ('Shin Hana Saga T01') is another title, a collection set apart by a dash ('100% Marvel - Punisher') is not. A lone
    'S' after it is one too ('Hana Saga S T01')."""
    text, name = fold(_strip_meta(stem)).replace("#", " "), series_re(series)
    match = name.search(text) if name else None
    if not match or lone_s(stem, text[match.end():]):
        return None
    before = text[:match.start()]
    apart = re.search(r"(?:[\s._]-[\s._]*|[:|/]\s*)$", before)
    return text[match.end():] if apart or set(tokens(before)) <= FILLER else None


def words_of(text: str) -> list[str]:
    """'HS01 bonus' -> hs, 01, bonus."""
    return re.findall(r"[a-z]+|\d+", text)


def before_number(rest: str, volume: int) -> str:
    """What stands before the number that gave `volume`."""
    text = re.sub(r"[._]", " ", rest.replace("t0me", "tome"))
    at = re.search(rf"{MARKER}\s*#?0*{volume}(?!\d)", text) or re.search(rf"(?<!\d)0*{volume}(?!\d)", text)
    return IN_ONE_RE.sub(" ", text[:at.start()] if at else text)


def says_special(rest: str) -> bool:
    """A folded name that says a special and no volume: 'HS', 'Hors-série', 'Artbook'."""
    return not any(parse_volumes(rest)[:2]) and bool(
        set(tokens(HORS_SERIE_RE.sub(" hs ", rest))) & (SPECIAL_WORDS | NOT_A_VOLUME))


def read_name(stem: str, series: str, names=()):
    """(kind, volume, title): 'T' and the volume for one volume, 'SP' for a special, None for anything else (chapters,
    ranges, a numbered artbook, a spin-off). `title` is '' when the file names the series (`series`, or one of `names`,
    its other titles), None when it names nothing ('T01', '012'), else the words it says instead."""
    rests = [r for r in (after_series(stem, n) for n in dict.fromkeys((series, *names))) if r is not None]
    said = set(tokens(stem)) - {w for n in (series, *names) for w in alias_tokens(n)}
    for rest in rests:
        if SP_RE.fullmatch(rest):  # a special already named by Lire
            return "SP", None, ""
        if SP_RE.match(rest):  # one named after its folder (special_name) keeps its name
            return None, None, ""
        volume = volume_of(rest)
        if volume and volume >= 1:
            lead = words_of(before_number(rest, volume))
            odd = {w for w in lead if w not in FILLER and not (w.isdigit() and (len(w) == 4 or int(w) == volume))}
            if not odd and not said & NOT_A_VOLUME:
                return "T", volume, ""
        elif says_special(rest):
            return "SP", None, ""
    if rests or any(alias_tokens(n) and strip_series(stem, n) != strip_series(stem, "") for n in (series, *names)):
        return None, None, ""  # it names the series and something more: a spin-off, or a title that contains it
    rest = fold(_strip_meta(stem)).replace("#", " ")
    volume = volume_of(rest)
    lead = words_of(before_number(rest, volume) if volume else rest)
    title = " ".join(w for w in lead if w not in FILLER) or None
    if volume and volume >= 1:
        special = set(lead) & SPECIAL_FIRST or said & NOT_A_VOLUME
        return (None, None, title) if special else ("T", volume, title)
    if says_special(rest):
        return "SP", None, title
    return None, None, title


def classify(stem: str, series: str, names=()):
    """('T', volume) for one volume, ('SP', None) for a special, None for anything else (chapters, ranges...)."""
    kind, volume, _ = read_name(stem, series, names)
    return (kind, volume) if kind else None


def is_numbered_special(stem: str, series: str) -> bool:
    """'Hana Saga - Artbook 2': a special whose number is not a volume's."""
    rest = after_series(stem, series)
    rest = strip_series(stem, series) if rest is None else rest
    volume = volume_of(rest)
    return bool(volume and (set(words_of(before_number(rest, volume))) | set(tokens(stem)) & NOT_A_VOLUME) & SPECIAL_FIRST)


def volumes_held(stem: str, series: str) -> set:
    """The volumes an archive stands for: its own, or a range's ('T01-T10'); none for a half volume, an artbook, a
    spin-off, or an extract of a few."""
    kind = classify(stem, series)
    if kind:
        return {kind[1]} - {None}
    rest = after_series(stem, series)
    volumes = parse_volumes(rest or "")[0]
    if len(volumes) < 2 or re.search(r"\d[.,]\d", rest) or set(tokens(stem)) & (SAMPLE_WORDS | NOT_A_VOLUME):
        return set()
    lead = words_of(before_number(rest, min(volumes)))
    return volumes if all(w in FILLER for w in lead) else set()


def names_series(stem: str, names) -> bool:
    """The file says it is of the series: its name, then a number, chapters or a special, and no other title."""
    known = FILLER | SPECIAL_FIRST | SPECIAL_WORDS | CHAPTER_WORDS
    return any(rest is not None and all(w in known for w in words_of(re.split(r"\d", rest)[0]))
               for rest in (after_series(stem, n) for n in names))


def strangers(folder: Path, names, author: str | None = None, listed=frozenset()) -> list[str]:
    """What a folder holds that nothing ties to one series: neither its reader (`listed`, paths from the folder) nor its
    own name. `names`: the titles of the series; `author`: a book's, whose files say its title and little else."""
    out = set()
    home = any(alias_tokens(folder.name) == alias_tokens(n) for n in names)  # the folder is the series' own
    for path in folder.rglob("*"):
        rel = PurePosixPath(path.relative_to(folder).as_posix())
        if hidden(rel) or not path.is_file() or unicodedata.normalize("NFC", str(rel)) in listed:
            continue
        kept = next((x for x in (*PARTIAL, REPLACED, ".extra") if rel.name.lower().endswith(x)), "")
        file = PurePosixPath(re.sub(r"\.\d{1,3}$", "", rel.name[: -len(kept)])) if kept else rel
        ext = file.suffix.lower()
        if ext in IMAGES and len(rel.parts) > 1 and author is None:  # pages: their folders say what they are
            if not home and not any(names_series(d, names) for d in rel.parts[:-1]):
                out.add(rel.parts[0])
        elif author is not None and ext.lstrip(".") in BOOK_FORMATS:
            import book_tidy
            if not any(book_tidy.says_work(file.name, f"{author}/{n}") for n in names):
                out.add(str(rel))
        elif author is None and ext in ARCHIVES and not names_series(file.stem, names):
            if not home or not (kept or read_name(file.stem, "", ())[2] is None):  # 'T01' in the folder of its series
                out.add(str(rel))
    return sorted(out)


def says_s(text: str, names) -> bool:
    return any((rest := strip_series(text, n)) != strip_series(text, "") and lone_s(text, rest) for n in names)


def misplaced(rel: str, title, volume, series: str, names, bare_beside: dict) -> bool:
    """A file that only says a number ('012.cbz', 'T01.cbz') is what its folder says: a chapter in 'Chapitre 012/' or
    beside other numbers in 'Tome 01/', a volume of something else in 'Artbooks/' or 'Hana Saga Z/'."""
    path = PurePosixPath(rel)
    if title is not None:
        return False
    marked = bool(re.search(rf"{MARKER}\s*#?0*{volume}(?!\d)", re.sub(r"[._]", " ", fold(path.stem))))
    for folder in path.parts[:-1]:
        words, held = set(words_of(fold(folder))), parse_volumes(folder)[0]
        if not marked and (words & CHAPTER_WORDS or (len(held) == 1 and (
                volume not in held or len(bare_beside.get(str(path.parent), ())) > 1))):
            return True
        if words & SPECIAL_FIRST and not held:
            return True
        if not held and says_s(folder, (series, *names)):  # 'Hana Saga S/'
            return True
        rests = [r for r in (after_series(folder, n) for n in (series, *names)) if r is not None]
        if rests and not held and all((w := set(tokens(r))) and not w & FILLER for r in rests):
            return True
    return False


def side_book(text: str, whole=False) -> bool:
    """A folder name, without its series and its number, that says an artbook, a guide or a 'Hors-série' and nothing that
    makes it an edition or a bundle. `whole`: it says nothing else at all."""
    text = re.sub(r"[^a-z0-9+&]+", " ", text)
    if BUNDLE_RE.search(text):
        return False
    if whole:
        text = re.split(r"\d", text)[0]  # 'Artbooks 1-3', but 'T01-T10 artbook' holds the volumes too
        left = SIDE_RE.sub(" ", text).split()
        return all(w in FILLER | SIDE_WORDS | SIDE_BETWEEN for w in left) and bool(SIDE_RE.search(text) or set(left) & SIDE_WORDS)
    words = [w for w in words_of(text) if w not in SIDE_BETWEEN]
    return bool(SIDE_RE.search(text) or words[-1:] and words[-1] in SIDE_WORDS)


def folder_reader(series: str, names=(), others=()):
    """How pack.volume_dirs reads the folders of pages of a series: (path from the folder the download is in, number) ->
    (proven to be no volume, the title it says besides the series, its name as a special).

    A number is the volume, as it always was, unless something proves it is not: an artbook or a 'Hors-série' by its own
    name or its folder's, another followed series (`others`, their names), 'Le 7e Hokage', 'Hana Saga S', or the number
    of the series itself ('Station 21 - Artbook')."""
    ours = tuple(dict.fromkeys((series, *names)))

    def key(text):
        return tuple(w for w in tokens(text) if w not in FILLER)
    known = {key(n) for n in others} - {key(n) for n in ours} - {()}

    def read(rel, number):
        path = PurePosixPath(rel)
        home, above = path.name, path.parts[:-1]
        rest = next((r for r in (after_series(home, n) for n in ours) if r is not None), None)
        named = rest is not None
        rest = rest if named else fold(_strip_meta(home)).replace("#", " ")
        lead, full = before_number(rest, number), before_number(fold(_strip_meta(home)), number)
        title = " ".join(w for w in words_of(lead) if w not in FILLER and not w.isdigit())
        if not title and not named:  # 'Hana Saga Z/Tome 5': the folder says it, but what is above says it of all of them
            title = " ".join(w for w in words_of(next((r for f in reversed(above[1:]) for r in (
                strip_series(f, next((n for n in ours if after_series(f, n) is not None), "")),) if r.strip()), ""))
                if w not in FILLER and not w.isdigit())
        special = (
            side_book(lead) or key(full) in known or says_s(home, ours)
            or (named and not re.search(rf"(?<!\d)0*{number}(?!\d)", rest))
            or (not parse_volumes(home)[0] and in_a_title(rest))
            or any(side_book(strip_series(f, next((n for n in ours if after_series(f, n) is not None), "")), True)
                   # The download's own folder may name an artbook among its volumes: 'Naruto - Guide (T01-T10)/'.
                   for i, f in enumerate(above) if i or not parse_volumes(f)[0])
            or any(says_s(f, ours) or (said := key(re.split(rf"\b{MARKER}?\s*\d", fold(f))[0])) in known
                   and any(said[:len(key(n))] == key(n) for n in ours) for f in above))
        return special, title, special_name(series, number, path, ours)
    return read


def paired(text: str) -> str:
    """The text up to its first bracket that is never closed, without those never opened."""
    opened, out = [], []
    for c in text:
        if c in "([{":
            opened.append((c, len(out)))
        elif c in ")]}":
            if not opened or opened[-1][0] != "([{"[")]}".index(c)]:
                continue
            opened.pop()
        out.append(c)
    return "".join(out[:opened[0][1]] if opened else out)


def special_name(series: str, number: int, path: PurePosixPath, names) -> str:
    """'Hana Saga SP05 - Z' for the folder 'Hana Saga Z T05', 'Hana Saga SP06 - Artbooks' for 'Artbooks/Tome 6'. The 'SP'
    comes right after the series: further on, Kavita cuts 'Station 21 - Artbook SP21' into a series named 'Station'. The
    whole name fits a disk (255 bytes) with what may follow: '+12.cbz', '.2.replaced'."""
    room = 255 - len(f"{series} SP{number:02d} - +999.cbz.99.replaced".encode(errors="surrogateescape"))
    marked = re.compile(rf"[\s.-]*(?<![a-z0-9]){MARKER}[\s.-]*#?0*{number}(?!\d)(?:v\d)?|(?:^|[\s.-]+)#?0*{number}$", re.I)
    for part in reversed(path.parts):
        text = unicodedata.normalize("NFC", part.replace("_", " "))
        flat = fold(text)
        series_at = next((m for n in names if series_re(n) and (m := series_re(n).search(flat))), None) if len(flat) == len(text) else None
        if series_at:
            before = text[:series_at.start()]
            text = (before if set(tokens(before)) - ARTICLES else "") + text[series_at.end():]
        if part is path.parts[-1]:
            text, own = marked.subn("", text, 1)
        else:  # 'Artbooks 1-3/'
            text, own = re.split(rf"[\s.-]*(?<![a-z0-9]){MARKER}?[\s.-]*#?\d", text, 1, re.I)[0], True
        text = re.sub(r"\s+", " ", text if " " in text.strip() else text.replace(".", " ")).strip(" .-_,")
        text = text.encode(errors="surrogateescape")[:min(150, max(room, 0))].decode(errors="ignore")
        text = paired(text).strip(" .-_,")
        if tokens(text) and not any(parse_volumes(text)[:2]):  # a number that would read as a volume or a chapter
            return f"{series} SP{number:02d} - {text}"
        if series_at and not own:  # the number was the series' own
            break
    return f"{series} SP{number:02d}"


def known_names(kind, folder) -> tuple[list, list]:
    """(other titles of the followed series kept in a folder, names of the other followed series)."""
    rows = monitor.series_rows("WHERE kind = ?", (kind,))
    ours = [n for s in rows if s["folder"] == folder for n in s["names"]]
    same = {tuple(alias_tokens(n)) for n in (folder, *ours)}
    return ours, [n for s in rows if not same & {tuple(alias_tokens(n)) for n in s["names"]} for n in s["names"]]


def in_parts(files) -> set:
    """The archives of a set in several files ('x.rar' and 'x.r00', 'x.part1.rar', 'x.zip' and 'x.z01'): renamed or moved
    without the others, none of them opens."""
    begun = {m[1].lower() for f in files if (m := re.fullmatch(r"(.*)\.[r-z]\d\d", f, re.I | re.S))}
    return {f for f in files if re.search(r"\.part\d+\.rar$", f, re.I)
            or (f.lower().endswith((".rar", ".zip")) and f.lower()[:-4] in begun)}


def plan_folder(series: str, files, held=None, names=()) -> dict:
    """Moves that put every volume of one series folder directly in it under its clean name.

    `files` are every file of the folder, as paths relative to it; `held` maps those a torrent holds to its hash.
    `names` are the other titles of the series. Unchanged files are not listed; running the plan, then planning again,
    gives no move (idempotent)."""
    held = held or {}
    found, unmapped, read, bare, parts = [], [], [], {}, in_parts(files)
    for rel in sorted(files):
        path = PurePosixPath(rel)
        if path.suffix.lower() not in ARCHIVES or hidden(rel):
            continue
        # 'T01T02' is placed as volume 1 is, under the name of both.
        kind, volume, title = read_name(GLUED_RE.sub(r"\1", path.stem) if glued_volumes(path.stem) else path.stem, series, names)
        read.append((rel, kind, volume, title))
        if kind == "T" and title is None:
            bare.setdefault(str(path.parent), []).append(rel)
    own = {volume for _, kind, volume, title in read if kind == "T" and not title}
    titles = {title for _, kind, _, title in read if kind == "T" and title}
    for rel, kind, volume, title in read:
        # A title Lire does not know may be the series under another name, or another series kept in its folder: it is
        # the series only when it is alone and brings what the folder has not.
        other = kind == "T" and title and (len(titles) > 1 or volume in own)
        if kind is None or other or rel in parts or (kind == "T" and misplaced(rel, title, volume, series, names, bare)):
            unmapped.append(rel)
        else:
            found.append((rel, kind, volume, PurePosixPath(rel).suffix.lower()))
    glued = {rel: numbers for rel, kind, _, _ in found if kind == "T" and (numbers := glued_volumes(PurePosixPath(rel).stem))}
    width = 3 if any(v and v >= 100 for _, _, v, _ in found) else 2
    sp_re = re.compile(re.escape(series) + r" SP(\d{2,3})(?:\+\d+)?$")
    numbers = {}
    for rel, kind, _, _ in found:
        m = sp_re.match(PurePosixPath(rel).stem) if kind == "SP" and "/" not in rel else None
        if m:
            numbers[rel] = int(m.group(1))
    free = (n for n in range(1, 1000) if n not in numbers.values())
    for rel, kind, _, _ in found:
        if kind == "SP" and rel not in numbers:
            numbers[rel] = next(free)

    def base(item):
        rel, kind, volume, ext = item
        if rel in glued:
            return glued_name(series, glued[rel], ext)
        return volume_name(series, volume, ext, width) if kind == "T" else f"{series} SP{numbers[rel]:02d}{ext}"

    taken, given = set(files), set()
    moves, clean = [], 0
    for item in sorted(found, key=lambda it: (it[0] != base(it), it[0])):  # files already right keep their name
        name = base(item)
        stem, ext = name[: -len(item[3])], item[3]
        for n in range(1, 1000):
            target = name if n == 1 else f"{stem}+{n}{ext}"
            if target == item[0]:
                clean += 1
                break
            if target not in taken and target not in given:
                moves.append({"from": item[0], "to": target, "volume": item[2], "special": item[1] == "SP",
                              "duplicate": n > 1, "torrent": held.get(item[0])})
                break
        given.add(target)
    by_volume: dict[int, list] = {}
    for rel, kind, volume, _ in found:
        if kind == "T" and rel not in glued:
            by_volume.setdefault(volume, []).append(rel)
    moved = {m["from"] for m in moves}
    left = {str(PurePosixPath(f).parent) for f in files if f not in moved}
    dirs = sorted({str(p) for m in moves for p in PurePosixPath(m["from"]).parents if str(p) != "."}
                  - {str(p) for d in left for p in [PurePosixPath(d), *PurePosixPath(d).parents]},
                  key=lambda d: -d.count("/"))
    return {"folder": series, "moves": moves, "unmapped": unmapped, "clean": clean, "dirs": dirs,
            "duplicates": {v: rels for v, rels in sorted(by_volume.items()) if len(rels) > 1}}


# ---------- The library as it is ----------

def to_local(path):
    """Lire's path of a qBittorrent path on any shelf, or None."""
    path = (path or "").rstrip("/")
    for sh in core().shelves():
        root = sh["save"].rstrip("/")
        if path == root or path.startswith(root + "/"):
            return Path(str(sh["local"]) + path[len(root):])
    return None


class Held(dict):
    """{local file path: (hash, path inside the torrent, local save path)}; `shared` are the files that keep their name:
    two downloads hold them (a cross-seed), and renamed through one of them the other would lose them, or they are where
    a torrent of a completed folder would save them, though Lire placed none of its files there."""

    def __init__(self):
        super().__init__()
        self.shared = set()


async def torrent_files(only: Path | None = None):
    """The files the download clients hold (Held) and the paths still downloading."""
    import completed
    m = core()
    held, busy, apart, ours, theirs = Held(), set(), [], set(), set()
    for t in await m.svc.qbit.torrents():
        save = to_local(t.get("save_path"))
        if save is None or (only is not None and only != save and only not in save.parents and save not in only.parents):
            continue
        if t.get("apart"):  # its files are in a completed folder: it holds none of the library's
            apart.append((t["hash"], save, PLACED_TAG in m.torrent_tags(t)))
            ours |= {save / name for name in completed.shown(t)}
            continue
        done = t.get("progress", 0) >= 1 and not str(t.get("state", "")).startswith(("moving", "checking"))
        for f in await m.svc.qbit.files(t["hash"]):
            path = save / f["name"]
            if path in held and held[path][0] != t["hash"]:
                held.shared.add(path)
            held[path] = (t["hash"], f["name"], save)
            if not done:
                busy.add(path)
    if held or not all(placed for *_, placed in apart):
        for info_hash, save, placed in apart:
            (ours if placed else theirs).update({save / f["name"] for f in await m.svc.qbit.files(info_hash)})
        # Placed: Lire's own copies, unless a torrent that has its files there holds them too. Not placed: a file there
        # is the client's, which saves into the library after all (a completed folder set by mistake).
        held.shared |= (held.keys() & ours) | (theirs - ours)
    return held, busy


async def placed_books(series_dir: Path) -> list[Path]:
    """The books Lire placed in a series folder from a completed one, under the names they came with."""
    m = core()
    return [path for t in await m.svc.qbit.torrents()
            if t.get("source") and PLACED_TAG in m.torrent_tags(t) and to_local(t.get("save_path")) == series_dir
            for f in await m.svc.qbit.files(t["hash"]) if (path := series_dir / f["name"]).suffix.lower() in ARCHIVES]


PLANNERS: dict = {}  # kind -> planner(sh, folder, files, held) for kinds named otherwise (magazines.tidy_plan)


def other_titles() -> dict:
    """{(kind, language, folder): the other titles of its series}."""
    return {(s["kind"], s["lang"], s["folder"]): s["names"] or [] for s in monitor.series_rows("WHERE folder IS NOT NULL")}


def folder_plan(sh, folder: str, held, busy, titles=None, sure=False, brought=()) -> dict:
    """`brought`: books that may still be there; one that is, and that is not listed, is a share that answered with an
    empty folder."""
    series_dir = sh["local"] / folder
    files = files_under(series_dir, sure)
    if missed := next((p for p in brought if p.relative_to(series_dir).as_posix() not in files and is_taken(p)), None):
        raise OSError(errno.EIO, "not listed, yet there", str(missed))
    hashes = {rel: held[series_dir / rel][0] for rel in files if series_dir / rel in held}
    planner = PLANNERS.get(sh["kind"])
    if planner:  # a kind with its own file names (magazines, 2.6.0)
        plan = planner(sh, folder, files, hashes)
    elif kinds.get(sh["kind"]).folder == kinds.AUTHOR_TITLE:  # a book: one file per work (book_tidy.py)
        import book_tidy
        plan = book_tidy.plan_book(folder, files, hashes, book_tidy.formats_for(sh["kind"], sh["lang"], folder))
    else:
        titles = other_titles() if titles is None else titles
        plan = plan_folder(folder, files, hashes, titles.get((sh["kind"], sh["lang"], folder), ()))
    plan.update(kind=sh["kind"], lang=sh["lang"], library=sh["library"],
                busy=any(series_dir / rel in busy or (rel.lower().endswith(PARTIAL) and not own_copy(rel)) for rel in files))
    return plan


async def library_plan():
    held, busy = await torrent_files()

    def look():  # a big library takes seconds to walk: never on the event loop, the whole app would wait
        plans, titles = [], other_titles()
        for sh in core().shelves():
            if not sh["local"].is_dir():
                continue
            if kinds.get(sh["kind"]).folder == kinds.AUTHOR_TITLE:  # '<Author>/<Title>' work folders
                import books
                folders = books.work_folders(sh["local"])
            else:
                folders = sorted(p.name for p in sh["local"].iterdir() if p.is_dir())
            plans += [folder_plan(sh, f, held, busy, titles) for f in folders if not hidden(f)]
        return plans
    return await asyncio.to_thread(look), held


# ---------- Apply ----------

def link_to_same(src: Path, dst: Path):
    """The link `src` made again at `dst`, leading to the same file. A relative link is written from its new folder, on
    the same disk only: the readers may mount another one elsewhere."""
    target = os.readlink(src)
    if not os.path.isabs(target):
        if os.stat(src.parent).st_dev != os.stat(dst.parent).st_dev:
            raise OSError(errno.EXDEV, "relative link to another disk", str(src))
        target = os.path.relpath(os.path.join(os.path.realpath(src.parent), target), os.path.realpath(dst.parent))
    os.symlink(target, dst)  # refuses a name already taken
    if not dst.exists() or not os.path.samefile(src, dst):  # folders that are links themselves: not the way to it
        dst.unlink()
        raise OSError(errno.ELOOP, "link not followed from its new folder", str(src))


def copy_whole(src: Path, dst: Path, part: Path | None = None, still=None):
    """`src` copied to another disk under a temporary name (or as `part`), checked, then put in place if the name is still
    free, and `still()` says it is wanted. What stops midway leaves nothing behind."""
    with writing(part or unfinished(dst)) as part:
        shutil.copy2(src, part)
        if part.stat().st_size != src.stat().st_size:
            raise OSError(errno.EIO, "copy incomplete", str(dst))
        if still and not still():
            raise FileExistsError(dst)
        put_in_place(part, dst)


def rename_on_disk(src: Path, dst: Path):
    """Rename a file no torrent holds; copied, then removed, across two mounts (a manual import to another language
    shelf). A link leads to the same file from its new folder."""
    if src.is_symlink() and src.parent != dst.parent:
        link_to_same(src, dst)
        src.unlink()
        return
    try:
        src.rename(dst)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        copy_whole(src, dst)
        src.unlink()


async def move(series_dir: Path, mv, held) -> str | None:
    """One move; None when done, else why it was skipped. Never overwrites, never leaves `series_dir` (the series
    folder for tidy, the common folder of both ends for a manual import). `held` follows the file."""
    import completed
    m = core()
    src, dst = series_dir / mv["from"], series_dir / mv["to"]
    try:
        if not src.is_file():
            return "gone"
        if is_taken(dst):
            return "exists"
    except OSError as exc:
        m.log.warning("tidy: %s not moved: %r", src, exc)
        return "error"
    if await asyncio.to_thread(lambda: completed.holds(src.parent) or completed.holds(dst.parent)):  # a link made by hand
        m.log.info("tidy: %s keeps its name, it is in a completed folder", src)
        return "refused"
    if src in getattr(held, "shared", ()):
        m.log.info("tidy: %s keeps its name, a download may hold it", src)
        return "refused"
    hit = held.get(src)
    if hit is None:
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)  # an audiobook's disc folder ('CD1/') lifted into its work
            await asyncio.to_thread(rename_on_disk, src, dst)  # checked free just above
        except FileExistsError:
            return "exists"
        except OSError as exc:  # a folder that cannot be written holds back its own files only
            m.log.warning("tidy: %s not moved: %r", src, exc)
            return "error"
        return None
    if src.is_symlink() and src.parent != dst.parent and not os.path.isabs(os.readlink(src)):
        m.log.info("tidy: %s keeps its name, its client would break the link", src)
        return "refused"
    info_hash, inside, save = hit
    try:
        target = dst.relative_to(save).as_posix()
    except ValueError:
        return "outside_torrent"
    try:
        await m.svc.qbit.rename_file(info_hash, inside, target)
    except (httpx.HTTPError, ValueError, OSError) as exc:
        m.log.warning("tidy: qbittorrent refused %s: %s", mv["from"], exc)
        return "refused"
    for _ in range(40):  # qBittorrent answers before the file has moved
        if dst.exists() and not src.exists():
            held[dst] = (info_hash, target, save)
            held.pop(src, None)
            return None
        await asyncio.sleep(0.25)
    return "refused"


async def apply_plan(sh, plan, held) -> dict:
    import completed
    series_dir = sh["local"] / plan["folder"]
    done, skipped = 0, []
    for mv in plan["moves"]:
        why = await move(series_dir, mv, held)
        if why:
            skipped.append({"from": mv["from"], "to": mv["to"], "reason": why})
        else:
            done += 1
    for d in plan["dirs"]:
        if await asyncio.to_thread(completed.holds, series_dir / d):
            continue
        try:
            (series_dir / d).rmdir()  # only an empty folder goes
        except OSError:
            pass
    return {"folder": plan["folder"], "kind": sh["kind"], "lang": sh["lang"], "moved": done, "skipped": skipped}


# ---------- Reading progress across the move ----------

def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", fold(name or ""))


async def folder_series(sh, folder, rd=None):
    rd = rd or registry().index()
    lib = await rd.library(rd.lib_name(sh))
    if not lib:
        return None, []
    return lib, [s for s in await rd.recent_series(limit=core().EVERY_SERIES, library_id=lib)
                 if f"{registry().folder_of(rd, sh, s)}/".startswith(f"{folder}/")]


def readers(rd=None):
    """(account id, key) of every account with a key in this reader (Kavita by default)."""
    m, column = core(), "komga_key" if rd is not None and rd.name == "komga" else "kavita_key"
    with m.db() as con:
        ids = [r[0] for r in con.execute("SELECT id FROM users")]
    return [(uid, u[column]) for uid in ids if (u := m.get_user_by_id(uid)) and u[column]]


def saved_key(rd, uid) -> str:
    """Key of one account's progress in the snapshot: the account id for Kavita (as before 2.5), 'komga:<id>'."""
    return f"komga:{uid}" if rd.name == "komga" else str(uid)


def from_saved_key(key: str):
    name, _, uid = key.rpartition(":")
    return registry().get(name or "kavita"), int(uid)


def chapter_key(v, ch, renames=None):
    """What identifies a chapter across a rename: its volume and chapter numbers, or, for specials and loose
    chapters (Kavita numbers them all alike), the name its file has once moved."""
    if 0 < (v.get("minNumber") or 0) < 100000:
        return f"{v.get('minNumber')}:{ch.get('minNumber')}"
    name = PurePosixPath(next((f.get("filePath") or "" for f in ch.get("files") or []), "")).name
    return f"f:{(renames or {}).get(name, name)}" if name else None


async def snapshot(sh, folder, moves=()) -> int:
    """Every person's progress in a series folder, in every reader (Kavita and Komga each keep their own), kept
    until the reader shows the series again. `moves` are the renames about to happen, so a special is found again
    under its new file name."""
    m = core()
    renames = {PurePosixPath(mv["from"]).name: PurePosixPath(mv["to"]).name for mv in moves}
    saved = {}
    for rd in registry().configured() or [registry().index()]:
        lib, series = await folder_series(sh, folder, rd)
        if lib and registry().misplaced(rd, sh):  # its series cannot be told from their paths: progress would be lost
            raise httpx.HTTPError(f"the {rd.label} library stands on another path than Settings say")
        for uid, key in readers(rd):
            for s in series:
                for v in await rd.volumes(s["id"], key):
                    for ch in v.get("chapters") or []:
                        if ch.get("pagesRead") and (ck := chapter_key(v, ch, renames)):
                            saved.setdefault(saved_key(rd, uid), {})[ck] = ch["pagesRead"]
    if saved:
        with m.db() as con:
            con.execute("INSERT INTO tidy_restore (kind, lang, folder, data, created_at) VALUES (?,?,?,?,?)",
                        (sh["kind"], sh["lang"], folder, json.dumps(saved), time.time()))
    return sum(len(v) for v in saved.values())


async def restore_pass():
    """Put saved progress back on the tidied series once each reader lists its volumes; a row ends when all is
    back."""
    m = core()
    with m.db() as con:
        rows = con.execute("SELECT id, kind, lang, folder, data, created_at FROM tidy_restore").fetchall()
    for rid, kind, lang, folder, data, created in rows:
        sh = m.shelf(kind, lang)
        saved, left, listed = json.loads(data), {}, {}
        for who, items in saved.items():
            rd, uid = from_saved_key(who)
            if rd.name not in listed:
                lib, series = await folder_series(sh, folder, rd) if rd.configured else (None, [])
                target = [s for s in series if norm(s["name"]) == norm(folder.split("/")[-1])] or (series if len(series) == 1 else [])
                listed[rd.name] = (lib, target, dict(readers(rd)))
            lib, target, keys = listed[rd.name]
            key = keys.get(uid)
            if not key or not target:
                if key:
                    left[who] = items
                continue
            s = target[0]
            found = {}
            for v in await rd.volumes(s["id"], key):
                for ch in v.get("chapters") or []:
                    # by file name too: a book Kavita filed as a loose chapter is a numbered volume once renamed
                    for ck in {chapter_key(v, ch), chapter_key({}, ch)} - {None}:
                        found.setdefault(ck, (v, ch))
            for ck, pages in items.items():
                if ck not in found:
                    left.setdefault(who, {})[ck] = pages
                    continue
                v, ch = found[ck]
                if (ch.get("pagesRead") or 0) < pages:
                    await rd.save_progress(key, s["id"], s.get("libraryId") or lib, v["id"], ch["id"], pages)
        with m.db() as con:
            if not left or time.time() - created > RESTORE_TTL:
                con.execute("DELETE FROM tidy_restore WHERE id = ?", (rid,))
                if left:
                    m.log.warning("tidy %s: progress of %d chapters not found again in the readers", folder,
                                  sum(len(v) for v in left.values()))
            else:
                con.execute("UPDATE tidy_restore SET data = ? WHERE id = ?", (json.dumps(left), rid))


# ---------- Runs ----------

async def run(plans, held, scan=True) -> dict:
    """Apply plans one series folder at a time: progress saved, files moved, the event recorded, and Kavita
    rescans the folder (unless the caller scans it itself: the import pipeline). `later` in the report: something
    kept its name for a reason that may pass (a disk, a client or a reader that fails, a download under way)."""
    m = core()
    report = {"at": time.time(), "folders": [], "moved": 0, "skipped": 0, "later": False}
    for plan in plans:
        if plan["busy"] or not plan["moves"]:
            report["later"] |= bool(plan["moves"])
            continue
        sh = m.shelf(plan["kind"], plan["lang"])
        try:
            await snapshot(sh, plan["folder"], plan["moves"])
        except httpx.HTTPError as exc:  # without a snapshot a merge could lose progress: leave this one alone
            m.log.warning("tidy %s: no progress snapshot (%s), skipped", plan["folder"], exc)
            report["later"] = True
            continue
        res = await apply_plan(sh, plan, held)
        report["folders"].append(res)
        report["moved"] += res["moved"]
        report["skipped"] += len(res["skipped"])
        report["later"] |= any(s["reason"] in ("refused", "error") for s in res["skipped"])
        if res["moved"]:
            m.log.info("tidy %s: %d files renamed, %d skipped", plan["folder"], res["moved"], len(res["skipped"]))
            events.emit("renamed", series=plan["folder"], kind=plan["kind"], lang=plan["lang"], moved=res["moved"],
                        skipped=len(res["skipped"]))
            monitor.refresh_soon(plan["kind"], plan["lang"], plan["folder"])  # owned volumes read after the rescan
            if scan:
                for rd in registry().configured():
                    try:
                        await rd.scan_folder(f"{rd.root(sh)}/{plan['folder']}")
                    except httpx.HTTPError as exc:
                        m.log.warning("tidy %s: %s scan: %s", plan["folder"], rd.name, exc)
    state["last"] = report
    return report


async def tidy_folder(kind, lang, folder, scan=True):
    """One series folder, for the import pipeline. Raises Running when a run is already moving files."""
    m = core()
    sh = m.shelf(kind, lang)
    if not (sh["local"] / folder).is_dir():
        return None
    async def job():
        held, busy = await torrent_files(sh["local"] / folder)
        brought = await placed_books(sh["local"] / folder)
        try:
            plan, unread = await asyncio.to_thread(folder_plan, sh, folder, held, busy, None, True, brought), False
        except OSError as exc:  # what can be read gets its name now, the rest at another try
            m.log.warning("tidy %s: %r", folder, exc)
            plan, unread = await asyncio.to_thread(folder_plan, sh, folder, held, busy), True
        report = await run([plan], held, scan)
        report["later"] |= unread
        return report
    return await guarded(job())


def aside_name(path: Path) -> str:
    """The first free '.replaced' name of a file: 'x.cbz.replaced', then 'x.cbz.2.replaced'."""
    names = (f"{path.name}{'' if n == 1 else f'.{n}'}{REPLACED}" for n in range(1, 1000))
    return next(n for n in names if not is_taken(path.with_name(n)))


async def set_aside(path: Path, held=None) -> Path | None:
    """Take a file out of Kavita's sight without deleting it: it gets the '.replaced' suffix, through qBittorrent
    when a torrent holds it (so it keeps seeding). Its new path, None when it did not move."""
    if held is None:
        held, _ = await torrent_files(path.parent)
    name = aside_name(path)
    return path.with_name(name) if await move(path.parent, {"from": path.name, "to": name}, held) is None else None


class Running(HTTPException):
    """Another run is moving files: this one did nothing."""

    def __init__(self):
        super().__init__(409, tr("tidy_running"))


async def guarded(job):
    """Run `job` alone: only one run moves files at a time. The flag goes up before anything is awaited."""
    if state["running"]:
        job.close()
        raise Running
    state["running"] = True
    try:
        return await job
    finally:
        state["running"] = False


async def tidy_pass():
    """Supervised loop: reading progress waiting to be put back after a rename."""
    await restore_pass()


# ---------- Admin API ----------

def plan_view(p):
    return {k: p[k] for k in ("folder", "kind", "lang", "library", "busy", "clean", "unmapped", "dirs")} | {
        "moves": [{k: mv[k] for k in ("from", "to", "volume", "special", "duplicate")} | {"torrent": bool(mv["torrent"])}
                  for mv in p["moves"]],
        "duplicates": [{"volume": v, "files": f} for v, f in p["duplicates"].items()]}


@router.get("/api/admin/tidy")
async def tidy_plan():
    """Dry run: what tidying would do, series by series. Nothing moves."""
    plans, _ = await library_plan()
    with core().db() as con:
        restores = con.execute("SELECT COUNT(*) FROM tidy_restore").fetchone()[0]
    shown = [plan_view(p) for p in plans if p["moves"] or p["unmapped"] or p["duplicates"]]
    return {"auto": conf.get("media.rename"), "running": state["running"], "last": state["last"], "restores": restores,
            "series": len(plans), "plans": shown,
            "totals": {"moves": sum(len(p["moves"]) for p in plans),
                       "duplicates": sum(1 for p in plans for mv in p["moves"] if mv["duplicate"]),
                       "unmapped": sum(len(p["unmapped"]) for p in plans),
                       "busy": sum(1 for p in plans if p["busy"] and p["moves"])}}


class TidyRun(BaseModel):
    folders: list[str] = Field(default_factory=list, max_length=2000)


@router.post("/api/admin/tidy")
async def tidy_apply(body: TidyRun, request: Request):
    """Apply the plan (every series, or the folders listed) in the background; GET shows the report."""
    async def job():
        plans, held = await library_plan()
        if body.folders:
            wanted = set(body.folders)
            plans = [p for p in plans if p["folder"] in wanted]
        if not ready.done():  # the page may be gone meanwhile
            ready.set_result(sum(1 for p in plans if p["moves"] and not p["busy"]))
        await run(plans, held)

    async def logged():
        try:
            await guarded(job())
        except Exception as exc:  # noqa: BLE001  report it, never leave the flag up
            if ready.done():
                core().log.warning("tidy: %r", exc)
            else:  # no plan could be made: the person who asked is told
                ready.set_exception(exc)

    if state["running"]:
        raise Running
    ready = asyncio.get_running_loop().create_future()
    _tasks.add(task := asyncio.create_task(logged()))
    task.add_done_callback(_tasks.discard)
    folders = await ready
    core().log.info("library tidy started by %s", request.state.user["username"])
    return {"started": True, "folders": folders}
