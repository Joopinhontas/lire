"""Reader features on top of the core app: reading stats, what to read next, member requests waiting for an
admin, and replacing a stuck download by hand. Everything lives on its own router; main.py only includes it and
calls `hold()` before a grab."""
import asyncio
import json
import re
import time
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from i18n import tr
from pydantic import BaseModel, Field

import commands
import events
import kinds
import live
import paper
import settings as conf

router = APIRouter()

OVERVIEW_TTL = 120
STUCK_STATES = {"stalledDL", "metaDL", "error", "missingFiles"}
STUCK_AFTER = 600
HASH_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_overview: dict[tuple, tuple[float, dict]] = {}
_overview_turn: dict[tuple, asyncio.Lock] = {}


def core():
    """main.py, looked up at call time: it imports this module, and tests reload it between runs."""
    import main
    return main


def approval_on() -> bool:
    return conf.get("general.member_approval")


def db():
    return core().db()


# ---------- Reading overview: stats and what comes next ----------

def volume_rows(volumes):
    """Numbered volumes in reading order with how far this reader got and when they last touched each."""
    out = []
    for v in volumes:
        chapters = v.get("chapters") or []
        pages = v.get("pages") or sum(c.get("pages") or 0 for c in chapters)
        read = v.get("pagesRead")
        read = sum(c.get("pagesRead") or 0 for c in chapters) if read is None else read
        last = max((c.get("lastReadingProgressUtc") or "" for c in chapters if c.get("pagesRead")), default="")
        number = v.get("minNumber") or 0
        out.append({"id": v["id"], "number": number if 0 < number < 100000 else None, "pages": pages,
                    "read": read, "last": last, "done": bool(pages) and read >= pages})
    out.sort(key=lambda r: (r["number"] is None, r["number"] or 0))
    return out


def series_state(s, volumes):
    """Where a reader stands in one series: last volume touched, whether it is finished, the next one."""
    rows = volume_rows(volumes)
    touched = [r for r in rows if r["read"]]
    current = max(enumerate(touched), key=lambda ir: (ir[1]["last"], ir[0]))[1] if touched else None  # a tie: the later one
    numbered = [r for r in rows if r["number"] is not None]
    nxt = None
    if current and current["done"] and current["number"] is not None:
        nxt = next((r for r in numbered if r["number"] > current["number"] and not r["done"]), None)
    return {"rows": rows, "current": current, "next": nxt, "owned": {r["number"] for r in numbered},
            "last": current["last"] if current else "", "volumes": volumes}


async def overview(user, kind="", partial=False):
    """Every series this person touched, across all of Lire's libraries (or in the reader of one kind), with volume
    detail. An error carries the reader it comes from (`reader`); with `partial`, one that is silent does not hide what
    the other says."""
    import readers
    mine = [(rd, only) for rd, only in readers.all_for(user) if readers.key_of(user, rd) and (not kind or kind in only)]
    found = await asyncio.gather(*(one_overview(user, rd, only) for rd, only in mine), return_exceptions=True)
    told = [data for data in found if not isinstance(data, BaseException)]
    for (rd, _), exc in zip(mine, found):
        if isinstance(exc, BaseException):
            exc.reader = rd
            if not (partial and told and isinstance(exc, httpx.HTTPError)):
                raise exc
            core().log.warning("reading overview, without %s: %r", rd.name, exc)
    return {part: [it for data in told for it in data[part]] for part in ("series", "touched")}


async def one_overview(user, rd, only):
    """The overview of the kinds read in one reader. Cached briefly; one page asks for it twice at once, the reader is
    asked once."""
    who = (user["id"], rd.name, *only)
    async with _overview_turn.setdefault(who, asyncio.Lock()):
        hit = _overview.get(who)
        if not hit or time.time() - hit[0] >= OVERVIEW_TTL:
            hit = _overview[who] = (time.time(), await read_overview(user, rd, only, hit[1] if hit else None))
        return hit[1]


def read_mark(s):
    return s.get("pages"), s.get("pagesRead"), s.get("lastChapterAdded"), s.get("latestReadDate")


async def read_overview(user, rd, only, before):
    """The overview, from the reader. The volumes of a series cost it a question each: only the series read or added to
    since `before` (the last overview) are asked again."""
    import readers
    m, key = core(), readers.key_of(user, rd)
    known = {str(s["id"]): (read_mark(s), st) for s, _, _, st in before["touched"]} if before else {}
    series = []
    for sh in m.shelves():
        lib = await rd.library(rd.lib_name(sh)) if sh["kind"] in only else None
        if lib:
            series += [(s, sh, lib) for s in await rd.recent_series(limit=m.EVERY_SERIES, library_id=lib, api_key=key)]
    gate = asyncio.Semaphore(6)

    async def state(s):
        mark, st = known.get(str(s["id"]), (None, None))
        if mark == read_mark(s):
            return st
        async with gate:
            return series_state(s, await rd.volumes(s["id"], key))

    touched = [it for it in series if it[0].get("pagesRead")]
    states = await asyncio.gather(*(state(s) for s, _, _ in touched))
    return {"series": series, "touched": [(s, sh, lib, st) for (s, sh, lib), st in zip(touched, states)]}


def reader_of(user, kind=""):
    import readers
    return readers.for_kind(user, kind)


def linked(user, kind="") -> bool:
    """Has this person an account in a reader they read in (the one of this kind)?"""
    import readers
    return any(readers.key_of(user, rd) for rd, only in readers.all_for(user) if not kind or kind in only)


def cover_url(s):
    import readers
    return readers.cover_url(s)


def volume_cover(s, volumes, volume_id):
    import readers
    return next((readers.volume_cover_url(v, s.get("reader")) for v in volumes if v["id"] == volume_id), None)


@router.get("/api/stats")
async def stats(request: Request, kind: str = ""):
    """Reading figures of one kind's library tab (all kinds without `kind`): volumes read this month, pages,
    series finished, the series furthest along."""
    user, kind = request.state.user, kind if kind in kinds.enabled() else ""
    rd = reader_of(user, kind)
    if not linked(user, kind):
        return {"available": False, "reason": f"no_{rd.name}"}
    try:
        data = await overview(user, kind)
    except httpx.HTTPError as exc:
        rd = exc.reader
        unlinked = await core().forget_refused_key(user, rd, exc)
        return {"available": False, "reason": f"no_{rd.name}" if unlinked else f"{rd.name}_down"}
    if kind:
        data = {"series": [it for it in data["series"] if it[1]["kind"] == kind],
                "touched": [it for it in data["touched"] if it[1]["kind"] == kind]}
    month = time.strftime("%Y-%m", time.gmtime())
    reading = []
    for s, _, _, st in data["touched"]:
        pages, read = s.get("pages") or 0, s.get("pagesRead") or 0
        if pages and read < pages:
            current = st["current"]
            reading.append({"id": s["id"], "name": s["name"], "pct": round(100 * read / pages),
                            "volume": current["number"] if current else None, "cover": cover_url(s)})
    reading.sort(key=lambda r: -r["pct"])
    return {"available": True,
            "volumes_month": sum(1 for *_, st in data["touched"] for r in st["rows"] if r["done"] and r["last"][:7] == month),
            "pages": sum(s.get("pagesRead") or 0 for s, _, _ in data["series"]),
            "series_done": sum(1 for s, _, _ in data["series"] if s.get("pages") and (s.get("pagesRead") or 0) >= s["pages"]),
            "reading": len(reading), "top": reading[0] if reading else None}


@router.get("/api/resume")
async def resume(request: Request):
    """Series whose current volume is finished: the next volume when the reader has it, and the gaps to fill."""
    user = request.state.user
    if not linked(user):
        return {"series": []}
    m = core()
    try:
        data = await overview(user, partial=True)
    except httpx.HTTPError as exc:
        raise m.reader_down(exc.reader, exc) from exc
    finished = [(s, sh, lib, st) for s, sh, lib, st in data["touched"] if st["current"] and st["current"]["done"]]
    finished.sort(key=lambda it: it[3]["last"], reverse=True)
    out = []
    for s, sh, lib, st in finished[:12]:
        anilist = kinds.get(sh["kind"]).source == kinds.ANILIST  # else no status: done when nothing is left
        info = await m.series_details(s) if anilist else {}
        owned = st["owned"]
        horizon = max([info.get("volumes") or 0, *owned])
        ref = info.get("anilist_id") if anilist else m.comics_slug(s["name"])
        missing = sorted(set(range(1, horizon + 1)) - owned - paper.skipped(user, sh["kind"], ref, sh["lang"]))
        if not st["next"] and not missing and (info.get("status") == "FINISHED" or not anilist):
            continue  # everything read and nothing left to get
        params = {"q": info.get("title") or s["name"], "rlang": sh["lang"]}
        complete = (f"#/serie/{info['anilist_id']}?{urlencode(params)}" if info.get("anilist_id")
                    else f"#/bd?{urlencode(params)}")
        out.append({"id": s["id"], "name": s["name"], "kind": sh["kind"], "lib": lib, "cover": cover_url(s),
                    "lang": None if sh["lang"] == m.DEFAULT_LANG else sh["lang"],
                    "finished": st["current"]["number"],
                    "next": {"volumeId": st["next"]["id"], "number": st["next"]["number"],
                             "cover": volume_cover(s, st["volumes"], st["next"]["id"])} if st["next"] else None,
                    "at": st["last"],
                    "missing": missing, "complete": complete if (missing or not st["next"]) else None})
    return {"series": out}


# ---------- Member requests waiting for an admin ----------

REQ_COLS = ("id", "user_id", "kind", "ref", "query", "lang", "title", "cover", "keys", "volumes", "size", "status",
            "reason", "created_at", "decided_at", "decided_by", "result")


def request_rows(where="", params=()):
    with db() as con:
        rows = con.execute(f"SELECT {', '.join('r.' + c for c in REQ_COLS)}, u.username FROM requests r "
                           f"LEFT JOIN users u ON u.id = r.user_id {where}", params).fetchall()
    out = []
    for row in rows:
        r = dict(zip(REQ_COLS, row))
        r["username"] = row[-1]
        for k in ("keys", "volumes", "result"):
            r[k] = json.loads(r[k]) if r[k] else None
        out.append(r)
    return out


def request_view(r):
    m = core()
    view = {k: r[k] for k in ("id", "kind", "ref", "query", "lang", "title", "cover", "volumes", "size", "status",
                              "reason", "created_at", "decided_at", "username")}
    view["label"] = m.fmt_volumes(set(r["volumes"] or []))
    view["releases"] = len(r["keys"] or [])
    view["approving"] = commands.running("approve", r["id"])  # accepted, its files are being sent
    view["failed"] = failures.get(r["id"]) if r["status"] == "pending" else None  # why the last try sent nothing
    errors = (r["result"] or {}).get("errors")
    view["not_sent"] = live.by_reason(errors) if errors else None  # approved, but these files did not leave
    return view


failures: dict[int, str] = {}  # request -> why approving it failed, until the next try


def is_trusted(uid: int) -> bool:
    with db() as con:
        row = con.execute("SELECT trusted FROM users WHERE id = ?", (uid,)).fetchone()
    return bool(row and row[0])


def needs_approval(user) -> bool:
    return approval_on() and user["role"] != "admin" and not is_trusted(user["id"])


def hold(entry, keys, user, lang):
    """A member's grab becomes a request when approval is on; None lets the normal grab run."""
    if not needs_approval(user):
        return None
    m = core()
    picked = {k: entry["by_key"][k] for k in dict.fromkeys(keys) if k in entry["by_key"] and not entry["by_key"][k].reject}
    if not picked:
        raise HTTPException(400, tr("unknown_release"))
    kind, card = entry["kind"], entry["card"]
    ref, query = kinds.entry_ref(entry), kinds.entry_query(entry)
    title = entry["fr"][0] if entry["fr"] and lang == "fr" else card["title"]
    with db() as con:
        old = sending = None
        for row in con.execute("SELECT id, keys FROM requests WHERE user_id = ? AND kind = ? AND ref = ? AND lang = ? "
                               "AND status = 'pending'", (user["id"], kind, ref, lang)).fetchall():
            if commands.running("approve", row[0]):  # accepted, being sent: what it lacks goes into another one
                sending = row
            else:
                old = row
        asked = [k for k in picked if not sending or k not in json.loads(sending[1] or "[]")]
        if not asked:
            old, asked = sending, []
        merged = list(dict.fromkeys([*(json.loads(old[1]) if old else []), *asked]))
        releases = [entry["by_key"][k] for k in merged if k in entry["by_key"]]
        volumes = sorted({v for r in releases for v in r.volumes if v >= 1})
        size = sum(r.size or 0 for r in releases)
        if old:
            con.execute("UPDATE requests SET keys = ?, volumes = ?, size = ?, created_at = ? WHERE id = ?",
                        (json.dumps(merged), json.dumps(volumes), size, time.time(), old[0]))
            rid = old[0]
        else:
            rid = con.execute("INSERT INTO requests (user_id, kind, ref, query, lang, title, cover, keys, volumes, size, "
                              "created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                              (user["id"], kind, ref, query, lang, title, card.get("cover"), json.dumps(merged),
                               json.dumps(volumes), size, time.time())).lastrowid
    m.log.info("request %s from %s waits for approval (%s)", rid, user["username"], title)
    if not old:
        events.tell("request_created", title, user["username"], "#/approbations", admins=True)
    return {"added": [], "skipped": [], "moved": 0, "errors": [], "folder": m.folder_for(entry, lang),
            "request": request_view(request_rows("WHERE r.id = ?", (rid,))[0])}


@router.get("/api/requests")
async def my_requests(request: Request, kind: str = "", ref: str = "", lang: str = ""):
    """The reader's own requests (an admin sees everyone's), optionally for one series."""
    user = request.state.user
    where, params = [], []
    if user["role"] != "admin":
        where.append("r.user_id = ?")
        params.append(user["id"])
    for col, value in (("kind", kind), ("ref", ref), ("lang", lang)):
        if value:
            where.append(f"r.{col} = ?")
            params.append(value[:80])
    clause = f"WHERE {' AND '.join(where)} " if where else ""
    rows = request_rows(clause + "ORDER BY r.created_at DESC", tuple(params))
    return {"approval_required": needs_approval(user), "requests": [request_view(r) for r in rows]}


@router.delete("/api/requests/{rid}")
async def cancel_request(rid: int, request: Request):
    rows = request_rows("WHERE r.id = ?", (rid,))
    if not rows or (rows[0]["user_id"] != request.state.user["id"] and request.state.user["role"] != "admin"):
        raise HTTPException(404, tr("request_not_found"))
    if rows[0]["status"] != "pending":
        raise HTTPException(409, tr("request_decided"))
    if commands.running("approve", rid):
        raise HTTPException(409, tr("request_running"))
    with db() as con:
        con.execute("DELETE FROM requests WHERE id = ?", (rid,))
    return {"ok": True}


@router.get("/api/admin/requests")
async def admin_requests():
    pending = request_rows("WHERE r.status = 'pending' ORDER BY r.created_at")
    recent = request_rows("WHERE r.status != 'pending' ORDER BY r.decided_at DESC LIMIT 20")
    with db() as con:
        members = con.execute("SELECT id, username, trusted FROM users WHERE role != 'admin' "
                              "ORDER BY username COLLATE NOCASE").fetchall()
    return {"approval": approval_on(), "pending": [request_view(r) for r in pending],
            "recent": [request_view(r) for r in recent],
            "members": [{"id": i, "username": n, "trusted": bool(t)} for i, n, t in members]}


def series_link(r):
    """In-app route of a request's series sheet."""
    params = urlencode({"q": r["query"] or r["title"] or "", "rlang": r["lang"]})
    return f"{kinds.get(r['kind']).page(r['ref'])}?{params}"


def pending_request(rid):
    rows = request_rows("WHERE r.id = ?", (rid,))
    if not rows:
        raise HTTPException(404, tr("request_not_found"))
    if rows[0]["status"] != "pending":
        raise HTTPException(409, tr("request_decided"))
    return rows[0]


def approved_before(s) -> bool:
    """True when an admin approved what this member asked for this series: its automatic grabs need no new request
    (a book requested without a release is searched for the member until found)."""
    if not s.get("user_id"):
        return False
    with db() as con:
        return con.execute("SELECT 1 FROM requests WHERE user_id = ? AND kind = ? AND ref = ? AND lang = ? AND "
                           "status = 'approved'", (s["user_id"], s["kind"], s["ref"], s["lang"])).fetchone() is not None


@router.post("/api/admin/requests/{rid}/approve")
async def approve_request(rid: int, request: Request):
    """Run the normal grab for the member, with the releases they picked. A long one goes on in the background
    ({"started": true}); the request stays pending until its files are sent, so a restart leaves it to approve again."""
    approver = request.state.user
    if not commands.running("approve", rid):  # a book asked for without a release is approved before its search ends
        pending_request(rid)

    def left(res, exc):
        """The admin's page is answered already: they read the end in their notifications, like the member."""
        r = (request_rows("WHERE r.id = ?", (rid,)) or [None])[0]
        if r and (exc or (res["errors"] and approver["id"] != r["user_id"])):
            events.tell("not_sent", r["title"], failures.get(rid) or live.by_reason(res["errors"]), "#/approbations",
                        users=[approver["id"]])

    done, res = await commands.run(("approve", rid), lambda: carry_out(rid, approver), left)
    view = request_view(request_rows("WHERE r.id = ?", (rid,))[0])
    return {**res, "request": view} if done else {"started": True, "request": view}


async def carry_out(rid, approver):
    """An approval from start to end. The member is told when it is done, with the files that did not leave."""
    m, r = core(), pending_request(rid)
    failures.pop(rid, None)
    try:
        res = await grab_request(r, approver)
    except Exception as exc:
        failures[rid] = live.reason(exc)
        raise
    with db() as con:
        con.execute("UPDATE requests SET status = 'approved', decided_at = ?, decided_by = ?, result = ? WHERE id = ?",
                    (time.time(), approver["id"], json.dumps(res), rid))
    m.log.info("request %s approved by %s", rid, approver["username"])
    request_event("request_approved", r, approver["id"])
    if res["errors"]:
        events.tell("not_sent", r["title"], live.by_reason(res["errors"]), series_link(r), users=[r["user_id"]])
    return res


async def grab_request(r, approver):
    m = core()
    try:
        if not r["keys"] and kinds.get(r["kind"]).source == kinds.OPENLIBRARY:  # a book asked for without a release:
            import books  # it becomes wanted for the member and is searched now
            return await books.approve(r, approver)
        entry = await m.load_entry(r["kind"], r["ref"], r["query"] or "", False, title=r["ref"])
    except httpx.HTTPError as exc:
        raise m.ServiceDown("search_down", exc) from exc
    res = await m.grab_entry(entry, r["keys"], r["user_id"], m.pick_lang(r["lang"]))
    if not res["added"] and not res["skipped"]:
        raise HTTPException(409, tr("request_nothing", why=live.by_reason(res["errors"])) if res["errors"]
                            else tr("request_failed"))
    return res


def request_event(event, r, decider, **details):
    """A request was decided: the history keeps it and the member who asked is told (a refusal says why)."""
    volumes = core().fmt_volumes(set(r["volumes"] or []))
    events.emit(event, series=r["title"], volumes=volumes, user_id=decider, kind=r["kind"], ref=r["ref"], lang=r["lang"],
                member=r["username"], **details)
    events.tell(event, r["title"], (details.get("reason") or "") if "reason" in details
                else kinds.volumes_text(r["kind"], volumes, r["ref"], r["lang"]), series_link(r),
                users=[r["user_id"]])


class Refusal(BaseModel):
    reason: str = Field(default="", max_length=300)


@router.post("/api/admin/requests/{rid}/refuse")
async def refuse_request(rid: int, body: Refusal, request: Request):
    r = pending_request(rid)
    if commands.running("approve", rid):
        raise HTTPException(409, tr("request_running"))
    with db() as con:
        con.execute("UPDATE requests SET status = 'refused', reason = ?, decided_at = ?, decided_by = ? WHERE id = ?",
                    (body.reason.strip() or None, time.time(), request.state.user["id"], rid))
    request_event("request_refused", r, request.state.user["id"], reason=body.reason.strip() or None)
    return {"request": request_view(request_rows("WHERE r.id = ?", (rid,))[0])}


class Trust(BaseModel):
    trusted: bool


@router.post("/api/admin/users/{uid}/trusted")
async def set_trusted(uid: int, body: Trust):
    """Trusted members skip the approval queue."""
    with db() as con:
        row = con.execute("SELECT role FROM users WHERE id = ?", (uid,)).fetchone()
        if not row:
            raise HTTPException(404, tr("no_such_user"))
        con.execute("UPDATE users SET trusted = ? WHERE id = ?", (int(body.trusted), uid))
    return {"id": uid, "trusted": body.trusted}


# ---------- Stuck downloads: replace the source by hand ----------

@router.get("/api/admin/stalled")
async def stalled():
    """Lire downloads that stopped moving: stuck states, or no progress for ten minutes."""
    m, now = core(), time.time()
    try:
        torrents = await m.svc.qbit.torrents()
    except httpx.HTTPError:
        return {"available": False, "items": []}
    out = []
    for t in torrents:
        tags = m.torrent_tags(t)
        if (m.series_tag(tags) is None or m.STALLED_TAG in tags or t.get("progress", 0) >= 1
                or t.get("category") not in m.CATEGORY_KIND):
            continue
        since = m.watch.get(t["hash"].lower(), {}).get("since")
        if t.get("state") in STUCK_STATES or (not t.get("dlspeed") and since and now - since > STUCK_AFTER):
            out.append({"hash": t["hash"].lower(), "name": t["name"], "folder": m.series_folder(t),
                        "state": m.STATE_CODES.get(t.get("state"), "waiting"), "progress": round(t.get("progress", 0), 4),
                        "seeds": t.get("num_seeds", 0), "stuck_for": round(now - since) if since else None})
    return {"available": True, "items": out}


@router.post("/api/admin/downloads/{info_hash}/replace")
async def replace_download(info_hash: str, request: Request):
    """One stuck download swapped for other releases of the same volumes, with the watchdog's own logic: the old
    torrent is paused and tagged, never deleted. Upstream failures become a 502 with their code (main.py)."""
    m, h = core(), info_hash.lower()
    if not HASH_RE.match(h):
        raise HTTPException(400, tr("not_lire_download"))
    res = await m.replace_source(h, user_id=request.state.user["id"])
    if res["reason"] in ("unknown_torrent", "not_lire"):
        raise HTTPException(404, tr("not_lire_download"))
    if not res["replaced"]:
        raise HTTPException(409, tr("no_alternative" if res["reason"] == "no_alternative" else "unknown_release"))
    m.watch.pop(h, None)
    m.log.info("source of %s replaced by %s", h, request.state.user["username"])
    return {"replaced": True, "added": res["added"]}
