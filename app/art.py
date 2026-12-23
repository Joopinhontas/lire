"""Artwork of the shelf: the cover of a series or of one volume, the strip of it a book shows on its spine, and the
blurred swatch that lights the room. All three come from the same small WebP, fetched once from the reader and kept
on disk; the strip and the swatch are cut from it on demand (a few KB each).

Also `Covers`, which finds the artwork of a download from its folder: a torrent only knows where it saves."""
import asyncio
import hashlib
import io
import time

import httpx
import kinds
import readers
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from PIL import Image, ImageFilter

router = APIRouter()
SHAPES = ("spine", "glow")
_gate: asyncio.Semaphore | None = None
_folders: dict[tuple, tuple[float, dict]] = {}


def core():
    import main
    return main


def db():
    return core().db()


def gate() -> asyncio.Semaphore:
    """Three images at once at most: a long series asks for all its spines together, and the container is small."""
    global _gate
    if _gate is None:
        _gate = asyncio.Semaphore(3)
    return _gate


def cut(content: bytes, shape: str) -> bytes:
    """The strip a spine shows (44 x 300, taken near the binding), or the swatch behind the page (24 x 36)."""
    with Image.open(io.BytesIO(content)) as image:
        image = image.convert("RGB")
        width, height = image.size
        if shape == "glow":
            image = image.resize((24, 36), Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(2))
        else:
            strip = max(1, min(width, round(height * 0.1)))
            left = min(width - strip, round(width * 0.06))
            image = image.crop((left, 0, left + strip, height)).resize((44, 300), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        image.save(out, "WEBP", quality=72, method=4)
    return out.getvalue()


def store(path, stem, data):
    """Write a file of the cover folder, dropping the older versions of the same picture."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for old in path.parent.glob(f"{stem}-*.webp"):
        old.unlink(missing_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


async def picture(stem, v, shape, fetch):
    """The file of one picture in one shape, made when it is not on disk yet. 404 when there is no artwork."""
    m = core()
    version = hashlib.sha1(v.encode()).hexdigest()[:12]
    full = m.COVER_DIR / f"{stem}-{version}.webp"
    path = m.COVER_DIR / f"{shape}-{stem}-{version}.webp" if shape in SHAPES else full
    if not path.exists():
        async with gate():
            try:
                if not full.exists():
                    store(full, stem, await asyncio.to_thread(m.make_thumbnail, await fetch()))
                if path != full and not path.exists():
                    store(path, f"{shape}-{stem}", await asyncio.to_thread(cut, full.read_bytes(), shape))
            except (httpx.HTTPError, OSError) as exc:
                raise HTTPException(404) from exc
    kept = "private, max-age=31536000, immutable" if v and v != "none" else "private, max-age=600"
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": kept})


@router.get("/api/cover/{series_id}")
async def cover(series_id: str, v: str = "", r: str = "", s: str = ""):
    """Cover of a series as a small WebP, cached on disk per version (`r=komga` for a Komga series, `s=spine` or
    `s=glow` for the strip or the swatch cut from it)."""
    rd = readers.cover_reader(r)
    if not rd.valid_id(series_id):
        raise HTTPException(404)

    async def fetch():
        return (await rd.cover(series_id))[0]

    return await picture(f"{readers.cover_file_prefix(rd)}{series_id}", v, s, fetch)


@router.get("/api/cover/volume/{volume_id}")
async def volume_cover(volume_id: str, v: str = "", r: str = "", s: str = ""):
    """Cover of one volume, same rules as a series."""
    rd = readers.cover_reader(r)
    if not rd.valid_id(volume_id):
        raise HTTPException(404)

    async def fetch():
        return (await rd.volume_cover(volume_id))[0]

    return await picture(f"vol-{readers.cover_file_prefix(rd)}{volume_id}", v, s, fetch)


# ---------- What a library page shows besides the volumes owned ----------

def monitored_row(kind, lang, folder, ref=None):
    """The monitored series of a folder (or of a catalogue id), as far as the shelf needs it."""
    with db() as con:
        row = con.execute(
            "SELECT id, ref, query, title, monitored, cover FROM series_monitor WHERE kind = ? AND lang = ? AND "
            "(ref = ? OR folder = ?) ORDER BY ref = ? DESC, monitored DESC LIMIT 1",
            (kind, lang, str(ref), folder, str(ref))).fetchone()
    return dict(zip(("id", "ref", "query", "title", "monitored", "cover"), row)) if row else None


async def shelf_around(rd, series, sh, info):
    """What surrounds the volumes a library page lists: `gaps` (volumes known in this language and not owned, with
    their state), the series page that can get them, and whether the series is followed. Volumes only exist on
    evidence, as everywhere (monitor.py): the count of the original edition never draws an empty slot."""
    import monitor
    kind, lang = sh["kind"], sh["lang"]
    root = rd.root(sh).rstrip("/") + "/"
    parts = (series.get("folderPath") or "").removeprefix(root).rstrip("/").split("/")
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
        for v in monitor.volume_rows(row["id"]):
            state = monitor.volume_state(v, True, coming, today)
            if state != "downloaded":
                out["gaps"].append({"n": v["number"], "state": state, "date": v["release_date"]})
    return out


# ---------- Artwork of a download ----------

async def folder_covers(kind, lang):
    """{folder: cover URL} of one shelf of the index reader, refreshed every five minutes."""
    hit = _folders.get((kind, lang))
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    m, rd = core(), readers.index()
    sh, found = m.shelf(kind, lang), {}
    root = rd.root(sh).rstrip("/") + "/"
    try:
        lib = await rd.library(rd.lib_name(sh))
        for s in await rd.recent_series(limit=1000, library_id=lib) if lib else []:
            path = (s.get("folderPath") or "").removeprefix(root)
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
