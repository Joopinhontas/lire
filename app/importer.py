"""Import: the one path every finished Lire download takes into the library.

    loose images packed into CBZ -> the books of a pack given to their own folders (book_packs) -> volumes renamed
    (Settings > Media management) -> the file an upgrade replaces set aside -> each reader (Kavita, Komga) scans the series folder -> events (history, the reader's notification)

The scanner loop looks at qBittorrent every pass and imports each series folder whose downloads are complete and
not yet tagged 'lire-scanned'. A folder is never imported while a tidy run is moving files: it waits one pass.
Reading progress is saved before a rename (tidy.snapshot) and put back by the tidy task once the readers rescanned.
Nothing downloaded is deleted here: a replaced file only gets a '.replaced' suffix."""
import asyncio
import logging
import time
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

import book_packs
import events
import kinds
import monitor
import profiles
import readers
import settings as conf
import tidy
from dlclients import OFFLINE
from pack import ARCHIVES, pack_images
from parse import fmt_volumes

log = logging.getLogger("lire")
SCANNED_TAG = "lire-scanned"
SOON = 8  # seconds between two passes while a download is on the way (else main.LOOP_PLAN decides)
COVERS_EVERY = 450
FULL_EVERY = 45
scan = {"tick": 0, "rescan": False, "covers": 0.0, "full": 0.0}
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


async def pack_torrent(t):
    """CBZ for every loose-image volume of a finished torrent; returns the files written."""
    m = core()
    content = local_path(t, t.get("content_path"))
    series_dir = local_path(t, f"{m.torrent_shelf(t)['save'].rstrip('/')}/{m.series_folder(t)}")
    if not conf.get("media.pack_images") or content is None or series_dir is None or not content.is_dir():
        return []
    if kinds.get(m.torrent_shelf(t)["kind"]).folder == kinds.AUTHOR_TITLE:  # a book's cover is no comic page
        return []
    try:
        made = await asyncio.to_thread(pack_images, content, series_dir, m.series_folder(t))
    except OSError as exc:
        log.warning("pack %s: %s", t.get("name"), exc)
        return []
    if made:
        log.info("packed %s into %s", t.get("name"), made)
    return made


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
    """Once, at start: library settings, then images finished before this version are packed."""
    m = core()
    try:
        await prepare_libraries()
    except Exception as exc:  # noqa: BLE001
        log.warning("prepare libraries: %r", exc)
    try:
        for t in await m.svc.qbit.torrents():
            if t.get("category") in m.CATEGORY_KIND and "lire" in m.torrent_tags(t) and t.get("progress", 0) >= 1:
                scan["rescan"] |= bool(await pack_torrent(t))
    except Exception as exc:  # noqa: BLE001
        log.warning("startup pack: %r", exc)


# ---------- One series folder ----------

def volume_file(series_dir: Path, folder: str, number: int, old: Path | None, old_fmt, prof):
    """The file of the series folder that holds volume `number` in a better format than the one it replaces."""
    rank = profiles.format_rank(old_fmt, prof)
    for path in sorted(p for p in series_dir.rglob("*") if p.is_file() and p.suffix.lower() in ARCHIVES):
        if path != old and path.stat().st_size and tidy.classify(path.stem, folder) == ("T", number) \
                and profiles.format_rank(profiles.file_format(path.name), prof) < rank:
            return path
    return None


async def finish_upgrades(sh, folder, hashes):
    """Upgrades these downloads bring: once the better file is in the series folder, the file it replaces is set
    aside. Returns [(series row, volume number)] of the upgrades that ended (replaced, or old file kept)."""
    marks = ",".join("?" * len(hashes))
    with core().db() as con:
        rows = con.execute(f"SELECT id, series_id, number, old_file, old_fmt FROM upgrades WHERE status = 'grabbed' "
                           f"AND info_hash IN ({marks})", [h.lower() for h in hashes]).fetchall()
    done = []
    for uid, sid, number, old_file, old_fmt in rows:
        s = monitor.one_series(sid)
        old = monitor.local_file(s["kind"], s["lang"], old_file)
        new = volume_file(sh["local"] / folder, folder, number, old, old_fmt, profiles.profile(s["profile_id"], s["kind"]))
        replaced = False
        if new and old and old.is_file():  # never touch the old file before the new one is really there
            try:
                await tidy.snapshot(sh, folder)
                replaced = await tidy.set_aside(old)
            except (httpx.HTTPError, OSError) as exc:
                log.warning("upgrade %s T%s: old file kept (%r)", folder, number, exc)
        with core().db() as con:
            con.execute("UPDATE upgrades SET status = ?, done_at = ? WHERE id = ?",
                        ("done" if replaced else "kept", time.time(), uid))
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


async def import_folder(kind, lang, folder, torrents):
    """The whole pipeline for the finished downloads of one series folder."""
    m = core()
    sh = m.shelf(kind, lang)
    hashes = [t["hash"] for t in torrents]
    for t in torrents:
        await pack_torrent(t)
    upgraded, given = [], []
    try:  # a pack of books: each file to the folder of its own book, before anything is renamed
        given = await tidy.guarded(book_packs.share(sh, folder))
    except Exception as exc:  # noqa: BLE001  never block an import: the files stay for the manual import
        log.warning("import %s: pack not shared out: %r", folder, exc)
    try:
        if conf.get("media.rename"):  # clean names before Kavita first sees the files
            await tidy.tidy_folder(kind, lang, folder, scan=False)
        upgraded = await finish_upgrades(sh, folder, hashes)
    except Exception as exc:  # noqa: BLE001  renaming is a nicety, never block an import
        log.warning("import %s: tidy or upgrade step failed: %r", folder, exc)
    if kinds.get(kind).library == kinds.NO_LIBRARY:  # an audiobook: Audiobookshelf scans it, Kavita and Komga
        import books  # never list audio files
        await books.audio_imported(sh, folder)
    else:
        for rd in readers.configured() or [readers.index()]:
            try:
                for path in (folder, *given):
                    await rd.scan_folder(f"{rd.root(sh)}/{path}")
            except httpx.HTTPError:
                if rd is readers.index():
                    raise  # the folder is tried again next pass
                log.warning("%s scan of %s/%s failed", rd.name, kind, folder)
    await m.svc.qbit.add_tags(hashes, SCANNED_TAG)
    log.info("scan requested for %s/%s", kind, folder)
    monitor.refresh_soon(kind, lang, folder)
    for t in torrents:
        events.emit("imported", series=folder, release=t.get("name"), info_hash=t["hash"], kind=kind, lang=lang)
    landed(hashes, page_of(kind, torrents))
    for s, number in upgraded:
        events.emit("upgraded", series=s["title"], volumes=fmt_volumes({number}), kind=kind, lang=lang, ref=s["ref"],
                    admins=True, link=f"#/series/{s['id']}")


async def scanner_pass():
    """One look at the download clients. Returns SOON while something is on the way: a volume that takes thirty
    seconds to download no longer waits as long again to be seen."""
    m = core()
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
    ready: dict[tuple[str, str, str], list] = {}
    for t in torrents:
        tags = m.torrent_tags(t)
        if "lire" not in tags or SCANNED_TAG in tags or t.get("state") == OFFLINE:  # its client is stopped: later
            continue
        if t.get("state") == "moving":
            scan["rescan"] = True
        elif t.get("progress", 0) >= 1:
            ready.setdefault((m.CATEGORY_KIND[t["category"]], m.torrent_lang(t), m.series_folder(t)), []).append(t)
    for (kind, lang, folder), found in ready.items():
        if tidy.state["running"]:  # a tidy run is moving files: this folder waits for the next pass
            continue
        await import_folder(kind, lang, folder, found)
        scan["rescan"] = True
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
    return SOON if busy or scan["rescan"] else None
