"""Turn releases shipped as loose images (one folder per volume) into one CBZ per volume.

Kavita files loose images under a separate series, so a series mixing CBZ packs and image folders shows up
twice. Lire packs the images next to the other volumes and its Kavita libraries skip loose images entirely;
the original files stay where they are so the torrent keeps seeding.
"""
import errno
import hashlib
import itertools
import os
import re
import secrets
import shutil
import time
import zipfile
import zlib
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from parse import ARTICLES, PLAIN_AFTER, VARIANTS, fold, glued_volumes, parse_volumes

IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp"}
ARCHIVES = {".cbz", ".cbr", ".cb7", ".zip", ".rar", ".7z", ".pdf", ".epub"}
# Folders a NAS, a sync tool or a system keeps for itself: what lies in them is no book of the library.
SYSTEM_DIRS = {"#recycle", "#snapshot", "@eadir", "@recycle", "@recently-snapshot", "@tmp", "$recycle.bin", "lost+found",
               "system volume information"}
BOOKS = ARCHIVES | {".mobi", ".azw", ".azw3"}
COVERS = 10  # pictures: as many or fewer beside a book are its covers, not the pages of a volume
# A number a title may hold: an ordinal ('Le 7e Hokage'), or one after an article ('Les 3 ninjas').
TITLE_NUMBER_RE = re.compile(r"(?<!\d)[1-9]\d*(?:er|e?re|e|i?eme|o|n?de|nd|st|rd|th)(?![a-z0-9])"
                             rf"|(?<![a-z0-9])(?<!, )(?:{'|'.join(sorted(ARTICLES))})\s+[1-9]\d*(?![a-z0-9])")
# After such a number, the word that says what it counts: '5e partie', 'La 5 parte', '5th issue'.
COUNTED = (PLAIN_AFTER - VARIANTS.keys()) | {
    "ausgabe", "auflage", "book", "buch", "edicion", "edizione", "episode", "issue", "libro", "livre", "opus", "part", "parte",
    "partie", "print", "printing", "season", "saison", "teil", "tirage", "volumen"}
# unfinished(); the second form is 3.6.0's, in the hidden folder of an audiobook.
LEFT_RE = re.compile(r"(?:.*/)?\.lire-[0-9a-f]{16}(?:/[0-9a-f]{16})?\.part", re.S)
SESSION = secrets.token_hex(8)  # two Lires on one library never write the same temporary file
WRITING: set[Path] = set()  # the temporary files this process is writing (completed.sweep)


def hidden(rel) -> bool:
    """A path (relative to its shelf or folder) nobody should tidy: '._x.cbz', '.stversions/', '#recycle/'..."""
    return any(p.startswith(".") or p.lower() in SYSTEM_DIRS for p in PurePosixPath(rel).parts)


UNREAD: dict[str, list] = {}  # {look and path: [first failure, last one, how many]}, until it is read; importer keeps it
DROPPED = 900  # seconds: a share that drops calls answers again before
LOST = 86400  # a disk that fails for a whole day will not come back by itself: Lire goes on without what it hides
APART = 7 * 3600  # two failures further apart are not one that lasts: what waits is tried again every six hours at least


class Unread(OSError):
    """What Lire cannot read in the library. `lasts`: for how long it has failed, for ever when its rights say so."""
    lasts: float = 0


def unread(path, exc: OSError, look="list ", refusable=True) -> Unread:
    """One more failure of a path, and since when. `look`: what failed."""
    err = Unread(exc.errno, exc.strerror, str(path))
    if refusable and exc.errno in (errno.EACCES, errno.EPERM) and not os.access(path, os.R_OK):
        err.lasts = float("inf")
        return err
    now, seen = time.time(), UNREAD.get(look + str(path))
    # The sweep of every day lists the folders: one given up is still failing, however long nobody asked for it.
    kept = seen and look == "list " and seen[1] - seen[0] > LOST
    if not seen or now < seen[1] or (now - seen[1] > APART and not kept):
        seen = UNREAD[look + str(path)] = [now, now, 0]
    seen[1:] = now, seen[2] + 1
    if seen[2] >= 5:
        err.lasts = seen[1] - seen[0]
    return err


def was_read(path, look="list "):
    UNREAD.pop(look + str(path), None)


def files_under(folder, sure=False) -> list[str]:
    """Every file under a folder, as sorted paths relative to it. Folders that are links, or that cannot be read, are
    not entered; `sure`: one that cannot be read, but a hidden one, is an error, for who acts on what is not there; not
    when Lire has no right to it, or after a day (LOST). A book listed is there, even when nothing more can be known of
    it. One look per folder: a library of thousands of series is read in seconds."""
    out, todo = [], [("", str(folder))]
    while todo:
        rel, path = todo.pop()
        try:
            with os.scandir(path) as found:
                entries = list(found)
            was_read(path)
        except OSError as exc:
            if sure and not hidden(rel) and not isinstance(exc, FileNotFoundError):
                if (lost := unread(path, exc, refusable=bool(rel))).lasts < LOST:
                    raise lost from exc
            continue
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    todo.append((f"{rel}{e.name}/", e.path))
                elif e.is_file():
                    out.append(rel + e.name)
                if UNREAD:
                    was_read(e.path, "stat ")
            except OSError as exc:  # a link that leads to itself: the others still count
                if sure and not hidden(rel + e.name) and exc.errno != errno.ELOOP:
                    if Path(e.name).suffix.lower() in BOOKS:
                        out.append(rel + e.name)
                    elif (lost := unread(e.path, exc, "stat ")).lasts < LOST:
                        raise lost from exc
                continue
    return sorted(out)


def is_taken(path) -> bool:
    """The name is in use. Unlike os.path.lexists, a disk that fails is an error, not a free name."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


def put_in_place(part: Path, dst: Path):
    """A finished temporary file takes its name, if it is free. A hard link never replaces a file, whoever wrote it a
    moment ago; where the disk makes none, one look comes before the rename."""
    try:
        os.link(part, dst)
    except FileExistsError:
        raise
    except OSError:
        if is_taken(dst):
            raise FileExistsError(dst) from None
        part.rename(dst)
    else:
        part.unlink()


def digest(text: str) -> str:
    return hashlib.sha1(text.encode(errors="surrogateescape")).hexdigest()[:16]


def unfinished(dst: Path) -> Path:
    """The temporary name of a file being written in the library: short, hidden, and Lire's own (completed.sweep)."""
    return dst.with_name(f".lire-{digest(SESSION + dst.name)}.part")


@contextmanager
def writing(part: Path):
    """Around the writing of a temporary file: nothing of it stays behind when it stops midway."""
    WRITING.add(part)
    try:
        yield part
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    finally:
        WRITING.discard(part)


def own_copy(rel) -> bool:
    """A temporary file of Lire: finished under its own name or never, so nothing waits for it."""
    return bool(LEFT_RE.fullmatch(str(rel)))


def natural_key(path: Path):
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", path.name)]


def image_dirs(root: Path, known=(), unread=None):
    """Folders holding images and no archive, with their images in reading order. A link to a folder counts for its own
    files, nothing below it is looked at. `known`: the pages the client says are there; a folder of them that is there,
    and that is not listed, is a share that answered with an empty one. `unread` gets each (path, error) of what could
    not be read, instead of an error for all."""
    if not root.is_dir():
        return
    found: dict[Path, list] = {}
    unread = [] if unread is None else unread
    todo = [(root, False)]
    while todo:
        folder, linked = todo.pop()
        try:
            with os.scandir(folder) as listed:
                entries = list(listed)
        except OSError as exc:
            if folder == root:
                raise
            if not isinstance(exc, FileNotFoundError) and not hidden(folder.relative_to(root)):
                unread.append((folder, exc))
            continue
        for e in entries:
            try:
                if e.is_dir():
                    if not linked:
                        todo.append((folder / e.name, e.is_symlink()))
                elif e.is_file():
                    found.setdefault(folder, []).append(folder / e.name)
            except OSError as exc:
                if exc.errno != errno.ELOOP and not hidden((folder / e.name).relative_to(root)):
                    unread.append((folder / e.name, exc))
    for page in {page.parent: page for page in known if page.parent not in found}.values():
        # The disk may spell the folder its own way (accents, case): it is then listed under another name.
        if page.parent == page.parent.resolve() and is_taken(page) and not any(os.path.samefile(page.parent, f) for f in found):
            unread.append((page.parent, OSError(errno.EIO, "listed without its pages", str(page.parent))))
    for folder, files in sorted(found.items(), key=lambda item: (item[0] != root, natural_key(item[0]))):
        images = [f for f in files if f.suffix.lower() in IMAGES]
        if images and not any(f.suffix.lower() in ARCHIVES for f in files):
            yield folder, sorted(images, key=natural_key)


def named_volume(name: str):
    """The volume a folder says it is ('Tome 64', 'Kingdom T07'), None for a bare number, chapters or a range."""
    volumes, chapters_only, _ = parse_volumes(name)
    return next(iter(volumes)) if len(volumes) == 1 and not chapters_only else None


class Pages(NamedTuple):
    folder: str  # from the folder of the download
    volumes: tuple  # one, or those of 'T01T02'
    special: str | None  # the name of pages proven to be no volume
    images: list


def stated(name: str) -> tuple:
    """The volumes a folder of pages says it holds: 'Tome 64', 'T01T02'; () for a bare number, chapters or a range."""
    volume = named_volume(name)
    if volume is not None:
        return (volume,)
    glued = glued_volumes(name)
    return glued if parse_volumes(name)[0] == set(glued) else ()


def volumes_of_book(stem: str) -> tuple:
    """The volume a book beside loose pages is, by its name; none for a special ('Gunnm SP01 - Artbook')."""
    return () if re.search(r" SP\d", stem) else stated(stem) or (lone_number(stem),)


def volume_dirs(root: Path, reads=None, known=()):
    """Each volume shipped as images: one folder of pages, or one folder per volume holding one folder per chapter
    ('Tome 70/Chapitre 758/01.jpg'). `reads` (tidy.folder_reader): whether a folder is proven to be no volume of the
    series, the title it says besides, and its name as a special; without it, any number is a volume. A title that comes
    with a volume the series has under its own name in the same download is another one, all of it. A few pictures beside
    the book of the same volume are its covers. `known`: see image_dirs. Once every volume that was wholly read is given,
    the first error of the others is raised."""
    groups: dict[Path, tuple[tuple, list]] = {}
    unread: list[tuple[Path, OSError]] = []
    for folder, images in image_dirs(root, known, unread):
        inside = [folder, *(p for p in folder.parents if p == root or root in p.parents)]
        home = next((p for p in inside if any(stated(p.name))), None)  # the nearest that names its volume, 'T00' none
        volumes = stated(home.name) if home else (lone_number(folder.name),)
        if volumes == (None,) or (home and home != folder and len(parse_volumes(folder.name)[0]) > 1):
            continue
        groups.setdefault(home or folder, (volumes, []))[1].append((folder, images))
    read = {home: reads(home.relative_to(root.parent), volumes[0]) if reads else (False, "", None)
            for home, (volumes, _) in groups.items()}
    own = {volumes for home, (volumes, _) in groups.items() if read[home][:2] == (False, "")}
    others = {read[home][1] for home, (volumes, _) in groups.items() if volumes in own} - {""}
    books = [PurePosixPath(rel) for rel in files_under(root) if PurePosixPath(rel).suffix.lower() in BOOKS and not hidden(rel)]
    for home, (volumes, parts) in sorted(groups.items(), key=lambda group: group[1][0]):  # stable: first folder first
        rel = PurePosixPath(home.relative_to(root).as_posix())
        special, title, name = read[home]
        if any(home == path or home in path.parents for path, _ in unread) or (unread and title and not special):
            continue  # a page of it may be missing, or the volume that tells it is another title
        special = name if special or title in others else None
        if sum(len(images) for _, images in parts) <= COVERS and any(rel in book.parents or (
                not special and volumes == volumes_of_book(book.stem)) for book in books):
            continue
        parts.sort(key=lambda part: [natural_key(home.joinpath(p)) for p in part[0].relative_to(home).parts])
        yield Pages(str(rel), volumes, special, [i for _, images in parts for i in images])
    if unread:
        raise unread[0][1]


def in_a_title(name: str) -> bool:
    """The number starts a phrase of a title: 'Le 7e Hokage' (though 'Hokage' is an edition too), 'Les 3 ninjas'. Not
    '5e tome', nor 'Kumo, Les 12 - Fleur'."""
    text = re.sub(r"[._]", " ", fold(name))
    number = TITLE_NUMBER_RE.search(text)
    word = re.match(r"\s*([a-z]{2,})", text[number.end():]) if number else None
    return bool(word) and word[1] not in COUNTED


def lone_number(name: str):
    """The one number of a name that is no chapter, list or range, whatever it counts."""
    volumes, chapters_only, _ = parse_volumes(name)
    if volumes or chapters_only:
        return next(iter(volumes)) if len(volumes) == 1 and not chapters_only else None
    match = re.fullmatch(r"\D*?0*(\d{1,3})\D*", name)
    return int(match.group(1)) if match else None


def volume_of(name: str):
    """Single volume number named by a folder ('Tome 64', 'T07', '12'); None for chapters, ranges or a number that is
    part of a title."""
    return None if not parse_volumes(name)[0] and in_a_title(name) else lone_number(name)


def volume_name(series: str, volume: int, ext: str = ".cbz", width: int = 2) -> str:
    """Clean file name of one volume, the one Kavita reads best (checked against Kavita's Parser.cs):
    'One Piece T01.cbz' is matched by MangaSeriesRegex `(?<Series>.+?):? (\\b|_|-)(t\\d+|tome(\\b|_)\\d+)`, by
    MangaVolumeRegex `(?<Series>.*)(\\b|_)((S|T)(?<Volume>\\d+)(\\b|_))` and, for comics, by ComicSeriesRegex
    `(?<Series>.+?)\\s?(\\b|_|-)\\s?((vol|tome|t)\\.?)(?<Volume>\\d+(-\\d+)?)`. A series ending in a digit gets
    'Kaiju No. 8 Tome 01.cbz': after 'T01' the MangaChapterRegex rule for 'Hinowa ga CRUSH! 018' reads the trailing
    8 as a chapter, and its `(?![\\s_]*-?[\\s_]*(?:vol(?:ume)?|tome)(?![a-zA-Z]))` lookahead only spares 'Tome'."""
    marker = "Tome " if series[-1:].isdigit() else "T"
    return f"{series} {marker}{volume:0{width}d}{ext}"


def glued_name(series: str, volumes, ext: str = ".cbz") -> str:
    """The clean name of 'T01T02', which readers take for a special: 'One Piece Tome 01-02.cbz' is both volumes for Kavita
    and for Lire. Three that do not follow each other ('T01T03T05') have no such name."""
    if len(volumes) == 2 or volumes[-1] - volumes[0] == len(volumes) - 1:
        return f"{series} Tome {volumes[0]:02d}-{volumes[-1]:02d}{ext}"
    return f"{series} {''.join(f'T{v:02d}' for v in volumes)}{ext}"


def checksum(path: Path) -> int:
    crc = 0
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            crc = zlib.crc32(block, crc)
    return crc


def packed_as(images, archives, special=None) -> Path | None:
    """The CBZ Lire made of these pages, whatever its name (the user may have renamed it): the size of each, then the
    first and the last themselves. `archives`: {path: its volumes}. One that cannot be read is what its name
    says: the caller knows its volumes. It is an error for a special of that name, and for a day (LOST) when it has none."""
    sizes = [image.stat().st_size for image in images]
    for path, held in archives.items():
        if path.suffix.lower() != ".cbz":
            continue
        try:
            if not 0 < path.stat().st_size - sum(sizes) <= 1000 * (len(sizes) + 1):  # pages are stored as they are
                continue
            with zipfile.ZipFile(path) as archive:
                pages = archive.infolist()
            was_read(path, "read ")
        except (FileNotFoundError, zipfile.BadZipFile):
            continue
        except OSError as exc:
            lost = unread(path, exc, "read ")
            named = held or re.search(r" SP\d", path.stem)
            if special and path.stem.split("+")[0] == special or not named and lost.lasts < LOST:
                raise lost from exc
            continue
        if [p.file_size for p in pages] == sizes and all(pages[n].CRC == checksum(images[n]) for n in (0, -1)):
            return path
    return None


def full(exc) -> bool:
    return isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT)


def free_name(folder: Path, name: str) -> Path:
    """'<name>.cbz', then '<name>+2.cbz', as tidy names a second file."""
    names = (f"{name}{'' if n == 1 else f'+{n}'}.cbz" for n in itertools.count(1))
    return next(folder / n for n in names if not is_taken(folder / n))


def pack_images(content: Path, series_dir: Path, series: str, holds=None, reads=None, done=frozenset(),
                packed=lambda folder: None, made=None, known=()) -> list[str]:
    """Write '<series> T<nn>.cbz' for every volume shipped as images the series has no archive for yet. `holds`: the
    volumes an archive of the series stands for, from its name (tidy.volumes_held); a half volume or an artbook is not
    the volume. `reads`: see volume_dirs; what is proven to be no volume is packed as a special, no reader lists loose
    images. `done`: folders packed before, whose volume may be deleted since; `packed` is told of each one that now is.
    A page keeps no date a zip cannot write (before 1980), and nothing unfinished stays behind. A volume that fails does
    not hold back the others; `made` is filled as they are written. `known`: see image_dirs."""
    holds = holds or (lambda stem: {volume_of(stem)} - {None})
    made = [] if made is None else made
    have, archives, failed = set(), None, None
    try:
        for folder, volumes, special, images in volume_dirs(content, reads, known):
            if folder in done:
                continue
            if archives is None:  # what the series has, looked at only when there are pages to pack
                archives = {series_dir / rel: holds(Path(rel).stem) for rel in files_under(series_dir, sure=True)
                            if Path(rel).suffix.lower() in ARCHIVES and not hidden(rel)}
                have = set().union(*archives.values())
            try:
                if twin := packed_as(images, archives, special):
                    if not (special and archives[twin]):  # an artbook that took a number (3.6.0): both come back once it is deleted
                        packed(folder)
                    continue
                if special:
                    target = free_name(series_dir, special)
                else:
                    target = series_dir / (glued_name(series, volumes) if len(volumes) > 1 else
                                           volume_name(series, volumes[0], width=3 if volumes[0] >= 100 else 2))
                    if have.issuperset(volumes) or is_taken(target):
                        continue
                if shutil.disk_usage(series_dir).free < sum(image.stat().st_size for image in images):
                    raise OSError(errno.ENOSPC, "not enough room for", str(target))  # known before writing for nothing
                with writing(unfinished(target)) as partial:
                    with zipfile.ZipFile(partial, "w", zipfile.ZIP_STORED, strict_timestamps=False) as archive:
                        for index, image in enumerate(images, 1):
                            archive.write(image, f"{index:04d}{image.suffix.lower()}")
                    put_in_place(partial, target)
            except Exception as exc:  # noqa: BLE001
                if full(exc):
                    raise
                failed = failed or exc
                continue
            archives[target] = set() if special else set(volumes)
            have |= archives[target]
            packed(folder)
            made.append(target.name)
    except OSError as exc:
        failed = exc if full(exc) else failed or exc
    if failed:
        raise failed
    return made
