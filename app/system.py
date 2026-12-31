"""System: status, health checks, background tasks, database backups, recent events and the app log, and the
API key that lets other tools use Lire's public endpoints (`X-Api-Key` header)."""
import asyncio
import hashlib
import hmac
import logging
import os
import platform
import re
import secrets
import shutil
import sqlite3
import sys
import time
from collections import deque

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse

import db as database
import disk
import importer
import kinds
import monitor
import settings as conf
import upstream
from i18n import tr

router = APIRouter()
log = logging.getLogger("lire")
VERSION = "3.8.0"
STARTED = time.time()
PROXY_SEEN = 86400  # an undeclared proxy is reported while it was seen in the last day
BACKUP_RE = re.compile(r"^lire-\d{8}-\d{6}(-[a-z]+)?\.db$")


def core():
    import main
    return main


# ---------- Log ring buffer (Events and Logs pages) ----------

RING: deque = deque(maxlen=2000)
KEY_IN_URL = re.compile(r"(?i)(?<=apikey=)[^&\s'\"]+")


class RingHandler(logging.Handler):
    def emit(self, record):
        try:
            text = record.getMessage()
            if record.exc_info and not record.exc_text:
                text += "\n" + logging.Formatter().formatException(record.exc_info).splitlines()[-1]
            redact = getattr(sys.modules.get("main"), "redact", None)
            text = redact.clean(text) if redact else KEY_IN_URL.sub("[redacted]", text)  # never keep a secret
            RING.append({"at": record.created, "level": record.levelname, "logger": record.name, "message": text[:2000]})
        except Exception:  # noqa: BLE001
            self.handleError(record)


def install_ring():
    """Called by main.py once logging is configured (adding a handler earlier would cancel basicConfig)."""
    # uvicorn.error does not propagate to the root logger, and it carries the tracebacks of failed requests
    detached = not logging.getLogger("uvicorn").propagate  # set by uvicorn's own logging config
    for logger in (logging.getLogger(), *([logging.getLogger("uvicorn.error")] if detached else [])):
        if not any(isinstance(h, RingHandler) for h in logger.handlers):
            logger.addHandler(RingHandler(logging.DEBUG))

LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}


@router.get("/api/admin/system/logs")
async def logs(level: str = "INFO", q: str = "", limit: int = 300):
    floor = LEVELS.get(level.upper(), 20)
    q = q.strip().lower()[:80]
    rows = [r for r in RING if LEVELS.get(r["level"], 0) >= floor and (not q or q in r["message"].lower())]
    return {"items": rows[-max(1, min(limit, 2000)):][::-1], "level": conf.get("general.log_level")}


@router.get("/api/admin/system/logs.txt")
async def logs_text():
    lines = [f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(r['at']))} {r['level']} {r['message']}" for r in RING]
    return PlainTextResponse("\n".join(lines) + "\n", headers={"Content-Disposition": 'attachment; filename="lire.log"'})


@router.get("/api/admin/system/events")
async def events():
    """Recent warnings and errors."""
    return {"items": [r for r in RING if LEVELS.get(r["level"], 0) >= 30][::-1][:200]}


# ---------- Status ----------

_probes: dict = {"at": 0.0, "data": None}


async def probe(name: str) -> dict:
    """Reachability of one service: ok, key_refused or down (with the error class)."""
    svc = core().svc
    try:
        if name == "prowlarr":
            r = await svc.http.get(f"{svc.PROWLARR_URL}/api/v1/health", headers={"X-Api-Key": svc.PROWLARR_KEY},
                                   timeout=8)
            if r.status_code == 401:
                return {"state": "key_refused"}
            r.raise_for_status()
            found = r.json()
            if not isinstance(found, list):
                raise upstream.BadAnswer("no list of issues")
            issues = [{"type": i.get("type"), "message": i.get("message")} for i in found if isinstance(i, dict)]
            return {"state": "ok", "issues": issues[:10]}
        if name == "downloads":
            return await probe_clients(svc.qbit.enabled())
        if name in ("kavita", "komga"):
            import readers
            rd = readers.get(name)
            return await rd.probe() if rd.configured else {"state": "off"}
        if name == "audiobookshelf":
            import abs as audiobookshelf
            found = await audiobookshelf.client.probe()
            if found["state"] == "ok":  # how its single sign-on finds the accounts Lire made (by email)
                found["match"] = (await audiobookshelf.client.auth_settings()).get("authOpenIDMatchExistingBy")
            return found
    except (httpx.HTTPError, ValueError) as exc:
        return {"state": "down", "error": upstream.brief(exc)}
    return {"state": "down"}


def library_problems(service: str, libraries) -> list:
    """[(code, params)]: the libraries of a reader or of Audiobookshelf ({name: folders} from its probe) in which Lire
    cannot find its files."""
    if libraries is None:
        return []
    if service == "audiobookshelf":
        import abs as audiobookshelf
        return audiobookshelf.library_problems(libraries)
    import readers
    return readers.library_problems(readers.get(service), libraries)


async def probe_clients(clients) -> dict:
    """Every enabled download client: ok when all answer; otherwise down, naming those that do not."""
    if not clients:
        return {"state": "down", "error": "no client"}
    found = await asyncio.gather(*(c.version() for c in clients), return_exceptions=True)
    down = [f"{c.cfg.name}: {upstream.brief(v)}" for c, v in zip(clients, found) if isinstance(v, Exception)]
    if down:
        return {"state": "down", "error": ", ".join(down)}
    return {"state": "ok", "version": ", ".join(f"{c.cfg.name} {v}" for c, v in zip(clients, found))[:120]}


async def services(fresh=False):
    if fresh or not _probes["data"] or time.time() - _probes["at"] > 30:
        import readers
        import abs as audiobookshelf
        names = ("prowlarr", "downloads", *(readers.names() or ["kavita"]),
                 *(["audiobookshelf"] if audiobookshelf.client.configured else []))
        results = await asyncio.gather(*(probe(n) for n in names))
        _probes.update(at=time.time(), data=dict(zip(names, results)))
    return _probes["data"]


def disks():
    """Free space of the library shelves and of the state folder, one entry per file system."""
    m = core()
    seen, out = set(), []
    for label, path in [*((f"{sh['kind']}:{sh['lang']}", sh["local"]) for sh in m.shelves()), ("state", m.STATE_DIR)]:
        try:
            dev = os.stat(path).st_dev
        except OSError:
            continue
        if dev in seen:
            continue
        seen.add(dev)
        usage = shutil.disk_usage(path)
        out.append({"label": label, "path": str(path), "total": usage.total, "free": usage.free,
                    "level": disk_level(usage.free, usage.total)})
    return out


@router.get("/api/admin/system/status")
async def status(fresh: bool = False):
    m = core()
    db_file = m.STATE_DIR / "lire.db"
    return {"version": VERSION, "started": STARTED, "uptime": time.time() - STARTED,
            "python": platform.python_version(), "platform": platform.platform(terse=True),
            "db_size": sum(p.stat().st_size for p in m.STATE_DIR.glob("lire.db*") if p.is_file()) if db_file.exists() else 0,
            "state_dir": str(m.STATE_DIR), "disks": disks(), "services": await services(fresh),
            "backups": len(backup_files())}


# ---------- Health ----------

DISK_WARN, DISK_ERROR = 5e9, 1e9


def disk_level(free, total):
    """None while there is room. A small volume, such as a state folder of 1 GB, is judged on its share left."""
    if free >= max(min(DISK_WARN, 0.2 * total), 0.05 * total):
        return None
    return "error" if free < min(DISK_ERROR, 0.05 * total) else "warning"


@router.get("/api/admin/system/health")
async def health(fresh: bool = False):
    """Problems with an explanation code and a fix code, both translated by the page."""
    m, out = core(), []
    for name, s in (await services(fresh)).items():
        if s["state"] == "down":
            out.append({"level": "error", "code": "service_down", "params": {"service": name, "err": s.get("error", "")}})
        elif s["state"] == "key_refused":
            out.append({"level": "error", "code": "key_refused", "params": {"service": name}})
        if s.get("admin") is False:
            out.append({"level": "error", "code": "not_admin", "params": {"service": name}})
        for code, params in library_problems(name, s.get("libraries")):
            out.append({"level": "error", "code": code, "params": {"service": name, **params}})
        if name == "audiobookshelf" and s["state"] == "ok" and m.OIDC_ISSUER and s.get("match") != "email":
            out.append({"level": "warning", "code": "abs_match", "params": {"service": name}})
        for issue in s.get("issues", []):
            out.append({"level": "warning" if issue["type"] != "error" else "error", "code": "prowlarr_issue",
                        "params": {"message": issue["message"]}})
    for name, people in m.unlinked_members().items():
        out.append({"level": "warning", "code": "member_unlinked", "params": {"service": name, "names": ", ".join(people)}})
    for name, problem in m.loop_problems().items():
        out.append({"level": "error", "code": f"loop_{problem}", "params": {"task": name}})
    for d in disks():
        if d["level"]:
            out.append({"level": d["level"], "code": "disk_low",
                        "params": {"path": d["path"], "free": d["free"]}})
    lost = await monitor.lost_shelves()
    for (kind, lang), x in lost.items():
        out.append({"level": "error", "code": "reader_empty" if x["reader"] else "shelf_lost",
                    "params": {"kind": kind, "lang": lang, **x}})
    for kind in kinds.homes():  # books and magazines are optional: their folder is a setup hint, not an error
        sh = m.shelf(kind)
        told = (kind, sh["lang"]) in lost and not lost[kind, sh["lang"]]["reader"]
        if kinds.get(kind).required and not told and not disk.is_dir(sh["local"]):
            out.append({"level": "error", "code": "library_missing", "params": {"path": str(sh["local"])}})
    every = conf.get("general.backup_every_hours")
    newest = max((p.stat().st_mtime for p in backup_files()), default=0)
    if every and time.time() - max(newest, STARTED) > 2 * every * 3600:
        out.append({"level": "warning", "code": "backup_old", "params": {"hours": round(every)}})
    for address, at in list(m.untrusted_proxies.items()):
        if time.time() - at < PROXY_SEEN:
            out.append({"level": "warning", "code": "proxy_untrusted", "params": {"address": address}})
    for c in m.svc.qbit.enabled():
        if c.cfg.id in m.svc.qbit.untidy:
            out.append({"level": "warning", "code": "tags_left", "params": {
                "client": c.cfg.name, "err": m.svc.qbit.untidy[c.cfg.id][1]}})
    unfiled = await importer.unfiled()
    return {"items": out + (unfiled or []), "unsure": ["not_filed"] if unfiled is None else []}


@router.post("/api/admin/system/shelves/{kind}/{lang}/empty")
async def shelf_is_empty(kind: str, lang: str, request: Request):
    """An admin confirms that a shelf Lire holds for lost (health above) really is empty: its files count as gone."""
    shelf = (await monitor.lost_shelves()).get((kind, lang))
    if not shelf or not shelf["accept"]:
        raise HTTPException(409, tr("shelf_not_lost"))
    await monitor.accept_empty(kind, lang)
    log.info("shelf %s:%s confirmed empty by %s", kind, lang, request.state.user["username"])
    return {"ok": True}


# ---------- Tasks ----------

@router.get("/api/admin/system/tasks")
async def tasks():
    m, now = core(), time.time()
    out = []
    for name, (_, every, _, _) in m.LOOP_PLAN.items():
        s = m.LOOPS.get(name, {})
        task = s.get("task")
        out.append({"name": name, "every": every, "last": s.get("finished"), "duration": s.get("duration"),
                    "next": s.get("next"), "running": bool(s.get("running")), "error": s.get("error"),
                    "alive": bool(task and not task.done()), "problem": m.loop_problems().get(name) if task else None,
                    "now": now})
    return {"items": out}


@router.post("/api/admin/system/tasks/{name}/run")
async def run_task(name: str, request: Request):
    m = core()
    s = m.LOOPS.get(name)
    if name not in m.LOOP_PLAN or not s or "wake" not in s:
        raise HTTPException(404, tr("no_such_task"))
    if s.get("running"):
        raise HTTPException(409, tr("task_running"))
    s["forced"] = True
    s["wake"].set()
    log.info("task %s started by hand by %s", name, request.state.user["username"])
    return {"ok": True}


# ---------- Backups ----------

def backup_dir():
    path = core().STATE_DIR / "backups"
    path.mkdir(mode=0o700, exist_ok=True)
    return path


def backup_files():
    return sorted((p for p in backup_dir().glob("lire-*.db") if BACKUP_RE.match(p.name)),
                  key=lambda p: p.stat().st_mtime, reverse=True)


def make_backup(label: str = "") -> str:
    """Consistent copy of the live database (SQLite online backup), owner-only, then old ones pruned."""
    m = core()
    name = f"lire-{time.strftime('%Y%m%d-%H%M%S')}{'-' + label if label else ''}.db"
    target = backup_dir() / name
    target.touch(mode=0o600)
    os.chmod(target, 0o600)
    src, dst = sqlite3.connect(m.STATE_DIR / "lire.db"), sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    keep = conf.get("general.backup_keep")
    for old in [p for p in backup_files() if not p.name.endswith("-prerestore.db")][keep:]:
        old.unlink(missing_ok=True)
    log.info("database backup %s written", name)
    return name


async def backup_pass():
    """Background task: a backup when the last one is older than the interval (or when run by hand)."""
    m = core()
    state = m.LOOPS.get("backup", {})
    every = conf.get("general.backup_every_hours")
    newest = max((p.stat().st_mtime for p in backup_files()), default=0)
    if state.get("forced") or (every and time.time() - newest >= every * 3600):
        await asyncio.to_thread(make_backup, "" if state.get("forced") else "auto")


@router.get("/api/admin/system/backups")
async def list_backups():
    return {"items": [{"name": p.name, "size": p.stat().st_size, "at": p.stat().st_mtime} for p in backup_files()],
            "every_hours": conf.get("general.backup_every_hours"), "keep": conf.get("general.backup_keep")}


@router.post("/api/admin/system/backups")
async def create_backup():
    return {"name": await asyncio.to_thread(make_backup)}


def backup_path(name: str):
    path = backup_dir() / name
    if not BACKUP_RE.match(name) or not path.is_file():
        raise HTTPException(404, tr("no_such_backup"))
    return path


@router.get("/api/admin/system/backups/{name}")
async def download_backup(name: str):
    return FileResponse(backup_path(name), media_type="application/vnd.sqlite3", filename=name)


@router.delete("/api/admin/system/backups/{name}")
async def delete_backup(name: str):
    backup_path(name).unlink()
    return {"ok": True}


def restore(path):
    """Copy a backup over the live database, after checking it and saving the current one aside."""
    m = core()
    check = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        ok = check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        ok = ok and check.execute("SELECT 1 FROM sqlite_master WHERE name = 'users'").fetchone() is not None
    except sqlite3.DatabaseError:
        ok = False
    finally:
        check.close()
    if not ok:
        raise HTTPException(400, tr("bad_backup"))
    safety = make_backup("prerestore")
    src, dst = sqlite3.connect(f"file:{path}?mode=ro", uri=True), sqlite3.connect(m.STATE_DIR / "lire.db")
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    database.reset()  # the restored file may come from an older version: migrate it on next use
    conf.apply()
    return safety


@router.post("/api/admin/system/backups/{name}/restore")
async def restore_backup(name: str, request: Request):
    safety = await asyncio.to_thread(restore, backup_path(name))
    log.warning("database restored from %s by %s (previous state saved as %s)", name,
                request.state.user["username"], safety)
    return {"ok": True, "saved_as": safety}


# ---------- API key ----------

# Endpoints an API key may call: (method, path template, description for the OpenAPI document).
API_ROUTES = [
    ("GET", "/api/search", "Search manga series on AniList by title (q, two letters at least)."),
    ("GET", "/api/series/{anilist_id}", "One manga series: releases found, download plan, shelf of volumes."),
    ("GET", "/api/series/{anilist_id}/related", "Series linked to a manga series, and series its readers recommend, with what Lire has of each."),
    ("GET", "/api/comics", "One comics series by name (q): releases found and download plan."),
    ("GET", "/api/library", "Series in the reader's libraries (Kavita or Komga) of one kind (kind=manga or comics)."),
    ("GET", "/api/library/positions", "Volume and page the reader is at in some series of the library (ids, 60 at most)."),
    ("GET", "/api/downloads", "Downloads grouped by series, with progress and status."),
    ("GET", "/api/servarr/series", "Monitored series, with owned, missing and total volume counts."),
    ("GET", "/api/servarr/series/{sid}", "One monitored series and its volumes."),
    ("GET", "/api/servarr/wanted", "Missing volumes of monitored series, and volumes below the quality cutoff."),
    ("GET", "/api/calendar", "Volumes announced between two dates."),
    ("GET", "/api/releases", "Interactive search: every release for a series (kind, ref, q, lang, volume) "
                             "with parsed volumes and the reasons it would be skipped."),
    ("POST", "/api/releases/grab", "Grab releases from an interactive search (override to take skipped ones)."),
    ("GET", "/api/admin/queue", "Download queue: Lire's torrents with progress, speed, ETA and sources."),
    ("GET", "/api/admin/history", "Event history (grabbed, imported, failed, blocklisted...), filtered and paged."),
    ("GET", "/api/admin/blocklist", "Releases set aside, with when they come back."),
    ("GET", "/api/admin/system/status", "Version, uptime, database size, disk space, service reachability."),
    ("GET", "/api/admin/system/health", "Current problems, each with an explanation code."),
    ("GET", "/api/admin/system/tasks", "Background tasks: last run, duration, next run."),
    ("POST", "/api/admin/system/tasks/{name}/run", "Run a background task now."),
    ("GET", "/api/docs/openapi.json", "This document."),
]
API_PATTERNS = [(meth, re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$")) for meth, path, _ in API_ROUTES]
KEY_HASH = "general.api_key_hash"


def key_digest(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def key_user(request: Request):
    """(user, denial) for a request carrying X-Api-Key: the first admin's identity on allowed routes only."""
    m = core()
    ip = m.client_ip(request)
    if m.throttled(m.attempts, ip, 8, 600):
        return None, JSONResponse({"detail": tr("too_many_tries")}, status_code=429)
    stored = conf.get_raw(KEY_HASH)
    given = request.headers.get("x-api-key", "")
    if not stored or not hmac.compare_digest(stored, key_digest(given)):
        m.attempts.setdefault(ip, []).append(time.time())
        log.warning("refused API key from %s", ip)
        return None, JSONResponse({"detail": "auth"}, status_code=401)
    path = request.url.path
    if not any(meth == request.method and rx.match(path) for meth, rx in API_PATTERNS):
        return None, JSONResponse({"detail": tr("api_key_route")}, status_code=403)
    with m.db() as con:
        row = con.execute("SELECT id FROM users WHERE role = 'admin' ORDER BY id LIMIT 1").fetchone()
    user = m.get_user_by_id(row[0]) if row else None
    return ({**user, "api": True}, None) if user else (None, JSONResponse({"detail": "auth"}, status_code=401))


@router.get("/api/admin/apikey")
async def api_key_state():
    return {"set": bool(conf.get_raw(KEY_HASH)), "hint": conf.get_raw("general.api_key_hint"),
            "created_at": conf.get_raw("general.api_key_at"), "header": "X-Api-Key",
            "routes": [{"method": meth, "path": path, "summary": text} for meth, path, text in API_ROUTES]}


@router.post("/api/admin/apikey")
async def new_api_key(request: Request):
    """A new key, shown this once (only its hash is kept). The previous key stops working."""
    if request.state.user.get("api"):
        raise HTTPException(403, tr("api_key_route"))
    key = secrets.token_hex(24)
    conf.put_raw(KEY_HASH, key_digest(key))
    conf.put_raw("general.api_key_hint", key[-4:])
    conf.put_raw("general.api_key_at", time.time())
    log.info("API key regenerated by %s", request.state.user["username"])
    return {"key": key, "hint": key[-4:]}


@router.delete("/api/admin/apikey")
async def revoke_api_key(request: Request):
    for key in (KEY_HASH, "general.api_key_hint", "general.api_key_at"):
        conf.put_raw(key, None)
    log.info("API key revoked by %s", request.state.user["username"])
    return {"ok": True}


@router.get("/api/docs/openapi.json")
async def openapi():
    """OpenAPI document of the endpoints an API key may call."""
    m = core()
    schema = m.app.openapi()
    allowed = {(meth.lower(), path): text for meth, path, text in API_ROUTES}
    paths = {}
    for path, ops in schema.get("paths", {}).items():
        kept = {meth: {**op, "tags": ["Lire API"], "description": allowed[(meth, path)],
                       "security": [{"ApiKey": []}]}
                for meth, op in ops.items() if (meth, path) in allowed}
        if kept:
            paths[path] = kept
    return {"openapi": schema.get("openapi", "3.1.0"),
            "info": {"title": "Lire API", "version": VERSION,
                     "description": "Send the key from Settings > General in the X-Api-Key header."},
            "paths": paths, "components": {**schema.get("components", {}),
                                           "securitySchemes": {"ApiKey": {"type": "apiKey", "in": "header",
                                                                          "name": "X-Api-Key"}}}}
