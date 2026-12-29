"""Artwork of the shelf: the cover of a series or of one volume, the spine drawn from it, and the blurred swatch that
lights the room. All three come from the same small WebP, fetched once from the reader and kept on disk; the spine and
the swatch are made from it on demand (a few KB each).

Every spine is laid out the same way, so a shelf looks like one collection: a plain colour taken from the cover, dark
enough for white text, and a small picture at the top. The page writes the title and the number on it (rayon.js). When
the files hold the whole jackets, the real spines are shown instead, for the whole series (jackets.py).

A series page shows every volume at once: its strips travel together, on sheets of SHEET volumes (`spines`), one
request instead of one per volume. The id of a picture is in the query of its address, never in the path: security
tools in front of Lire (CrowdSec's http-crawl-non_statics...) count the different paths a visitor asks for, take a
page of covers for a robot, and lock the reader out of the whole server.

Also `Covers`, which finds the artwork of a download from its folder: a torrent only knows where it saves."""
import asyncio
import colorsys
import hashlib
import io
import re
import secrets
import time
from urllib.parse import parse_qsl, urlsplit

import httpx
import jackets
import kinds
import readers
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response
from PIL import Image, ImageFilter

router = APIRouter()
SHAPES = ("spine", "glow")
STRIP = (72, 272)  # a drawn spine: its picture, and enough plain colour under it for the page to stretch
PICTURE = (7, 20, 58, 186)  # x, y, width and height of the picture on it
STYLE = "2"  # part of the version of every spine: raised when they are drawn differently
SHEET = 60  # strips per sheet: 60 are 4560 px wide, far under what WebP and browsers take
EDGE = 2  # px repeated on each side of a strip on a sheet: scaled down, a spine never shows its neighbour's colour
_gate: tuple | None = None  # (event loop, semaphore)
_folders: dict[tuple, tuple[float, dict]] = {}


def core():
    import main
    return main


def db():
    return core().db()


def gate() -> asyncio.Semaphore:
    """Three images at once at most: a long series asks for all its spines together, and the container is small."""
    global _gate
    loop = asyncio.get_running_loop()
    if _gate is None or _gate[0] is not loop:
        _gate = (loop, asyncio.Semaphore(3))
    return _gate[1]


def contrast_with_white(colour) -> float:
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in colour)
    return 1.05 / (0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05)


def tone(cover):
    """The colour of a spine: the main hue of its cover, dark enough for white text (5.5:1). Grey when the cover has
    none. Skin counts little, or every manga would be beige."""
    weight, total = [0.0] * 24, [[0.0, 0.0, 0.0] for _ in range(24)]
    data = cover.resize((28, 40), Image.Resampling.BOX).tobytes()
    for i in range(0, len(data), 3):
        h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in data[i:i + 3]))
        if s < 0.25 or v < 0.15:
            continue
        w, k = s * v * (0.25 if 0.02 < h < 0.12 and s < 0.6 else 1), int(h * 24) % 24
        weight[k] += w
        for j, x in enumerate((h, s, v)):
            total[k][j] += w * x
    h, s, v = 0.0, 0.0, 0.22
    if sum(weight) > 0.03 * len(data) / 3:
        k = max(range(24), key=lambda i: weight[i] + 0.5 * (weight[i - 1] + weight[(i + 1) % 24]))
        h, s, v = (x / weight[k] for x in total[k])
        s, v = min(0.78, max(0.45, s)), min(0.62, max(0.34, v * 0.8))
    while contrast_with_white(colorsys.hsv_to_rgb(h, s, v)) < 5.5:
        v *= 0.96
    return tuple(round(255 * x) for x in colorsys.hsv_to_rgb(h, s, v))


def best_part(cover):
    """The box of the cover shown on the spine: where there is most skin with something drawn on it, so a face when there
    is one, else the middle. The top of a cover is avoided, titles are there; so is flat white, most of them are."""
    high = 60
    wide = max(1, round(high * cover.width / cover.height))
    small = cover.resize((wide, high), Image.Resampling.BILINEAR).tobytes()
    tall = high // 2
    part = min(wide, max(1, round(tall * PICTURE[2] / PICTURE[3])))
    column = [[0.0] * wide for _ in range(high + 1)]  # sums from the top, to weigh a box at once
    drawn = [[0.0] * wide for _ in range(high + 1)]  # how much changes from one pixel to the next: a plain background, little
    for y in range(high):
        for x in range(wide):
            at = 3 * (y * wide + x)
            h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in small[at:at + 3]))
            skin = 1 if 0.015 < h < 0.12 and 0.12 < s < 0.62 and v > 0.5 else -1 if s < 0.12 and v > 0.85 else 0
            column[y + 1][x] = column[y][x] + skin
            drawn[y + 1][x] = drawn[y][x] + (sum(abs(small[at + i] - small[at + i - 3]) for i in range(3)) / 765 if x else 0)

    def worth(box):
        x, y = box
        skin, lines = (sum(kept[y + tall][i] - kept[y][i] for i in range(x, x + part)) / (part * tall) for kept in (column, drawn))
        return skin + 1.2 * min(1, lines / 0.08) - 0.0013 * abs(x + part / 2 - wide / 2) - 0.0004 * abs(y + tall / 2 - 28)

    x, y = max(((x, y) for y in range(12, high - tall - 2, 2) for x in range(wide - part + 1)), key=worth)
    k = cover.height / high
    return round(x * k), round(y * k), max(round(x * k) + 1, min(cover.width, round((x + part) * k))), round((y + tall) * k)


def cut(content: bytes, shape: str) -> bytes:
    """The spine drawn from a cover (STRIP), or the swatch behind the page (24 x 36)."""
    with Image.open(io.BytesIO(content)) as image:
        image = image.convert("RGB")
        if shape == "glow":
            image = image.resize((24, 36), Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(2))
        else:
            x, y, *size = PICTURE
            spine = Image.new("RGB", STRIP, tone(image))
            spine.paste(image.crop(best_part(image)).resize(size, Image.Resampling.LANCZOS), (x, y))
            image = spine
        out = io.BytesIO()
        image.save(out, "WEBP", quality=80 if shape == "spine" else 72, method=4)
    return out.getvalue()


def store(path, stem, data):
    """Write a file of the cover folder, dropping the older versions of the same picture."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for old in path.parent.glob(f"{stem}-*.webp"):
        old.unlink(missing_ok=True)
    tmp = path.with_suffix(f".{secrets.token_hex(4)}.tmp")  # two readers may draw the same picture at once
    tmp.write_bytes(data)
    tmp.replace(path)


async def made(stem, v, shape, fetch):
    """The file of one picture in one shape, made when it is not on disk yet. Raises when there is no artwork."""
    m = core()
    version = hashlib.sha1(v.encode()).hexdigest()[:12]
    full = m.COVER_DIR / f"{stem}-{version}.webp"
    path = m.COVER_DIR / f"{shape}-{stem}-{version}.webp" if shape in SHAPES else full
    if shape == "spine":
        path = path.with_name(f"spine-{stem}-{hashlib.sha1(f'{v}#{STYLE}'.encode()).hexdigest()[:12]}.webp")
    if not path.exists():
        async with gate():
            if not full.exists():
                store(full, stem, await asyncio.to_thread(m.make_thumbnail, await fetch()))
            if path != full and not path.exists():
                store(path, f"{shape}-{stem}", await asyncio.to_thread(cut, full.read_bytes(), shape))
    return path


def sent(path, lasting):
    kept = "private, max-age=31536000, immutable" if lasting else "private, max-age=600"
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": kept})


async def picture(stem, v, shape, fetch):
    """One picture, as an answer. 404 when there is no artwork."""
    try:
        return sent(await made(stem, v, shape, fetch), v and v != "none")
    except (httpx.HTTPError, OSError) as exc:
        raise HTTPException(404) from exc


# ---------- The strips of a whole series ----------

def sheet_version(volumes, real) -> str:
    """What the sheets of a series were drawn from: its volumes, in order, and the version of each cover."""
    drawn = "jackets" if real else STYLE
    return hashlib.sha1("|".join([drawn, *(v["cover"] for v in volumes)]).encode()).hexdigest()[:12]


def place_strips(series_id, rd, volumes):
    """Tell each volume of a series where its spine is: `src` (its sheet), `w` and `x` (background-size and
    background-position, in % of the spine), and `real` when it is the one of its jacket."""
    real = bool(jackets.real(rd, volumes))
    if len(volumes) < 2 and not real:  # a lone book keeps the spine of its own cover
        return volumes
    version, extra = sheet_version(volumes, real), "&r=komga" if rd.name == "komga" else ""
    spine = (jackets.SIZE if real else STRIP)[0]
    cell = spine + 2 * EDGE
    for i, volume in enumerate(volumes):
        page, at = divmod(i, SHEET)
        width = cell * min(SHEET, len(volumes) - page * SHEET)
        volume["strip"] = {"src": f"/api/cover/spines?id={series_id}&v={version}&p={page}{extra}", "real": real,
                           "w": round(100 * width / spine, 3), "x": round(100 * (at * cell + EDGE) / (width - spine), 4)}
    return volumes


def lay_out(paths, size=STRIP) -> bytes:
    """The spines side by side, each with its edges repeated. No file: left transparent (the page has a plain colour
    behind)."""
    wide, high = size
    cell = wide + 2 * EDGE
    sheet = Image.new("RGBA", (cell * len(paths), high))
    for i, path in enumerate(paths):
        if path is None:
            continue
        with Image.open(path) as strip:
            strip = strip.convert("RGBA")
            for x, at in ((0, 0), (wide - 1, EDGE + wide)):
                sheet.paste(strip.crop((x, 0, x + 1, high)).resize((EDGE, high)), (i * cell + at, 0))
            sheet.paste(strip, (i * cell + EDGE, 0))
    out = io.BytesIO()
    sheet.save(out, "WEBP", quality=80, method=4)
    return out.getvalue()


@router.get("/api/cover/spines")
async def spines(id: str, v: str = "", p: int = Query(default=0, ge=0, le=999), r: str = ""):
    """One sheet of the spines of a series (place_strips says where each one is)."""
    m, rd = core(), readers.cover_reader(r)
    if not rd.valid_id(id) or not re.fullmatch(r"[0-9a-f]{12}", v):
        raise HTTPException(404)
    stem = f"sheet-{readers.cover_file_prefix(rd)}{id}-{p}"
    path = m.COVER_DIR / f"{stem}-{v}.webp"
    if path.exists():
        return sent(path, True)
    try:
        volumes = await m.volume_list(rd, id)
    except httpx.HTTPError as exc:
        raise HTTPException(404) from exc
    page = volumes[p * SHEET:(p + 1) * SHEET]
    real = bool(jackets.real(rd, volumes))
    if sheet_version(volumes, real) != v or not page:  # the series changed since the page was drawn: it asks again
        raise HTTPException(404)

    async def strip(volume):
        if real:
            return jackets.place(rd, volume)
        query = dict(parse_qsl(urlsplit(volume["cover"]).query))

        async def fetch():
            return (await rd.volume_cover(volume["volumeId"]))[0]

        try:
            return await made(volume_stem(rd, volume["volumeId"]), query.get("v", ""), "spine", fetch)
        except (httpx.HTTPError, OSError):
            return None

    paths = await asyncio.gather(*map(strip, page))
    data = await asyncio.to_thread(lay_out, paths, jackets.SIZE if real else STRIP)
    if None in paths:  # a cover missing for now: shown without it, not kept
        return Response(data, media_type="image/webp", headers={"Cache-Control": "private, max-age=600"})
    store(path, stem, data)
    return sent(path, True)


# ---------- One picture ----------

def volume_stem(rd, volume_id) -> str:
    return f"vol-{readers.cover_file_prefix(rd)}{volume_id}"


@router.get("/api/cover/series")
async def series_cover(id: str, v: str = "", r: str = "", s: str = ""):
    """Cover of a series as a small WebP, cached on disk per version (`r=komga` for a Komga series, `s=spine` or
    `s=glow` for the spine or the swatch made from it)."""
    return await cover(id, v, r, s)


@router.get("/api/cover/volume")
async def one_volume_cover(id: str, v: str = "", r: str = "", s: str = ""):
    """Cover of one volume, same rules as a series."""
    return await volume_cover(id, v, r, s)


@router.get("/api/cover/{series_id}")
async def cover(series_id: str, v: str = "", r: str = "", s: str = ""):
    """The address of a series cover before 3.0.2: kept for the ones already stored and for pages still open."""
    rd = readers.cover_reader(r)
    if not rd.valid_id(series_id):
        raise HTTPException(404)

    async def fetch():
        return (await rd.cover(series_id))[0]

    return await picture(f"{readers.cover_file_prefix(rd)}{series_id}", v, s, fetch)


@router.get("/api/cover/volume/{volume_id}")
async def volume_cover(volume_id: str, v: str = "", r: str = "", s: str = ""):
    """The address of a volume cover before 3.0.2."""
    rd = readers.cover_reader(r)
    if not rd.valid_id(volume_id):
        raise HTTPException(404)

    async def fetch():
        return (await rd.volume_cover(volume_id))[0]

    return await picture(volume_stem(rd, volume_id), v, s, fetch)


# ---------- What a library page shows besides the volumes owned ----------

def monitored_row(kind, lang, folder, ref=None):
    """The monitored series of a folder (or of a catalogue id), as far as the shelf needs it."""
    with db() as con:
        row = con.execute(
            "SELECT id, ref, query, title, monitored, cover FROM series_monitor WHERE kind = ? AND lang = ? AND "
            "(ref = ? OR folder = ?) ORDER BY ref = ? DESC, monitored DESC LIMIT 1",
            (kind, lang, str(ref), folder, str(ref))).fetchone()
    return dict(zip(("id", "ref", "query", "title", "monitored", "cover"), row)) if row else None


async def shelf_around(rd, series, sh, info, user=None):
    """What surrounds the volumes a library page lists: `gaps` (volumes known in this language and not owned, with
    their state), the series page that can get them, and whether the series is followed. Volumes only exist on
    evidence, as everywhere (monitor.py): the count of the original edition never draws an empty slot. The volumes
    `user` has on paper are theirs alone; one the person who follows the series has on paper is only not looked for."""
    import monitor
    import paper
    kind, lang = sh["kind"], sh["lang"]
    parts = readers.folder_of(rd, sh, series).split("/")
    folder = "/".join(parts[:kinds.get(kind).depth])
    row = monitored_row(kind, lang, folder, info.get("anilist_id"))
    anilist = kinds.get(kind).source == kinds.ANILIST
    ref = info.get("anilist_id") or (row["ref"] if row and anilist else None)
    out = {"gaps": [], "follow": None, "find": None, "lang": lang}
    words = (row or {}).get("query") or info.get("title") or series["name"]
    if anilist or kinds.get(kind).source == kinds.QUERY:
        out["find"] = {"ref": ref, "q": words} if ref or not anilist else None
    elif row:
        out["find"] = {"ref": row["ref"], "q": words}
    if row:
        if row["monitored"]:
            out["follow"] = {"id": row["id"]}
        coming = (await monitor.downloading_map()).get((kinds.tag(kind, row["ref"]), lang), set())
        today = time.strftime("%Y-%m-%d")
        rows, mine = monitor.volume_rows(row["id"]), paper.marks(user, kind, row["ref"], lang)[0]
        for v in rows:
            state = monitor.volume_state(v, True, coming, today)
            if state not in ("downloaded", "downloading") and v["number"] in mine:
                state = "paper"
            elif state == "paper":
                state = "unmonitored"
            if state != "downloaded":
                out["gaps"].append({"n": v["number"], "state": state, "date": v["release_date"]})
        out["gaps"] += [{"n": n, "state": "paper", "date": None} for n in sorted(mine - {v["number"] for v in rows})]
    return out


# ---------- Artwork of a download ----------

async def folder_covers(kind, lang):
    """{folder: cover URL} of one shelf of the index reader, refreshed every five minutes."""
    hit = _folders.get((kind, lang))
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    m, rd = core(), readers.index()
    sh, found = m.shelf(kind, lang), {}
    try:
        lib = await rd.library(rd.lib_name(sh))
        for s in await rd.recent_series(limit=1000, library_id=lib) if lib else []:
            path = readers.folder_of(rd, sh, s)
            found.setdefault(path, readers.cover_url(s))
            found.setdefault(path.split("/")[0], readers.cover_url(s))
    except httpx.HTTPError:
        found = hit[1] if hit else {}
    _folders[(kind, lang)] = (time.time(), found)
    return found


async def cover_for(kind, lang, folder, ref=None):
    """The cover of what a download brings, or None: the monitored series first, then the reader's own copy, then
    the catalogue's picture kept when the download was started (a series nobody has here yet)."""
    row = monitored_row(kind, lang, folder, ref)
    if row and row["cover"]:
        return row["cover"]
    mine = (await folder_covers(kind, lang)).get(folder)
    if mine:
        return mine
    with db() as con:
        kept = con.execute("SELECT cover FROM grabs WHERE folder = ? AND cover IS NOT NULL ORDER BY id DESC LIMIT 1",
                           (folder,)).fetchone()
    return kept[0] if kept else None
