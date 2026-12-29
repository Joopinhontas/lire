"""What a person reads in Lire, sent to their AniList list: the last volume finished of each manga.

It needs their agreement on AniList: a page there shows a code, pasted once into Lire. The code opens their account, so
it is kept like the readers' keys: never given back by the API, never logged, forgotten with the link. AniList makes no
smaller key, and renews none: after a year, the person asks for another one.

What goes out follows four rules:
- only what is read from the moment it is switched on, unless the person asks for what came before;
- never less than what AniList already says, and never a status they chose there (paused, dropped, rereading, completed);
- only series whose AniList entry is certain: what Lire downloaded or follows, or one single entry of that exact name;
- nothing when the reading app does not answer: its silence is not "nothing read".

`sent` remembers, by series folder, the last volume seen when it was sent or when sending was switched on: only what is
above it is news. AniList is not asked anything while there is none."""
import asyncio
import base64
import json
import math
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import anilist
import notify
import settings as conf
import upstream
from i18n import tr

router = APIRouter()

AUTHORIZE = "https://anilist.co/api/v2/oauth/authorize?"
CODE_RE = re.compile(r"[\w-]+\.[\w-]+\.[\w-]+")
VIEWER_QUERY = "query { Viewer { id name } }"
ENTRIES_QUERY = """query ($ids: [Int]) { Page(perPage: 50) { media(id_in: $ids, type: MANGA) {
  id status volumes chapters mediaListEntry { status progressVolumes progress } } } }"""
SAVE_QUERY = """mutation ($id: Int, $status: MediaListStatus, $volumes: Int, $chapters: Int) {
  SaveMediaListEntry(mediaId: $id, status: $status, progressVolumes: $volumes, progress: $chapters) {
    id status progressVolumes progress } }"""
PER_READ = 50  # entries asked for at once
# AniList takes 30 requests a minute (90 when it is well), shared with the pages: a pass leaves room for them.
WRITES_PER_PASS = 15
SEARCHES_PER_PASS = 5
PAUSE = 1.0  # seconds between two writes
SOON = 60  # seconds before the next pass when some are left
SUSPENDED = 900  # seconds without asking when AniList answers 403: it does so when its API is switched off
UNKNOWN_FOR = 7 * 86400  # a name nothing matched is searched again after that
_names: dict[str, tuple[float, int | None]] = {}  # folded name -> (when it was searched, its AniList id)
_quiet = {"until": 0.0}  # AniList asked to wait


def core():
    import main
    return main


def db():
    return core().db()


# ---------- What is stored ----------

def stored(uid):
    with db() as con:
        row = con.execute("SELECT username, code_ends, send, sent, send_result, code IS NOT NULL FROM anilist_links "
                          "WHERE user_id = ?", (uid,)).fetchone()
    if not row:
        return None
    return {"username": row[0], "code_ends": row[1], "send": bool(row[2]), "sent": json.loads(row[3]) if row[3] else None,
            "result": json.loads(row[4]) if row[4] else {}, "connected": bool(row[5])}


def code_of(uid) -> str | None:
    with db() as con:
        row = con.execute("SELECT code FROM anilist_links WHERE user_id = ?", (uid,)).fetchone()
    return row[0] if row else None


def store(uid, **fields):
    for key in ("sent", "send_result"):
        if fields.get(key) is not None:
            fields[key] = json.dumps(fields[key])
    with db() as con:
        con.execute(f"UPDATE anilist_links SET {', '.join(f'{k} = ?' for k in fields)} WHERE user_id = ?",
                    (*fields.values(), uid))


def remember(uid, volumes):
    """These folders are up to date. Read again and written at once: the person may have switched sending on or off, or
    asked for everything, while a pass was waiting for AniList."""
    at = stored(uid)
    if at and at["send"]:
        store(uid, sent={**(at["sent"] or {}), **volumes})


def view(uid) -> dict:
    """The part of /api/anilist about sending; empty when nobody can sign in here (no AniList application)."""
    client, at = conf.get("lists.anilist_client_id"), stored(uid)
    if not client and not (at and at["connected"]):
        return {}
    result = at["result"] if at else {}
    return {"progress": {
        "authorize": AUTHORIZE + urlencode({"client_id": client, "response_type": "token"}) if client else None,
        "connected": bool(at and at["connected"]), "on": bool(at and at["connected"] and at["send"]),
        "expired": bool(result.get("expired")), "failed": bool(result.get("failed")),
        "sent": result.get("sent") or [], "sent_at": result.get("at")}}


# ---------- What was read ----------

def volumes_read(volumes) -> tuple[set, set]:
    """(volumes finished, volumes there) of a series, numbered as services.volume_files does: a T01-T03 file is three
    volumes, and one Kavita filed as a chapter goes by its file name. Specials and side volumes (7.5) have no number."""
    done, there = set(), set()

    def add(numbers, item):
        pages = item.get("pages") or 0
        there.update(numbers)
        if pages and (item.get("pagesRead") or 0) >= pages:
            done.update(numbers)
    for v in volumes:
        lo, hi = v.get("minNumber") or 0, v.get("maxNumber") or v.get("minNumber") or 0
        if 0 < lo <= hi < 400:
            add({int(n) for n in v.get("numbers") or range(math.ceil(lo), math.floor(hi) + 1)}, v)
            continue
        for chapter in v.get("chapters") or []:
            for f in chapter.get("files") or []:
                add(set(core().svc.named_volumes(Path(f.get("filePath") or "").stem)), chapter)
    return done, there


async def reading(user) -> list[dict]:
    """The manga this person finished a volume of: [{key, folder, name, volume, there}], one per language shelf. Raises
    when their reader does not answer."""
    import features
    import readers
    rd, out = readers.for_kind(user, "manga"), []
    for s, sh, _, state in (await features.overview(user, "manga"))["touched"]:
        done, there = volumes_read(state["volumes"]) if sh["kind"] == "manga" else (set(), set())
        if done:
            folder = (s.get("folderPath") or "").removeprefix(rd.root(sh).rstrip("/") + "/").split("/")[0] or s["name"]
            out.append({"key": f"{sh['lang']}/{folder}", "folder": folder, "name": s["name"], "volume": max(done),
                        "there": max(there)})
    return out


# ---------- Which AniList entry ----------

def entry_known(folder) -> int | None:
    """The AniList id Lire downloaded this folder for, else the one it follows it under; None when they are several."""
    with db() as con:
        for query in ("SELECT DISTINCT anilist_id FROM grabs WHERE folder = ? AND anilist_id IS NOT NULL",
                      "SELECT DISTINCT CAST(ref AS INTEGER) FROM series_monitor WHERE kind = 'manga' AND folder = ? "
                      "AND ref NOT GLOB '*[^0-9]*'"):
            found = con.execute(query, (folder,)).fetchall()
            if len(found) == 1:
                return found[0][0]
    return None


class Finder:
    """AniList ids of library series, with a bounded number of searches."""

    def __init__(self):
        self.searches, self.unknown, self.unsearched = SEARCHES_PER_PASS, [], False

    async def find(self, item) -> int | None:
        found = entry_known(item["folder"])
        if found:
            return found
        name = anilist.fold_name(item["name"])
        at, found = _names.get(name, (0.0, None))
        if not found and time.time() - at > UNKNOWN_FOR:
            if not self.searches:
                self.unsearched = True  # neither known nor unknown: another pass looks
                return None
            self.searches -= 1
            cards = await core().svc.search_series(item["name"])
            same = {c["id"] for c in cards if name and name in {
                anilist.fold_name(t) for t in (c.get("title"), c.get("romaji"), c.get("english"),
                                               *(c.get("synonyms") or [])) if t}}
            found = same.pop() if len(same) == 1 else None
            _names[name] = (time.time(), found)
        if not found:
            self.unknown.append(item["name"])
        return found


async def grouped(items, finder) -> dict[int, dict]:
    """{AniList id: {read: {key: volume}, volume, there, title}}: the languages of one series are one entry."""
    out: dict[int, dict] = {}
    for item in items:
        aid = await finder.find(item)
        if aid:
            g = out.setdefault(aid, {"read": {}, "volume": 0, "there": 0, "title": item["name"]})
            g["read"][item["key"]] = item["volume"]
            g["volume"], g["there"] = max(g["volume"], item["volume"]), max(g["there"], item["there"])
    if out:
        with db() as con:  # volumes Lire knows of, owned or not
            for ref, last in con.execute("SELECT s.ref, MAX(v.number) FROM series_monitor s JOIN series_volumes v "
                                         "ON v.series_id = s.id WHERE s.kind = 'manga' GROUP BY s.ref").fetchall():
                if ref.isdigit() and int(ref) in out:
                    out[int(ref)]["there"] = max(out[int(ref)]["there"], last)
    return out


# ---------- What AniList is told ----------

def change(media, volume, last) -> dict | None:
    """What to save for a series read up to `volume`, whose last known volume in Lire is `last`; None when AniList is up
    to date. An edition cut in more volumes than the original counts no further than the original's last one, and is
    finished only when its own last volume is."""
    entry, total = media.get("mediaListEntry") or {}, media.get("volumes")
    status = entry.get("status")
    volumes = min(volume, total) if total else volume
    if status == "COMPLETED" or volumes <= (entry.get("progressVolumes") or 0):
        return None
    out = {"id": media["id"], "volumes": volumes}
    if status in (None, "PLANNING", "CURRENT"):
        if media.get("status") == "FINISHED" and total and volume >= max(total, last):
            out["status"] = "COMPLETED"
            if (media.get("chapters") or 0) > (entry.get("progress") or 0):
                out["chapters"] = media["chapters"]
        elif status != "CURRENT":
            out["status"] = "CURRENT"
    return out


async def changes(code, groups) -> list[tuple[dict, dict | None]]:
    """[(group, what to save or None)] for these series, as AniList stands now."""
    out, ids = [], list(groups)
    for start in range(0, len(ids), PER_READ):
        some = ids[start:start + PER_READ]
        page = await core().svc.anilist_as(code, ENTRIES_QUERY, {"ids": some})
        media = {m["id"]: m for m in (page.get("Page") or {}).get("media") or []}
        out += [(groups[i], change(media[i], groups[i]["volume"], groups[i]["there"]) if i in media else None)
                for i in some]
    return out


async def send_to(uid) -> bool:
    """One person: what they read since the last time goes to AniList. True when some is left for the next pass."""
    m, at = core(), stored(uid)
    if at["code_ends"] and at["code_ends"] < time.time():
        raise m.svc.AniListCodeRefused("code past its date")
    sent = at["sent"] or {}
    news = [it for it in await reading(m.get_user_by_id(uid)) if it["volume"] > sent.get(it["key"], 0)]
    if not news:
        return False
    finder, code, writes, done = Finder(), code_of(uid), 0, []
    try:
        for group, what in await changes(code, await grouped(news, finder)):
            if what:
                if writes >= WRITES_PER_PASS:
                    return True
                if writes:
                    await asyncio.sleep(PAUSE)
                now = stored(uid)
                if not now or not now["send"] or code_of(uid) != code:  # switched off or unlinked meanwhile
                    return False
                writes += 1
                try:
                    await m.svc.anilist_as(code, SAVE_QUERY, what)
                    done.append({"title": group["title"], "volumes": what["volumes"]})
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code not in (400, 404):
                        raise
                    # this entry only: asked again at the next volume
                    m.log.warning("anilist progress of %s: %s", group["title"], upstream.brief(exc))
            remember(uid, group["read"])
    finally:  # what went before a failure is told too
        if done and stored(uid):
            anilist._lists.pop(uid, None)  # the page shows the list as it is now
            store(uid, send_result={"at": time.time(), "sent": done[:-6:-1]})
            m.log.info("anilist: progress of %d series sent", len(done))
    if at["result"].get("failed") and not done:
        store(uid, send_result={k: v for k, v in at["result"].items() if k != "failed"})
    return finder.unsearched


def code_ended(uid):
    """AniList refuses the code: forgotten, and the person told once. What they read meanwhile waits for the next one."""
    at = stored(uid)
    if at and at["connected"]:
        store(uid, code=None, code_ends=None, send_result={**at["result"], "expired": True, "failed": False})
        notify.notify(uid, "anilist_expired", "AniList", "", "#/anilist")


async def send_pass() -> float | None:
    """Everyone who switched it on, one after the other. Returns the seconds before the next pass when it should come
    sooner than usual."""
    m, left = core(), False
    if time.time() < _quiet["until"]:
        return max(SOON, _quiet["until"] - time.time())
    with db() as con:
        people = [r[0] for r in con.execute("SELECT user_id FROM anilist_links WHERE send = 1 AND code IS NOT NULL")]
    for uid in people:
        try:
            left |= await send_to(uid)
        except m.svc.AniListCodeRefused:
            code_ended(uid)
        except Exception as exc:  # noqa: BLE001  one person's trouble never stops the others
            m.log.warning("anilist progress: %s", upstream.brief(exc) if isinstance(exc, httpx.HTTPError) else repr(exc))
            if from_anilist(exc) and (at := stored(uid)):
                store(uid, send_result={**at["result"], "failed": True})
            if wait := told_to_wait(exc):
                _quiet["until"] = time.time() + wait
                return wait
    return SOON if left else None


def from_anilist(exc) -> bool:
    return isinstance(exc, httpx.HTTPError) and upstream.public(exc) == "AniList"


def told_to_wait(exc) -> float | None:
    if not isinstance(exc, httpx.HTTPStatusError) or not from_anilist(exc):
        return None
    if exc.response.status_code == 429:
        return upstream.retry_after(exc.response) or SOON
    return SUSPENDED if exc.response.status_code == 403 else None


# ---------- Routes ----------

class Code(BaseModel):
    code: str = Field(min_length=1, max_length=6000)


class Switch(BaseModel):
    on: bool


def read_code(text) -> str:
    """The code as pasted: alone, or inside the address AniList sends to."""
    text = text.strip()
    if "access_token=" in text:
        text = parse_qs(re.split(r"[#?]", text)[-1]).get("access_token", [""])[0]
    if not CODE_RE.fullmatch(text):
        raise HTTPException(400, tr("anilist_bad_code"))
    return text


def ends(code) -> float | None:
    """When a code stops working, as it says itself."""
    payload = code.split(".")[1]
    try:
        said = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))).get("exp")
        return float(said) if said else None
    except (ValueError, TypeError, AttributeError):
        return None


async def switch_on(user):
    """From now on: what is read already is the starting point."""
    try:
        items = await reading(user)
    except httpx.HTTPError as exc:
        raise core().reader_down(exc.reader, exc) from exc
    store(user["id"], send=1, sent={it["key"]: it["volume"] for it in items})


@router.post("/api/anilist/connect")
async def connect(body: Code, request: Request):
    """Keep the code AniList gave this person, link the account when it was not, and start sending."""
    m, user = core(), request.state.user
    if not conf.get("lists.anilist_client_id"):
        raise HTTPException(404)
    code = read_code(body.code)
    try:
        who = (await m.svc.anilist_as(code, VIEWER_QUERY, {})).get("Viewer") or {}
    except m.svc.AniListCodeRefused as exc:
        raise HTTPException(400, tr("anilist_bad_code")) from exc
    except httpx.HTTPError as exc:
        raise m.ServiceDown("anilist_down", exc) from exc
    if not who.get("id"):
        raise HTTPException(400, tr("anilist_bad_code"))
    link = anilist.link_of(user["id"])
    if link and link["anilist_id"] != who["id"]:
        raise HTTPException(409, tr("anilist_other_account", other=who["name"], name=link["username"]))
    if not link:
        with db() as con:
            con.execute("INSERT INTO anilist_links (user_id, anilist_id, username, lang, created_at) VALUES (?,?,?,?,?)",
                        (user["id"], who["id"], who["name"], m.DEFAULT_LANG, time.time()))
    at = stored(user["id"])
    store(user["id"], code=code, code_ends=ends(code),
          send_result={k: v for k, v in at["result"].items() if k in ("at", "sent")})
    m.log.info("anilist progress: account connected for %s", user["username"])
    if at["send"]:  # a new code after the old one ended: what was read meanwhile goes
        wake()
    else:
        try:
            await switch_on(user)
        except m.ServiceDown as exc:  # the account is kept, the page offers the switch
            m.log.warning("anilist progress: not started for %s: %s", user["username"], exc.text)
    return anilist.view(anilist.link_of(user["id"]))


def connected(request) -> dict:
    at = stored(request.state.user["id"])
    if not at or not at["connected"]:
        raise HTTPException(409, tr("anilist_not_connected"))
    return at


@router.put("/api/anilist/progress")
async def switch(body: Switch, request: Request):
    user, at = request.state.user, connected(request)
    if body.on and not at["send"]:
        await switch_on(user)
    elif not body.on:
        store(user["id"], send=0, sent=None)
    return anilist.view(anilist.link_of(user["id"]))


@router.get("/api/anilist/progress")
async def behind(request: Request):
    """How many series AniList is behind on, those read before it was switched on included, and those Lire could not
    find there."""
    m, user = core(), request.state.user
    connected(request)
    try:
        items = await reading(user)
    except httpx.HTTPError as exc:
        raise m.reader_down(exc.reader, exc) from exc
    finder = Finder()
    try:
        found = await changes(code_of(user["id"]), await grouped(items, finder))
    except m.svc.AniListCodeRefused as exc:
        code_ended(user["id"])
        raise HTTPException(409, tr("anilist_not_connected")) from exc
    except httpx.HTTPError as exc:
        raise m.ServiceDown("anilist_down", exc) from exc
    return {"pending": sum(1 for _, what in found if what), "unknown": sorted(set(finder.unknown), key=str.casefold)}


@router.post("/api/anilist/progress/send")
async def send_everything(request: Request):
    """What was read before counts too: the next passes send all AniList is behind on."""
    if not connected(request)["send"]:
        raise HTTPException(409, tr("anilist_not_connected"))
    waiting = await behind(request)
    store(request.state.user["id"], sent={})
    wake()
    return {"pending": waiting["pending"]}


def wake():
    """The AniList loop looks now instead of at its next hour."""
    event = core().LOOPS.get("anilist", {}).get("wake")
    if event:
        event.set()
