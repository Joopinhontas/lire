"""Completed folders: torrents whose files Lire takes from a folder of their own into the library (a seedbox whose
finished files are synchronised here, or downloads kept apart from the library).

A download client with a completed folder for a shelf (Settings > Download clients) lists its torrents of that shelf
with a `source`: the folder of their files as Lire sees it (dlclients.present). Once such a torrent is finished and
each of its files is there at the size the client gives, they are placed in its series folder under the same relative
names, as if the client had saved there, and the import goes on as for any other download.

The source is only ever read: a hard link when both folders are under one mount, a copy otherwise. Nothing is
overwritten in the library, and a torrent once placed is tagged (PLACED_TAG), so a volume renamed or deleted there does
not come back."""
import asyncio
import errno
import filecmp
import hashlib
import logging
import os
import shutil
import time
from pathlib import Path, PurePosixPath

import httpx

import book_packs
import book_tidy
import importer
import kinds
import tidy
from dlclients import PLACED_TAG
from pack import files_under, hidden

log = logging.getLogger("lire")


def inside(name: str) -> bool:
    """A file name of a torrent that stays in the folder it is given."""
    path = PurePosixPath(name)
    return bool(path.parts) and not path.is_absolute() and ".." not in path.parts


def pending(t, tags) -> bool:
    """A finished torrent of Lire whose files are still to come from its completed folder, however long they take."""
    return bool(t.get("source")) and t.get("progress", 0) >= 1 and "lire" in tags and importer.SCANNED_TAG not in tags


def waiting(t, tags) -> bool:
    """Pending, and not placed yet: the library has nothing of it, whatever the client says of its progress."""
    return pending(t, tags) and PLACED_TAG not in tags


def lately(seconds) -> set[str]:
    """Hashes of the downloads imported in the last `seconds`: the client may have finished them long before."""
    with importer.core().db() as con:
        return {h for h, in con.execute("SELECT info_hash FROM history WHERE event = 'imported' AND at > ?",
                                        (time.time() - seconds,)) if h}


def foreign(t, tags) -> bool:
    """A finished torrent Lire did not start, on a client with a completed folder: it says nothing of what the library
    has, wherever it is saved."""
    return bool(t.get("source") or t.get("stays")) and t.get("progress", 0) >= 1 and not {"lire", PLACED_TAG} & set(tags)


def holds(folder) -> bool:
    """Whether a folder is, links followed, in a completed folder: nothing there is renamed, moved or packed."""
    real = os.path.realpath(folder)
    roots = {r + suffix for c in importer.core().svc.qbit.clients for r in c.cfg.completed.values()
             for suffix in ("", "-lang")}
    return any(real == r or real.startswith(r.rstrip("/") + "/") for r in map(os.path.realpath, roots))


class LeadsOut(Exception):
    """A file of the torrent is, by its name or a link, outside the folder it should be in."""


def there(root: Path, source: Path, files) -> dict[str, Path] | None:
    """{name in the torrent: its file} once every file is in `source` at its size; None while one is not."""
    base, out = root.resolve(), {}
    for f in files:
        path = (source / f["name"]).resolve()
        if not path.is_file():
            return None
        if base not in path.parents:
            raise LeadsOut
        if path.stat().st_size != f["size"]:
            return None
        out[f["name"]] = path
    return out


def same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b) or (a.stat().st_size == b.stat().st_size and filecmp.cmp(a, b, shallow=False))
    except OSError:
        return False


def numbered(name: str, n: int) -> PurePosixPath:
    """The same name with ' (n)', its stem cut where a disk would refuse it (255 bytes)."""
    path, mark = PurePosixPath(name), f" ({n})"
    room = 255 - len((mark + path.suffix).encode())
    return path.with_name(path.stem.encode()[:room].decode(errors="ignore") + mark + path.suffix)


def lifted(found: dict[str, Path], work: Path) -> dict[str, Path]:
    """The files without their release's folder, as qBittorrent saves an audiobook into the library, when the work
    folder holds no other audiobook (its own tracks there, from a pass cut short, are not one). A release keeps its
    folder when one inside it names no disc ('Part I/'): each would read as a release. One with an ebook does too beside
    the work's own ebook: tidy tells the two apart by it. Tracks the work folder already has, all of them, are left
    out."""
    if len({PurePosixPath(name).parts[0] for name in found}) != 1 or any("/" not in name for name in found):
        return found
    out = {name.split("/", 1)[1]: src for name, src in found.items()}
    if any(book_tidy.is_audio(name) and book_tidy.release_of(name) for name in out):
        return found

    def ours(rel):
        return any(same(src, work / rel) for src in found.values())
    here = [rel for rel in files_under(work) if not hidden(rel)]
    audio = [rel for rel in here if book_tidy.is_audio(rel)]
    top = [work / rel for rel in audio if not book_tidy.release_of(rel)]
    tracks = [name for name in out if book_tidy.is_audio(name)]
    if tracks and top and all(any(same(out[name], p) for p in top) for name in tracks):
        return {name: src for name, src in out.items() if name not in tracks}
    other = any(book_tidy.release_of(rel) or not ours(rel) for rel in audio)
    ebook = any(map(book_tidy.is_book, found)) and any(book_tidy.is_book(rel) and not ours(rel) for rel in here)
    return found if other or ebook else out


def digest(text: str) -> str:
    return hashlib.sha1(text.encode(errors="surrogateescape")).hexdigest()[:16]


def bring_near(found: dict[str, Path], near: Path, alive) -> dict[str, Path]:
    """The files linked or copied into `near`, a hidden folder of the work: only once they are all there do the tracks
    of an audiobook get their names in the library."""
    out, left = {}, sum(src.stat().st_size for name, src in found.items() if not os.path.lexists(near / digest(name)))
    for name, src in found.items():
        alive()
        out[name] = path = near / digest(name)
        if os.path.lexists(path) and not same(src, path):
            path.unlink()
        if not os.path.lexists(path):
            book_packs.place(src, path, path.with_name(path.name + ".part"))
            left -= src.stat().st_size
        if left > shutil.disk_usage(near).free and not os.path.samefile(src, path):  # copies: not all of it at each pass
            raise OSError(errno.ENOSPC, "not enough space for the whole audiobook", str(near))
    return out


def place_all(found: dict[str, Path], series_dir: Path, alive=lambda: None, together=False) -> int:
    """Each file under its own name in the series folder, ' (2)' when another file has it. One the folder already
    holds, whatever its name (a pass cut short, a copy made by a script), is not placed twice; a track only counts in
    its own folder, two releases of an audiobook may share one. `together`: see `bring_near`.
    `alive` is called at each file: a pack copied for long is not a scanner that hangs."""
    held = [series_dir / rel for rel in files_under(series_dir)
            if Path(rel).suffix.lower() in importer.BOOKS and not hidden(rel)]

    def missing(name, src):
        alike = [h for h in held if h.parent == (series_dir / name).parent] if book_tidy.is_audio(name) else held
        return src.suffix.lower() not in importer.BOOKS or not any(same(src, h) for h in alike)
    todo = {name: src for name, src in found.items() if missing(name, src)}
    near, placed = series_dir / f".lire-{digest(chr(0).join(sorted(map(str, found.values()))))}", 0
    try:
        for name, src in (bring_near(todo, near, alive) if together else todo).items():
            alive()
            dst, n = series_dir / name, 2
            while os.path.lexists(dst) and not same(src, dst):
                dst, n = series_dir / numbered(name, n), n + 1
            if os.path.lexists(dst):
                continue
            if together:
                dst.parent.mkdir(parents=True, exist_ok=True)
                src.rename(dst)
            else:  # the temporary name is short, and no name of the torrent
                book_packs.place(src, dst, dst.with_name(f".lire-{digest(dst.name)}.part"))
            placed += 1
    finally:
        if together:
            shutil.rmtree(near, ignore_errors=True)
    return placed


async def bring(t) -> bool:
    """The files of a finished torrent put in its series folder; False while it has to wait. Waiting for the files is
    a normal state (`awaiting`), a completed folder that is not there or a copy that fails is a problem."""
    qbit = importer.core().svc.qbit
    key = (t.get("client"), t.get("remote"))
    if PLACED_TAG in importer.core().torrent_tags(t):
        qbit.awaiting.discard(key)
        qbit.problems.pop(key, None)
        return True

    def problem(code, path):
        qbit.awaiting.discard(key)
        if (qbit.problems.get(key) or {}).get("code") != code:
            log.warning("%s: not imported from %s (%s)", t.get("name"), path, code)
        qbit.problems[key] = {"code": code, "path": path}
        return False

    def alive():
        if loop := importer.core().LOOPS.get("scanner"):
            loop["beat"] = time.time()

    m, root, source = importer.core(), Path(t["source_root"]), Path(t["source"])
    sh = m.torrent_shelf(t)
    series_dir = importer.local_path(t, t.get("save_path"))
    try:
        if series_dir is None:
            return problem("unseen_folder", t.get("content_path"))
        # The first file of a language brings its folder '<completed>-lang': only the shelf's own has to be there.
        if not await asyncio.to_thread(
                lambda: root.is_dir() or Path(str(root).removesuffix("-lang")).is_dir()):
            return problem("unseen_folder", str(root))
        if not await asyncio.to_thread(m.placeable, sh):  # made here, it would go with the container
            return problem("unseen_shelf", str(sh["local"] if sh["lang"] == m.DEFAULT_LANG else sh["local"].parent))
        files = [f for f in await qbit.files(t["hash"])  # Deluge also lists the padding, which is never written
                 if f.get("priority", 1) and ".pad" not in PurePosixPath(f["name"]).parts]
        if any(not inside(f["name"]) for f in files):
            raise LeadsOut

        def linked(names):  # by hand: a folder of the library that leads to a completed one
            return any(map(holds, {(series_dir / name).parent for name in names}))
        if await asyncio.to_thread(linked, [f["name"] for f in files]):
            return problem("leads_out", str(series_dir))
        found = whole = await asyncio.to_thread(there, root, source, files) if files else None
        audiobook = kinds.get(sh["kind"]).flatten
        if found and audiobook:
            found = await asyncio.to_thread(lifted, whole, series_dir)
            if await asyncio.to_thread(linked, found):
                return problem("leads_out", str(series_dir))
    except httpx.HTTPError as exc:
        log.warning("%s: its files are not listed: %r", t.get("name"), exc)
        return False
    except LeadsOut:
        return problem("leads_out", str(source))
    except (OSError, RuntimeError) as exc:  # no right to look there, links that loop
        log.warning("%s: %r", t.get("name"), exc)
        return problem("unseen_folder", str(root))
    if not whole:
        qbit.problems.pop(key, None)
        if key not in qbit.awaiting:
            log.info("%s: finished, waiting for its files in %s", t.get("name"), source)
        qbit.awaiting.add(key)
        return False

    async def place():
        if not await qbit.files(t["hash"]):  # deleted with its series since: its folder must not come back
            return None
        n = await asyncio.to_thread(place_all, found, series_dir, alive, audiobook)
        return n if await qbit.files(t["hash"]) else None  # removed during the copy: nothing to announce

    try:
        placed = await tidy.guarded(place())
        if placed is None:
            return False
        await qbit.add_tags([t["hash"]], PLACED_TAG)
    except tidy.Running:  # files are being moved: next pass
        return False
    except httpx.HTTPError as exc:  # not tagged: next pass, which places nothing twice
        log.warning("%s: %r", t.get("name"), exc)
        return False
    except (OSError, shutil.Error) as exc:
        log.warning("%s: %r", t.get("name"), exc)
        return problem("not_copied", str(source))
    qbit.awaiting.discard(key)
    qbit.problems.pop(key, None)
    log.info("%s: %d files placed from %s", t.get("name"), placed, source)
    return True
