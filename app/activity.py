"""Activity, the operations side of Lire: event history, the download queue, the blocklist and the interactive
(manual) release search. The events themselves are written by events.emit(), wherever things happen."""
import json
import logging
import re
import time

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import art
import events
import kinds
import settings as conf
from dlclients import OFFLINE
from i18n import tr

router = APIRouter()
log = logging.getLogger("lire")
HASH_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
HIST_COLS = ("id", "at", "event", "kind", "ref", "lang", "series", "volumes", "release", "info_hash", "user_id",
             "details")
# Extra release checks (profiles): each takes (release, context dict) and returns a list of reason codes.
profile_checks: list = []


def core():
    import main
    return main


def db():
    return core().db()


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
        wanted = event.split(",")[:12]
        where.append(f"h.event IN ({','.join('?' * len(wanted))})")
        params += wanted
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
                              (SELECT g.volumes FROM grabs g WHERE g.info_hash = f.info_hash ORDER BY g.id DESC LIMIT 1),
                              (SELECT h.kind FROM history h WHERE h.info_hash = f.info_hash ORDER BY h.id DESC LIMIT 1),
                              (SELECT h.ref FROM history h WHERE h.info_hash = f.info_hash ORDER BY h.id DESC LIMIT 1)
                              FROM failed f ORDER BY f.created_at DESC""").fetchall()
    return {"days": ttl / 86400, "items": [{"hash": h, "release": r, "created_at": at, "expires_at": at + ttl,
                                            "series": s, "volumes": v, "kind": k, "ref": ref}
                                           for h, r, at, s, v, k, ref in rows]}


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


def tag_ref(tags) -> str | None:
    """The series ref a download's Lire tag names ('lire-m-Q123:hs' gives 'Q123:hs'), None without one."""
    parsed = kinds.parse_tag(core().series_tag(tags) or "")
    return parsed[1] if parsed else None


def grab_of(con, h: str, t=None) -> tuple:
    """(series, volumes, kind, ref) of a download: its grab row, then the kind and ref its grab event (or its Lire
    tag, when the torrent is known) carries. Grabs keep an AniList id only, so a magazine issue needs the ref to
    read 'Hors-série 24', not '#24'."""
    grab = con.execute("SELECT series, volumes, anilist_id FROM grabs WHERE info_hash = ? ORDER BY id DESC LIMIT 1",
                       (h,)).fetchone()
    series, volumes, anilist_id = grab or (None, None, None)
    if anilist_id:
        return series, volumes, "manga", anilist_id
    if t is not None and (ref := tag_ref(core().torrent_tags(t))):
        return series, volumes, core().CATEGORY_KIND.get(t.get("category")), ref
    seen = con.execute("SELECT kind, ref FROM history WHERE info_hash = ? AND kind IS NOT NULL AND ref IS NOT NULL "
                       "ORDER BY id DESC LIMIT 1", (h,)).fetchone()
    return series, volumes, *(seen or (None, None))


def block(h: str, release: str, user_id=None, reason: str = "manual", t=None):
    """Set a release aside for BLACKLIST_DAYS, with its history event (`t`: its torrent, when known)."""
    m = core()
    with db() as con:
        con.execute("INSERT OR REPLACE INTO failed (info_hash, release, created_at) VALUES (?,?,?)",
                    (h, release, time.time()))
        series, volumes, kind, ref = grab_of(con, h, t)
    events.emit("blocklisted", series=series, volumes=volumes, release=release, info_hash=h, user_id=user_id,
                ref=ref, kind=kind, reason=reason, days=m.FAILED_TTL / 86400,
                admins=reason == "stalled", link="#/activite/liste-noire")  # only the watchdog's own decisions ring


# ---------- Queue ----------

DONE_STATES = {"uploading", "stalledUP", "pausedUP", "stoppedUP", "queuedUP", "forcedUP", "checkingUP"}


def queue_state(t, tags):
    m = core()
    if m.STALLED_TAG in tags:
        return "set_aside"
    if t.get("problem"):  # a finished usenet job Lire could not bring to its series folder
        return "error"
    if t.get("state") == OFFLINE and "lire" in tags and "lire-scanned" not in tags:
        return "offline"
    if t.get("progress", 0) >= 1 and t.get("state") in (*DONE_STATES, OFFLINE):
        if t.get("awaiting") and "lire" in tags and "lire-scanned" not in tags:  # its files are not here yet
            return "awaiting"
        # A torrent Lire did not start never gets the "scanned" tag: it is simply finished, not stuck importing.
        return "importing" if "lire" in tags and "lire-scanned" not in tags else "done"
    return m.STATE_CODES.get(t.get("state"), "waiting")


@router.get("/api/admin/queue")
async def queue(all: bool = False):
    """Lire's downloads in every client, with what they bring. Finished and imported ones only with all=true."""
    m = core()
    torrents = [t for t in await m.svc.qbit.torrents(sort="added_on", reverse="true")
                if t.get("category") in m.CATEGORY_KIND]
    with db() as con:
        grabs = {h: (s, v, a, u) for h, s, v, a, u in con.execute(
            "SELECT info_hash, series, volumes, anilist_id, user_id FROM grabs WHERE info_hash IS NOT NULL ORDER BY id")}
        names = dict(con.execute("SELECT id, username FROM users"))
    can = {c.cfg.id: c.can for c in m.svc.qbit.clients}  # what each client can do: the page hides the rest
    items = []
    for t in torrents:
        tags = m.torrent_tags(t)
        state = queue_state(t, tags)
        if state == "done" and not all:
            continue
        h = t["hash"].lower()
        series, volumes, anilist_id, uid = grabs.get(h, (None, None, None, None))
        eta = t.get("eta", 0)
        kind, lang, ref = m.CATEGORY_KIND[t["category"]], m.torrent_lang(t), anilist_id or tag_ref(tags)
        items.append({
            "hash": h, "cover": await art.cover_for(kind, lang, m.series_folder(t), ref), "name": t.get("name"), "series": series or m.series_folder(t), "volumes": volumes,
            "kind": kind, "lang": lang, "ref": ref,
            "lire": m.series_tag(tags) is not None, "state": state, "qb_state": t.get("state"),
            "progress": round(t.get("progress", 0), 4), "size": t.get("size", 0), "left": t.get("amount_left", 0),
            "dlspeed": t.get("dlspeed", 0), "upspeed": t.get("upspeed", 0),
            "eta": eta if 0 < eta < 8640000 and t.get("progress", 0) < 1 else None,
            "seeds": t.get("num_seeds", 0), "seeds_total": t.get("num_complete", 0), "peers": t.get("num_leechs", 0),
            "priority": t.get("priority", 0), "added": t.get("added_on", 0), "ratio": round(t.get("ratio", 0), 2),
            "user": names.get(uid), "client": t.get("client_name"), "protocol": t.get("protocol", "torrent"),
            "can": [] if t.get("state") == OFFLINE else sorted(
                set(can.get(t.get("client"), ())) - ({"delete_files"} if t.get("apart") else set())),
            "problem": t.get("problem"), "apart": bool(t.get("apart"))})
    order = {"error": 0, "missing": 0, "set_aside": 1, "offline": 1, "downloading": 2, "importing": 3, "checking": 3, "moving": 3,
             "awaiting": 4, "searching": 4, "waiting": 4, "queued": 5, "paused": 6, "done": 7}
    items.sort(key=lambda i: (order.get(i["state"], 4), i["priority"] or 10**6, -i["added"]))
    return {"items": items, "total_speed": sum(i["dlspeed"] for i in items), "offline": m.svc.qbit.offline()}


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
    """Take a download out of its client. Its files stay unless delete_files (and the client can delete them);
    blocklist keeps the release away."""
    m, h, user = core(), check_hash(info_hash), request.state.user
    t = await lire_torrent(h)
    body.delete_files &= not t.get("apart")  # they stay (Downloads.delete): the event says so
    await m.svc.qbit.delete([t["hash"]], files=body.delete_files)
    m.watch.pop(h, None)
    if body.blocklist:
        block(h, t.get("name"), user["id"], reason="removed", t=t)
    with db() as con:
        series, volumes, kind, ref = grab_of(con, h, t)
    events.emit("removed", series=series or m.series_folder(t), volumes=volumes, release=t.get("name"), info_hash=h,
                user_id=user["id"], kind=kind, ref=ref, delete_files=body.delete_files, blocklist=body.blocklist)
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
    except m.svc.Unsupported as exc:
        raise HTTPException(409, tr("client_cannot", client=exc.client)) from exc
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
    if not r.alive:
        reasons.append("no_seeders")
    if r.info_hash and r.info_hash in by_hash:
        reasons.append("in_client")
    for check in profile_checks:
        reasons += check(r, ctx)
    return reasons


async def entry_for(kind: str, ref: str, q: str, refresh: bool):
    m, k = core(), kinds.get(kind)
    if k.source == kinds.QUERY:  # the series is its search words: their slug names it
        return await m.load_entry(kind, m.comics_slug(q or ref), q, refresh, title=ref)
    if not k.named(ref):
        raise HTTPException(400, tr("reload_series"))
    return await m.load_entry(kind, ref, q, refresh)


@router.get("/api/releases")
async def releases(request: Request, kind: str = kinds.DEFAULT, ref: str = "", q: str = "", lang: str = "",
                   volume: int = 0, refresh: bool = False):
    """Every release the indexers returned for a series, with parsed volumes and why each would be skipped."""
    m = core()
    kind = kinds.pick(kind)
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
                     "label": kinds.volumes_text(kind, r.volumes, ref, lang), "size": r.size, "seeders": r.seeders,
                     "leechers": int(raw.get("leechers") or 0), "published": raw.get("publishDate"),
                     "format": r.fmt, "edition": r.variant, "official": r.official, "unofficial": r.unofficial,
                     "langs": sorted(r.langs), "protocol": r.protocol,
                     "reasons": release_reasons(r, lang, dead, by_hash, ctx)})
    rows.sort(key=lambda x: (bool(x["reasons"]), x["reasons"][:1] == ["wrong_category"], -x["seeders"]))
    user = request.state.user
    import features
    card = entry["card"]
    return {"kind": kind, "ref": kinds.entry_ref(entry), "query": kinds.entry_query(entry),
            "title": entry["fr"][0] if entry["fr"] and lang == "fr" else card["title"], "cover": card.get("cover"),
            "lang": lang, "volume": volume or None, "partial": entry.get("partial", False),
            "cut": entry.get("cut", False),
            "volumes": sorted({v for r in entry["releases"] if not r.reject for v in r.volumes if v >= 1}),
            "releases": rows, "approval": features.needs_approval(user),
            "can_override": not features.needs_approval(user)}


class ManualGrab(BaseModel):
    kind: str = Field(pattern=kinds.PATTERN)
    ref: str = Field(min_length=1, max_length=80)
    keys: list[str] = Field(min_length=1, max_length=20)
    lang: str = Field(default="", max_length=8)
    override: bool = False


@router.post("/api/releases/grab")
async def manual_grab(body: ManualGrab, request: Request):
    """Grab chosen rows. Rows with reasons need override, which only admins and trusted members have; other
    members' grabs become requests waiting for approval."""
    import features
    m, user, lang = core(), request.state.user, core().pick_lang(body.lang)
    entry = m.cache.get(kinds.get(body.kind).cache_key(body.ref))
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
