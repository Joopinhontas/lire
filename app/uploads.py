"""Bring your own files: an admin drops books in the browser, Lire reads what they are and files them.

A file arrives in pieces (a proxy in front of Lire often caps a request, and a cut connection only costs one piece)
into '.lire-depot', a hidden folder of the shelf it is meant for: same disk, so filing it is a rename. Until it is
filed it keeps a '.depot' suffix, because a reader scanning hidden folders must not list it. What each file is comes
from the file itself first (an EPUB's own record, a comic's ComicInfo.xml), then from its folder, then from its name.

Filing goes through manual_import.py: same plan, same names, nothing overwritten. Files that are already in the
library, or that nothing names, stay in the depot until the admin decides."""
import asyncio
import errno
import hashlib
import logging
import os
import re
import shutil
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path, PurePosixPath

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from i18n import tr
from parse import LANGS, tokens
from pydantic import BaseModel, Field

import kinds
import manual_import as mi
import monitor
import parse_book as pb
import tidy

log = logging.getLogger("lire")
router = APIRouter()
DEPOT, SUFFIX = mi.DEPOT, mi.SUFFIX
PARTIAL = ".partial"
PIECE_MAX = 16 * 1024 * 1024
KEEP_PARTIAL = 2 * 86400  # an upload nobody resumed
SPARE = 1024 ** 3  # disk space left alone
LISTED = 1000  # deposited files shown at once
RECORD_MAX = 2 * 1024 * 1024
# Folders that name a collection, not a series: '/Mangas/Hana Saga T01.cbz' says nothing about the series.
GENERIC = {"manga", "mangas", "comic", "comics", "bd", "bds", "livre", "livres", "book", "books", "ebook", "ebooks",
           "magazine", "magazines", "library", "bibliotheque", "calibre", "downloads", "download", "telechargements",
           "media", "data", "kavita", "komga", "import", "upload", "divers", "misc", "bedetheque", "mangatheque",
           "collection", "collections", "scans", "documents", "desktop", "bureau", "ma", "mes", "mon", "my", "a", "trier"}
PLAIN = {"fr", "en", "vf", "vo", "new", "nouveau"}  # these say nothing at all: '/One Piece/FR/T01.cbz' is One Piece
MARK = re.compile(r"(?i)[\s\-,:]*\b(?:t|tomes?|vol(?:ume)?s?\.?|v)\s*\.?\s*\d+.*$")  # 'T01', 'Vol. 3-5' and after
_uploads: dict[str, dict] = {}
_naming = threading.Lock()  # two files that end at once never take the same free name
_records: dict[tuple, dict] = {}


def core():
    import main
    return main


# ---------- Receiving ----------

class Begin(BaseModel):
    root: str = Field(max_length=20)
    path: str = Field(min_length=1, max_length=1000)
    size: int = Field(gt=0, le=1 << 40)


def clean_path(path: str) -> str:
    """The dropped path as Lire keeps it: at most three folders and the file, each a plain visible name."""
    parts = []
    for part in path.replace("\\", "/").split("/"):
        part = re.sub(r"\s+", " ", mi.BAD_FOLDER.sub(" ", part)).strip().lstrip(".").strip()
        if part:
            parts.append(part)
    if not parts:
        raise HTTPException(400, tr("path_refused"))
    *folders, name = parts[-4:]
    ext = PurePosixPath(name).suffix
    stem = name[: len(name) - len(ext)] if ext else name

    def short(text, limit):
        return text.encode()[:limit].decode(errors="ignore").strip(" .")
    return "/".join([*(short(f, 180) or "_" for f in folders), f"{short(stem, 180) or '_'}{ext}"])


def signature(path: Path, ext: str) -> str | None:
    """Why a complete file is not the book its name says, None when it is one."""
    with path.open("rb") as f:
        head = f.read(1024)
    if ext == ".pdf":
        return None if b"%PDF" in head else "damaged"
    if ext in (".mobi", ".azw", ".azw3"):
        return None if head[60:68] in (b"BOOKMOBI", b"TEXtREAd") else "damaged"
    if head.startswith(b"PK"):
        if not zipfile.is_zipfile(path):
            return "damaged"
        with zipfile.ZipFile(path) as z:
            names = [n.lower() for n in z.namelist() if not n.endswith("/")]
        inner = [n for n in names if PurePosixPath(n).suffix in mi.ARCHIVES | mi.BOOK_FILES]
        return "pack" if inner and ext != ".epub" else None  # an archive of books, not a book
    known = head.startswith((b"Rar!", b"7z\xbc\xaf\x27\x1c")) and ext != ".epub"
    return None if known else "damaged"


def free_name(path: Path) -> Path:
    """`path` under the depot suffix, numbered when another file already waits there."""
    for n in range(1, 1000):
        name = f"{path.stem}{'' if n == 1 else f'+{n}'}{path.suffix}{SUFFIX}"
        if not (path.parent / name).exists():
            return path.parent / name
    raise HTTPException(409, tr("path_refused"))


def purge(folder: Path):
    now = time.time()
    for p in folder.glob("*.part"):
        if now - p.stat().st_mtime > KEEP_PARTIAL:
            p.unlink(missing_ok=True)


def disk_error(exc: OSError) -> HTTPException:
    if exc.errno in (errno.ENOSPC, errno.EDQUOT):
        return HTTPException(507, tr("up_full"))
    log.warning("upload: %r", exc)
    return HTTPException(409, tr("up_readonly"))


@router.post("/api/admin/upload")
async def begin(body: Begin, request: Request):
    """Announce a file. The same file announced again picks up where it stopped: `offset` bytes are already here."""
    sh = mi.shelf_of(body.root)
    if not sh["local"].is_dir() and not core().mounted(sh["kind"]):
        raise HTTPException(409, tr("up_no_shelf"))
    rel = clean_path(body.path)
    if PurePosixPath(rel).suffix.lower() not in mi.files_of(sh):
        raise HTTPException(415, tr("up_not_book"))
    depot = sh["local"] / DEPOT
    uid = hashlib.sha256(f"{request.state.user['id']}|{body.root}|{rel}|{body.size}".encode()).hexdigest()[:24]
    done = depot / f"{rel}{SUFFIX}"
    if done.is_file() and done.stat().st_size == body.size:  # sent before, still waiting to be filed
        return {"id": uid, "offset": body.size, "done": True}
    part = depot / PARTIAL / f"{uid}.part"
    try:
        part.parent.mkdir(parents=True, exist_ok=True)
        purge(part.parent)
        have = part.stat().st_size if part.is_file() else 0
        if have > body.size:
            part.unlink()
            have = 0
        if shutil.disk_usage(depot).free < body.size - have + SPARE:
            raise HTTPException(507, tr("up_full"))
        part.touch()
    except OSError as exc:
        raise disk_error(exc) from exc
    old = _uploads.get(uid)
    _uploads[uid] = {"part": part, "final": depot / rel, "size": body.size, "user": request.state.user["id"],
                     "lock": old["lock"] if old else asyncio.Lock()}
    if have == body.size:  # the last piece came, its answer was lost
        async with _uploads[uid]["lock"]:
            done = await asyncio.to_thread(finish, uid) if uid in _uploads else {"done": True}  # announced twice at once
        return {"id": uid, "offset": have, **done}
    return {"id": uid, "offset": have, "done": False}


def finish(uid) -> dict:
    """The file is whole: checked, then left in the depot under its own name."""
    up = _uploads.pop(uid)
    part, final = up["part"], up["final"]
    try:
        why = signature(part, final.suffix.lower())
    except (OSError, zipfile.BadZipFile, ValueError, NotImplementedError):
        why = "damaged"
    if why:
        part.unlink(missing_ok=True)
        raise HTTPException(422, tr(f"up_{why}"))
    try:
        final.parent.mkdir(parents=True, exist_ok=True)
        with _naming:
            part.rename(free_name(final))
    except OSError as exc:
        raise disk_error(exc) from exc
    try:
        part.parent.rmdir()  # only once no other upload is under way
    except OSError:
        pass
    return {"done": True}


@router.put("/api/admin/upload/{uid}")
async def piece(uid: str, request: Request, offset: int = 0):
    """The next bytes of an announced file, `offset` being where they go. 409 with the right offset when it is not
    where the file stops: the browser goes on from there."""
    up = _uploads.get(uid)
    if not up or up["user"] != request.state.user["id"]:
        raise HTTPException(404, tr("up_unknown"))
    async with up["lock"]:
        if uid not in _uploads:  # finished by another request meanwhile
            raise HTTPException(404, tr("up_unknown"))
        part = up["part"]
        have = part.stat().st_size if part.is_file() else 0
        if offset != have:
            return JSONResponse({"detail": tr("up_resume"), "offset": have}, status_code=409)
        got = 0
        try:
            with part.open("ab") as f:
                async for data in request.stream():
                    got += len(data)
                    if got > PIECE_MAX or have + got > up["size"]:
                        f.truncate(have)
                        raise HTTPException(413, tr("up_piece"))
                    await asyncio.to_thread(f.write, data)
        except OSError as exc:
            raise disk_error(exc) from exc
        if have + got < up["size"]:
            return {"offset": have + got, "done": False}
        return {"offset": have + got, **await asyncio.to_thread(finish, uid)}


# ---------- What a file says about itself ----------

def xml_of(z: zipfile.ZipFile, name: str):
    """A small XML member, None when it is missing, too big, or declares entities (never expanded here)."""
    try:
        if z.getinfo(name).file_size > RECORD_MAX:
            return None
        with z.open(name) as f:
            data = f.read(RECORD_MAX)
        return None if b"<!ENTITY" in data else ET.fromstring(data)
    except Exception:  # noqa: BLE001  damaged, encrypted, unknown encoding: whatever is wrong with it, no record
        return None


def local(tag) -> str:
    return str(tag).rsplit("}", 1)[-1].lower()


def epub_record(z) -> dict:
    box = xml_of(z, "META-INF/container.xml")
    opf = next((e.get("full-path") for e in box.iter() if local(e.tag) == "rootfile"), None) if box is not None else None
    root = xml_of(z, opf) if opf else None
    if root is None:
        return {}
    out = {}
    for e in root.iter():
        name, text = local(e.tag), re.sub(r"\s+", " ", e.text or "").strip()
        if name == "title" and text:
            out.setdefault("title", text[:300])
        elif name == "creator" and text:
            out.setdefault("author", text[:200])
        elif name == "language" and text:
            out.setdefault("lang", text[:2].lower())
        elif name == "meta" and e.get("name") == "calibre:series" and e.get("content"):
            out["series"] = e.get("content")[:200]
        elif name == "meta" and e.get("property") == "belongs-to-collection" and text:
            out.setdefault("series", text[:200])
    return out


def number(value) -> int | None:
    text = str(value or "").strip()
    return int(text) if text.isdigit() and 0 < int(text) <= 400 else None  # 'Volume' may hold a year


def comic_record(z) -> dict:
    name = next((n for n in z.namelist() if n.lower() == "comicinfo.xml"), None)
    root = xml_of(z, name) if name else None
    if root is None:
        return {}
    got = {local(e.tag): (e.text or "").strip() for e in root}
    lang = got.get("languageiso", "")[:2].lower()
    return {k: v for k, v in {"series": got.get("series", "")[:200], "volume": number(got.get("volume")),
                              "number": number(got.get("number")), "lang": lang}.items() if v}


def record(path: Path) -> dict:
    """The file's own record ({} without one), read once per version of the file."""
    try:
        st = path.stat()
        key = (str(path), st.st_mtime, st.st_size)
        if key in _records:
            return _records[key]
        out = {}
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                out = epub_record(z) if "META-INF/container.xml" in z.namelist() else comic_record(z)
    except (OSError, zipfile.BadZipFile, ValueError, NotImplementedError):
        return {}
    if len(_records) > 5000:
        _records.clear()
    _records[key] = out
    return out


# ---------- Where it belongs ----------

def series_words(name: str) -> str:
    """A series name out of a folder name: no tags, no volume range, no release words at the end."""
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}", " ", name)
    text = re.sub(r"_+|\.(?=\S)", " ", text)
    words = MARK.sub("", text).split()
    while len(words) > 1 and (not tokens(words[-1]) or all(t in mi.NOISE for t in tokens(words[-1]))):
        words.pop()
    return kinds.clean_name(" ".join(words))


def folder_series(rel: str) -> tuple[str, bool]:
    """The closest folder of a dropped path that names a series ('' when none does: 'Mangas', 'Tome 3'), and whether
    a collection sits in between: in 'My shelf/Misc/x.cbz', 'My shelf' is above the series, not one of them."""
    above = False
    for folder in reversed(PurePosixPath(rel).parts[:-1]):
        name = series_words(folder)
        toks = set(tokens(name)) - PLAIN
        if toks and toks <= GENERIC:
            above = True
        elif toks and not re.fullmatch(r"\W*\d{1,3}\W*", name):
            return name, above
    return "", above


def name_series(stem: str) -> str:
    """The series a loose file names: the words before 'T01', else before its number."""
    return series_words(stem if MARK.search(re.sub(r"[_.]", " ", stem)) else mi.title_guess(stem))


def key_of(name: str) -> str:
    return " ".join(tokens(name.replace("/", " ")))


def heaps(files: list[str]) -> set[str]:
    """Folders holding volumes of several series: their own name is not a series ('To read/Naruto T01', 'Bleach T03')."""
    seen: dict[str, set] = {}
    for rel in files:
        path = PurePosixPath(rel)
        name = key_of(name_series(path.stem)) if MARK.search(re.sub(r"[_.]", " ", path.stem)) else ""
        if name and not set(key_of(series_words(path.parent.name)).split()) & set(name.split()):
            seen.setdefault(str(path.parent), set()).add(name)
    return {folder for folder, names in seen.items() if len(names) > 1}


def series_of(rel: str, rec: dict, names: dict, mixed: set) -> str:
    """The series of a volume: its own record, then its folder, then its file name. The file name goes first when
    the folder is a heap, sits above the series, or when the library already has a series of that name."""
    folder, above = folder_series(rel)
    loose = name_series(PurePosixPath(rel).stem)
    first = loose and (above or str(PurePosixPath(rel).parent) in mixed or key_of(loose) in names)
    return kinds.clean_name(rec.get("series") or "") or (loose if first else folder) or loose or folder


def book_folder(rel: str, rec: dict) -> str:
    """'<Author>/<Title>' of a book, from its own record or a Calibre folder ('Author/Title (12)/...'); '' when
    neither says who wrote it: a file name alone does not tell the author from the title."""
    title, author = rec.get("title"), rec.get("author")
    parts = PurePosixPath(rel).parts
    calibre = re.fullmatch(r"(.+) \(\d+\)", parts[-2]) if len(parts) > 2 else None
    if calibre and not (title and author):
        title, author = calibre.group(1), parts[-3]
    if not title or not author:
        return ""
    if author.count(",") == 1:  # 'Hugo, Victor'
        author = " ".join(reversed([x.strip() for x in author.split(",")]))
    return kinds.folder_name("book", title, [author])


def placed(sh, rel: str, names: dict, mixed: set) -> tuple[str, dict]:
    """(path the file would have if its series folder were made by hand, its record). `names` keeps one spelling per
    series: the folder on the shelf first, else the first one met."""
    rec = record(sh["local"] / DEPOT / f"{rel}{SUFFIX}")
    name = PurePosixPath(rel).name
    if mi.is_books(sh["kind"]):
        folder = book_folder(rel, rec)
    else:
        folder = series_of(rel, rec, names, mixed)
    if not folder:
        return name, rec
    return f"{names.setdefault(key_of(folder), folder)}/{name}", rec


def shelf_names(sh) -> dict:
    root = sh["local"]
    if not root.is_dir():
        return {}
    folders = mi.book_folders(sh) if mi.is_books(sh["kind"]) else [
        p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")]
    return {key_of(f): f for f in sorted(folders, reverse=True)}


def deposited(sh) -> list[str]:
    """Files waiting in a shelf's depot, without their suffix, the preferred book format first."""
    depot = sh["local"] / DEPOT
    if not depot.is_dir():
        return []
    found = [p.relative_to(depot).as_posix()[: -len(SUFFIX)] for p in depot.rglob(f"*{SUFFIX}") if p.is_file()]
    order = {f: i for i, f in enumerate(pb.EBOOK_ORDER)} if mi.is_books(sh["kind"]) else {}
    return sorted(found, key=lambda f: (order.get(PurePosixPath(f).suffix.lower().lstrip("."), 9), mi.natural(f)))


def guess(sh, rel, series, known_rules, names, mixed) -> dict:
    """manual_import's guess for a deposited file, as if it already sat in the folder of its series."""
    as_rel, rec = placed(sh, rel, names, mixed)
    g = mi.guess(sh, as_rel, series, known_rules, deposited=True)
    if sh["kind"] == "manga" and rec.get("volume"):
        g.update(volume=rec["volume"], special=False)
    elif sh["kind"] == "comics" and not g["volume"] and not g["special"]:  # there 'Volume' often names the run
        g["volume"] = rec.get("number") or rec.get("volume")
    lang = rec.get("lang")
    if lang in LANGS and mi.is_books(sh["kind"]) and g["target"] and not g["target"].get("series_id"):
        g["target"] = {**g["target"], "lang": lang}  # an English book does not go to the French shelf
    return g


async def waiting() -> dict:
    """Every deposited file with Lire's guess and plan, best first; what is already owned says so."""
    held, busy, _ = await mi.torrent_state()
    series, known = monitor.series_rows(), mi.rules()

    def look():
        found, guesses = [], []
        for sh in core().shelves():
            files = deposited(sh)
            names, mixed = (shelf_names(sh), heaps(files)) if files else ({}, set())
            for rel in files:
                if len(found) >= LISTED:
                    return found, guesses, True
                found.append((sh, f"{DEPOT}/{rel}{SUFFIX}", "upload"))
                guesses.append(guess(sh, rel, series, known, names, mixed))
        return found, guesses, False
    found, guesses, more = await asyncio.to_thread(look)
    items = await mi.described(found, guesses, held, busy)
    seen = set()
    for it in items:  # the same book in a second format: one is enough
        p = it["plan"]
        if p["target_root"] and mi.is_books(p["target_root"].split(":")[0]) and not p["blocked"]:
            key = (p["target_root"], p["folder"])
            if key in seen and "owned" not in p["warnings"]:
                p["warnings"].append("owned")
            seen.add(key)
    return {"items": items, "truncated": more, "running": tidy.state["running"]}


@router.get("/api/admin/upload")
async def listing():
    """The page's state: the shelves a file can go to, what waits in the depots, what Lire already knows."""
    m = core()
    shelves = [{"id": mi.root_id(sh), "kind": sh["kind"], "lang": sh["lang"], "library": sh["library"]}
               for sh in m.shelves() if sh["local"].is_dir() or (sh["lang"] != m.DEFAULT_LANG and m.mounted(sh["kind"]))]
    return {**await waiting(), "shelves": shelves, "piece": PIECE_MAX,
            "formats": {kind: sorted(mi.files_of({"kind": kind})) for kind in kinds.homes()}}


class Discard(BaseModel):
    items: list[mi.Choice] = Field(max_length=LISTED)


@router.post("/api/admin/upload/discard")
async def discard(body: Discard, request: Request):
    """Delete deposited files: only copies waiting in a depot, never a file of the library."""
    gone = 0
    for c in body.items:
        sh = mi.shelf_of(c.root)
        path = mi.inside(sh, c.path)
        if sh["local"] / DEPOT not in path.parents or not path.name.endswith(SUFFIX):
            raise HTTPException(400, tr("path_refused"))
        if path.is_file():
            os.unlink(path)
            mi.prune_dirs(path, sh["local"])
            gone += 1
    log.info("upload: %s removed %s deposited file(s)", request.state.user["username"], gone)
    return {"removed": gone}
