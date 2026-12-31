"""Import: the one path every finished Lire download takes into the library.

    files taken from the completed folder of their client, when it has one (completed.py) -> loose images packed into CBZ
    -> the books of a pack given to their own folders (book_packs) -> volumes renamed
    (Settings > Media management) -> the file an upgrade replaces set aside -> each reader (Kavita, Komga) scans the series folder -> events (history, the reader's notification)

The scanner loop looks at qBittorrent every pass and imports each series folder whose downloads are complete and
not yet tagged 'lire-scanned'. A folder is never imported while a tidy run is moving files: it waits one pass.
Reading progress is saved before a rename (tidy.snapshot) and put back by the tidy task once the readers rescanned.
Nothing downloaded is deleted here: a replaced file only gets a '.replaced' suffix."""
import asyncio
import logging
import os
import time
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

import book_packs
import book_tidy
import events
import kinds
import monitor
import profiles
import readers
import settings as conf
import tidy
from dlclients import OFFLINE, PLACED_TAG, USENET
from pack import ARCHIVES, IMAGES, UNREAD, Unread, files_under, full, hidden, pack_images
from parse import fmt_volumes, parse_volumes

log = logging.getLogger("lire")
SCANNED_TAG = "lire-scanned"
UNREAD_KEPT = "library.unread"  # pack.UNREAD
UNTIDY = "library.untidy"  # {"kind/lang/folder": [tries, not before]}: folders to rename again; outlives a restart
UNPACKED = "library.unpacked"  # {hash: [tries, not before, untold]}: some of its pages still to pack; outlives a restart
TIDY_TRIES = 20  # at the next pass, then 1, 3, 7, 15... minutes later, at last every six hours: about three days in all
BOOKS = {*ARCHIVES, *(f".{fmt}" for fmt in tidy.BOOK_FORMATS)}
SOON = 8  # seconds between two passes while a download is on the way (else main.LOOP_PLAN decides)
COVERS_EVERY = 450
FULL_EVERY = 45
SWEEP_EVERY = 86400
scan = {"tick": 0, "rescan": False, "covers": 0.0, "full": 0.0, "swept": 0.0}
cover_tries: dict[str, float] = {}


def core():
    import main
    return main


def local_path(t, path):
    """Path of a qBittorrent path inside Lire's own mounts, or None when it lies elsewhere."""
    sh = core().torrent_shelf(t)
    root = sh["save"].rstrip("/")
    path = (path or "").rstrip("/")
    if path != root and not path.startswith(root + "/"):
        return None
    return Path(str(sh["local"]) + path[len(root):])


class NotPacked(Exception):
    """Some pages could not be packed. `full`: the disk has no room, the download is not imported yet. `bare`: it has
    brought nothing at all, there is nothing to announce. `path`: what the library does not let read, if that is why."""

    def __init__(self, exc: OSError, made=(), content=None):
        super().__init__(str(exc))
        self.full, self.made, self.path = full(exc), list(made), exc.filename if isinstance(exc, Unread) else None
        self.bare = not made and not any(Path(rel).suffix.lower() in BOOKS for rel in files_under(content))


async def pack_torrent(t):
    """CBZ for every loose-image volume of a finished torrent; returns the files written. Each folder of pages is packed
    once: a volume deleted or renamed since does not come back, one that could not be packed is tried at each start."""
    import completed
    m = core()
    content = local_path(t, t.get("content_path"))
    series_dir = local_path(t, f"{m.torrent_shelf(t)['save'].rstrip('/')}/{m.series_folder(t)}")
    if not conf.get("media.pack_images") or content is None or series_dir is None:
        return []
    if kinds.get(m.torrent_shelf(t)["kind"]).folder == kinds.AUTHOR_TITLE:  # a book's cover is no comic page
        return []

    def packed(pages):
        with m.db() as con:
            con.execute("INSERT OR REPLACE INTO packed_pages VALUES (?, ?, ?)", (t["hash"], pages, time.time()))
    made, folder, save = [], m.series_folder(t), local_path(t, t.get("save_path"))
    try:
        if not content.is_dir() or await asyncio.to_thread(completed.holds, series_dir):
            return []
        try:
            files = [] if t.get("protocol") == USENET or save is None else await m.svc.qbit.files(t["hash"])
        except httpx.HTTPError:
            files = []
        pages = [path for f in files if (path := save / f["name"]).suffix.lower() in IMAGES and content in path.parents]
        with m.db() as con:
            done = {f for f, in con.execute("SELECT folder FROM packed_pages WHERE info_hash = ?", (t["hash"],))}
        await asyncio.to_thread(pack_images, content, series_dir, folder, lambda stem: tidy.volumes_held(stem, folder),
                                tidy.folder_reader(folder, *tidy.known_names(m.torrent_shelf(t)["kind"], folder)), done, packed, made,
                                pages)
    except OSError as exc:  # full, or a read that failed once: nothing says there is nothing to pack
        log.warning("pack %s: %r", t.get("name"), exc)
        raise NotPacked(exc, made, content) from exc
    except Exception as exc:  # noqa: BLE001  one odd release never blocks the others
        log.warning("pack %s: %r", t.get("name"), exc)
    if made:
        log.info("packed %s into %s", t.get("name"), made)
    return made


def remember_unpacked(t, failed: bool, untold=0):
    """Its pages are tried again: at the next pass, then 1, 3, 7... minutes later, at last every six hours. `untold`: when
    it was imported, if nobody was told because it had brought nothing yet."""
    known = conf.get_raw(UNPACKED, {})
    tries = known.pop(t["hash"], (0,))[0]
    if failed:
        known[t["hash"]] = [tries + 1, time.time() + min(60 * (2 ** min(tries, 9) - 1), 6 * 3600), untold]
    elif not tries:
        return
    conf.put_raw(UNPACKED, known or None)


async def pack(t, late=False) -> NotPacked | list:
    """pack_torrent, what fails kept for later: the names it made, or its NotPacked. `late`: imported already."""
    key, problems = (t.get("client"), t.get("remote")), core().svc.qbit.problems
    try:
        got = await pack_torrent(t)
    except NotPacked as exc:
        got = exc
    failed = isinstance(got, NotPacked)
    if failed:
        problems[key] = {"code": "not_packed", "path": got.path or str(core().torrent_shelf(t)["local"] / core().series_folder(t))}
    elif (problems.get(key) or {}).get("code") == "not_packed":
        del problems[key]
    untold = conf.get_raw(UNPACKED, {}).get(t["hash"], (0, 0, 0))[2] if late else failed and got.bare and time.time()
    if late and untold and (got.made if failed else got):
        announce(core().CATEGORY_KIND[t["category"]], core().torrent_lang(t), core().series_folder(t), [t])
        untold = 0
    if not failed or late or not got.full:
        remember_unpacked(t, failed, untold or 0)
    return got


async def pack_again(torrents):
    """The pages that could not be packed when their download was imported."""
    m, listed = core(), {t["hash"]: t for t in torrents}
    for h, (_, at, _) in conf.get_raw(UNPACKED, {}).items():
        t = listed.get(h)
        if t is None:  # deleted from its client
            remember_unpacked({"hash": h}, False)
            continue
        if tidy.state["running"]:
            return
        if (t.get("state") == OFFLINE or SCANNED_TAG not in m.torrent_tags(t)
                or time.time() < at < time.time() + 6 * 3600):  # further: the clock has moved
            continue
        got = await pack(t, late=True)
        if made := got.made if isinstance(got, NotPacked) else got:
            kind, lang, folder = m.CATEGORY_KIND[t["category"]], m.torrent_lang(t), m.series_folder(t)
            log.info("%s: %s packed at last", t.get("name"), made)
            scan["rescan"] = True
            await scan_readers(m.shelf(kind, lang), kind, folder)
            monitor.refresh_soon(kind, lang, folder)


async def prepare_libraries():
    """Lire's libraries skip loose images: image releases are packed into CBZ instead (no duplicate series)."""
    m = core()
    if not conf.get("media.pack_images"):
        return
    for rd in readers.configured():  # Komga never indexes loose images: nothing to change there
        for sh in m.shelves():
            try:
                if await rd.skip_loose_images(rd.lib_name(sh)):
                    log.info("%s library %s no longer indexes loose images", rd.name, rd.lib_name(sh))
            except httpx.HTTPError as exc:
                log.warning("library %s: %s", rd.lib_name(sh), exc)


async def ensure_covers():
    """Give every manga series without a cover the AniList artwork, in each reader (visible inside it too)."""
    for rd in readers.configured():
        try:
            await reader_covers(rd)
        except httpx.HTTPError as exc:
            log.warning("covers in %s: %s", rd.name, exc)


async def reader_covers(rd):
    svc = core().svc
    root = rd.root(core().shelf("manga")).rstrip("/") + "/"
    with core().db() as con:
        by_folder = dict(con.execute("SELECT folder, anilist_id FROM grabs WHERE anilist_id IS NOT NULL").fetchall())
    for s in await rd.recent_series(limit=500):
        tried = f"{rd.name}:{s['id']}"
        if s.get("coverImage") or time.time() - cover_tries.get(tried, 0) < 86400:
            continue
        cover_tries[tried] = time.time()
        folder = (s.get("folderPath") or "").removeprefix(root).split("/")[0]
        url = None
        if folder in by_folder:
            try:
                url = (await svc.series_card(by_folder[folder])).get("cover")
            except httpx.HTTPError:
                url = None
        url = url or await svc.anilist_cover(s["name"])
        if url:
            try:
                await rd.set_cover_url(s["id"], url)
                log.info("cover set for %s in %s", s["name"], rd.name)
            except httpx.HTTPError as exc:
                log.warning("cover %s: %s", s["name"], exc)


async def start():
    """Once, at start: library settings, then the pages no pass has packed yet."""
    m = core()
    try:
        await prepare_libraries()
    except Exception as exc:  # noqa: BLE001
        log.warning("prepare libraries: %r", exc)
    try:
        for t in await m.svc.qbit.torrents():
            if t.get("source") and PLACED_TAG not in m.torrent_tags(t):  # not in the library yet: packed once placed
                continue
            if t.get("category") in m.CATEGORY_KIND and "lire" in m.torrent_tags(t) and t.get("progress", 0) >= 1:
                if t["hash"] in conf.get_raw(UNPACKED, {}):
                    got = await pack(t, late=True)
                    scan["rescan"] |= bool(got.made if isinstance(got, NotPacked) else got)
                    continue
                try:
                    scan["rescan"] |= bool(await pack_torrent(t))
                except NotPacked as exc:  # logged; the next start packs it
                    scan["rescan"] |= bool(exc.made)
    except Exception as exc:  # noqa: BLE001
        log.warning("startup pack: %r", exc)


# ---------- One series folder ----------

def file_ids(folder: Path) -> dict:
    """{path: identity on disk} of the files of a folder: a file is found again under the name tidy gives it."""
    out = {}
    for path in folder.rglob("*") if folder.is_dir() else ():
        try:
            st = path.stat()
        except OSError:  # a dead link
            continue
        out[path] = (st.st_dev, st.st_ino)
    return out


def replaced_file(sh, folder: str, s, old_file, before) -> Path | None:
    """The file an upgrade replaces, where it is now. Books keep Lire's own path, the others the reader's."""
    old = monitor.local_file(s["kind"], s["lang"], old_file)
    if old is None and old_file and s["kind"] == book_packs.KIND and sh["local"] / folder in Path(old_file).parents:
        old = Path(old_file)
    if old is None or old.is_file():
        return old
    known = (before or {}).get(old)
    return next((path for path, same in file_ids(sh["local"] / folder).items() if known and same == known), None)


def volume_file(series_dir: Path, folder: str, number: int, old: Path | None, old_fmt, prof, names=()):
    """The file of the series folder that holds volume `number` in a better format than the one it replaces."""
    rank = profiles.format_rank(old_fmt, prof)
    for path in sorted(p for p in series_dir.rglob("*") if p.suffix.lower() in ARCHIVES and p.is_file()):
        rel = path.relative_to(series_dir).as_posix()
        kind, volume, title = tidy.read_name(path.stem, folder, names)
        if path != old and (kind, volume) == ("T", number) and not title and not hidden(rel) and path.stat().st_size \
                and not tidy.misplaced(rel, title, volume, folder, names, {}) \
                and profiles.format_rank(profiles.file_format(path.name), prof) < rank:
            return path
    return None


def book_file(work: Path, folder: str, old: Path | None, old_fmt, prof):
    """The same for a book: a file whose name says this work and nothing else (a pack leaves other books there)."""
    import books
    rank = profiles.format_rank(old_fmt, prof)
    found = [p for p in books.book_files(work) if p != old and book_tidy.says_work(p.name, folder)
             and profiles.format_rank(profiles.file_format(p.name), prof) < rank]
    return min(found, key=lambda p: profiles.format_rank(profiles.file_format(p.name), prof), default=None)


async def finish_upgrades(sh, folder, hashes, before=None):
    """Upgrades these downloads bring: once the better file is in the series folder, the file it replaces is set
    aside. A file of several volumes ('T01-T03') stays until each of them has its better file. `before`: file_ids from
    before the folder was tidied. Returns [(series row, volume number)] of the volumes that have their better file."""
    marks = ",".join("?" * len(hashes))
    with core().db() as con:
        rows = con.execute(f"SELECT id, series_id, number, old_file, old_fmt FROM upgrades WHERE status = 'grabbed' "
                           f"AND info_hash IN ({marks})", [h.lower() for h in hashes]).fetchall()
    done, series_dir = [], sh["local"] / folder
    for uid, sid, number, old_file, old_fmt in rows:
        s = monitor.one_series(sid)
        old = replaced_file(sh, folder, s, old_file, before)
        prof = profiles.profile(s["profile_id"], s["kind"])

        def better(n):
            if s["kind"] == book_packs.KIND:
                return book_file(series_dir, folder, old, old_fmt, prof)
            return volume_file(series_dir, folder, n, old, old_fmt, prof, s["names"] or ())
        new, replaced = better(number), False
        if new and old and old.name.endswith(tidy.REPLACED):  # another volume of the same file came first
            replaced = True
        elif new and old and old.is_file():  # never touch the old file before the new one is really there
            holds = {number}
            if s["kind"] != book_packs.KIND:
                holds |= parse_volumes(tidy.strip_series(old.stem, folder))[0] | {
                    v["number"] for v in monitor.volume_rows(sid) if v["file"] == old_file}
            if all(better(n) for n in holds):
                try:
                    await tidy.snapshot(sh, folder)
                    replaced = bool(await tidy.set_aside(old))
                except (httpx.HTTPError, OSError) as exc:
                    log.warning("upgrade %s T%s: old file kept (%r)", folder, number, exc)
            else:
                log.info("upgrade %s T%s: %s stays, it holds other volumes", folder, number, old.name)
        with core().db() as con:
            con.execute("UPDATE upgrades SET status = ?, done_at = ? WHERE id = ?",
                        ("done" if replaced else "kept", time.time(), uid))
        if new:
            done.append((s, number))
    return done


def landed(hashes, link=None):
    """Tell each reader whose grab just reached Kavita: one notification per reader and series. `link`: the page
    of a kind whose grabs know no AniList id (books)."""
    marks = ",".join("?" * len(hashes))
    with core().db() as con:
        rows = con.execute(f"SELECT user_id, anilist_id, series, folder, volumes FROM grabs WHERE user_id IS NOT NULL "
                           f"AND info_hash IN ({marks})", [h.lower() for h in hashes]).fetchall()
        mags = {r[0]: r[1] for r in con.execute("SELECT title, ref FROM series_monitor WHERE kind = 'magazine'")}
    found: dict[tuple, set] = {}
    for uid, aid, series, folder, vols in rows:
        found.setdefault((uid, aid, series or folder), set()).update(monitor.parse_label(vols))
    for (uid, aid, series), vols in found.items():
        page = link or (f"#/serie/{aid}?{urlencode({'q': series})}" if aid else f"#/bd?{urlencode({'q': series})}")
        text = "" if link else fmt_volumes(vols)
        if not link and not aid and series in mags:  # a magazine: '#130', and its page
            text, page = kinds.volumes_text("magazine", vols, mags[series]), f"#/magazine/{quote(mags[series])}"
        events.tell("imported", series, text, page, users=[uid])


def page_of(kind, torrents):
    """The in-app page of a downloaded book (its tag names the work); None for the kinds landed() links itself."""
    if kinds.get(kind).source != kinds.OPENLIBRARY:
        return None
    m = core()
    for t in torrents:
        parsed = kinds.parse_tag(m.series_tag(m.torrent_tags(t)) or "")
        if parsed:
            return kinds.get(parsed[0]).page(parsed[1])
    return None


def filed(folder: Path, files) -> bool:
    """One of the books of a torrent (`files`, as its client lists them) is in this series folder: a script copied it
    there from another machine. Its size tells it, to the byte: a half made copy or the older edition of the same name
    does not count, and a book tidy renamed still does. Only books: releases of one team share the same small files."""
    sizes = {f.get("size") for f in files if Path(f["name"]).suffix.lower() in BOOKS} - {None, 0}
    for rel in files_under(folder) if sizes else ():
        if Path(rel).suffix.lower() in BOOKS and not hidden(rel):
            try:
                if (folder / rel).stat().st_size in sizes:
                    return True
            except OSError:  # gone since it was listed
                continue
    return False


async def astray(t) -> bool:
    """A finished torrent with none of its files where its client says they are, nor filed in its series folder (the
    client, or a script of it, moved them elsewhere): announcing it would be wrong. A place Lire has no way to look at
    tells nothing."""
    qbit, content, save = core().svc.qbit, local_path(t, t.get("content_path")), local_path(t, t.get("save_path"))
    key = (t.get("client"), t.get("remote"))
    if t.get("apart") and PLACED_TAG not in core().torrent_tags(t) and (content is None or save is None):
        # Grabbed for a completed folder, then moved by its client out of every save folder: the library has nothing.
        if key not in qbit.problems:
            log.warning("%s: finished in %s, outside the save folders", t.get("name"), t.get("content_path"))
        qbit.problems[key] = {"code": "unseen_folder", "path": t.get("content_path")}
        return True
    try:
        if t.get("protocol") == USENET or content is None or save is None or content.exists():  # settle() looks after usenet
            cleared(key)
            return False
        files = [f for f in await qbit.files(t["hash"]) if f.get("priority", 1)]
        series_dir = core().torrent_shelf(t)["local"] / core().series_folder(t)
        if not files or any((save / f["name"]).exists() for f in files) or filed(series_dir, files):
            cleared(key)
            return False
    except httpx.HTTPError:  # nothing says they are gone
        return False
    except OSError as exc:  # no right to look there, or a disk that fails: this download waits, not the others
        log.warning("%s: %r", t.get("name"), exc)
    if key not in qbit.problems:
        log.warning("%s: finished in %s, but no file is there", t.get("name"), t.get("content_path"))
        qbit.problems[key] = {"code": "unseen_folder", "path": t.get("content_path")}
    return True


def cleared(key):
    """The files of a download are where they belong. Pages that could not be packed keep their own problem."""
    problems = core().svc.qbit.problems
    if (problems.get(key) or {}).get("code") != "not_packed":
        problems.pop(key, None)


async def unfiled() -> list | None:
    """What System > Health says of each finished download Lire cannot file: the problem its import met, or files that
    have stopped coming (completed.stuck_since). None while nothing tells: a client that does not answer, or no pass
    since the start."""
    import completed
    m = core()
    loop = m.LOOPS.get("scanner")
    if loop is not None and not loop.get("finished"):
        return None
    try:
        torrents = await m.svc.qbit.torrents()
    except httpx.HTTPError:
        return None
    out, hours = [], conf.get("download.stall_hours")
    for t in torrents:
        tags = m.torrent_tags(t)
        imported = SCANNED_TAG in tags and (t.get("problem") or {}).get("code") != "not_packed"  # all but some pages
        if ("lire" not in tags or imported or m.STALLED_TAG in tags or t.get("progress", 0) < 1
                or t.get("category") not in m.CATEGORY_KIND):
            continue
        problem = t.get("problem")
        if (problem or {}).get("code") == "unseen_folder" and local_path(t, t.get("content_path")) \
                and local_path(t, t.get("save_path")):
            # Where Lire looks, and not there yet: a script may bring it from another machine.
            completed.note_arrivals(t["hash"], None)
            if time.time() - completed.stuck_since(t["hash"]) < hours * 3600:
                continue
        if not problem and t.get("awaiting") and time.time() - completed.stuck_since(t["hash"]) >= hours * 3600:
            problem = {"code": "not_arrived", "path": t.get("source"), "hours": f"{hours:g}"}
        if problem:
            out.append({"level": "error", "code": "not_filed", "params": {
                "hash": t["hash"], "name": t.get("name") or t["hash"], "reason": problem["code"],
                "path": problem.get("path") or "", "hours": problem.get("hours", "")}})
    return out


async def tidy_up(kind, lang, folder, scan=True):
    """The clean names of a series folder. What kept its name for a reason that may pass is tried again (tidy_again):
    the torrent that brought it is tagged once and for all."""
    key, later = f"{kind}/{lang}/{folder}", True
    tries, _ = conf.get_raw(UNTIDY, {}).get(key, (0, 0))
    try:
        report = await tidy.tidy_folder(kind, lang, folder, scan=scan)
        later = bool(report and report["later"])
    except tidy.Running:
        later = None
        raise
    finally:
        if later is not None and (later or tries):
            known = conf.get_raw(UNTIDY, {})
            known.pop(key, None)
            if later and tries < TIDY_TRIES:
                known[key] = [tries + 1, time.time() + min(60 * (2 ** min(tries, 9) - 1), 6 * 3600)]
            conf.put_raw(UNTIDY, known or None)


def readable_again(key) -> bool:
    """A folder of this series that failed can be listed again: what waited for it need not wait longer."""
    kind, lang, folder = key.split("/", 2)
    series = str(core().shelf(kind, lang)["local"] / folder)
    for path in [p for k in UNREAD if (p := k.removeprefix("list ")) != k and (p == series or p.startswith(series + "/"))]:
        try:
            os.scandir(path).close()
            return True
        except OSError:
            continue
    return False


async def show(sh, folder):
    """The clean names of what was just put in a series folder, then the readers. Its download is not over."""
    try:
        if conf.get("media.rename"):
            await tidy_up(sh["kind"], sh["lang"], folder, scan=False)
    except tidy.Running:
        raise
    except Exception as exc:  # noqa: BLE001  renaming is a nicety, never block an import
        log.warning("rename %s: %r", folder, exc)
    await scan_readers(sh, sh["kind"], folder)
    log.info("scan requested for %s/%s", sh["kind"], folder)
    monitor.refresh_soon(sh["kind"], sh["lang"], folder)


async def tidy_again():
    for key, (_, at) in conf.get_raw(UNTIDY, {}).items():
        if tidy.state["running"] or not conf.get("media.rename"):
            return
        if time.time() < at <= time.time() + 6 * 3600 and not await asyncio.to_thread(readable_again, key):
            continue
        try:
            await tidy_up(*key.split("/", 2))
        except Exception as exc:  # noqa: BLE001  renaming is a nicety
            log.warning("rename %s again: %r", key, exc)


async def scan_readers(sh, kind, *folders):
    for rd in readers.configured() or [readers.index()]:
        try:
            for path in folders:
                await rd.scan_folder(f"{rd.root(sh)}/{path}")
        except httpx.HTTPError:
            if rd is readers.index():
                raise  # the folder is tried again next pass
            log.warning("%s scan of %s/%s failed", rd.name, kind, folders[0])


def announce(kind, lang, folder, torrents):
    for t in torrents:
        events.emit("imported", series=folder, release=t.get("name"), info_hash=t["hash"], kind=kind, lang=lang)
    if torrents:
        landed([t["hash"] for t in torrents], page_of(kind, torrents))


async def import_folder(kind, lang, folder, torrents):
    """The whole pipeline for the finished downloads of one series folder; False when it has to wait for a later pass."""
    m = core()
    sh = m.shelf(kind, lang)
    waiting, bare = [], []
    for t in torrents:
        got = await pack(t)
        if isinstance(got, NotPacked) and got.full:  # neither announced nor tagged: the next pass finds it again
            waiting.append(t)
        elif isinstance(got, NotPacked) and got.bare:  # announced with its first volume
            bare.append(t)
    if waiting:
        torrents = [t for t in torrents if t not in waiting]
        if not torrents:
            return False
    hashes = [t["hash"] for t in torrents]
    if tidy.state["running"]:  # a run started while the pages were packed: this folder waits for the next pass
        return False
    upgraded, given = [], []
    before = file_ids(sh["local"] / folder)
    try:  # a pack of books: each file to the folder of its own book, before anything is renamed
        given = await tidy.guarded(book_packs.share(sh, folder))
    except tidy.Running:
        return False
    except Exception as exc:  # noqa: BLE001  never block an import: the files stay for the manual import
        log.warning("import %s: pack not shared out: %r", folder, exc)
    try:
        if conf.get("media.rename"):  # clean names before Kavita first sees the files
            await tidy_up(kind, lang, folder, scan=False)
        upgraded = await tidy.guarded(finish_upgrades(sh, folder, hashes, before))
    except tidy.Running:  # a run pressed on the page meanwhile: what is left is done in the next pass
        return False
    except Exception as exc:  # noqa: BLE001  renaming is a nicety, never block an import
        log.warning("import %s: tidy or upgrade step failed: %r", folder, exc)
    if kinds.get(kind).library == kinds.NO_LIBRARY:  # an audiobook: Audiobookshelf scans it, Kavita and Komga
        import books  # never list audio files
        await books.audio_imported(sh, folder)
    else:
        await scan_readers(sh, kind, folder, *given)
    await m.svc.qbit.add_tags(hashes, SCANNED_TAG)
    log.info("scan requested for %s/%s", kind, folder)
    monitor.refresh_soon(kind, lang, folder)
    announce(kind, lang, folder, [t for t in torrents if t not in bare])
    for s, number in upgraded:
        events.emit("upgraded", series=s["title"], volumes=fmt_volumes({number}), kind=kind, lang=lang, ref=s["ref"],
                    admins=True, link=f"#/series/{s['id']}")
    return True


def remember_unread(starting):
    """What the library does not let read, and since when: a restart does not begin the wait again."""
    kept = conf.get_raw(UNREAD_KEPT, {})
    if starting:
        UNREAD.clear()
        UNREAD.update({k: list(v) for k, v in kept.items()})
    elif kept != UNREAD:
        conf.put_raw(UNREAD_KEPT, {k: list(v) for k, v in UNREAD.items()} or None)


async def scanner_pass():
    """One look at the download clients. Returns SOON while something is on the way: a volume that takes thirty
    seconds to download no longer waits as long again to be seen."""
    import completed
    m = core()
    if time.time() - scan["swept"] > SWEEP_EVERY:
        scan["swept"] = time.time()
        try:
            await asyncio.to_thread(completed.sweep_all, m.shelves())
        except Exception as exc:  # noqa: BLE001  the disk only keeps a file for nothing
            log.warning("unfinished copies: %r", exc)
    remember_unread(scan["tick"] == 0)
    if scan["tick"] == 0:
        await start()
    if scan["tick"] == 0 or (scan["covers"] and time.time() - scan["covers"] > COVERS_EVERY):
        scan["covers"] = time.time()
        try:
            await ensure_covers()
        except Exception as exc:  # noqa: BLE001  covers are cosmetic, never break the scanner
            log.warning("covers: %r", exc)
    scan["tick"] += 1
    torrents = [t for t in await m.svc.qbit.torrents() if t.get("category") in m.CATEGORY_KIND]
    await m.svc.qbit.move_tags()
    for gone in completed.FILED.keys() - {(t["hash"], t.get("added_on")) for t in torrents}:
        del completed.FILED[gone]
    ready: dict[tuple[str, str, str], list] = {}
    for t in torrents:
        tags = m.torrent_tags(t)
        if "lire" not in tags or SCANNED_TAG in tags or t.get("state") == OFFLINE:  # its client is stopped: later
            continue
        if t.get("state") == "moving":
            scan["rescan"] = True
        elif t.get("progress", 0) >= 1 and (await completed.bring(t) if t.get("source") else not await astray(t)):
            ready.setdefault((m.CATEGORY_KIND[t["category"]], m.torrent_lang(t), m.series_folder(t)), []).append(t)
    await tidy_again()
    failed = None
    try:
        await pack_again(torrents)
    except Exception as exc:  # noqa: BLE001  tried again later, never before the imports
        log.warning("pages packed again: %r", exc)
    for (kind, lang, folder), found in ready.items():
        if tidy.state["running"]:  # a tidy run is moving files: this folder waits for the next pass
            continue
        try:
            if await import_folder(kind, lang, folder, found) is not False:  # False: it waits for a later pass
                scan["rescan"] = True
        except Exception as exc:  # noqa: BLE001  one folder that fails never holds back the others
            log.warning("import %s: %r", folder, exc)
            failed = failed or exc
    busy = any("lire" in m.torrent_tags(t) and (t.get("dlspeed", 0) > 0 or t.get("state") in ("moving", "metaDL"))
               for t in torrents if t.get("progress", 0) < 1 or t.get("state") == "moving")
    # Whole libraries are read once the downloads are over, or every FULL_EVERY while they last: each series folder was
    # already scanned on its own.
    if (scan["rescan"] and not any(t.get("state") == "moving" for t in torrents)
            and (not busy or time.time() - scan["full"] >= FULL_EVERY)):
        scan["full"] = time.time()
        for rd in readers.configured() or [readers.index()]:
            for sh in m.shelves():
                try:  # a reader that is down scans on its own when it comes back
                    await rd.scan_library(rd.lib_name(sh))
                except httpx.HTTPError as exc:
                    log.warning("%s scan of %s failed: %r", rd.name, rd.lib_name(sh), exc)
        scan["rescan"] = False
    if failed:  # tried again next pass; the supervisor still sees that something is wrong
        raise failed
    return SOON if busy or scan["rescan"] else None
