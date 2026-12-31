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
import logging
import os
import re
import secrets
import shutil
import time
from pathlib import Path, PurePosixPath

import httpx

import book_packs
import book_tidy
import importer
import kinds
import settings as conf
import tidy
from dlclients import PLACED_TAG
from pack import ARCHIVES, DROPPED, LOST, SYSTEM_DIRS, WRITING, Unread, digest, files_under, full, hidden, is_taken, \
    own_copy, unfinished, unread, volume_name, was_read

log = logging.getLogger("lire")
QUIET = 86400  # seconds: a copy nothing has written to for that long is cut short, another Lire's too
NEAR_RE = re.compile(r"(?:.*/)?\.lire-[0-9a-f]{16}/[0-9a-f]{16}", re.S)  # a whole track beside them
NEAR_KEPT = 7 * 86400  # the next pass goes on from these tracks: only an audiobook nobody asks for any more is that old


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
    untold = {h.lower() for h, (*_, at) in importer.conf.get_raw(importer.UNPACKED, {}).items() if at > time.time() - seconds}
    with importer.core().db() as con:
        return {h for h, in con.execute("SELECT info_hash FROM history WHERE event = 'imported' AND at > ?",
                                        (time.time() - seconds,)) if h} | untold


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


def arrived(source: Path, files) -> str | None:
    """What the folders of a torrent hold, temporary files of the program that copies them included: it changes as long
    as something comes in. None when the disk does not tell."""
    seen = []
    for folder in sorted({source, *((source / f["name"]).parent for f in files)}):
        try:
            with os.scandir(folder) as found:
                stats = [(e.name, e.stat(follow_symlinks=False)) for e in found]
            seen += sorted((str(folder), name, st.st_size, st.st_blocks, st.st_mtime_ns) for name, st in stats)
        except FileNotFoundError:
            continue
        except OSError:
            return None
    return digest(repr(seen))


AWAITED = "download.awaited"  # {hash: [what had arrived, when it last changed]}, by Lire's own clock; outlives a restart


def note_arrivals(h: str, seen: str | None):
    known, now = conf.get_raw(AWAITED, {}), time.time()
    old = known.get(h)
    if not old or old[1] > now or seen not in (None, old[0]):
        listed = importer.core().svc.qbit.where
        conf.put_raw(AWAITED, {k: v for k, v in known.items() if k in listed} | {h: [seen, now]})


def stuck_since(h: str) -> float:
    """When the last bytes of an awaited torrent came in; now when Lire never saw it."""
    return conf.get_raw(AWAITED, {}).get(h, (None, time.time()))[1]


def same(a: Path, b: Path) -> bool:
    """The same content. A file that cannot be read is an error, not another file: it would be placed twice. `b` is the
    library's: its own is an Unread."""
    look = "size "
    try:
        if not (linked := os.path.samefile(a, b)) and a.stat().st_size == b.stat().st_size:
            was_read(b, look)
            look = "read "
            linked = filecmp.cmp(a, b, shallow=False)
        was_read(b, look)
        return linked
    except FileNotFoundError:
        return False
    except OSError as exc:
        if str(exc.filename or b) == str(b):
            raise unread(b, exc, look) from exc
        raise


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
    here = [rel for rel in files_under(work, sure=True) if not hidden(rel)]
    audio = [rel for rel in here if book_tidy.is_audio(rel)]
    top = [work / rel for rel in audio if not book_tidy.release_of(rel)]
    tracks = [name for name in out if book_tidy.is_audio(name)]
    if tracks and top and all(any(same(out[name], p) for p in top) for name in tracks):
        return {name: src for name, src in out.items() if name not in tracks}
    other = any(book_tidy.release_of(rel) or not ours(rel) for rel in audio)
    ebook = any(map(book_tidy.is_book, found)) and any(book_tidy.is_book(rel) and not ours(rel) for rel in here)
    return found if other or ebook else out


def bring_near(found: dict[str, Path], near: Path, alive) -> dict[str, Path]:
    """The files linked or copied into `near`, a hidden folder of the work: only once they are all there do the tracks
    of an audiobook get their names in the library."""
    out, left = {}, sum(src.stat().st_size for name, src in found.items() if not is_taken(near / digest(name)))
    for name, src in found.items():
        alive()
        out[name] = path = near / digest(name)
        if is_taken(path) and not same(src, path):
            path.unlink()
        if not is_taken(path):
            book_packs.place(src, path, unfinished(path))
            left -= src.stat().st_size
        if left > shutil.disk_usage(near).free and not os.path.samefile(src, path):  # copies: not all of it at each pass
            raise OSError(errno.ENOSPC, "not enough space for the whole audiobook", str(near))
    return out


def clock(folder: Path) -> float:
    """The time where the folder is: a share dates its files by the clock of its server, which may be hours away."""
    probe = folder / f".lire-{secrets.token_hex(8)}.part"
    probe.touch(exist_ok=False)
    try:
        return probe.stat().st_ctime
    finally:
        probe.unlink()


def cut_by_360(path: Path) -> bool:
    """'<name>.cbz.part' as Lire 3.6.0 left it, tidy waits for it for ever. Other programs use such names: only one that
    is empty, that has the name and the first page of a volume Lire was packing ('<series> T05.cbz', '0001.jpg' stored
    as it is), or that is the start of the finished file."""
    whole = path.with_suffix("")
    volume = re.search(r"(\d+)$", whole.stem)
    ours = volume and whole.name in {volume_name(path.parent.name, int(volume[1]), width=w) for w in (2, 3)}
    if path.suffix != ".part" or whole.suffix.lower() not in ARCHIVES:
        return False
    with path.open("rb") as part:
        head = part.read(45)
        stored = head[:4] == b"PK\3\4" and head[8:10] == b"\0\0"
        if not head or (ours and stored and re.match(rb"0001\.(?:jpe?g|png|webp|gif|avif|bmp)", head[30:])):
            return True
        if not whole.is_file() or whole.stat().st_size < path.stat().st_size:
            return False
        part.seek(0)
        with whole.open("rb") as file:
            while block := part.read(1 << 20):
                if file.read(len(block)) != block:
                    return False
    return True


def sweep(folder: Path):
    """Remove the unfinished copies a killed Lire left in a folder, never one under way: neither one this process is
    writing, nor one written to in the last day (QUIET), it may be another Lire's. The whole tracks of an audiobook cut
    short go after a week without a change (NEAR_KEPT)."""
    now = None
    for rel in files_under(folder):
        path = folder / rel
        whole = bool(NEAR_RE.fullmatch(rel))
        if path in WRITING or {p.lower() for p in PurePosixPath(rel).parts} & SYSTEM_DIRS or not (
                whole or rel.endswith(".part")):
            continue
        try:
            if not (whole or own_copy(rel) or (not hidden(rel) and cut_by_360(path))):
                continue
            now = now or clock(folder)
            if now - path.lstat().st_ctime > (NEAR_KEPT if whole else QUIET):
                path.unlink()
                log.info("%s removed: the copy was cut short", path)
                if path.parent.name.startswith(".lire-") and not any(path.parent.iterdir()):
                    path.parent.rmdir()
        except OSError as exc:
            log.warning("%s not removed: %r", path, exc)


def sweep_all(shelves):
    for sh in shelves:
        if sh["local"].is_dir():
            for folder in sorted(p for p in sh["local"].iterdir() if p.is_dir() and not hidden(p.name) and not holds(p)):
                sweep(folder)


def same_volume(a: str, b: str, series) -> bool | None:
    """Whether book `a` holds every volume of book `b`, by their names alone; None when these do not say. `series`: its
    names."""
    a, b = PurePosixPath(a).name, PurePosixPath(b).name
    if a == b:
        return True

    def says(name):
        stem = PurePosixPath(name).stem
        return (set().union(*(tidy.volumes_held(stem, s) for s in series)),
                any(tidy.classify(stem, s) or tidy.is_numbered_special(stem, s) for s in series))
    (va, special_a), (vb, special_b) = says(a), says(b)
    if va and vb:
        return vb <= va
    return False if va and special_b or vb and special_a else None


def place_all(found: dict[str, Path], series_dir: Path, alive=lambda: None, together=False, names=(), filed=None) -> int:
    """Each file under its own name in the series folder, ' (2)' when another file has it. One the folder already
    holds, whatever its name (a pass cut short, a copy made by a script), is not placed twice; a track only counts in
    its own folder, two releases of an audiobook may share one. `together`: see `bring_near`.
    A book of the library that cannot be read is there for the volume its name says (`names`: the other titles of the
    series): that one is not placed again, the others are. The download waits (Unread) until it can be read, or is gone.
    `alive` is called at each file: a pack copied for long is not a scanner that hangs. `filed` gets the names that are
    in the library, those from before an error too; books come first, a page that fails holds none of them back."""
    filed = set() if filed is None else filed
    sweep(series_dir)

    def books():
        return [series_dir / rel for rel in files_under(series_dir, sure=True)
                if Path(rel).suffix.lower() in importer.BOOKS and not hidden(rel)]
    held, lost = books(), {}

    def missing(name, src, held=held):
        alike = [h for h in held if h.parent == (series_dir / name).parent] if book_tidy.is_audio(name) else held
        if src.suffix.lower() not in importer.BOOKS:
            return True
        for h in alike:
            try:
                if same(src, h):
                    return False
            except Unread as exc:
                there = same_volume(h.name, name, (series_dir.name, *names))
                if there or there is None and exc.lasts < LOST:
                    lost[name] = exc
        return name not in lost

    def taken(src, dst):
        if not is_taken(dst):
            return False
        try:
            return not same(src, dst)
        except Unread as exc:  # its own name, and the same size: not another file
            if exc.lasts < DROPPED:
                raise
            return False
    todo = {}
    for name, src in sorted(found.items(), key=lambda item: item[1].suffix.lower() not in importer.BOOKS):
        if missing(name, src):
            todo[name] = src
        elif name not in lost:
            filed.add(name)
    near, placed = series_dir / f".lire-{digest(chr(0).join(sorted(map(str, found.values()))))}", 0
    try:
        for name, src in (bring_near(todo, near, alive) if together else todo).items():
            alive()
            dst, n = series_dir / name, 2
            while taken(src, dst):
                dst, n = series_dir / numbered(name, n), n + 1
            if is_taken(dst):
                filed.add(name)
                continue
            if together:
                dst.parent.mkdir(parents=True, exist_ok=True)
                src.rename(dst)
            else:
                # Another Lire may have placed and renamed it during the copy.
                book_packs.place(src, dst, unfinished(dst), lambda name=name, src=src: missing(name, src, books()))
            placed += 1
            filed.add(name)
    finally:
        if together:
            shutil.rmtree(near, ignore_errors=True)
    if lost:
        raise next(iter(lost.values()))
    return placed


FILED: dict[tuple, tuple] = {}  # {download: (its names already in the library, the books shown before the rest)}


def filed_of(t) -> tuple[set, set]:
    """The same torrent grabbed again is another download."""
    return FILED.setdefault((t["hash"], t.get("added_on")), (set(), set()))


def shown(t) -> set:
    return FILED.get((t["hash"], t.get("added_on")), ((), ()))[1]


async def file_beside(t, sh, series_dir: Path, files, alive):
    """The books of a torrent held back by one file that cannot be read or copied: in the library, under their clean names
    and shown, while the torrent itself waits as before, its pages with it. Nothing as long as a file is still to come."""
    m, h, (filed, seen) = importer.core(), t["hash"], filed_of(t)
    with m.db() as con:  # both files would stay side by side until the end
        upgrade = con.execute("SELECT 1 FROM upgrades WHERE status = 'grabbed' AND info_hash = ?", (h.lower(),)).fetchone()
    kind = kinds.get(sh["kind"])
    if upgrade or kind.flatten or kind.folder == kinds.AUTHOR_TITLE:
        return
    titles, _ = tidy.known_names(sh["kind"], series_dir.name)
    parts = tidy.in_parts([f["name"] for f in files])

    def books():
        out = {}
        for f in files:
            try:
                got = there(Path(t["source_root"]), Path(t["source"]), [f])
            except OSError:
                continue
            if got is None:
                return {}
            out |= {name: src for name, src in got.items() if src.suffix.lower() in importer.BOOKS
                    and name not in parts and not holds((series_dir / name).parent)}
        return out

    def place(found):
        for name in [n for n in found if n not in filed]:
            try:
                place_all({name: found[name]}, series_dir, alive, False, titles, filed)
            except (OSError, shutil.Error) as exc:
                if full(exc):
                    return

    async def run():
        found = await asyncio.to_thread(books)
        if found and await m.svc.qbit.files(h):  # not deleted meanwhile
            await asyncio.to_thread(place, found)
        return (filed & found.keys()) - seen
    new = set()
    try:
        if new := await tidy.guarded(run()):
            log.info("%s: %d books filed, the rest waits", t.get("name"), len(new))
            seen |= new
            await importer.show(sh, series_dir.name)
    except (tidy.Running, LeadsOut, RuntimeError, httpx.HTTPError) as exc:  # next pass
        seen -= new
        log.warning("%s: %r", t.get("name"), exc)


async def bring(t) -> bool:
    """The files of a finished torrent put in its series folder; False while it has to wait. Waiting for the files is
    a normal state (`awaiting`), a completed folder that is not there or a copy that fails is a problem."""
    qbit = importer.core().svc.qbit
    key = (t.get("client"), t.get("remote"))
    if PLACED_TAG in importer.core().torrent_tags(t):
        qbit.awaiting.discard(key)
        importer.cleared(key)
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
    series_dir, files = importer.local_path(t, t.get("save_path")), []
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
    except Unread as exc:
        log.warning("%s: %r", t.get("name"), exc)
        return problem("unread", exc.filename)
    except (OSError, RuntimeError) as exc:  # no right to look there, links that loop
        log.warning("%s: %r", t.get("name"), exc)
        if files:
            await file_beside(t, sh, series_dir, files, alive)
        return problem("unseen_folder", str(root))
    if not whole:
        qbit.problems.pop(key, None)
        if key not in qbit.awaiting:
            log.info("%s: finished, waiting for its files in %s", t.get("name"), source)
        qbit.awaiting.add(key)
        note_arrivals(t["hash"], await asyncio.to_thread(arrived, source, files))
        return False

    titles, _ = tidy.known_names(sh["kind"], series_dir.name)
    filed = set() if audiobook else filed_of(t)[0]

    async def place():
        if not await qbit.files(t["hash"]):  # deleted with its series since: its folder must not come back
            return None
        n = await asyncio.to_thread(place_all, {name: src for name, src in found.items() if name not in filed}, series_dir,
                                    alive, audiobook, titles, filed)
        return n if await qbit.files(t["hash"]) else None  # removed during the copy: nothing to announce

    try:
        placed = await tidy.guarded(place())
        if placed is None:
            return False
        await qbit.add_tags([t["hash"]], PLACED_TAG)
        FILED.pop((t["hash"], t.get("added_on")), None)
    except tidy.Running:  # files are being moved: next pass
        return False
    except httpx.HTTPError as exc:  # not tagged: next pass, which places nothing twice
        log.warning("%s: %r", t.get("name"), exc)
        return False
    except (OSError, shutil.Error) as exc:
        log.warning("%s: %r", t.get("name"), exc)
        if not full(exc):
            await file_beside(t, sh, series_dir, files, alive)
        return problem("unread", exc.filename) if isinstance(exc, Unread) else problem("not_copied", str(source))
    qbit.awaiting.discard(key)
    qbit.problems.pop(key, None)
    log.info("%s: %d files placed from %s", t.get("name"), placed, source)
    return True
