"""Monitored series and volumes, Sonarr style.

Every series Lire knows becomes a row of `series_monitor` (monitored or not, edition lock, quality profile,
language shelf) with one `series_volumes` row per volume (monitored flag, release date, owned file and format).
A volume's state is derived, never stored: downloaded, downloading, paper (the person who follows the series has it
on paper, paper.py), unreleased (dated in the future), unmonitored or missing. Three supervised loops keep it current:
  - refresh: imports the Kavita libraries, refreshes files, metadata and release dates;
  - search: Wanted > Missing (and Cutoff Unmet when the profile allows upgrades), a few series per run, every day
    until grabbed;
  - rss: the latest indexer releases matched against everything wanted, between full searches.
Grabs go through main.grab_entry and features.hold, so member approval applies as everywhere else. A finished
upgrade is completed by the import pipeline (importer.py), which sets the replaced file aside.

A volume only exists here on evidence in the series' own language: a file owned, a release seen on the indexers,
a dated edition. The count of the original edition (AniList, MangaUpdates) never creates volumes for a
translation, which is often behind: its total stays unknown rather than wrong."""
import asyncio
import json
import logging
import re
import time
from functools import partial
from pathlib import Path
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Request
from i18n import tr
from parse import EXTRAS, VARIANTS, alias_tokens, analyse, match_series, tokens
from plan import build_plan, plausible_cap
from pydantic import BaseModel, Field

import commands
import disk
import events
import kinds
import paper
import profiles
import releases_calendar as rc
import settings as conf
import upstream

router = APIRouter()
ROUTERS = [router, profiles.router, rc.router]
log = logging.getLogger("lire")

SEARCH_GAP = 20  # seconds between two series of one search run
REFRESH_EVERY = 6 * 3600
IMPORT_EVERY = 6 * 3600
REFRESH_MAX = 3
IMPORT_RESOLVE_MAX = 10
ARRIVING = 2 * 3600  # a finished download counts as on its way this long: Kavita is indexing it
PACK_RATIO = 0.5  # an automatic grab takes a pack only when at least half of it is wanted
STATES = ("downloaded", "downloading", "paper", "unreleased", "unmonitored", "missing")

SERIES_COLS = ("id", "kind", "ref", "lang", "title", "cover", "query", "monitored", "monitor_new", "variant",
               "profile_id", "folder", "card", "names", "status", "total", "kavita_id", "user_id", "added_at",
               "refreshed_at", "searched_at", "last_result", "loose", "author_ref")
VOLUME_COLS = ("series_id", "number", "monitored", "release_date", "has_file", "file", "fmt", "source", "grabbed_at")
_import = {"due": 0.0}
_rss = {"at": 0.0}
_rss_seen: dict[str, float] = {}
_search_lock = asyncio.Lock()
# Kinds whose volumes are not small consecutive numbers (magazine issues: '#130', or 202603 for a cover month) bring
# their own refresh, search and RSS steps: {kind: {"refresh": async (s), "search": async (s, numbers, user, entry),
# "rss": (s, raws, missing, top, prof, rps)}}. IMPORTERS run after each library import (folders found on disk).
HOOKS: dict[str, dict] = {}
IMPORTERS: list = []
SEEN = "monitor.shelves_seen"  # shelves of manga and comics Lire itself has seen files on
LISTED = 100_000  # series asked to the reader at most: a full page says nothing of what is not on it
EMPTIED = "monitor.shelves_emptied"  # shelves of manga and comics whose series the reader suddenly stopped listing
_lost: set = set()  # shelves already told as lost


def core():
    """main.py, looked up at call time: it imports this module, and tests reload it between runs."""
    import main
    return main


def db():
    return core().db()


# ---------- Rows ----------

def series_rows(where="", params=()):
    with db() as con:
        rows = con.execute(f"SELECT {', '.join(SERIES_COLS)} FROM series_monitor {where}", params).fetchall()
    out = []
    for row in rows:
        s = dict(zip(SERIES_COLS, row))
        s["card"] = json.loads(s["card"]) if s["card"] else None
        s["names"] = json.loads(s["names"]) if s["names"] else [s["query"] or s["title"]]
        s["last_result"] = json.loads(s["last_result"]) if s["last_result"] else None
        s["monitored"], s["monitor_new"] = bool(s["monitored"]), bool(s["monitor_new"])
        out.append(s)
    return out


def one_series(sid):
    rows = series_rows("WHERE id = ?", (sid,))
    if not rows:
        raise HTTPException(404, tr("series_unknown"))
    return rows[0]


def volume_rows(sid):
    """The volumes of a series. `paper`: the person who follows it has this one on paper and wants no file of it."""
    with db() as con:
        rows = con.execute(f"""SELECT {', '.join('v.' + c for c in VOLUME_COLS)}, EXISTS (
            SELECT 1 FROM series_monitor s JOIN paper_series o USING (user_id, kind, ref, lang)
            JOIN paper_volumes p USING (user_id, kind, ref, lang)
            WHERE s.id = v.series_id AND p.number = v.number AND NOT o.digital)
            FROM series_volumes v WHERE v.series_id = ? ORDER BY v.number""", (sid,)).fetchall()
    return [{**dict(zip(VOLUME_COLS, r)), "paper": bool(r[-1])} for r in rows]


def on_paper(s) -> set:
    """Every number not to look for because the person who follows the series has it on paper, listed or not yet."""
    return paper.skipped({"id": s["user_id"]}, s["kind"], s["ref"], s["lang"]) if s["user_id"] else set()


def below_cutoff(v, prof) -> bool:
    """True for a file a better one would replace; nobody waits for a better file of a volume kept on paper."""
    return bool(v["has_file"] and not v["paper"] and not profiles.meets_cutoff(v["fmt"], prof))


def cover_of(s):
    return s["cover"] or (s["card"] or {}).get("cover")


def volume_state(v, series_monitored, downloading, today):
    """downloaded > downloading > paper > unreleased > unmonitored > missing. A dated volume turns from unreleased to
    missing on its release day."""
    if v["has_file"]:
        return "downloaded"
    if v["number"] in downloading:
        return "downloading"
    if v.get("paper"):
        return "paper"
    if str(v.get("source") or "").startswith("expected:") and v["source"][9:] > today:  # an expected issue (2.6.0)
        return "unreleased"
    if v["release_date"] and v["release_date"] > today:
        return "unreleased"
    if not (series_monitored and v["monitored"]):
        return "unmonitored"
    return "missing"


def known_files(kind, ref, lang) -> set:
    """The volumes on disk at the last refresh of a series, for when the reader does not answer."""
    with db() as con:
        return {r[0] for r in con.execute("SELECT number FROM series_volumes v JOIN series_monitor s ON s.id = v.series_id "
                                          "WHERE s.kind = ? AND s.ref = ? AND s.lang = ? AND v.has_file = 1",
                                          (kind, ref, lang))}


def known_french(anilist_id) -> list:
    """[French title] of a manga as last seen, for when MangaDex does not answer."""
    with db() as con:
        return [r[0] for r in con.execute("SELECT title FROM series_monitor WHERE kind = 'manga' AND ref = ? AND "
                                          "lang = 'fr' AND title != ''", (str(anilist_id),))]


def parse_label(label):
    """'1-3, 5' (parse.fmt_volumes) back to {1, 2, 3, 5}."""
    out = set()
    for part in (label or "").split(","):
        a, _, b = part.strip().partition("-")
        if a.isdigit() and (not b or b.isdigit()):
            out.update(range(int(a), int(b or a) + 1))
    return out


def series_key(s):
    return kinds.tag(s["kind"], s["ref"])


def searchable(s):
    return kinds.get(s["kind"]).named(s["ref"])


async def downloading_map(torrents=None):
    """{(series tag, lang): volumes on their way}, from live Lire torrents and the grab history. A download that
    just finished still counts until Kavita has had time to index it (ARRIVING), so it is never searched again."""
    import book_packs
    from completed import lately, pending
    from dlclients import PLACED_TAG
    m = core()
    if torrents is None:
        try:
            torrents = await m.svc.qbit.torrents()
        except (httpx.HTTPError, RuntimeError):
            return {}
    live, also, late = {}, {}, lately(ARRIVING)
    for t in torrents:
        tags = m.torrent_tags(t)
        tag = m.series_tag(tags)
        arriving = (t.get("progress", 0) < 1 or time.time() - (t.get("completion_on") or 0) < ARRIVING
                    or pending(t, tags) or (PLACED_TAG in tags and t["hash"].lower() in late))
        if tag and arriving and m.STALLED_TAG not in tags and t.get("category") in m.CATEGORY_KIND:
            live[t["hash"].lower()] = (tag, m.torrent_lang(t))
            for ref in book_packs.brought(tags):  # a pack: the other books of the series it holds
                also[(kinds.tag(book_packs.KIND, ref), m.torrent_lang(t))] = {1}
    if not live:
        return {}
    marks = ",".join("?" * len(live))
    with db() as con:
        rows = con.execute(f"SELECT info_hash, volumes FROM grabs WHERE info_hash IN ({marks})", list(live)).fetchall()
    out: dict[tuple, set] = {}
    for key, vols in also.items():
        out.setdefault(key, set()).update(vols)
    for h, label in rows:
        out.setdefault(live[h], set()).update(parse_label(label))
    return out


def counts(s, vols, downloading, prof, today):
    c = dict.fromkeys(STATES, 0)
    c["cutoff"] = 0
    for v in vols:
        c[volume_state(v, s["monitored"], downloading, today)] += 1
        c["cutoff"] += below_cutoff(v, prof)
    c["total"] = len(vols)
    return c


def next_release(vols, today):
    upcoming = [v for v in vols if v["release_date"] and v["release_date"] >= today and not v["has_file"]
                and not v["paper"]]
    v = min(upcoming, key=lambda v: v["release_date"], default=None)
    return {"number": v["number"], "date": v["release_date"]} if v else None


def single_body(s, numbers) -> str:
    """A notification's volumes as people read them ('1-3', '#130'), or nothing for a kind of one volume per work
    (a book is not 'volume 1')."""
    if kinds.get(s["kind"]).max_volume == 1:
        return ""
    return kinds.volumes_text(s["kind"], numbers, s["ref"], s["lang"])


def wanted_gaps(sid, downloading=frozenset(), today=None):
    """The gap logic in one place: {"missing": [numbers], "cutoff": [numbers], "unreleased": [numbers]} for one
    series. Missing means monitored, released (or undated) and not owned nor on its way."""
    s = one_series(sid)
    prof = profiles.profile(s["profile_id"], s["kind"])
    today = today or rc.today()
    out = {"missing": [], "cutoff": [], "unreleased": []}
    for v in volume_rows(sid):
        state = volume_state(v, s["monitored"], downloading, today)
        if state in ("missing", "unreleased") and (state == "missing" or v["monitored"]):
            out[state].append(v["number"])
        if below_cutoff(v, prof):
            out["cutoff"].append(v["number"])
    return out


def volume_cap(sid):
    """The highest volume number the series' kind allows."""
    with db() as con:
        row = con.execute("SELECT kind FROM series_monitor WHERE id = ?", (sid,)).fetchone()
    return kinds.get(row[0] if row else None).max_volume


def add_volumes(sid, numbers, monitored):
    cap = volume_cap(sid)
    with db() as con:
        con.executemany("INSERT OR IGNORE INTO series_volumes (series_id, number, monitored) VALUES (?,?,?)",
                        [(sid, n, int(monitored)) for n in numbers if 1 <= n <= cap])


# ---------- A shelf that is not there ----------

def lost_now(only=None) -> dict:
    """{(kind, lang): {"path", "files"}} of the shelves Lire knows files on, but whose folder is absent, unreadable or
    without a single book: far more often a disk that is not mounted than a library someone emptied. What was known is
    kept and nothing is searched there, until the files are back or an admin says it really is empty (accept_empty).

    What is owned of manga and comics comes from the reader, and Lire works without seeing their folders: only a shelf
    it has seen files on can be lost from its side. The reader can lose one too (`reader`: its name, see note_listing).
    `accept`: False while Lire sees files the reader does not list, there is nothing to accept then."""
    m, out = core(), {}
    with db() as con:
        rows = con.execute("SELECT s.kind, s.lang, COUNT(*) FROM series_monitor s JOIN series_volumes v ON "
                           "v.series_id = s.id WHERE v.has_file = 1 GROUP BY s.kind, s.lang").fetchall()
    known: dict = {}
    for kind, lang, n in rows:
        shelf = (kinds.get(kind).home, lang)
        known[shelf] = known.get(shelf, 0) + n
    seen, emptied = conf.get_raw(SEEN, []), conf.get_raw(EMPTIED, [])
    for shelf, files in known.items():
        if (only and shelf != only) or shelf[0] not in kinds.homes():
            continue
        path, name = Path(m.shelf(*shelf)["local"]), ":".join(shelf)
        from_reader = kinds.get(shelf[0]).source in (kinds.ANILIST, kinds.QUERY)
        try:
            there = disk.holds_media(path)
        except OSError:
            there = False
        if there and from_reader and name not in seen:
            seen = [*seen, name]
            conf.put_raw(SEEN, seen)
        if not there and (not from_reader or name in seen):
            out[shelf] = {"path": str(path), "files": files, "reader": "", "accept": True}
        elif from_reader and name in emptied:
            out[shelf] = {"path": str(path), "files": files, "reader": index_reader().label, "accept": not there}
        if shelf in out and shelf not in _lost:
            _lost.add(shelf)
            log.warning("shelf %s: %s, but Lire knows %d file(s) there: they are kept as owned and nothing is searched "
                        "for this shelf", name, f"{out[shelf]['reader']} lists nothing any more" if out[shelf]["reader"]
                        else f"{path} is missing, unreadable or empty", files)
        elif shelf not in out and shelf in _lost:
            _lost.discard(shelf)
            log.info("shelf %s is back", name)
    return out


async def lost_shelves() -> dict:
    return await asyncio.to_thread(lost_now)


async def shelf_lost(kind, lang) -> bool:
    """True when the shelf of this kind and language is lost: what is not found there may still be owned."""
    return bool(await asyncio.to_thread(lost_now, (kinds.get(kind).home, lang)))


async def accept_empty(kind, lang):
    """An admin says a lost shelf really is empty: its files are gone, those the reader still lists excepted. When the
    reader lists its manga or comics as usual, only the folder is no longer waited for."""
    home = kinds.get(kind).home
    name, emptied, left = f"{home}:{lang}", conf.get_raw(EMPTIED, []), set()
    from_reader = kinds.get(home).source in (kinds.ANILIST, kinds.QUERY)
    if name in emptied:
        sh, rd = core().shelf(home, lang), index_reader()
        if lib := await rd.library(rd.lib_name(sh)):
            left = {str(x["id"]) for x in await rd.recent_series(limit=LISTED, library_id=lib)}
    if not from_reader or name in emptied:
        gone = [(r["id"],) for r in series_rows("WHERE lang = ?", (lang,))
                if kinds.get(r["kind"]).home == home and str(r["kavita_id"]) not in left]
        with db() as con:
            con.executemany("UPDATE series_volumes SET has_file = 0, file = NULL, fmt = NULL WHERE series_id = ?", gone)
    conf.put_raw(SEEN, [x for x in conf.get_raw(SEEN, []) if x != name])
    conf.put_raw(EMPTIED, [x for x in conf.get_raw(EMPTIED, []) if x != name])
    _lost.discard((home, lang))


def note_listing(sh, listed: int):
    """Komga marks a whole library as deleted when its storage is empty for a while: a reader that suddenly lists
    nothing, or next to nothing, of a shelf with known files has lost sight of them, they are not gone."""
    name, emptied = f"{sh['kind']}:{sh['lang']}", conf.get_raw(EMPTIED, [])
    with db() as con:
        known = con.execute("SELECT COUNT(DISTINCT s.id) FROM series_monitor s JOIN series_volumes v ON v.series_id = "
                            "s.id WHERE v.has_file = 1 AND s.kind = ? AND s.lang = ?", (sh["kind"], sh["lang"])).fetchone()[0]
    lost = listed < LISTED and listed * 10 < known
    if lost != (name in emptied):
        conf.put_raw(EMPTIED, [x for x in emptied if x != name] + ([name] if lost else []))


async def check_listing(sh, rd):
    if lib := await rd.library(rd.lib_name(sh)):
        note_listing(sh, len(await rd.recent_series(limit=LISTED, library_id=lib)))


async def still_owned(s, sh, rd, volumes, files) -> dict | None:
    """The volumes Lire knew that the reader no longer lists, {number: [file]}, when their file is still on disk: it is
    the reader that lost it. None when the whole shelf is lost and nobody can tell."""
    gone = {v["number"]: v["file"] for v in volume_rows(s["id"]) if v["has_file"] and v["number"] not in files}
    if not gone:
        return {}
    if not files:  # the whole series: is it alone?
        await check_listing(sh, rd)
    if await shelf_lost(s["kind"], s["lang"]):
        return None
    listed = {f.get("filePath") for v in volumes for c in v.get("chapters") or [] for f in c.get("files") or []}

    def there(path):  # a file still listed under another number is only numbered differently
        local = path and path not in listed and local_file(s["kind"], s["lang"], path)
        return bool(local) and (local.is_file() or disk.maybe_there(local, sh["local"]))

    return await asyncio.to_thread(lambda: {n: [path] for n, path in gone.items() if there(path)})


def known_owned(kind, ref, lang) -> set:
    """Volumes of a series Lire knows as owned while its shelf is lost, for the pages that ask the reader."""
    if (kinds.get(kind).home, lang) not in lost_now((kinds.get(kind).home, lang)):
        return set()
    with db() as con:
        return {n for (n,) in con.execute("SELECT v.number FROM series_volumes v JOIN series_monitor s ON s.id = "
                                          "v.series_id WHERE v.has_file = 1 AND s.kind = ? AND s.ref = ? AND s.lang = ?",
                                          (kind, str(ref), lang))}


# ---------- Following a series, library import ----------

def monitor_series(kind, ref, lang, *, title=None, cover=None, query="", variant=None, user_id=None, baseline=0):
    """Start monitoring a series for its coming volumes (the Follow button, an AniList list). Volumes up to
    `baseline`, the highest one owned now, are kept unmonitored: following never fills old gaps on its own.
    Returns (series id, True when it was not monitored before)."""
    with db() as con:
        row = con.execute("SELECT id, monitored FROM series_monitor WHERE kind = ? AND ref = ? AND lang = ?",
                          (kind, ref, lang)).fetchone()
        if row:
            sid, new = row[0], not row[1]
            con.execute("UPDATE series_monitor SET monitored = 1, searched_at = 0, variant = COALESCE(?, variant), "
                        "user_id = COALESCE(user_id, ?) WHERE id = ?", (variant, user_id, sid))
        else:
            sid, new = con.execute("INSERT INTO series_monitor (kind, ref, lang, title, cover, query, monitored, variant, "
                                   "user_id, added_at) VALUES (?,?,?,?,?,?,1,?,?,?)",
                                   (kind, ref, lang, title, cover, query, variant, user_id, time.time())).lastrowid, True
        if new:
            top = 0 if kind in HOOKS else min(baseline or 0, kinds.get(kind).max_volume)
            con.execute("UPDATE series_volumes SET monitored = 0 WHERE series_id = ? AND has_file = 0 AND number <= ?",
                        (sid, top))
            con.executemany("INSERT OR IGNORE INTO series_volumes (series_id, number, monitored) VALUES (?,?,0)",
                            [(sid, n) for n in range(1, top + 1)])
    return sid, new


def follow_state(kind, ref, lang):
    """What the series page shows on its Follow button: None when the series is not monitored."""
    with db() as con:
        row = con.execute("SELECT id FROM series_monitor WHERE kind = ? AND ref = ? AND lang = ? AND monitored = 1",
                          (kind, ref, lang)).fetchone()
        if not row:
            return None
        baseline = con.execute("SELECT COALESCE(MAX(number), 0) FROM series_volumes WHERE series_id = ? AND "
                               "(monitored = 0 OR has_file = 1)", (row[0],)).fetchone()[0]
    return {"id": row[0], "baseline": baseline}


class FollowIn(BaseModel):
    kind: str = Field(pattern=kinds.PATTERN)
    ref: str = Field(min_length=1, max_length=80)
    query: str = Field(default="", max_length=120)
    lang: str = Field(default="", max_length=8)
    variant: str = Field(default="", max_length=40)


@router.post("/api/servarr/follow")
async def follow(body: FollowIn, request: Request):
    """The Follow button of a series page: monitor the series for the volumes after the ones owned now. Stopping
    is an ordinary edit (monitored: false). A follow grabs on its own: not for members waiting on approval."""
    m = core()
    if not can_edit(request.state.user):
        raise HTTPException(403, tr("follow_needs_trust"))
    lang = m.pick_lang(body.lang)
    entry = m.cache.get(kinds.get(body.kind).cache_key(body.ref))
    if not entry:
        raise HTTPException(409, tr("reload_series"))
    own = await m.ownership(entry, lang)
    if down := m.reader_unknown(own):  # followed "after volume 0", everything owned would be downloaded again
        raise down
    owned, downloading, _, _ = own
    card = entry["card"]
    monitor_series(body.kind, body.ref, lang, title=entry["fr"][0] if entry["fr"] and lang == "fr" else card["title"],
                   cover=card.get("cover"), query=body.query, variant=body.variant or None,
                   user_id=request.state.user["id"], baseline=max([0, *owned, *downloading]))
    return {"follow": follow_state(body.kind, body.ref, lang)}


def is_side_book(name, titles):
    """True when a library series is a guide, artbook or the like of a work (its own name says so and the work's
    titles do not): it must never be linked to the main series' entry."""
    extra = set(tokens(name)) & EXTRAS
    return bool(extra) and not any(extra & set(tokens(t or "")) for t in titles)


async def confirmed_entry(name, aid):
    """The AniList entry found for a library series, or None when it is not that work. A search always answers
    something: the entry counts only when one of its titles (French ones included) names the library series."""
    m = core()
    card = await m.svc.series_card(aid)
    titles = [card.get("title"), card.get("romaji"), card.get("english"), *(card.get("synonyms") or [])]
    if is_side_book(name, titles):
        return None

    def named(names):
        return match_series(name, [alias_tokens(t) for t in names if t])[0]

    return aid if named(titles) or named((await m.svc.french_titles(card))[0]) else None


async def library_entry(k):
    """AniList id of a library series: the one its downloads were made for or the first search result, when
    confirmed; else the first confirmed result for its name or its short name ("Akira - Edition Originale")."""
    m = core()
    first = await m.anilist_id_for(k)
    if first and await confirmed_entry(k["name"], first):
        return first
    for query in dict.fromkeys((k["name"], re.split(r"\s+[-:(]", k["name"])[0])):
        for r in (await m.svc.search_series(query))[:3]:
            if r["id"] != first and await confirmed_entry(k["name"], r["id"]):
                return r["id"]
    return None


def index_reader():
    """The reader whose listing tells what Lire owns. When it changes (Kavita removed, Komga left alone), the
    series ids kept from the previous one mean nothing: they are dropped and found again by folder."""
    import readers
    rd = readers.index()
    if conf.get_raw("monitor.index_reader", "kavita") != rd.name:
        with db() as con:
            con.execute("UPDATE series_monitor SET kavita_id = NULL")
        conf.put_raw("monitor.index_reader", rd.name)
    return rd


def kavita_cover(s):
    import readers
    return readers.cover_url(s)


def forget_lost_series(sh, kavita_ids, linked):
    """Kavita series that vanished (a tidy merged them, or their files left): a series listed from the library only
    goes with it; one someone follows or asked for is unlinked, to be linked again by its folder."""
    with db() as con:
        rows = con.execute("SELECT id, kavita_id, monitored, user_id FROM series_monitor WHERE kind = ? AND lang = ? "
                           "AND kavita_id IS NOT NULL", (sh["kind"], sh["lang"])).fetchall()
        for sid, kid, monitored, user_id in rows:
            if kid in kavita_ids:
                continue
            linked.discard(kid)
            kept = monitored or user_id is not None or con.execute(
                "SELECT 1 FROM upgrades WHERE series_id = ?", (sid,)).fetchone()
            if kept:
                con.execute("UPDATE series_monitor SET kavita_id = NULL WHERE id = ?", (sid,))
            else:
                con.execute("DELETE FROM series_volumes WHERE series_id = ?", (sid,))
                con.execute("DELETE FROM series_monitor WHERE id = ?", (sid,))


async def import_library(resolve_max=IMPORT_RESOLVE_MAX):
    """Every series of the libraries Lire manages becomes a (unmonitored) series here. Manga are matched to
    AniList a few per pass; those without a match stay listed but are never searched. Returns how many are left.
    The listing is the index reader's (Kavita, else Komga); `kavita_id` holds that reader's series id. A shelf or a
    kind that fails counts as left and never stops the others."""
    m, rd = core(), index_reader()
    with db() as con:
        linked = {r[0] for r in con.execute("SELECT kavita_id FROM series_monitor WHERE kavita_id IS NOT NULL")}
    resolved, left = 0, 0
    for sh in m.shelves():
        try:
            done, later = await import_shelf(sh, rd, linked, resolve_max - resolved)
            resolved, left = resolved + done, left + later
        except httpx.TransportError as exc:  # the reader is down: it would not answer for the next shelf either
            log.warning("library import: %s: %r", rd.name, exc)
            left += 1
            break
        except Exception as exc:  # noqa: BLE001
            log.warning("library import, %s in %s: %r", sh["kind"], sh["lang"], exc)
            left += 1
    import books
    for hook in (*IMPORTERS, books.scan_library):  # books are matched from their folders on disk
        try:
            left += await hook() or 0
        except Exception as exc:  # noqa: BLE001
            log.warning("library import, %s: %r", getattr(hook, "__module__", hook), exc)
            left += 1
    return left


async def import_shelf(sh, rd, linked, resolve_max) -> tuple[int, int]:
    """import_library for one shelf: (series looked up on AniList, series left for a later pass)."""
    m, resolved, left = core(), 0, 0
    lib = await rd.library(rd.lib_name(sh))
    if not lib:
        return 0, 0
    root = rd.root(sh).rstrip("/") + "/"
    listed = await rd.recent_series(limit=LISTED, library_id=lib)
    note_listing(sh, len(listed))
    if len(listed) < LISTED and not await shelf_lost(sh["kind"], sh["lang"]):
        forget_lost_series(sh, {k["id"] for k in listed}, linked)
    for k in listed:
        if k["id"] in linked:
            continue
        folder = (k.get("folderPath") or "").removeprefix(root).split("/")[0] or k["name"]
        with db() as con:
            hit = con.execute("UPDATE series_monitor SET kavita_id = ?, cover = ? WHERE kind = ? AND lang = ? "
                              "AND folder = ? AND kavita_id IS NULL", (k["id"], kavita_cover(k), sh["kind"],
                                                                     sh["lang"], folder)).rowcount
        if hit:
            continue
        if kinds.get(sh["kind"]).source == kinds.QUERY:  # named by its folder: nothing to match
            ref = m.svc.slug(k["name"]) or f"k{k['id']}"
        elif kinds.get(sh["kind"]).source != kinds.ANILIST:  # books and magazines: matched by their own scan
            continue
        elif resolved >= resolve_max:
            left += 1
            continue
        else:
            resolved += 1
            try:
                aid = await library_entry(k)
            except httpx.HTTPError:
                left += 1
                continue
            ref = str(aid) if aid else f"k{k['id']}"
        with db() as con:
            con.execute("INSERT OR IGNORE INTO series_monitor (kind, ref, lang, title, cover, query, folder, "
                        "kavita_id, added_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (sh["kind"], ref, sh["lang"], k["name"], kavita_cover(k), k["name"], folder, k["id"],
                         time.time()))
            con.execute("UPDATE series_monitor SET kavita_id = ?, cover = ?, folder = COALESCE(folder, ?) "
                        "WHERE kind = ? AND ref = ? AND lang = ? AND kavita_id IS NULL",
                        (k["id"], kavita_cover(k), folder, sh["kind"], ref, sh["lang"]))
        linked.add(k["id"])
    return resolved, left


# ---------- Refresh: files, metadata, release dates ----------

def best_file(paths, prof):
    return min(paths, key=lambda p: profiles.format_rank(profiles.file_format(p), prof)) if paths else None


async def metadata(s):
    """(card, names, folder, title, status, total) for a series, without touching the indexers."""
    m = core()
    if kinds.get(s["kind"]).source == kinds.ANILIST and s["ref"].isdigit():
        card = await m.svc.series_card(int(s["ref"]))
        try:
            fr, _ = await m.svc.french_titles(card)
        except httpx.HTTPError:
            if not s["folder"]:
                raise
            return card, s["names"], s["folder"], s["title"], card.get("status"), card.get("volumes")
        names = m.svc.match_aliases(card, fr, s["query"] or "")
        title = fr[0] if fr and s["lang"] == "fr" else card["title"]
        folder = m.svc.folder_name(card, fr if s["lang"] == "fr" else [])
        return card, names, folder, title, card.get("status"), card.get("volumes")
    title = s["title"] or s["ref"]
    if kinds.get(s["kind"]).folder == kinds.AUTHOR_TITLE:  # '<Author>/<Title>' (books)
        folder = s["folder"] or kinds.folder_name(s["kind"], title, (s["card"] or {}).get("authors") or ())
    else:
        folder = s["folder"] or m.svc.folder_name({"id": s["ref"], "english": title}, [])
    return s["card"], s["names"], folder, title, s["status"], s["total"]


def edition_total(lang, status, total, top):
    """The volume count that can be shown for this language's edition, or None when it is unknown. AniList and
    MangaUpdates count the original edition: it only stands for the Japanese shelf, or for a translation that has
    visibly caught up with a finished series."""
    if not total or top > total:  # volumes past the count: the count belongs to a homonym
        return None
    if lang == "ja" or (status == "FINISHED" and top >= total):
        return total
    return None


async def refresh_series(s):
    """Owned files and formats from Kavita, metadata and release dates. Volumes are added on evidence only: a file,
    a dated edition in this language, and the original count for the Japanese shelf of a finished series."""
    if hook := HOOKS.get(s["kind"], {}).get("refresh"):
        if await shelf_lost(s["kind"], s["lang"]):  # these read the folder: what they do not find is not gone
            with db() as con:
                con.execute("UPDATE series_monitor SET refreshed_at = ? WHERE id = ?", (time.time(), s["id"]))
            return {"files": 0, "dates": 0}
        return await hook(s)
    m, k = core(), kinds.get(s["kind"])
    if k.source == kinds.OPENLIBRARY:  # a book: its file on disk and its edition's date
        import books
        return await books.refresh(s)
    sh = m.shelf(s["kind"], s["lang"])
    card, names, folder, title, status, total = await metadata(s)
    kavita_id, files, loose, rd = s["kavita_id"], None, s["loose"], index_reader()
    lib = await rd.library(rd.lib_name(sh))
    if lib and not kavita_id:
        _, found = await rd.owned_volumes(names, rd.lib_name(sh))
        kavita_id = next(iter(found), None)
    if kavita_id:
        volumes = await rd.volumes(kavita_id)
        files, loose = m.svc.volume_files(volumes, k.albums)
        kept = await still_owned(s, sh, rd, volumes, files)
        files, loose = (None, s["loose"]) if kept is None else (files | kept, loose)
    if k.source == kinds.ANILIST and status == "FINISHED" and not total:
        total, _ = await rc.mangaupdates_total((card or {}).get("romaji") or title, (card or {}).get("year"))
    dates = await rc.google_books(title, [alias_tokens(n) for n in names], s["lang"], s["variant"] or "Standard")
    prof = profiles.profile(s["profile_id"], s["kind"])
    have = {v["number"] for v in volume_rows(s["id"])}
    known = set(have) | set(files or {}) | set(dates)
    total = edition_total(s["lang"], status, total, max(known, default=0))
    if total and s["lang"] == "ja":
        known |= set(range(1, total + 1))
    if searchable(s):  # a series Lire cannot name lists what is there, not the gaps before it
        known = set(range(1, max(known, default=0) + 1))
    add_volumes(s["id"], known - have, s["monitor_new"])
    with db() as con:
        if files is not None:
            con.execute("UPDATE series_volumes SET has_file = 0, file = NULL, fmt = NULL WHERE series_id = ?", (s["id"],))
            for n, paths in files.items():
                path = best_file(paths, prof)
                con.execute("UPDATE series_volumes SET has_file = 1, file = ?, fmt = ? WHERE series_id = ? AND number = ?",
                            (path or None, profiles.file_format(path), s["id"], n))
        for n, d in dates.items():
            con.execute("UPDATE series_volumes SET release_date = ? WHERE series_id = ? AND number = ?", (d, s["id"], n))
        cover = s["cover"] if s["cover"] and s["cover"].startswith("/api/") else (card or {}).get("cover") or s["cover"]
        con.execute("UPDATE series_monitor SET card = ?, names = ?, folder = ?, title = ?, status = ?, total = ?, "
                    "kavita_id = ?, cover = ?, loose = ?, refreshed_at = ? WHERE id = ?",
                    (json.dumps(card) if card else None, json.dumps(names), folder, title, status, total, kavita_id,
                     cover, loose, time.time(), s["id"]))
    return {"files": len(files or {}), "dates": len(dates)}


def refresh_soon(kind, lang, folder, delay=300):
    """A download of this series was just imported or tidied: refresh it, and read the library listing again (Kavita
    may have merged or replaced series), once Kavita has had a few minutes to index it."""
    _import["due"] = min(_import["due"], time.time() + delay)
    with db() as con:
        con.execute("UPDATE series_monitor SET refreshed_at = ? WHERE kind = ? AND lang = ? AND folder = ?",
                    (time.time() - REFRESH_EVERY + delay, kind, lang, folder))


async def drop_lost_upgrades():
    """An upgrade whose download was removed or set aside is over: its volume may be upgraded again."""
    m = core()
    with db() as con:
        rows = con.execute("SELECT id, info_hash FROM upgrades WHERE status = 'grabbed'").fetchall()
    if not rows:
        return
    live, dead = {t["hash"].lower() for t in await m.svc.qbit.torrents()}, m.failed_hashes()
    lost = [(time.time(), uid) for uid, h in rows if h in dead or h not in live]
    with db() as con:
        con.executemany("UPDATE upgrades SET status = 'failed', done_at = ? WHERE id = ?", lost)


async def refresh_pass():
    if time.time() >= _import["due"]:
        try:
            left = await import_library()
        except Exception as exc:  # noqa: BLE001  what Lire already knows is still refreshed
            log.warning("library import: %r", exc)
            left = 1
        _import["due"] = time.time() + (60 if left else IMPORT_EVERY)
    else:
        for name in conf.get_raw(EMPTIED, []):  # its files may be back: do not wait for the next import to see it
            try:
                await check_listing(core().shelf(*name.split(":")), index_reader())
            except httpx.HTTPError as exc:
                log.warning("reader listing of %s: %r", name, exc)
    due = series_rows("WHERE refreshed_at < ? ORDER BY monitored DESC, refreshed_at LIMIT ?",
                      (time.time() - REFRESH_EVERY, REFRESH_MAX))
    for s in due:
        try:
            await refresh_series(s)
        except Exception as exc:  # one series with broken metadata must not stop the others
            log.warning("refresh %s: %r", s["title"], exc)
            with db() as con:
                con.execute("UPDATE series_monitor SET refreshed_at = ? WHERE id = ?", (time.time(), s["id"]))
    await drop_lost_upgrades()


# ---------- Search: Wanted > Missing and Cutoff Unmet ----------

async def entry_for(s):
    return await core().load_entry(s["kind"], s["ref"], s["query"] or "", refresh=True,
                                     title=s["title"] or s["ref"])


def mini_entry(s, releases):
    """A series entry made of a few releases (RSS hits), enough for main.grab_entry and features.hold."""
    m, anilist = core(), kinds.get(s["kind"]).source == kinds.ANILIST
    card = s["card"] or {"id": s["ref"], "title": s["title"], "english": s["title"], "romaji": None}
    return {"at": time.time(), "card": card, "fr": [s["title"]] if s["lang"] == "fr" and anilist else [],
            "names": s["names"], "queries": {s["query"] or s["title"]}, "releases": releases,
            "by_key": {m.release_key(r.raw): r for r in releases}, "folder": s["folder"] or s["title"],
            "kind": s["kind"], "tag": series_key(s), "anilist_id": int(s["ref"]) if anilist else None}


def acceptable(s, releases, prof, rps, variant):
    m = core()
    dead = m.failed_hashes()
    return [r for r in m.in_lang(releases, s["lang"]) if not r.reject and r.variant == variant
            and not getattr(r, "by_hand", False)  # a box set, or maybe another book, is never taken on its own (books)
            and r.info_hash not in dead and profiles.rejection(r, prof, rps) is None]


def edition_of(s, releases):
    """The edition a series is locked on, None when it is not. A word of its own title is no edition ("Perfect
    Garden"): a lock on one, from the time Lire read it so, means the regular edition."""
    locked = s["variant"]
    if locked and all(r.reject or r.variant != locked for r in releases) and any(
            VARIANTS.get(t) == locked for name in [s["title"], *s["names"]] for t in tokens(name or "")):
        return "Standard"
    return locked


def choose(s, ok, prof, rps, variant, wanted, everything, forced=False, known=None):
    """(picks, review): releases covering wanted volumes, best first by the profile. Packs that are mostly
    unwanted are left for a human unless the search was asked for by hand. `known`: volumes sure to exist
    (plan.plausible_cap), `everything` and `wanted` when None."""
    if not wanted or not ok:
        return [], []
    plan = build_plan(ok, variant, owned=(everything | wanted) - wanted, weight=lambda r: profiles.weight(r, prof, rps),
                      known=everything | wanted if known is None else known)
    picks, review = [], []
    for r, vols in plan.picks:
        new = vols & wanted
        if not new:
            continue
        (picks if forced or len(new) >= PACK_RATIO * len(vols) else review).append((r, new))
    return picks, review


def learned(releases, top, cap=None):
    """Volume numbers the indexers really show for a series, from its acceptable releases. One badly named release
    must not invent volumes: a number counts when two releases carry it, when it is the very next volume, or when
    it sits inside a pack that reaches back to known ground (volume 1 or a volume already known)."""
    support: dict[int, int] = {}
    for r in releases:
        for v in r.volumes:
            if v >= 1 and (cap is None or v <= cap):
                support[v] = support.get(v, 0) + 1
    seen = {v for v, n in support.items() if n >= 2}
    runs = [vols for r in releases if (vols := sorted(v for v in r.volumes if v in support))
            and vols[-1] - vols[0] == len(vols) - 1]  # single volumes and unbroken packs
    grew = True
    while grew:
        floor = max([top, *seen])
        new = {v for vols in runs if vols[0] <= floor + 1 and (len(vols) > 1 or vols[0] == floor + 1) for v in vols}
        grew = not new <= seen
        seen |= new
    return seen


async def grab(s, entry, picks, user=None):
    """Grab picks for a series as `user` (default: whoever monitors it). Members waiting on approval get a request
    instead. Returns (started release titles, request or None)."""
    m = core()
    import features
    if not picks:
        return set(), None
    owner = user or (m.get_user_by_id(s["user_id"]) if s["user_id"] else None)
    keys = {id(r): k for k, r in entry["by_key"].items()}
    wanted_keys = [keys[id(r)] for r, _ in picks if id(r) in keys]
    if owner and features.needs_approval(owner) and not (owner["id"] == s["user_id"] and features.approved_before(s)):
        held = features.hold(entry, wanted_keys, owner, s["lang"])
        return set(), held.get("request")
    res = await m.grab_entry(entry, wanted_keys, owner["id"] if owner else None, s["lang"])
    s["not_sent"] = res["errors"]  # for run_search
    return set(res["added"]) | set(res["skipped"]), None


async def in_a_pack(s) -> bool:
    """True when a pack already brought the book Lire is about to look for: it is marked as owned."""
    if kinds.get(s["kind"]).source != kinds.OPENLIBRARY:
        return False
    import books
    return await books.note_pack(s)


async def search_series(s, numbers=None, user=None, entry=None):
    """Search one series now for its missing volumes (or `numbers`) and, when the profile allows it, upgrades of
    volumes below the cutoff. Learns new volumes the indexers know about. Refused while its shelf is lost."""
    if await shelf_lost(s["kind"], s["lang"]):
        raise HTTPException(409, tr("shelf_lost"))
    if hook := HOOKS.get(s["kind"], {}).get("search"):
        return await hook(s, numbers, user, entry)
    m = core()
    await in_a_pack(s)
    entry = entry or await entry_for(s)
    prof, rps = profiles.profile(s["profile_id"], s["kind"]), profiles.release_profiles(True)
    variant = edition_of(s, entry["releases"]) or m.default_variant(m.in_lang(entry["releases"], s["lang"]))
    ok = acceptable(s, entry["releases"], prof, rps, variant)
    card = entry["card"]
    found = [v for r in ok for v in r.volumes if v >= 1]
    numbered = {v["number"] for v in volume_rows(s["id"])}
    cap = plausible_cap(card.get("volumes"), card.get("status"), found, numbered)
    top = max(numbered, default=0)
    seen = learned(ok, top, cap)
    add_volumes(s["id"], set(range(1, max(seen, default=0) + 1)), s["monitor_new"])
    vols = volume_rows(s["id"])
    downloading = (await downloading_map()).get((series_key(s), s["lang"]), set())
    today = rc.today()
    states = {v["number"]: volume_state(v, s["monitored"], downloading, today) for v in vols}
    if numbers is None:
        missing = {n for n, st in states.items() if st == "missing"}
    else:  # asked for by hand: monitored or not, on paper or not, like a manual search in Sonarr
        missing = {n for n, st in states.items() if st in ("missing", "unmonitored", "paper") and n in numbers}
    everything = seen | set(states)
    picks, review = choose(s, ok, prof, rps, variant, missing, everything, forced=numbers is not None)
    upgrade_picks = []
    if prof["upgrades"]:
        with db() as con:
            pending = {r[0] for r in con.execute("SELECT number FROM upgrades WHERE series_id = ? AND status = 'grabbed'",
                                                 (s["id"],))}
        low = {v["number"]: v for v in vols if v["has_file"] and not profiles.meets_cutoff(v["fmt"], prof)
               and v["number"] not in pending and v["monitored"]
               and (not v["paper"] if numbers is None else v["number"] in numbers)}
        worst = max((profiles.format_rank(v["fmt"], prof) for v in low.values()), default=0)
        better = [r for r in ok if r.fmt is not None and profiles.format_rank(r.fmt, prof) < worst]
        for r, new in choose(s, better, prof, rps, variant, set(low), everything, forced=False)[0]:
            new = {n for n in new if profiles.better(r, low[n]["fmt"], prof)}
            if new:
                upgrade_picks.append((r, new))
    started, request = await grab(s, entry, picks + upgrade_picks, user)
    grabbed = sorted({v for r, new in picks if r.title in started for v in new})
    upgraded = sorted({v for r, new in upgrade_picks if r.title in started for v in new})
    now = time.time()
    with db() as con:
        for r, new in picks + upgrade_picks:
            if r.title not in started:
                continue
            con.executemany("UPDATE series_volumes SET grabbed_at = ?, source = ? WHERE series_id = ? AND number = ?",
                            [(now, profiles.source_of(r), s["id"], n) for n in new])
        for r, new in upgrade_picks:
            if r.title in started:
                con.executemany("INSERT INTO upgrades (series_id, number, old_file, old_fmt, info_hash, release, created_at)"
                                " VALUES (?,?,?,?,?,?,?)", [(s["id"], n, low[n]["file"], low[n]["fmt"], r.info_hash,
                                                            r.title, now) for n in new])
    result = {"at": now, "grabbed": grabbed, "upgraded": upgraded, "review": [
        {"title": r.title, "volumes": sorted(new)} for r, new in review][:5], "missing": sorted(missing - set(grabbed)),
        "requested": bool(request), "error": None}
    with db() as con:
        con.execute("UPDATE series_monitor SET searched_at = ?, last_result = ? WHERE id = ?",
                    (now, json.dumps(result), s["id"]))
    if grabbed or upgraded:
        log.info("wanted %s: grabbed %s, upgrading %s", s["title"], grabbed, upgraded)
        if user is None:  # an automatic search: whoever asked by hand already sees the result
            events.tell("grabbed", s["title"], single_body(s, set(grabbed) | set(upgraded)), f"#/series/{s['id']}",
                        users=[s["user_id"]], admins=True)
    return result


_searching: dict[int, asyncio.Lock] = {}


async def run_search(s, *args):
    """search_series, one at a time for a series: two at once would download the same volumes twice. `not_sent` of the
    result says which files did not leave, and why."""
    import live
    async with _searching.setdefault(s["id"], asyncio.Lock()):
        result = await search_series(s, *args)
        if errors := s.get("not_sent"):
            result["not_sent"] = live.by_reason(errors)
            keep_result(s, result)
        return result


def keep_result(s, result):
    with db() as con:
        con.execute("UPDATE series_monitor SET last_result = ? WHERE id = ?", (json.dumps(result), s["id"]))


def failed_result(exc) -> dict:
    import live
    known = isinstance(exc, (HTTPException, httpx.HTTPError, core().ServiceDown))
    return {"at": time.time(), "grabbed": [], "upgraded": [], "review": [], "missing": [],
            "error": live.reason(exc) if known else exc.__class__.__name__}


def due_for_search(limit=None, lost=()):
    """Monitored series to search, oldest search first: those with wanted volumes, and continuing ones (their next
    volume may already be out). Series whose last download failed come first. Those of a `lost` shelf wait."""
    cutoff = time.time() - conf.get("indexers.search_hours") * 3600
    anilist = kinds.by_source(kinds.ANILIST)
    marks, others = ",".join("?" * len(anilist)), ",".join("?" * (len(kinds.NAMES) - len(anilist)))
    with db() as con:  # a grab the watchdog set aside makes its series due right away (grabs know AniList ids only)
        con.execute(f"""UPDATE series_monitor SET searched_at = 0 WHERE monitored = 1 AND id IN (
            SELECT s.id FROM series_monitor s
            JOIN grabs g ON (s.kind IN ({marks}) AND g.anilist_id = CAST(s.ref AS INTEGER))
            OR (s.kind IN ({others}) AND g.anilist_id IS NULL AND g.folder = s.folder)
            JOIN failed f ON f.info_hash = g.info_hash WHERE f.created_at > s.searched_at)""",
                    (*anilist, *(k for k in kinds.NAMES if k not in anilist)))
    rows = series_rows("WHERE monitored = 1 AND searched_at < ? ORDER BY searched_at", (cutoff,))
    today = rc.today()
    out = []
    for s in rows:
        if not searchable(s) or (kinds.get(s["kind"]).home, s["lang"]) in lost:
            continue
        if kinds.get(s["kind"]).source == kinds.OPENLIBRARY:
            import books
            if books.due_later(s):
                continue
        vols = volume_rows(s["id"])
        wants = any(volume_state(v, True, set(), today) == "missing" for v in vols)
        if wants or s["status"] != "FINISHED":
            out.append(s)
        if limit and len(out) >= limit:
            break
    return out


async def search_pass(limit=0, gap=None):
    """One run of the wanted search: `limit` series (0: the setting, None: all of them), one after the other."""
    if _search_lock.locked():
        return
    core().svc.patient.set(True)
    async with _search_lock:
        due = due_for_search(conf.get("indexers.search_max") if limit == 0 else limit, await lost_shelves())
        for i, s in enumerate(due):
            if i:
                await asyncio.sleep(SEARCH_GAP if gap is None else gap)
            try:
                await run_search(s)
            except Exception as exc:  # an indexer refusing one series must not stop the run
                log.warning("wanted search %s: %r", s["title"], exc)
                with db() as con:
                    con.execute("UPDATE series_monitor SET searched_at = ?, last_result = ? WHERE id = ?",
                                (time.time(), json.dumps(failed_result(exc)), s["id"]))


# ---------- RSS sync ----------

def reader_of(s):
    """What reads a release for a manga or a comic, with all a search knows of it (main.series_base): the short forms
    of its title, which need more care, its authors, its volume count once it is finished."""
    card, names = s["card"] or {}, [n for n in s["names"] if n]
    aliases = [alias_tokens(n) for n in names]
    short = {tuple(a) for a in aliases if any(len(b) > len(a) and b[:len(a)] == a for b in aliases)}
    return partial(analyse, aliases=aliases, categories=kinds.get(s["kind"]).categories, lang=None,
                   loose=short & core().svc.loose_aliases(card, [], names),
                   authors={t for name in card.get("authors") or [] for t in tokens(name) if len(t) > 2},
                   complete=card.get("volumes") if card.get("status") == "FINISHED" else None)


def rss_matches(s, raws, missing, top, prof, rps):
    """(release, wanted volumes) among the latest uploads for this series: missing volumes, and volumes after the
    last known one when the series monitors new volumes. The smallest set of releases, like a search."""
    if hook := HOOKS.get(s["kind"], {}).get("rss"):
        return hook(s, raws, missing, top, prof, rps)
    if kinds.get(s["kind"]).source == kinds.OPENLIBRARY:  # books are read against their titles and authors
        import books
        releases = books.rss_releases(s, raws)
    else:
        releases = list(map(reader_of(s), raws))
    variant = edition_of(s, releases) or "Standard"
    ok = acceptable(s, releases, prof, rps, variant)
    wanted = {v for r in ok for v in r.volumes if v in missing or (s["monitor_new"] and v > top)} - on_paper(s)
    everything = set(range(1, top + 1)) | {v for r in ok for v in r.volumes if v >= 1}
    return choose(s, ok, prof, rps, variant, wanted, everything, known=set(range(1, top + 1)))[0]


async def rss_pass():
    m = core()
    if time.time() - _rss["at"] < conf.get("indexers.rss_minutes") * 60 and not m.LOOPS.get("monitor_rss", {}).get("forced"):
        return
    _rss["at"] = time.time()
    lost = await lost_shelves()
    watched = [s for s in series_rows("WHERE monitored = 1") if searchable(s) and s["refreshed_at"]
               and (kinds.get(s["kind"]).home, s["lang"]) not in lost]
    if not watched:
        return
    raws = await m.svc.prowlarr_search("")
    if any(s["kind"] == "magazine" for s in watched):  # their categories are not all under the shared ones
        try:
            raws += await m.svc.prowlarr_search("", kinds.get("magazine").search)
        except httpx.HTTPError as exc:
            log.warning("rss magazines: %s", exc.__class__.__name__)
    now = time.time()
    for h, at in list(_rss_seen.items()):
        if now - at > 7 * 86400:
            _rss_seen.pop(h)
    fresh = [r for r in raws if (r.get("infoHash") or r.get("guid") or r.get("title")) not in _rss_seen]
    for r in fresh:
        _rss_seen[r.get("infoHash") or r.get("guid") or r.get("title")] = now
    if not fresh:
        return
    downloading = await downloading_map()
    today = rc.today()
    for s in watched:
        vols = volume_rows(s["id"])
        busy = downloading.get((series_key(s), s["lang"]), set())
        missing = {v["number"] for v in vols if volume_state(v, True, busy, today) == "missing"}
        top = max((v["number"] for v in vols), default=0)
        prof, rps = profiles.profile(s["profile_id"], s["kind"]), profiles.release_profiles(True)
        hits = rss_matches(s, fresh, missing, top, prof, rps)
        if not hits or await in_a_pack(s):
            continue
        try:
            add_volumes(s["id"], {v for _, new in hits for v in new if v > top}, True)
            entry = mini_entry(s, [r for r, _ in hits])
            started, _ = await grab(s, entry, hits)
        except Exception as exc:
            log.warning("rss grab %s: %r", s["title"], exc)
            continue
        grabbed = sorted({v for r, new in hits if r.title in started for v in new})
        if grabbed:
            with db() as con:
                con.executemany("UPDATE series_volumes SET grabbed_at = ? WHERE series_id = ? AND number = ?",
                                [(now, s["id"], n) for n in grabbed])
            log.info("rss %s: grabbed %s", s["title"], grabbed)
            events.tell("grabbed", s["title"], single_body(s, set(grabbed)), f"#/series/{s['id']}",
                        users=[s["user_id"]], admins=True)


def local_file(kind, lang, kavita_path):
    """Path of a file as the index reader sees it (Kavita, else Komga) inside Lire's own mounts, or None."""
    sh = core().shelf(kind, lang)
    root = index_reader().root(sh).rstrip("/")
    if not kavita_path or not kavita_path.startswith(root + "/"):
        return None
    return Path(str(sh["local"]) + kavita_path[len(root):])


# name: (one pass, seconds between passes, seconds without a heartbeat before /healthz complains, first delay)
LOOP_PLAN = {"monitor_refresh": (refresh_pass, 120, 3600, 90),
             "monitor_search": (search_pass, 900, 7200, 300),
             "monitor_rss": (rss_pass, 300, 3600, 600)}  # rss_pass keeps to Settings > Indexers itself


# ---------- API ----------

def can_edit(user):
    import features
    return user["role"] == "admin" or not features.needs_approval(user)


def series_view(s, vols, downloading, today):
    prof = profiles.profile(s["profile_id"], s["kind"])
    c = counts(s, vols, downloading, prof, today)
    k = kinds.KINDS.get(s["kind"])
    link = (f"{k.page(s['ref'])}?q={quote(k.search_words(s['query'], s['title']))}&rlang={s['lang']}"
            if k and k.named(s["ref"]) else None)
    return {"id": s["id"], "kind": s["kind"], "ref": s["ref"], "lang": s["lang"], "title": s["title"] or s["ref"],
            "cover": cover_of(s), "monitored": s["monitored"], "monitor_new": s["monitor_new"],
            "variant": s["variant"] or "Standard", "profile": {"id": prof["id"], "name": prof["name"]},
            "ended": s["status"] == "FINISHED", "status": s["status"], "total": s["total"], "counts": c,
            "next": next_release(vols, today), "searchable": searchable(s), "releases_link": link,
            "searched_at": s["searched_at"] or None, "refreshed_at": s["refreshed_at"] or None,
            "last_result": s["last_result"], "searching": commands.running("search", s["id"]),
            "shelf": core().shelf(s["kind"], s["lang"])["library"], "loose": s["loose"]}


@router.get("/api/servarr/series")
async def list_series():
    downloading = await downloading_map()
    today = rc.today()
    out = []
    for s in series_rows("ORDER BY title COLLATE NOCASE"):
        out.append(series_view(s, volume_rows(s["id"]), downloading.get((series_key(s), s["lang"]), set()), today))
    return {"series": out, "profiles": [{"id": p["id"], "name": p["name"]} for p in profiles.listed()]}


@router.get("/api/servarr/series/{sid}")
async def series_detail(sid: int, request: Request):
    s = one_series(sid)
    vols = volume_rows(sid)
    busy = (await downloading_map()).get((series_key(s), s["lang"]), set())
    today = rc.today()
    prof = profiles.profile(s["profile_id"], s["kind"])
    with db() as con:
        pending = {r[0] for r in con.execute("SELECT number FROM upgrades WHERE series_id = ? AND status = 'grabbed'",
                                             (sid,))}
    return {**series_view(s, vols, busy, today), "can_edit": can_edit(request.state.user),
            "profiles": [{"id": p["id"], "name": p["name"]} for p in profiles.listed()],
            "volumes": [{"number": v["number"], "state": volume_state(v, s["monitored"], busy, today),
                         "monitored": bool(v["monitored"]), "date": v["release_date"], "format": v["fmt"],
                         "file": (v["file"] or "").rsplit("/", 1)[-1] or None,
                         "cutoff_unmet": below_cutoff(v, prof),
                         "upgrading": v["number"] in pending} for v in vols]}


NUMBERS_MAX = 20_000  # volumes, or series, one call may name: more than fifty years of a daily


class SeriesEdit(BaseModel):
    monitored: bool | None = None
    monitor_new: bool | None = None
    variant: str | None = Field(default=None, max_length=40)
    profile_id: int | None = None


def apply_edit(ids, body: SeriesEdit):
    sets, params = [], []
    for col in ("monitored", "monitor_new"):
        value = getattr(body, col)
        if value is not None:
            sets.append(f"{col} = ?")
            params.append(int(value))
    if body.variant is not None:
        sets.append("variant = ?")
        params.append(body.variant.strip() or None)
    if body.profile_id is not None:
        if body.profile_id not in {p["id"] for p in profiles.listed()}:
            raise HTTPException(400, tr("bad_profile"))
        sets.append("profile_id = ?")
        params.append(body.profile_id)
    if not sets or not ids:
        return
    marks = ",".join("?" * len(ids))
    with db() as con:
        con.execute(f"UPDATE series_monitor SET {', '.join(sets)} WHERE id IN ({marks})", (*params, *ids))
        if body.monitored:  # monitoring a series again makes it due for a search
            con.execute(f"UPDATE series_monitor SET searched_at = 0 WHERE id IN ({marks})", ids)


@router.post("/api/servarr/series/{sid}")
async def edit_series(sid: int, body: SeriesEdit, request: Request):
    if not can_edit(request.state.user):
        raise HTTPException(403, tr("follow_needs_trust"))
    one_series(sid)
    apply_edit([sid], body)
    return await series_detail(sid, request)


class Bulk(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=NUMBERS_MAX)
    monitored: bool | None = None
    profile_id: int | None = None


@router.post("/api/admin/servarr/bulk")
async def bulk_edit(body: Bulk):
    apply_edit(body.ids, SeriesEdit(monitored=body.monitored, profile_id=body.profile_id))
    return {"ok": True, "count": len(body.ids)}


class VolumeEdit(BaseModel):
    numbers: list[int] = Field(min_length=1, max_length=NUMBERS_MAX)
    monitored: bool


@router.post("/api/servarr/series/{sid}/volumes")
async def edit_volumes(sid: int, body: VolumeEdit, request: Request):
    if not can_edit(request.state.user):
        raise HTTPException(403, tr("follow_needs_trust"))
    one_series(sid)
    with db() as con:
        con.executemany("UPDATE series_volumes SET monitored = ? WHERE series_id = ? AND number = ?",
                        [(int(body.monitored), sid, n) for n in body.numbers])
    return await series_detail(sid, request)


class SearchIn(BaseModel):
    numbers: list[int] | None = Field(default=None, max_length=NUMBERS_MAX)


@router.post("/api/servarr/series/{sid}/search")
async def search_now(sid: int, body: SearchIn, request: Request):
    """Search a series by hand (all its wanted volumes, or the given ones). Members waiting on approval get a
    request instead of a download, like on the series page. A long search goes on in the background ({"started": true}):
    `searching` and `last_result` of the series then tell how it goes."""
    s, user = one_series(sid), request.state.user
    if not searchable(s):
        raise HTTPException(409, tr("series_unmatched"))

    async def work():
        try:
            return await run_search(s, set(body.numbers) if body.numbers else None, user)
        except core().svc.ProwlarrDown:
            raise
        except httpx.HTTPError as exc:
            raise core().ServiceDown("search_down", exc) from exc

    def left(result, exc):
        """The page was answered before the end: the result waits in the series and in the notifications."""
        if exc:
            result = failed_result(exc)
            keep_result(s, result)
        page = f"#/series/{sid}"
        if result["grabbed"] or result["upgraded"]:
            events.tell("grabbed", s["title"], single_body(s, {*result["grabbed"], *result["upgraded"]}), page,
                        users=[user["id"]])
        if why := result["error"] or result.get("not_sent"):
            events.tell("not_sent", s["title"], why, page, users=[user["id"]])

    done, result = await commands.run(("search", sid, user["id"], *sorted(body.numbers or ())), work, left)
    return {"result": result, "series": await series_detail(sid, request), **({} if done else {"started": True})}


@router.post("/api/servarr/series/{sid}/refresh")
async def refresh_now(sid: int, request: Request):
    if not can_edit(request.state.user):
        raise HTTPException(403, tr("follow_needs_trust"))
    s = one_series(sid)
    try:
        await refresh_series(s)
    except httpx.HTTPError as exc:
        raise core().ServiceDown("upstream_down" if upstream.public(exc) else f"{index_reader().name}_down", exc) from exc
    return await series_detail(sid, request)


WANTED_MAX = 1000


@router.get("/api/servarr/wanted")
async def wanted(kind: str = "missing", by: str = "volume"):
    """What monitored series miss (or have below the cutoff): one item per volume, the first WANTED_MAX of `total`;
    with by=series one item per series, all of them, with its `numbers`."""
    downloading = await downloading_map()
    today = rc.today()
    rows, total = [], 0
    for s in series_rows("ORDER BY title COLLATE NOCASE"):
        prof = profiles.profile(s["profile_id"], s["kind"])
        busy = downloading.get((series_key(s), s["lang"]), set())
        hits = []
        for v in volume_rows(s["id"]):
            state = volume_state(v, s["monitored"], busy, today)
            if kind == "cutoff":
                hit = s["monitored"] and below_cutoff(v, prof)
            else:
                hit = state == "missing"
            if hit:
                hits.append(v)
        if not hits:
            continue
        total += len(hits)
        common = {"series_id": s["id"], "title": s["title"] or s["ref"], "kind": s["kind"], "ref": s["ref"],
                  "lang": s["lang"], "cover": cover_of(s), "cutoff": prof["cutoff"], "profile": prof["name"],
                  "upgrades": prof["upgrades"], "searchable": searchable(s), "searching": commands.running("search", s["id"]),
                  "searched_at": s["searched_at"] or None}
        if by == "series":
            rows.append({**common, "numbers": [v["number"] for v in hits],
                         "formats": sorted({v["fmt"] for v in hits if v["fmt"]})})
        else:
            rows += [{**common, "number": v["number"], "date": v["release_date"], "format": v["fmt"]}
                     for v in hits[:max(0, WANTED_MAX - len(rows))]]
    return {"kind": "cutoff" if kind == "cutoff" else "missing", "items": rows, "total": total}


async def search_everything():
    """Every monitored series with something wanted, one after the other, gently."""
    with db() as con:
        con.execute("UPDATE series_monitor SET searched_at = 0 WHERE monitored = 1")
    await search_pass(limit=None)


@router.post("/api/admin/servarr/search-all")
async def search_all():
    busy = _search_lock.locked()
    if not busy:
        asyncio.create_task(search_everything())
    return {"started": not busy}


@router.get("/api/servarr/status")
async def status():
    m = core()
    return {"search_every_hours": conf.get("indexers.search_hours"), "search_max": conf.get("indexers.search_max"),
            "rss_every_minutes": conf.get("indexers.rss_minutes"), "searching": _search_lock.locked(),
            "release_dates": bool(conf.get("lists.google_books_key")),
            "loops": {name: {"beat": m.LOOPS.get(name, {}).get("beat")} for name in LOOP_PLAN}}
