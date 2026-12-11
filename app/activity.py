"""Activity, the operations side of Lire: event history, the download queue, the blocklist and the interactive
(manual) release search. main.py calls `record()` where things happen; everything else lives on this router."""
import json
import logging
import re
import time

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import settings as conf
from i18n import tr

router = APIRouter()
log = logging.getLogger("lire")
HASH_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
HIST_COLS = ("id", "at", "event", "kind", "ref", "lang", "series", "volumes", "release", "info_hash", "user_id",
             "details")
# Called with each recorded event (a dict like a history item) when Settings > Connect has it on.
listeners: list = []
# Extra release checks (profiles): each takes (release, context dict) and returns a list of reason codes.
profile_checks: list = []
_ready: set = set()


def core():
    import main
    return main


def db():
    return core().db()


def migrate(con, state_dir):
    """History table, created by main.db() before any write so the backfill never sees a new grab."""
    if str(state_dir) not in _ready:
        fresh = not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'history'").fetchone()
        con.execute("""CREATE TABLE IF NOT EXISTS history (
            id INTEGER PRIMARY KEY, at REAL NOT NULL, event TEXT NOT NULL, kind TEXT, ref TEXT, lang TEXT,
            series TEXT, volumes TEXT, release TEXT, info_hash TEXT, user_id INTEGER, details TEXT)""")
        con.execute("CREATE INDEX IF NOT EXISTS history_at ON history (at)")
        if fresh:
            backfill(con)
        _ready.add(str(state_dir))


def backfill(con):
    """First start with a history table: grabs and blocklisted releases from before become events."""
    con.execute("""INSERT INTO history (at, event, kind, ref, series, volumes, release, info_hash, user_id, details)
                   SELECT created_at, 'grabbed', CASE WHEN anilist_id IS NULL THEN 'comics' ELSE 'manga' END,
                          CAST(anilist_id AS TEXT), series, volumes, release, info_hash, user_id, '{"backfill": true}'
                   FROM grabs""")
    con.execute("""INSERT INTO history (at, event, series, release, info_hash, details)
                   SELECT f.created_at, 'blocklisted', (SELECT g.series FROM grabs g WHERE g.info_hash = f.info_hash
                          ORDER BY g.id DESC LIMIT 1), f.release, f.info_hash, '{"backfill": true}' FROM failed f""")


def record(event: str, *, series=None, volumes=None, release=None, info_hash=None, user_id=None, kind=None,
           ref=None, lang=None, **details):
    """Write one event to the history. Never raises: history must not break the action it describes."""
    try:
        row = {"at": time.time(), "event": event, "kind": kind, "ref": None if ref is None else str(ref), "lang": lang,
               "series": series, "volumes": volumes, "release": release,
               "info_hash": (info_hash or "").lower() or None, "user_id": user_id,
               "details": json.dumps(details) if details else None}
        with db() as con:
            row["id"] = con.execute(f"INSERT INTO history ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                                    tuple(row.values())).lastrowid
    except Exception as exc:  # noqa: BLE001
        log.warning("history %s: %r", event, exc)
        return None
    if listeners and (f"connect.{event}" not in conf.FIELDS or conf.get(f"connect.{event}")):
        for listener in listeners:
            try:
                listener({**row, "details": details})
            except Exception as exc:  # noqa: BLE001
                log.warning("history listener %r: %r", listener, exc)
    return row["id"]


def since_value(raw: str):
    """Epoch seconds from '1734000000' or '2026-12-01'; None when empty."""
    raw = (raw or "").strip()
    if not raw:
        return None
    if re.fullmatch(r"\d{1,12}(\.\d+)?", raw):
        return float(raw)
    try:
        return time.mktime(time.strptime(raw[:10], "%Y-%m-%d"))
    except ValueError as exc:
        raise HTTPException(400, tr("bad_date")) from exc


@router.get("/api/admin/history")
async def history(event: str = "", series: str = "", user: str = "", kind: str = "", ref: str = "",
                  since: str = "", until: str = "", page: int = 1, size: int = 50):
    """Events newest first. Filters: event type, series (part of the name), user id or 'system', kind and ref
    (one series), since / until (epoch seconds or YYYY-MM-DD, until is inclusive of that day)."""
    where, params = [], []
    if event:
        where.append(f"h.event IN ({','.join('?' * len(event.split(',')))})")
        params += event.split(",")[:12]
    if series:
        where.append("h.series LIKE ? ESCAPE '\\'")
        params.append("%" + re.sub(r"([%_\\])", r"\\\1", series[:80]) + "%")
    if user == "system":
        where.append("h.user_id IS NULL")
    elif user.isdigit():
        where.append("h.user_id = ?")
        params.append(int(user))
    for col, value in (("kind", kind), ("ref", ref)):
        if value:
            where.append(f"h.{col} = ?")
            params.append(value[:80])
    start, end = since_value(since), since_value(until)
    if start is not None:
        where.append("h.at >= ?")
        params.append(start)
    if end is not None:
        where.append("h.at < ?")
        params.append(end + (86400 if len(until.strip()) == 10 and "-" in until else 0))
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    size, page = max(1, min(size, 200)), max(1, page)
    with db() as con:
        total = con.execute(f"SELECT COUNT(*) FROM history h {clause}", params).fetchone()[0]
        rows = con.execute(f"SELECT {', '.join('h.' + c for c in HIST_COLS)}, u.username FROM history h "
                           f"LEFT JOIN users u ON u.id = h.user_id {clause} ORDER BY h.at DESC, h.id DESC "
                           f"LIMIT ? OFFSET ?", (*params, size, (page - 1) * size)).fetchall()
        users = con.execute("SELECT id, username FROM users ORDER BY username COLLATE NOCASE").fetchall()
    items = []
    for row in rows:
        item = dict(zip(HIST_COLS, row))
        item["username"] = row[-1]
        item["details"] = json.loads(item["details"]) if item["details"] else {}
        items.append(item)
    return {"items": items, "total": total, "page": page, "pages": max(1, -(-total // size)), "size": size,
            "events": conf.EVENTS, "users": [{"id": i, "username": n} for i, n in users]}


# ---------- Blocklist ----------

@router.get("/api/admin/blocklist")
async def blocklist():
    m = core()
    ttl = m.FAILED_TTL
    with db() as con:
        con.execute("DELETE FROM failed WHERE created_at <= ?", (time.time() - ttl,))
        rows = con.execute("""SELECT f.info_hash, f.release, f.created_at,
                              (SELECT g.series FROM grabs g WHERE g.info_hash = f.info_hash ORDER BY g.id DESC LIMIT 1),
                              (SELECT g.volumes FROM grabs g WHERE g.info_hash = f.info_hash ORDER BY g.id DESC LIMIT 1)
                              FROM failed f ORDER BY f.created_at DESC""").fetchall()
    return {"days": ttl / 86400, "items": [{"hash": h, "release": r, "created_at": at, "expires_at": at + ttl,
                                            "series": s, "volumes": v} for h, r, at, s, v in rows]}


def check_hash(info_hash: str) -> str:
    h = info_hash.lower()
    if not HASH_RE.match(h):
        raise HTTPException(400, tr("not_lire_download"))
    return h


@router.delete("/api/admin/blocklist/{info_hash}")
async def unblock(info_hash: str, request: Request):
    h = check_hash(info_hash)
    with db() as con:
        gone = con.execute("DELETE FROM failed WHERE info_hash = ?", (h,)).rowcount
    if not gone:
        raise HTTPException(404, tr("not_blocklisted"))
    log.info("release %s taken off the blocklist by %s", h, request.state.user["username"])
    return {"ok": True}


@router.delete("/api/admin/blocklist")
async def clear_blocklist(request: Request):
    with db() as con:
        n = con.execute("DELETE FROM failed").rowcount
    log.info("blocklist cleared by %s (%d releases)", request.state.user["username"], n)
    return {"removed": n}


def block(h: str, release: str, user_id=None, reason: str = "manual"):
    """Set a release aside for BLACKLIST_DAYS, with its history event."""
    m = core()
    with db() as con:
        con.execute("INSERT OR REPLACE INTO failed (info_hash, release, created_at) VALUES (?,?,?)",
                    (h, release, time.time()))
        grab = con.execute("SELECT series, volumes, anilist_id FROM grabs WHERE info_hash = ? ORDER BY id DESC LIMIT 1",
                           (h,)).fetchone()
    series, volumes, anilist_id = grab or (None, None, None)
    record("blocklisted", series=series, volumes=volumes, release=release, info_hash=h, user_id=user_id,
           ref=anilist_id, kind="manga" if anilist_id else None, reason=reason, days=m.FAILED_TTL / 86400)


# ---------- Queue ----------

DONE_STATES = {"uploading", "stalledUP", "pausedUP", "stoppedUP", "queuedUP", "forcedUP", "checkingUP"}


def queue_state(t, tags):
    m = core()
    if m.STALLED_TAG in tags:
        return "set_aside"
    if t.get("progress", 0) >= 1 and t.get("state") in DONE_STATES:
        return "done" if "lire-scanned" in tags else "importing"
    return m.STATE_CODES.get(t.get("state"), "waiting")


@router.get("/api/admin/queue")
async def queue(all: bool = False):
    """Lire's torrents in qBittorrent, with what they bring. Finished and imported ones only with all=true."""
    m = core()
    torrents = [t for t in await m.svc.qbit.torrents(sort="added_on", reverse="true")
                if t.get("category") in m.CATEGORY_KIND]
    with db() as con:
        grabs = {h: (s, v, a, u) for h, s, v, a, u in con.execute(
            "SELECT info_hash, series, volumes, anilist_id, user_id FROM grabs WHERE info_hash IS NOT NULL ORDER BY id")}
        names = dict(con.execute("SELECT id, username FROM users"))
    items = []
    for t in torrents:
        tags = m.torrent_tags(t)
        state = queue_state(t, tags)
        if state == "done" and not all:
            continue
        h = t["hash"].lower()
        series, volumes, anilist_id, uid = grabs.get(h, (None, None, None, None))
        eta = t.get("eta", 0)
        items.append({
            "hash": h, "name": t.get("name"), "series": series or m.series_folder(t), "volumes": volumes,
            "kind": m.CATEGORY_KIND[t["category"]], "lang": m.torrent_lang(t), "ref": anilist_id,
            "lire": m.series_tag(tags) is not None, "state": state, "qb_state": t.get("state"),
            "progress": round(t.get("progress", 0), 4), "size": t.get("size", 0), "left": t.get("amount_left", 0),
            "dlspeed": t.get("dlspeed", 0), "upspeed": t.get("upspeed", 0),
            "eta": eta if 0 < eta < 8640000 and t.get("progress", 0) < 1 else None,
            "seeds": t.get("num_seeds", 0), "seeds_total": t.get("num_complete", 0), "peers": t.get("num_leechs", 0),
            "priority": t.get("priority", 0), "added": t.get("added_on", 0), "ratio": round(t.get("ratio", 0), 2),
            "user": names.get(uid)})
    order = {"error": 0, "missing": 0, "set_aside": 1, "downloading": 2, "importing": 3, "checking": 3, "moving": 3,
             "searching": 4, "waiting": 4, "queued": 5, "paused": 6, "done": 7}
    items.sort(key=lambda i: (order.get(i["state"], 4), i["priority"] or 10**6, -i["added"]))
    return {"items": items, "total_speed": sum(i["dlspeed"] for i in items)}


class Removal(BaseModel):
    delete_files: bool = False
    blocklist: bool = False


async def lire_torrent(h):
    m = core()
    t = next((t for t in await m.svc.qbit.torrents() if t["hash"].lower() == h), None)
    if t is None or t.get("category") not in m.CATEGORY_KIND:
        raise HTTPException(404, tr("not_lire_download"))
    return t


@router.post("/api/admin/queue/{info_hash}/remove")
async def remove_from_queue(info_hash: str, body: Removal, request: Request):
    """Take a download out of qBittorrent. Its files stay unless delete_files; blocklist keeps the release away."""
    m, h, user = core(), check_hash(info_hash), request.state.user
    t = await lire_torrent(h)
    await m.svc.qbit.delete([t["hash"]], files=body.delete_files)
    m.watch.pop(h, None)
    if body.blocklist:
        block(h, t.get("name"), user["id"], reason="removed")
    with db() as con:
        grab = con.execute("SELECT series, volumes, anilist_id FROM grabs WHERE info_hash = ? ORDER BY id DESC LIMIT 1",
                           (h,)).fetchone()
    series, volumes, anilist_id = grab or (m.series_folder(t), None, None)
    record("removed", series=series, volumes=volumes, release=t.get("name"), info_hash=h, user_id=user["id"],
           ref=anilist_id, delete_files=body.delete_files, blocklist=body.blocklist)
    log.info("download %s removed by %s (files %s)", t.get("name"), user["username"],
             "deleted" if body.delete_files else "kept")
    return {"ok": True}


@router.post("/api/admin/queue/{info_hash}/replace")
async def blocklist_and_search(info_hash: str, request: Request):
    """Blocklist this release and grab another covering the same volumes (the watchdog's own logic: the old
    torrent is paused and tagged, never deleted)."""
    m, h = core(), check_hash(info_hash)
    res = await m.replace_source(h, user_id=request.state.user["id"])
    if res["reason"] in ("unknown_torrent", "not_lire"):
        raise HTTPException(404, tr("not_lire_download"))
    if not res["replaced"]:
        raise HTTPException(409, tr("no_alternative" if res["reason"] == "no_alternative" else "unknown_release"))
    m.watch.pop(h, None)
    return res


class QueueAction(BaseModel):
    action: str = Field(pattern="^(recheck|resume|pause|top|bottom|up|down)$")


@router.post("/api/admin/queue/{info_hash}/action")
async def queue_action(info_hash: str, body: QueueAction):
    m, h = core(), check_hash(info_hash)
    t = await lire_torrent(h)
    try:
        if body.action == "recheck":
            await m.svc.qbit.recheck([t["hash"]])
        elif body.action == "resume":
            await m.svc.qbit.start([t["hash"]])
        elif body.action == "pause":
            await m.svc.qbit.stop([t["hash"]])
        else:
            await m.svc.qbit.queue_move([t["hash"]], body.action)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 409:  # qBittorrent answers 409 when torrent queueing is off
            raise HTTPException(409, tr("queueing_off")) from exc
        raise
    return {"ok": True}


# ---------- Interactive search ----------

def release_reasons(r, lang, dead, by_hash, ctx):
    reasons = [r.reject] if r.reject else []
    if not r.reject and lang not in r.langs:
        reasons.append("wrong_language")
    if r.info_hash and r.info_hash in dead:
        reasons.append("blocklisted")
    if r.seeders <= 0:
        reasons.append("no_seeders")
    if r.info_hash and r.info_hash in by_hash:
        reasons.append("in_client")
    for check in profile_checks:
        reasons += check(r, ctx)
    return reasons


async def entry_for(kind: str, ref: str, q: str, refresh: bool):
    m = core()
    if kind == "comics":
        return await m.load_comics(m.comics_slug(q or ref), q or ref, refresh)
    if not ref.isdigit():
        raise HTTPException(400, tr("reload_series"))
    return await m.load_series(int(ref), q, refresh)


@router.get("/api/releases")
async def releases(request: Request, kind: str = "manga", ref: str = "", q: str = "", lang: str = "",
                   volume: int = 0, refresh: bool = False):
    """Every release the indexers returned for a series, with parsed volumes and why each would be skipped."""
    m = core()
    kind = kind if kind in m.KINDS else "manga"
    lang = m.pick_lang(lang)
    try:
        entry = await entry_for(kind, ref.strip()[:80], q.strip()[:120], refresh)
    except (m.svc.ProwlarrDown, HTTPException):
        raise
    except httpx.HTTPError as exc:
        raise m.ServiceDown("search_down", exc) from exc
    try:
        by_hash = {t["hash"].lower(): t for t in await m.svc.qbit.torrents()}
    except httpx.HTTPError:
        by_hash = {}
    dead = m.failed_hashes()
    keys = {id(r): k for k, r in entry["by_key"].items()}
    ctx = {"entry": entry, "lang": lang, "kind": kind}
    rows = []
    for r in entry["releases"]:
        if volume and volume not in r.volumes:
            continue
        raw = r.raw
        rows.append({"key": keys[id(r)], "title": r.title, "indexer": raw.get("indexer"), "volumes": sorted(r.volumes),
                     "label": m.fmt_volumes(r.volumes), "size": r.size, "seeders": r.seeders,
                     "leechers": int(raw.get("leechers") or 0), "published": raw.get("publishDate"),
                     "format": r.fmt, "edition": r.variant, "official": r.official, "unofficial": r.unofficial,
                     "langs": sorted(r.langs), "reasons": release_reasons(r, lang, dead, by_hash, ctx)})
    rows.sort(key=lambda x: (bool(x["reasons"]), x["reasons"][:1] == ["wrong_category"], -x["seeders"]))
    user = request.state.user
    import features
    card = entry["card"]
    return {"kind": kind, "ref": str(card["id"]) if kind == "comics" else str(entry["anilist_id"]),
            "query": card["title"] if kind == "comics" else next(iter(sorted(entry["queries"])), ""),
            "title": entry["fr"][0] if entry["fr"] and lang == "fr" else card["title"], "cover": card.get("cover"),
            "lang": lang, "volume": volume or None, "partial": entry.get("partial", False),
            "volumes": sorted({v for r in entry["releases"] if not r.reject for v in r.volumes if v >= 1}),
            "releases": rows, "approval": features.needs_approval(user),
            "can_override": not features.needs_approval(user)}


class ManualGrab(BaseModel):
    kind: str = Field(pattern="^(manga|comics)$")
    ref: str = Field(min_length=1, max_length=80)
    query: str = Field(default="", max_length=120)
    keys: list[str] = Field(min_length=1, max_length=20)
    lang: str = Field(default="", max_length=8)
    override: bool = False


@router.post("/api/releases/grab")
async def manual_grab(body: ManualGrab, request: Request):
    """Grab chosen rows. Rows with reasons need override, which only admins and trusted members have; other
    members' grabs become requests waiting for approval."""
    import features
    m, user, lang = core(), request.state.user, core().pick_lang(body.lang)
    entry = m.cache.get(f"c:{body.ref}" if body.kind == "comics" else int(body.ref) if body.ref.isdigit() else None)
    if not entry:
        raise HTTPException(409, tr("reload_series"))
    if features.needs_approval(user):
        if body.override:
            raise HTTPException(403, tr("override_trusted"))
        return features.hold(entry, body.keys, user, lang)
    dead, by_hash = m.failed_hashes(), {t["hash"].lower(): t for t in await m.svc.qbit.torrents()}
    ctx = {"entry": entry, "lang": lang, "kind": body.kind}
    blocked = []
    for key in body.keys:
        r = entry["by_key"].get(key)
        reasons = release_reasons(r, lang, dead, by_hash, ctx) if r else ["unknown"]
        if [x for x in reasons if x != "in_client"] and not body.override:
            blocked.append({"key": key, "title": r.title if r else None, "reasons": reasons})
    if blocked:
        return JSONResponse({"detail": tr("needs_override"), "error": "needs_override", "blocked": blocked}, 409)
    res = await m.grab_entry(entry, body.keys, user["id"], lang, override=body.override)
    log.info("manual grab by %s: %s%s", user["username"], res["added"], " (override)" if body.override else "")
    return res
