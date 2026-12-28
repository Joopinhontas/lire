"""The real spine of a volume, when its file holds the whole jacket (back, spine and front on one wide picture).

The jacket is recognised by the volume's own cover: it is looked for inside every wide picture at either end of the
file. A double page, a logo or an advert does not contain it. Where it is found also says where the spine is: a jacket
is symmetrical, so the spine is centred and goes up to the cover, on whichever side the cover stands (both reading
directions exist). Anything unclear is no jacket: the shelf then draws its own spine (art.py).

Only ZIP archives are read: the pictures of the others would need an extractor. The search runs once per volume, in the
background, the first time somebody opens the series. A series has its real spines or none: one volume without a jacket
and the whole shelf keeps the drawn ones, two styles side by side would look broken."""
import asyncio
import hashlib
import io
import logging
import re
import zipfile
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import httpx
import readers
from PIL import Image, ImageChops, ImageStat

log = logging.getLogger("lire.jackets")

ENDS = 4  # pictures looked at from each end of the file
WIDE = (1.3, 3.4)  # width / height of a jacket, without its flaps to with large ones
THICK = (0.025, 0.2)  # thickness of a spine, for a height of 1
ALIKE = 0.12  # mean difference (0 to 1) under which the cover is the one of the jacket
LARGEST = 80_000_000  # pixels: a picture past this is left alone, the container is small
SIZE = (48, 640)  # of the spine kept
TRIM = 0.09  # of the spine, taken off each side: a scanned cover has lost its bleed, a bit of it would show
PICTURES = (".jpg", ".jpeg", ".png", ".webp")
_looking: dict[tuple, asyncio.Task] = {}  # (reader, series id): the search under way
_unreadable: set[str] = set()  # files Lire cannot open: not tried again before it restarts
_one: tuple | None = None  # (event loop, lock): one series at a time, a jacket is a large picture


def in_order(names):
    return sorted((n for n in names if n.lower().endswith(PICTURES) and "__MACOSX" not in n),
                  key=lambda n: [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", n.lower())])


def opened(archive, name, height=None):
    """A picture of the archive, reduced while it is decoded (a jacket is often 7000 px wide)."""
    image = Image.open(io.BytesIO(archive.read(name)))
    if height:
        image.draft("RGB", (round(image.width * height / image.height), height))
        image = image.convert("RGB").resize((max(1, round(image.width * height / image.height)), height), Image.Resampling.BILINEAR)
    return image


def difference(jacket, cover, x):
    part = jacket.crop((x, 0, x + cover.width, cover.height))
    return sum(ImageStat.Stat(ImageChops.difference(part, cover)).mean) / 765


def find_cover(jacket, cover):
    """(difference, left edge, right edge) of the cover inside the jacket, both 640 px high; edges in px of it."""
    small, best = jacket.resize((round(jacket.width * 0.15), 96), Image.Resampling.BILINEAR), None
    face = cover.resize((max(1, round(cover.width * 0.15)), 96), Image.Resampling.BILINEAR)
    for x in range(small.width - face.width + 1):
        found = difference(small, face, x)
        if best is None or found < best[0]:
            best = (found, x)
    if best is None or best[0] > ALIKE * 1.5:
        return None
    around = round(best[1] / 0.15)
    return min((difference(jacket, cover, x), x, x + cover.width)
               for x in range(max(0, around - 10), min(jacket.width - cover.width, around + 10) + 1))


def spine_box(width, height, left, right):
    """(left, right) of the spine of a jacket whose front cover goes from `left` to `right`, or None when that is no spine."""
    middle = width / 2
    half = left - middle if left + right > width else middle - right
    if not THICK[0] <= 2 * half / height <= THICK[1]:
        return None
    half *= 1 - 2 * TRIM
    return middle - half, middle + half


def spine_of(path):
    """The spine cut from the jacket of a volume (48 x 640, RGB), or None. Raises OSError when the file cannot be read."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = in_order(archive.namelist())
            ends = list(dict.fromkeys(names[:ENDS] + names[-ENDS:]))
            sizes = {}
            for name in ends:
                with archive.open(name) as f, Image.open(f) as image:
                    sizes[name] = image.size
            front = next((n for n in ends[:ENDS] if 0.5 < sizes[n][0] / sizes[n][1] < 0.9), None)
            wide = [n for n in ends if WIDE[0] <= sizes[n][0] / sizes[n][1] <= WIDE[1] and sizes[n][0] * sizes[n][1] <= LARGEST]
            if not front or not wide or sizes[front][0] * sizes[front][1] > LARGEST:
                return None
            cover = opened(archive, front, SIZE[1])
            for name in wide:
                jacket = opened(archive, name, SIZE[1])
                found = find_cover(jacket, cover) if jacket.width > cover.width else None
                box = spine_box(jacket.width, jacket.height, *found[1:]) if found and found[0] <= ALIKE else None
                if box:
                    return jacket.crop((round(box[0]), 0, round(box[1]), jacket.height)).resize(SIZE, Image.Resampling.LANCZOS)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None  # damaged, protected or odd archive: no jacket to show
    return None


# ---------- The spines of a series ----------

def core():
    import main
    return main


def place(rd, volume) -> Path:
    """Where the spine of a volume is kept, for this version of its file. An empty file: it has no jacket."""
    version = dict(parse_qsl(urlsplit(volume["cover"]).query)).get("v", "")
    return core().COVER_DIR / f"{stem(rd, volume)}-{hashlib.sha1(version.encode()).hexdigest()[:12]}.webp"


def stem(rd, volume) -> str:
    return f"jacket-{readers.cover_file_prefix(rd)}{volume['volumeId']}"


def real(rd, volumes):
    """True when every volume has its real spine, False when one has none, None when nobody has looked yet."""
    sizes = []
    for volume in volumes:
        path = place(rd, volume)
        try:
            sizes.append(path.stat().st_size)
        except OSError:
            sizes.append(0 if path.name in _unreadable else None)
    return False if 0 in sizes or not sizes else None if None in sizes else True


def on_disk(rd, volume):
    """The file of a volume inside Lire's own mounts, or None: not mounted, not an archive, or in several files."""
    files = [f.get("filePath") or "" for chapter in volume.get("chapters") or [] for f in chapter.get("files") or []]
    if len(files) != 1 or not files[0].lower().endswith((".cbz", ".zip")):
        return None
    roots = [(rd.root(sh).rstrip("/") + "/", sh["local"]) for sh in core().shelves()]
    root, local = max((r for r in roots if files[0].startswith(r[0])), key=lambda r: len(r[0]), default=(None, None))
    return Path(local) / files[0][len(root):] if root else None


def keep(rd, volume, file):
    import art
    path, out = place(rd, volume), io.BytesIO()
    if file is None:
        _unreadable.add(path.name)
        return False
    try:
        found = spine_of(file)
    except OSError as exc:
        log.info("jacket of %s: %s", file, exc)
        _unreadable.add(path.name)
        return False
    if found:
        found.save(out, "WEBP", quality=82, method=4)
    art.store(path, stem(rd, volume), out.getvalue())
    return bool(found)


async def search(rd, series_id):
    """Look at the files of a series, and stop at the first volume without a jacket."""
    global _one
    loop = asyncio.get_running_loop()
    if _one is None or _one[0] is not loop:
        _one = (loop, asyncio.Lock())
    async with _one[1]:
        try:
            files = {str(v["id"]): on_disk(rd, v) for v in await rd.volumes(series_id)}
            for volume in await core().volume_list(rd, series_id):
                if not place(rd, volume).exists() and not await asyncio.to_thread(keep, rd, volume, files.get(str(volume["volumeId"]))):
                    return
        except (httpx.HTTPError, OSError) as exc:
            log.info("jackets of series %s: %s", series_id, exc)


def look(rd, series_id, volumes) -> bool:
    """Start the search for a series nobody has looked at. True while it runs: the page then asks again."""
    key = (rd.name, str(series_id))
    if real(rd, volumes) is None and key not in _looking:
        _looking[key] = asyncio.create_task(search(rd, series_id))
        _looking[key].add_done_callback(lambda _: _looking.pop(key, None))
    return key in _looking
