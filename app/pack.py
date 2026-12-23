"""Turn releases shipped as loose images (one folder per volume) into one CBZ per volume.

Kavita files loose images under a separate series, so a series mixing CBZ packs and image folders shows up
twice. Lire packs the images next to the other volumes and its Kavita libraries skip loose images entirely;
the original files stay where they are so the torrent keeps seeding.
"""
import re
import zipfile
from pathlib import Path

from parse import parse_volumes

IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp"}
ARCHIVES = {".cbz", ".cbr", ".cb7", ".zip", ".rar", ".7z", ".pdf", ".epub"}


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


def volume_dirs(root: Path):
    """(volume number, images in reading order) of each volume shipped as images: one folder of pages, or one
    folder per volume holding one folder per chapter ('Tome 70/Chapitre 758/01.jpg')."""
    groups: dict[Path, tuple[int, list]] = {}
    for folder, images in image_dirs(root):
        inside = [folder, *(p for p in folder.parents if p == root or root in p.parents)]
        home = next((p for p in inside if named_volume(p.name)), None)  # the nearest that names its volume
        volume = named_volume(home.name) if home else volume_of(folder.name)
        if volume is None or (home and home != folder and len(parse_volumes(folder.name)[0]) > 1):
            continue
        groups.setdefault(home or folder, (volume, []))[1].append((folder, images))
    for home, (volume, parts) in sorted(groups.items(), key=lambda group: group[1][0]):  # stable: first folder first
        parts.sort(key=lambda part: [natural_key(home.joinpath(p)) for p in part[0].relative_to(home).parts])
        yield volume, [image for _, images in parts for image in images]


def volume_of(name: str):
    """Single volume number named by a folder ('Tome 64', 'T07', '12'); None for chapters or ranges."""
    volumes, chapters_only, _ = parse_volumes(name)
    if chapters_only:
        return None
    if len(volumes) == 1:
        return next(iter(volumes))
    if volumes:
        return None
    match = re.fullmatch(r"\D*?0*(\d{1,3})\D*", name)
    return int(match.group(1)) if match else None


def volume_name(series: str, volume: int, ext: str = ".cbz", width: int = 2) -> str:
    """Clean file name of one volume, the one Kavita reads best (checked against Kavita's Parser.cs):
    'One Piece T01.cbz' is matched by MangaSeriesRegex `(?<Series>.+?):? (\\b|_|-)(t\\d+|tome(\\b|_)\\d+)`, by
    MangaVolumeRegex `(?<Series>.*)(\\b|_)((S|T)(?<Volume>\\d+)(\\b|_))` and, for comics, by ComicSeriesRegex
    `(?<Series>.+?)\\s?(\\b|_|-)\\s?((vol|tome|t)\\.?)(?<Volume>\\d+(-\\d+)?)`. A series ending in a digit gets
    'Kaiju No. 8 Tome 01.cbz': after 'T01' the MangaChapterRegex rule for 'Hinowa ga CRUSH! 018' reads the trailing
    8 as a chapter, and its `(?![\\s_]*-?[\\s_]*(?:vol(?:ume)?|tome)(?![a-zA-Z]))` lookahead only spares 'Tome'."""
    marker = "Tome " if series[-1:].isdigit() else "T"
    return f"{series} {marker}{volume:0{width}d}{ext}"


def pack_images(content: Path, series_dir: Path, series: str) -> list[str]:
    """Write '<series> T<nn>.cbz' for every volume shipped as images the series has no archive for yet."""
    have = set()
    for archive in series_dir.rglob("*"):
        if archive.is_file() and archive.suffix.lower() in ARCHIVES:
            have |= parse_volumes(archive.stem)[0]
    made = []
    for volume, images in volume_dirs(content):
        if volume in have:
            continue
        target = series_dir / volume_name(series, volume, width=3 if volume >= 100 else 2)
        partial = target.with_name(target.name + ".part")
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_STORED) as archive:
            for index, image in enumerate(images, 1):
                archive.write(image, f"{index:04d}{image.suffix.lower()}")
        partial.replace(target)
        have.add(volume)
        made.append(target.name)
    return made
