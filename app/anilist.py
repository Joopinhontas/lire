"""A reader's AniList account: their public CURRENT and PLANNING manga lists, what Lire already has of them, and
following what they read. Only the AniList username and user id are needed for that: public lists need no code
(sending the progress does, see anilist_progress.py).

Following a series from a list monitors it (monitor.monitor_series); members who need approval get requests
instead. The optional sync runs in its own supervised loop (main.LOOP_PLAN["anilist"])."""
import json
import re
import time

import httpx
from fastapi import APIRouter, HTTPException, Request
from i18n import tr
from plan import build_plan, default_variant
from pydantic import BaseModel, Field

import monitor
import paper
import settings as conf

router = APIRouter()

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{2,30}$")  # AniList usernames: letters, digits, and a few separators
LIST_TTL = 300
PENDING_PER_PASS = 2  # requests made per sync pass: each one searches the indexers
_lists: dict[int, tuple[float, dict]] = {}

USER_QUERY = "query ($name: String) { User(name: $name) { id name } }"
LIST_QUERY = """query ($id: Int, $status: [MediaListStatus]) {
  MediaListCollection(userId: $id, type: MANGA, status_in: $status) { lists { entries {
    status progressVolumes
    media { id status volumes title { romaji english } coverImage { large } }
  } } } }"""


def core():
    import main
    return main


def db():
    return core().db()


LINK_COLS = ("user_id", "anilist_id", "username", "lang", "sync", "seen", "pending", "last_sync", "last_result")


def link_rows(where="", params=()):
    with db() as con:
        rows = con.execute(f"SELECT {', '.join(LINK_COLS)} FROM anilist_links {where}", params).fetchall()
    out = []
    for row in rows:
        link = dict(zip(LINK_COLS, row))
        for k in ("seen", "pending", "last_result"):
            link[k] = json.loads(link[k]) if link[k] else None
        link["seen"], link["pending"] = set(link["seen"] or []), list(link["pending"] or [])
        out.append(link)
    return out


def link_of(uid):
    rows = link_rows("WHERE user_id = ?", (uid,))
    return rows[0] if rows else None


def save(uid, **fields):
    for k in ("seen", "pending"):
        if k in fields:
            fields[k] = json.dumps(sorted(fields[k]) if k == "seen" else fields[k])
    if "last_result" in fields:
        fields["last_result"] = json.dumps(fields["last_result"])
    with db() as con:
        con.execute(f"UPDATE anilist_links SET {', '.join(f'{k} = ?' for k in fields)} WHERE user_id = ?",
                    (*fields.values(), uid))


async def fetch_lists(anilist_id, statuses=("CURRENT", "PLANNING")):
    """{status: [entry]} for one AniList user, one entry per series (custom lists repeat them)."""
    data = await core().svc.anilist(LIST_QUERY, {"id": anilist_id, "status": list(statuses)})
    out, seen = {s: [] for s in statuses}, set()
    for lst in (data.get("MediaListCollection") or {}).get("lists") or []:
        for e in lst.get("entries") or []:
            m = e.get("media") or {}
            if not m.get("id") or (e.get("status"), m["id"]) in seen or e.get("status") not in out:
                continue
            seen.add((e["status"], m["id"]))
            title = m.get("title") or {}
            out[e["status"]].append({
                "id": m["id"], "title": title.get("english") or title.get("romaji") or str(m["id"]),
                "romaji": title.get("romaji"), "cover": (m.get("coverImage") or {}).get("large"),
                "status": m.get("status"), "volumes": m.get("volumes"), "progress": e.get("progressVolumes") or 0})
    return out


async def cached_lists(link, refresh=False):
    hit = _lists.get(link["user_id"])
    if hit and not refresh and time.time() - hit[0] < LIST_TTL:
        return hit[1]
    lists = await fetch_lists(link["anilist_id"])
    _lists[link["user_id"]] = (time.time(), lists)
    return lists


def fold_name(s):
    return " ".join(core().tokens(s or ""))


async def library_names(user):
    """Folded names of every series in the libraries this person reads; empty when they are out of reach."""
    import features
    try:
        data = await features.overview(user, partial=True)
    except httpx.HTTPError:
        return set()
    return {fold_name(s["name"]) for s, _, _ in data["series"]}


def states(user, ids, names_in_library, lists):
    """What Lire knows of each AniList series: in the library, followed, requested, or missing."""
    ids = [str(i) for i in ids]
    marks = ",".join("?" * len(ids)) or "''"
    with db() as con:
        grabbed = {str(r[0]) for r in con.execute(f"SELECT DISTINCT anilist_id FROM grabs WHERE anilist_id IN ({marks})", ids)}
        followed = {r[0] for r in con.execute(
            f"SELECT ref FROM series_monitor WHERE kind = 'manga' AND monitored = 1 AND ref IN ({marks})", ids)}
        requested = {r[0] for r in con.execute(
            f"SELECT ref FROM requests WHERE kind = 'manga' AND status = 'pending' AND user_id = ? AND ref IN ({marks})",
            (user["id"], *ids))}
    out = {}
    for entries in lists.values():
        for e in entries:
            ref = str(e["id"])
            names = {fold_name(n) for n in (e["title"], e["romaji"], *(e.get("synonyms") or ()))} - {""}
            in_lib = ref in grabbed or bool(names & names_in_library)
            out[e["id"]] = ("followed" if ref in followed else "requested" if ref in requested
                            else "library" if in_lib else "missing")
    return out


def view(link):
    import anilist_progress
    return {"linked": True, "username": link["username"], "anilist_id": link["anilist_id"], "lang": link["lang"],
            "sync": bool(link["sync"]), "last_sync": link["last_sync"] or None, "last_result": link["last_result"],
            "queued": len(link["pending"]), **anilist_progress.view(link["user_id"])}


def follow_series(user, entry, lang):
    """Trusted readers: the series is monitored from its first volume, searched by the next passes. True when new."""
    return monitor.monitor_series("manga", str(entry["id"]), lang, title=entry["title"], cover=entry.get("cover"),
                                  user_id=user["id"])[1]


async def request_series(user, anilist_id, lang, upto=0):
    """Members waiting on approval: a request for every volume Lire can find and the reader does not have (`upto`:
    the last one they say they own elsewhere)."""
    import features
    m = core()
    entry = await m.load_series(anilist_id, "", False)
    own = await m.ownership(entry, lang)
    if down := m.reader_unknown(own):
        raise down
    owned, downloading, _, _ = own
    pool = [r for r in m.in_lang(entry["releases"], lang) if r.info_hash not in m.failed_hashes()]
    owned = owned | downloading | set(range(1, upto + 1)) | paper.skipped(user, "manga", anilist_id, lang)
    plan = build_plan(pool, default_variant(pool), owned=owned,
                      known_volumes=entry["card"].get("volumes"), status=entry["card"].get("status"))
    keys = {id(r): k for k, r in entry["by_key"].items()}
    picks = [keys[id(r)] for r, _ in plan.picks]
    held = features.hold(entry, picks, user, lang) if picks else None
    return held["request"] if held else None  # None too when the reader was trusted meanwhile: nothing to hold


async def act(user, link, entries):
    """Follow (or queue a request for) each AniList entry. Returns counts for the reader."""
    import features
    if not features.needs_approval(user):
        return {"followed": sum(follow_series(user, e, link["lang"]) for e in entries), "queued": 0}
    pending = list(dict.fromkeys([*link["pending"], *(e["id"] for e in entries)]))
    save(user["id"], pending=pending)
    return {"followed": 0, "queued": len(pending) - len(link["pending"])}


# ---------- Routes ----------

class LinkBody(BaseModel):
    username: str = Field(min_length=2, max_length=30)


class Settings(BaseModel):
    sync: bool | None = None
    lang: str = Field(default="", max_length=8)


class FollowBody(BaseModel):
    ids: list[int] = Field(default_factory=list, max_length=500)
    all_current: bool = False


@router.get("/api/anilist")
async def anilist_view(request: Request, refresh: bool = False):
    import features
    user = request.state.user
    link = link_of(user["id"])
    if not link:
        import anilist_progress
        return {"linked": False, **anilist_progress.view(user["id"])}
    try:
        lists = await cached_lists(link, refresh)
    except httpx.HTTPError as exc:
        raise core().ServiceDown("anilist_down", exc) from exc
    ids = [e["id"] for entries in lists.values() for e in entries]
    marks = states(user, ids, await library_names(user), lists)
    return {**view(link), "approval_required": features.needs_approval(user),
            "lists": {status.lower(): [{**e, "state": marks[e["id"]]} for e in entries]
                      for status, entries in lists.items()}}


@router.post("/api/anilist/link")
async def link_account(body: LinkBody, request: Request):
    name = body.username.strip()
    if not NAME_RE.match(name):
        raise HTTPException(400, tr("anilist_bad_name"))
    try:
        found = (await core().svc.anilist(USER_QUERY, {"name": name})).get("User")
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise HTTPException(404, tr("anilist_no_user")) from exc
        raise core().ServiceDown("anilist_down", exc) from exc
    except httpx.HTTPError as exc:
        raise core().ServiceDown("anilist_down", exc) from exc
    if not found:
        raise HTTPException(404, tr("anilist_no_user"))
    user = request.state.user
    with db() as con:
        con.execute("""INSERT INTO anilist_links (user_id, anilist_id, username, lang, created_at) VALUES (?,?,?,?,?)
                       ON CONFLICT(user_id) DO UPDATE SET anilist_id = excluded.anilist_id,
                       username = excluded.username, sync = 0, seen = NULL, pending = NULL, last_result = NULL,
                       code = NULL, code_ends = NULL, send = 0, sent = NULL, send_result = NULL""",
                    (user["id"], found["id"], found["name"], core().DEFAULT_LANG, time.time()))
    _lists.pop(user["id"], None)
    core().log.info("anilist account linked for %s", user["username"])
    return view(link_of(user["id"]))


@router.delete("/api/anilist")
async def unlink_account(request: Request):
    """Forget the AniList account and stop the sync. Follows already made stay: they are ordinary follows."""
    with db() as con:
        con.execute("DELETE FROM anilist_links WHERE user_id = ?", (request.state.user["id"],))
    _lists.pop(request.state.user["id"], None)
    return {"linked": False}


@router.put("/api/anilist/settings")
async def update_settings(body: Settings, request: Request):
    user = request.state.user
    link = link_of(user["id"])
    if not link:
        raise HTTPException(404, tr("anilist_not_linked"))
    fields = {}
    if body.lang:
        fields["lang"] = core().pick_lang(body.lang)
    if body.sync is not None and body.sync != bool(link["sync"]):
        fields["sync"] = int(body.sync)
        if body.sync:  # only series added to CURRENT from now on are followed by the sync
            try:
                current = (await fetch_lists(link["anilist_id"], ("CURRENT",)))["CURRENT"]
            except httpx.HTTPError as exc:
                raise core().ServiceDown("anilist_down", exc) from exc
            fields.update(seen={e["id"] for e in current}, last_sync=time.time())
    if fields:
        save(user["id"], **fields)
    return view(link_of(user["id"]))


@router.post("/api/anilist/follow")
async def follow(body: FollowBody, request: Request):
    """Follow series of the reader's lists: every CURRENT one, or the ids given. A member waiting on approval gets
    a request now for a single series, and queued requests (made by the sync task) for several."""
    import features
    user = request.state.user
    link = link_of(user["id"])
    if not link:
        raise HTTPException(404, tr("anilist_not_linked"))
    try:
        lists = await cached_lists(link)
    except httpx.HTTPError as exc:
        raise core().ServiceDown("anilist_down", exc) from exc
    by_id = {e["id"]: e for entries in lists.values() for e in entries}
    wanted = lists["CURRENT"] if body.all_current else [by_id[i] for i in dict.fromkeys(body.ids) if i in by_id]
    if not wanted:
        raise HTTPException(400, tr("anilist_nothing"))
    if len(wanted) == 1 and features.needs_approval(user):
        try:
            req = await request_series(user, wanted[0]["id"], link["lang"])
        except httpx.HTTPError as exc:
            raise core().ServiceDown("search_down", exc) from exc
        if not req:
            raise HTTPException(409, tr("anilist_nothing_found"))
        return {"followed": 0, "queued": 0, "request": req}
    return await act(user, link, wanted)


# ---------- Sync, run by its own background task ----------

async def sync_pass():
    """Linked readers with sync on: follow (or queue requests for) series newly added to CURRENT, then turn up to
    PENDING_PER_PASS queued series into requests. Then what was read goes to AniList (anilist_progress.py), which may
    ask for a sooner pass. One broken account never stops the others."""
    import anilist_progress
    import features
    m = core()
    with db() as con:
        con.execute("DELETE FROM anilist_links WHERE user_id NOT IN (SELECT id FROM users)")
    every = conf.get("lists.anilist_sync_hours") * 3600
    for link in link_rows("WHERE sync = 1 AND last_sync < ?", (time.time() - every,)):
        user = m.get_user_by_id(link["user_id"])
        try:
            current = (await fetch_lists(link["anilist_id"], ("CURRENT",)))["CURRENT"]
            new = [e for e in current if e["id"] not in link["seen"]]
            result = {"at": time.time(), "new": len(new), **(await act(user, link, new) if new else {})}
            save(user["id"], seen=link["seen"] | {e["id"] for e in current}, last_sync=time.time(),
                 last_result=result)
        except Exception as exc:  # an AniList hiccup for one reader: retried at the next interval
            m.log.warning("anilist sync for %s: %r", user["username"], exc)
            save(user["id"], last_sync=time.time(), last_result={"at": time.time(), "error": exc.__class__.__name__})
    budget = PENDING_PER_PASS
    for link in link_rows("WHERE pending IS NOT NULL AND pending != '[]'"):
        user = m.get_user_by_id(link["user_id"])
        if not features.needs_approval(user):  # trusted since they queued: what waited is simply followed
            for anilist_id in link["pending"]:
                monitor.monitor_series("manga", str(anilist_id), link["lang"], user_id=user["id"])
            save(user["id"], pending=[])
            continue
        while link["pending"] and budget:
            budget -= 1
            anilist_id = link["pending"].pop(0)
            try:
                await request_series(user, anilist_id, link["lang"])
            except m.ServiceDown as exc:  # asked again at the next pass
                m.log.warning("anilist request %s for %s: %s", anilist_id, user["username"], exc.text)
                save(user["id"], pending=[anilist_id, *link["pending"]])
                break
            except Exception as exc:  # the series stays out of the queue: the reader can ask again by hand
                m.log.warning("anilist request %s for %s: %r", anilist_id, user["username"], exc)
            save(user["id"], pending=link["pending"])
        if not budget:
            break
    return await anilist_progress.send_pass()
