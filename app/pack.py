"""Turn releases shipped as loose images (one folder per volume) into one CBZ per volume.

Kavita files loose images under a separate series, so a series mixing CBZ packs and image folders shows up
twice. Lire packs the images next to the other volumes and its Kavita libraries skip loose images entirely;
the original files stay where they are so the torrent keeps seeding.
"""
import errno
import os
import re
import shutil
import zipfile
from pathlib import Path, PurePosixPath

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


def hidden(rel) -> bool:
    """A path (relative to its shelf or folder) nobody should tidy: '._x.cbz', '.stversions/', '#recycle/'..."""
    return any(p.startswith(".") or p.lower() in SYSTEM_DIRS for p in PurePosixPath(rel).parts)


def files_under(folder) -> list[str]:
    """Every file under a folder, as sorted paths relative to it. Folders that are links, or that cannot be read, are
    not entered. One look per folder: a library of thousands of series is read in seconds."""
    out, todo = [], [("", str(folder))]
    while todo:
        rel, path = todo.pop()
        try:
            with os.scandir(path) as found:
                entries = list(found)
        except OSError:
            continue
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    todo.append((f"{rel}{e.name}/", e.path))
                elif e.is_file():
                    out.append(rel + e.name)
            except OSError:  # a link that leads to itself: the others still count
                continue
    return sorted(out)


def natural_key(path: Path):
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", path.name)]


def image_dirs(root: Path):
    """Folders holding images and no archive, with their images in reading order."""
    if not root.is_dir():
        return
    for folder in [root, *sorted((d for d in root.rglob("*") if d.is_dir()), key=natural_key)]:
        files = [f for f in folder.iterdir() if f.is_file()]
        images = [f for f in files if f.suffix.lower() in IMAGES]
        if images and not any(f.suffix.lower() in ARCHIVES for f in files):
            yield folder, sorted(images, key=natural_key)


def named_volume(name: str):
    """The volume a folder says it is ('Tome 64', 'Kingdom T07'), None for a bare number, chapters or a range."""
    volumes, chapters_only, _ = parse_volumes(name)
    return next(iter(volumes)) if len(volumes) == 1 and not chapters_only else None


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


def volume_dirs(root: Path):
    """(volume numbers, images in reading order) of each volume shipped as images: one folder of pages, or one folder per
    volume holding one folder per chapter ('Tome 70/Chapitre 758/01.jpg'). A few pictures beside the book of the same
    volume are its covers."""
    groups: dict[Path, tuple[tuple, list]] = {}
    for folder, images in image_dirs(root):
        inside = [folder, *(p for p in folder.parents if p == root or root in p.parents)]
        home = next((p for p in inside if any(stated(p.name))), None)  # the nearest that names its volume, 'T00' none
        volumes = stated(home.name) if home else (volume_of(folder.name),)
        if volumes == (None,) or (home and home != folder and len(parse_volumes(folder.name)[0]) > 1):
            continue
        groups.setdefault(home or folder, (volumes, []))[1].append((folder, images))
    books = [PurePosixPath(rel) for rel in files_under(root) if PurePosixPath(rel).suffix.lower() in BOOKS and not hidden(rel)]
    for home, (volumes, parts) in sorted(groups.items(), key=lambda group: group[1][0]):  # stable: first folder first
        rel = PurePosixPath(home.relative_to(root).as_posix())
        if sum(len(images) for _, images in parts) <= COVERS and any(
                rel in book.parents or volumes == volumes_of_book(book.stem) for book in books):
            continue
        parts.sort(key=lambda part: [natural_key(home.joinpath(p)) for p in part[0].relative_to(home).parts])
        yield volumes, [image for _, images in parts for image in images]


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


def pack_images(content: Path, series_dir: Path, series: str, holds=None) -> list[str]:
    """Write '<series> T<nn>.cbz' for every volume shipped as images the series has no archive for yet. `holds`: the
    volumes an archive of the series stands for, from its name (tidy.volumes_held); a half volume or an artbook is not
    the volume. A page keeps no date a zip cannot write (before 1980), and nothing unfinished stays behind."""
    holds = holds or (lambda stem: {volume_of(stem)} - {None})
    have = set()
    for archive in series_dir.rglob("*"):
        if archive.suffix.lower() in ARCHIVES and not hidden(archive.relative_to(series_dir)) and archive.is_file():
            have |= holds(archive.stem)
    made = []
    for volumes, images in volume_dirs(content):
        target = series_dir / (glued_name(series, volumes) if len(volumes) > 1 else
                               volume_name(series, volumes[0], width=3 if volumes[0] >= 100 else 2))
        if have.issuperset(volumes) or target.exists():
            continue
        if shutil.disk_usage(series_dir).free < sum(image.stat().st_size for image in images):
            raise OSError(errno.ENOSPC, "not enough room for", str(target))  # known before writing for nothing
        partial = target.with_name(target.name + ".part")
        try:
            with zipfile.ZipFile(partial, "w", zipfile.ZIP_STORED, strict_timestamps=False) as archive:
                for index, image in enumerate(images, 1):
                    archive.write(image, f"{index:04d}{image.suffix.lower()}")
            partial.replace(target)
        except BaseException:
            partial.unlink(missing_ok=True)  # a '.part' left there would read as a download under way for ever
            raise
        have |= set(volumes)
        made.append(target.name)
    return made
