"""New versions of Lire: the list of releases is read on GitHub once a day, and admins are told when one is newer.

Lire never updates itself: a container cannot replace itself without the keys of the whole machine (the Docker socket).
The page shows what changed and the command to copy. The request says nothing about this server, not even its version,
and the setting `general.update_check` stops it. What was read stays in memory; a restart reads it again."""
import logging
import re
import time
from datetime import datetime

import httpx
from fastapi import APIRouter

import settings as conf
import upstream

router = APIRouter()
log = logging.getLogger("lire")
REPO = "Joopinhontas/lire"
PAGE = f"https://github.com/{REPO}/releases"
API = f"https://api.github.com/repos/{REPO}/releases?per_page=30"
VERSION_RE = re.compile(r"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})")
EVERY = 86400  # between two readings
RETRY = 3600  # after a failed one
SETTLE = 3600  # a release is told once its image had the time to be built: before that, pulling brings the old one
MAX_NOTES, MAX_TEXT = 8, 6000
_state: dict = {"tried": 0.0, "checked": 0.0, "failed": False, "releases": []}


def core():
    import main
    return main


def number(version) -> tuple | None:
    """(3, 10, 0) for "v3.10.0"; None for anything that is not a finished version."""
    found = VERSION_RE.fullmatch(version) if isinstance(version, str) else None
    return tuple(int(n) for n in found.groups()) if found else None


def installed() -> str:
    import system
    return system.VERSION


def read(raw) -> dict | None:
    """One release of GitHub's list, or None when it is a draft, a trial version or not a release at all."""
    if not isinstance(raw, dict) or raw.get("draft") or raw.get("prerelease") or not number(raw.get("tag_name")):
        return None
    try:
        at = datetime.fromisoformat(raw["published_at"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None
    tag, text = raw["tag_name"], raw.get("body")
    text = text.replace("\r\n", "\n").strip() if isinstance(text, str) else ""
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT - 4].rsplit("\n", 1)[0] + "\n..."
    return {"version": tag.removeprefix("v"), "at": at, "url": f"{PAGE}/tag/{tag}", "text": text}


def available() -> dict | None:
    """The newest version when it is newer than this one, with the notes of every version in between, newest first."""
    if not conf.get("general.update_check"):
        return None
    here, now = number(installed()), time.time()
    newer = [r for r in _state["releases"] if number(r["version"]) > here and now - r["at"] >= SETTLE]
    if not newer:
        return None
    newer.sort(key=lambda r: number(r["version"]), reverse=True)
    top = newer[0]
    return {"version": top["version"], "at": top["at"], "url": top["url"], "behind": len(newer), "notes": newer[:MAX_NOTES]}


async def fetch():
    """Read the releases. GitHub out of reach is not a problem of Lire (a server may have no access to the Internet):
    what was known stays, and the next pass tries again."""
    _state["tried"] = time.time()
    try:
        r = await core().svc.http.get(API, headers={"Accept": "application/vnd.github+json"}, timeout=20)
        if r.status_code != 200:
            raise upstream.BadAnswer(f"HTTP {r.status_code}")
        found = r.json()
        if not isinstance(found, list):
            raise upstream.BadAnswer("no list of releases")
    except (httpx.HTTPError, ValueError) as exc:
        _state["failed"] = True
        log.info("new versions: GitHub was not read (%s), next try in an hour", upstream.brief(exc))
        return
    _state.update(failed=False, checked=time.time(), releases=[x for x in map(read, found) if x])


def tell():
    """Each connection that picked the event hears of a version once."""
    import connect
    new = available()
    if new and conf.get_raw("updates.told") != new["version"] \
            and connect.publish("update_available", version=new["version"], installed=installed()):
        conf.put_raw("updates.told", new["version"])


async def update_pass():
    """Background task: every hour, but GitHub is read once a day (or when run by hand)."""
    if not conf.get("general.update_check"):
        return
    wait = RETRY if _state["failed"] else EVERY
    if core().LOOPS.get("updates", {}).get("forced") or time.time() - _state["tried"] >= wait:
        await fetch()
    tell()


LOOP_PLAN = {"updates": (update_pass, 3600, 7200, 60)}


@router.get("/api/admin/system/update")
async def update():
    return {"installed": installed(), "enabled": bool(conf.get("general.update_check")),
            "checked": _state["checked"] or None, "failed": _state["failed"], "update": available()}
