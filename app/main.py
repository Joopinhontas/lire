import asyncio
import base64
import hashlib
import hmac
import io
import ipaddress
import logging
import os
import re
import secrets
import shutil
import time
import unicodedata
from collections import Counter
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path, PurePosixPath
from stat import S_ISREG
from urllib.parse import quote, urlencode

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from PIL import Image
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import abs as audiobookshelf
import activity
import anilist
import anilist_progress
import art
import book_packs
import book_tidy
import books
import connect
import db as database
import dlclients
import events
import features
import i18n
import importer
import jackets
import kinds
import komga
import list_import
import live
import magazines
import newsstand
import manual_import
import monitor
import notify
import paper
import readers
import related
import services as svc
import tidy
import updates
import uploads
import wrapped
import settings as conf
import system
import upstream
from i18n import tr
from parse import DEFAULT_LANG, KNOWN_HASHES, LANGS, alias_tokens, analyse, fmt_volumes, release_id, tokens
from plan import build_plan, default_variant, variants_summary

log = logging.getLogger("lire")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
for noisy in ("httpx", "httpcore"):  # they log every request URL at INFO, query string included
    logging.getLogger(noisy).setLevel(logging.WARNING)


class RedactSecrets(logging.Filter):
    """Last line of defence: upstream errors quote the URL they failed on, and some carry a key."""

    def __init__(self, values=()):
        super().__init__()
        literals = "|".join(re.escape(v) for v in values if v and len(v) >= 8)
        jwt = r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]+"  # the code of an AniList account
        self.pattern = re.compile(rf"(?i)(?<=apikey=)[^&\s'\"]+|{jwt}" + (f"|{literals}" if literals else ""))

    def clean(self, text: str) -> str:
        return self.pattern.sub("[redacted]", text)

    def filter(self, record):
        record.msg, record.args = self.clean(record.getMessage()), None
        if record.exc_info and not record.exc_text:
            record.exc_text = self.clean(logging.Formatter().formatException(record.exc_info))
        return True


svc.qbit.loader = dlclients.apply  # the download clients saved in Settings, read on first use
redact = RedactSecrets([svc.KAVITA_KEY, svc.PROWLARR_KEY, svc.QBIT_PASS, os.environ.get("OIDC_CLIENT_SECRET", ""),
                        os.environ.get("POCKET_ID_API_KEY", ""), komga.KOMGA_KEY, komga.KOMGA_PASSWORD])
for handler in logging.getLogger().handlers:
    handler.addFilter(redact)
system.install_ring()  # Events and Logs pages (secrets cleaned there too)

BOOTSTRAP_USER = os.environ.get("LIRE_ADMIN", "admin")
BOOTSTRAP_PASSWORD = os.environ["LIRE_PASSWORD"]
SECRET = os.environ["SESSION_SECRET"].encode()
STATE_DIR = Path(os.environ.get("STATE_DIR", "/state"))
LIBRARY_DIR = Path(os.environ.get("LIBRARY_MANGA_DIR", "/library/manga"))
COMICS_DIR = Path(os.environ.get("LIBRARY_COMICS_DIR", "/library/comics"))
BOOKS_DIR = Path(os.environ.get("LIBRARY_BOOKS_DIR", "/library/books"))  # ebooks and audiobooks (2.6.0)
MAGAZINES_DIR = Path(os.environ.get("LIBRARY_MAGAZINES_DIR", "/library/magazines"))
STATIC = Path(__file__).parent / "static"
SESSION_DAYS = 60
CACHE_TTL = 900
UNNAMED_TTL = 60  # an entry made without its French title is soon read again
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,30}$")

cache: dict[int, dict] = {}
attempts: dict[str, list[float]] = {}
user_failures: dict[str, list[float]] = {}
api_hits: dict[str, list[float]] = {}
COVER_DIR = STATE_DIR / "covers"
RATE_LIMITS = [(re.compile(path), limit, 60) for path, limit in (  # what asks the indexers and catalogues
    (r"/api/series/(?!\d+/related$)", 30), (r"/api/series/\d+/related$", 60), (r"/api/search", 90), (r"/api/releases", 30),
    (r"/api/servarr/series/\d+/(search|refresh)$", 40))]


def db():
    """A connection to Lire's database, brought up to date on first use (db.py owns the schema)."""
    return database.connect(STATE_DIR)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
        computed = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(computed.hex(), digest)
    except ValueError:
        return False


def new_password() -> str:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(4))


def bootstrap_admin():
    try:  # databases created before the file was made private
        os.chmod(STATE_DIR / "lire.db", 0o600)
    except OSError:
        pass
    with db() as con:
        if con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES (?,?,?,?)",
                        (BOOTSTRAP_USER, hash_password(BOOTSTRAP_PASSWORD), "admin", time.time()))
            log.info("admin account %s created", BOOTSTRAP_USER)


def get_user_by_id(uid: int):
    """The account, with its key in each reader and the reader it reads in (`reader`, `reader_key`)."""
    with db() as con:
        row = con.execute("SELECT id, username, role, session_version, kavita_key, oidc_sub, komga_key, reader, "
                          "sso_email, komga_twin, abs_id FROM users WHERE id = ?", (uid,)).fetchone()
    if not row:
        return None
    admin = row[2] == "admin"
    kavita_key = row[4] or (svc.KAVITA_KEY if admin else None)
    komga_key = row[6] or (komga.ADMIN if admin and komga.komga.configured else None)
    reader = readers.resolve(row[7])
    return {"id": row[0], "username": row[1], "role": row[2], "version": row[3], "kavita_key": kavita_key,
            "komga_key": komga_key, "sso": bool(row[5]), "reader": reader, "reader_choice": row[7],
            "reader_key": komga_key if reader == "komga" else kavita_key, "sso_email": row[8], "komga_twin": row[9],
            "abs_id": row[10]}


def reader_down(rd, exc=None):
    """What a page answers when a call to a reader failed: the reader is down (kavita_down, komga_down) when it gives no
    answer or an error of its own, else it refused, and why."""
    if isinstance(exc, httpx.HTTPStatusError) and exc.response.is_client_error and exc.response.status_code != 429:
        return ReaderRefused(rd, exc)
    return ServiceDown(f"{rd.name}_down", exc)


async def forget_refused_key(user, rd, exc) -> bool:
    """A reader does not take this person's key any more: Lire drops it, so the pages say the account is not linked and
    the next sign-in links it again (link_readers). Not while the reader refuses Lire's own key too: it is the reader,
    or what stands in front of it, that refuses everyone."""
    column = KEY_COLUMNS[rd.name]
    if not user or user["role"] == "admin" or not isinstance(exc, svc.KeyRefused) or exc.key != user[column]:
        return False
    try:
        if (await rd.probe())["state"] != "ok":
            return False
    except (httpx.HTTPError, ValueError):
        return False
    with db() as con:
        con.execute(f"UPDATE users SET {column} = NULL WHERE id = ? AND {column} = ?", (user["id"], exc.key))
    conf.put_raw(UNLINKED, [*(x for x in conf.get_raw(UNLINKED, []) if x != [user["id"], rd.name]), [user["id"], rd.name]])
    log.warning("%s refuses the key of %s: it is linked again at the next sign-in", rd.name, user["username"])
    return True


UNLINKED = "readers.unlinked"  # [user id, reader] of the accounts whose key was refused


def unlinked_members() -> dict:
    """{reader name: [usernames]} of the people whose key was refused and who are not linked again yet."""
    out = {}
    for uid, name in conf.get_raw(UNLINKED, []):
        user = get_user_by_id(uid)
        if user and not user[KEY_COLUMNS[name]]:
            out.setdefault(name, []).append(user["username"])
    return out


def sign(payload: str) -> str:
    return hmac.new(SECRET, payload.encode(), hashlib.sha256).hexdigest()


def make_session(uid: int, version: int) -> str:
    payload = f"{uid}.{version}.{int(time.time()) + SESSION_DAYS * 86400}"
    return f"{payload}.{sign(payload)}"


def session_user(token: str | None):
    if not token or token.count(".") != 3:
        return None
    uid, version, exp, sig = token.split(".")
    if not (uid.isdigit() and version.isdigit() and exp.isdigit()) or int(exp) < time.time():
        return None
    if not hmac.compare_digest(sig, sign(f"{uid}.{version}.{exp}")):
        return None
    user = get_user_by_id(int(uid))
    return user if user and user["version"] == int(version) else None


COOKIE_SECURE = "__Host-lire"
COOKIE_PLAIN = "lire_session"
DUMMY_HASH = hash_password(secrets.token_hex(16))
TRUSTED_PROXIES = [ipaddress.ip_network(n.strip()) for n in
                   os.environ.get("TRUSTED_PROXIES", "127.0.0.0/8,172.16.0.0/12").split(",") if n.strip()]


def session_cookie(request: Request):
    return request.cookies.get(COOKIE_SECURE) or request.cookies.get(COOKIE_PLAIN)


def from_trusted_proxy(request: Request) -> bool:
    try:
        peer = ipaddress.ip_address(request.client.host if request.client else "")
    except ValueError:
        return False
    return any(peer in net for net in TRUSTED_PROXIES)


untrusted_proxies: dict[str, float] = {}  # address -> when it last sent forwarding headers that are ignored


def note_proxy(request: Request):
    """Remember a private address that forwards requests without being in TRUSTED_PROXIES: every reader then shares its
    address, and eight wrong passwords lock them all out (System > Health says so)."""
    peer = request.client.host if request.client else ""
    if ("x-real-ip" in request.headers or "x-forwarded-for" in request.headers) and not from_trusted_proxy(request):
        try:
            private = not ipaddress.ip_address(peer).is_global  # anyone on the Internet can send these headers
        except ValueError:
            return
        if private and (peer in untrusted_proxies or len(untrusted_proxies) < 20):
            untrusted_proxies[peer] = time.time()


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else ""
    forwarded = request.headers.get("x-real-ip") if from_trusted_proxy(request) else None
    return forwarded or peer or "?"


def is_https(request: Request) -> bool:
    """HTTPS as the browser sees it: X-Forwarded-Proto only counts when a trusted proxy sent it."""
    forwarded = request.headers.get("x-forwarded-proto") if from_trusted_proxy(request) else None
    return (forwarded or request.url.scheme) == "https"


def throttled(bucket: dict, key: str, limit: int, window: float) -> bool:
    now = time.time()
    hits = [t for t in bucket.get(key, []) if now - t < window]
    bucket[key] = hits
    return len(hits) >= limit


KINDS = {  # the shelf folders and library names of each kind of kinds.py (what else differs lives there)
    "manga": {"save": svc.MANGA_SAVE_ROOT, "kavita": svc.KAVITA_MANGA_ROOT, "local": LIBRARY_DIR,
              "category": kinds.KINDS["manga"].category, "library": svc.KAVITA_LIBRARY,
              "komga": svc.KAVITA_MANGA_ROOT, "komga_library": svc.KAVITA_LIBRARY},
    "comics": {"save": svc.COMICS_SAVE_ROOT, "kavita": svc.KAVITA_COMICS_ROOT, "local": COMICS_DIR,
               "category": kinds.KINDS["comics"].category, "library": svc.KAVITA_COMICS_LIBRARY,
               "komga": svc.KAVITA_COMICS_ROOT, "komga_library": svc.KAVITA_COMICS_LIBRARY},
    "book": {"save": "/data/books", "kavita": "/books", "local": BOOKS_DIR, "category": kinds.KINDS["book"].category,
             "library": "Books", "komga": "/books", "komga_library": "Books"},
    "audiobook": {"save": "/data/books", "kavita": "/books", "local": BOOKS_DIR,  # the books folder, next to ebooks
                  "category": kinds.KINDS["audiobook"].category, "library": "Books", "komga": "/books",
                  "komga_library": "Books"},
    "magazine": {"save": "/data/magazines", "kavita": "/magazines", "local": MAGAZINES_DIR,
                 "category": kinds.KINDS["magazine"].category, "library": "Magazines", "komga": "/magazines",
                 "komga_library": "Magazines"},
}  # the komga keys follow the Kavita ones unless Settings give Komga its own folders and names (settings.apply)


def category_kinds():
    """Download-client category -> kind, for the enabled kinds only: a category of a kind still being built (or
    another application's 'books') is not Lire's."""
    return {KINDS[name]["category"]: name for name in kinds.enabled()}


CATEGORY_KIND = category_kinds()
LANG_LABEL = {"ja": "JP"}


def pick_lang(lang):
    return lang if lang in LANGS else DEFAULT_LANG


def shelf(kind, lang=DEFAULT_LANG):
    """Where one kind of book in one language lives. Other languages get sibling '<root>-lang/<code>' folders and
    their own library in each reader, since Kavita merges same-named series inside a library ('kavita'/'library'
    are the folder and library name in Kavita, 'komga'/'komga_library' in Komga)."""
    base = KINDS.get(kind, KINDS[kinds.DEFAULT])
    home = kinds.get(kind).home
    if home != kind:  # audiobooks: always the books folder on disk, whatever changed it
        base = {**base, "local": KINDS[home]["local"]}
    if lang == DEFAULT_LANG:
        return {**base, "kind": kind, "lang": lang}
    label = LANG_LABEL.get(lang, lang.upper())
    return {"kind": kind, "lang": lang, "category": base["category"],
            "save": f"{base['save'].rstrip('/')}-lang/{lang}", "kavita": f"{base['kavita'].rstrip('/')}-lang/{lang}",
            "local": Path(f"{base['local']}-lang") / lang, "library": f"{base['library']} {label}",
            "komga": f"{base['komga'].rstrip('/')}-lang/{lang}", "komga_library": f"{base['komga_library']} {label}"}


def shelves():
    """Every language shelf of the enabled kinds that own their folders (audiobooks live in the books shelves)."""
    return [shelf(kind, lang) for kind in kinds.homes() for lang in LANGS]


def mounted(kind) -> bool:
    """True when the default-language folder of a kind is there (mounted into Lire's container)."""
    return Path(KINDS[kinds.get(kind).home]["local"]).is_dir()


def placeable(sh) -> bool:
    """True when Lire itself may put files on a shelf: its folder is mounted (the '-lang' one for another language), or
    that one can be made in the mount that holds the default-language folder too, not in Lire's own container."""
    home = Path(KINDS[kinds.get(sh["kind"]).home]["local"])
    if sh["lang"] == DEFAULT_LANG:
        return home.is_dir()
    return sh["local"].parent.is_dir() or (home.is_dir() and not os.path.ismount(home))


def torrent_lang(t):
    tags = {x.strip() for x in (t.get("tags") or "").split(",")}
    tagged = next((x[len("lire-lang-"):] for x in tags if x.startswith("lire-lang-")), None)
    if tagged:
        return pick_lang(tagged)
    save = (t.get("save_path") or "").rstrip("/")
    return next((lang for lang in LANGS if f"-lang/{lang}/" in save + "/"), DEFAULT_LANG)


def torrent_shelf(t):
    return shelf(CATEGORY_KIND.get(t.get("category"), kinds.DEFAULT), torrent_lang(t))


async def ensure_library(sh, refused=None):
    """The library of a language shelf in every reader, created on first use. Returns the index reader's (None when
    it cannot see the folder); another reader failing only logs, it never blocks a download. When the index reader
    refuses to create it, its reason is added to the refused list.

    A library is created from scratch as soon as its folder is mounted; the other languages of manga and comics copy
    the default-language one (kinds.TEMPLATE). None is made for manga or comics when a library of another name already
    shows the default-language folder: it is the reader's own, its name belongs in Settings. A kind without a Kavita or Komga library
    (audiobooks) has none here."""
    k = kinds.get(sh["kind"])
    if k.library == kinds.NO_LIBRARY:
        return None
    result = None
    for rd in readers.configured() or [readers.index()]:
        primary = rd is readers.index()
        if primary:  # its id kept from before would hide a reader that is down now
            rd.libraries.pop(rd.lib_name(sh), None)
        try:
            lib = await rd.library(rd.lib_name(sh))
        except httpx.HTTPError as exc:
            if primary:
                raise
            log.warning("%s library %s: %s", rd.name, rd.lib_name(sh), exc)
            continue
        copy = k.library == kinds.TEMPLATE and sh["lang"] != DEFAULT_LANG
        if not lib and k.library == kinds.TEMPLATE and (theirs := readers.named_otherwise(rd, sh)):
            log.warning("%s has no library %s: %s shows the folder %s", rd.name, rd.lib_name(theirs[0]),
                        ", ".join(theirs[1]), rd.root(theirs[0]))
            lib = None
        elif not lib and (copy or mounted(sh["kind"])):
            try:
                if placeable(sh) or not any(c.cfg.completed for c in svc.qbit.enabled()):  # else taken for a mount
                    sh["local"].mkdir(parents=True, exist_ok=True)
                template = rd.lib_name(shelf(sh["kind"]))
                if copy and await rd.library(template):
                    lib = await rd.create_library(rd.lib_name(sh), template, rd.root(sh))
                else:
                    lib = await rd.new_library(rd.lib_name(sh), rd.root(sh), k.library if k.library != kinds.TEMPLATE
                                               else sh["kind"])
                log.info("%s library %s created on %s", rd.name, rd.lib_name(sh), rd.root(sh))
            except (OSError, httpx.HTTPError) as exc:
                reason = svc.refusal(exc) if isinstance(exc, httpx.HTTPStatusError) else str(exc)
                log.warning("%s library %s not created: %s", rd.name, rd.lib_name(sh), reason)
                if primary and refused is not None and isinstance(exc, httpx.HTTPStatusError):
                    refused.append(reason)
                lib = None
        if primary:
            result = lib
    return result


def series_folder(t):
    """The series folder a download saves into: its first folder under the shelf ('<Author>/<Title>', two of
    them, for books)."""
    sh = torrent_shelf(t)
    save = (t.get("save_path") or "").rstrip("/")
    root = sh["save"].rstrip("/")
    if save.startswith(root + "/"):
        parts = save[len(root) + 1:].split("/")
        depth = kinds.get(sh["kind"]).depth
        if depth == 2 and len(parts) > 2 and re.match(r"^\d{1,3} - ", parts[2]):  # '<Author>/<Series>/<NN> - <Title>'
            depth = 3
        return "/".join(parts[:depth])
    return (t.get("content_path") or t.get("name") or "").rstrip("/").split("/")[-1]


async def watchdog_pass():
    await svc.qbit.settle(tidy.to_local)  # finished usenet jobs into their series folder (no seeding to keep)
    torrents = [t for t in await svc.qbit.torrents()
                if t.get("category") in CATEGORY_KIND and t.get("state") != dlclients.OFFLINE]
    adopt_grabs(torrents)
    await skip_twin_documents(torrents)
    await watchdog(torrents)


# name: (one pass, seconds between passes, seconds without a heartbeat before /healthz reports it, first delay)
LOOP_PLAN = {"scanner": (importer.scanner_pass, 45, 900, 0), "watchdog": (watchdog_pass, 60, 1800, 30),
             "tidy": (tidy.tidy_pass, 120, 3600 * 8, 90), "anilist": (anilist.sync_pass, 600, 3600, 60),
             "backup": (system.backup_pass, 3600, 7200, 120), **monitor.LOOP_PLAN, **connect.LOOP_PLAN,
             **books.LOOP_PLAN, **magazines.LOOP_PLAN, **newsstand.LOOP_PLAN, **list_import.LOOP_PLAN,
             **updates.LOOP_PLAN}
LOOPS: dict[str, dict] = {}


async def nap(state, seconds):
    """Sleep between passes; System > Tasks "run now" sets the loop's wake event to cut it short."""
    wake = state.get("wake")
    if wake is None:
        return await asyncio.sleep(seconds)
    try:
        await asyncio.wait_for(wake.wait(), seconds)
    except asyncio.TimeoutError:
        pass
    wake.clear()


async def run_forever(name, step, every, delay=0):
    """Run `step` every `every` seconds for ever. A failed pass is logged and backed off, never fatal. A step may
    return a shorter wait before its next pass (the importer, while downloads are on the way)."""
    state = LOOPS.setdefault(name, {})
    failures = 0
    state["next"] = time.time() + delay
    await nap(state, delay)
    while True:
        state.update(running=True, started=time.time())
        sooner = None
        try:
            sooner = await step()
            failures = 0
            state["error"] = None
        except Exception as exc:  # an upstream outage or a bug in one pass must not end the loop
            failures += 1
            state["error"] = repr(exc)[:300]
            log.warning("%s loop: pass failed (%d in a row): %r", name, failures, exc, exc_info=failures == 1)
        pause = min(every * 2 ** min(failures, 5), max(every, 300))
        if not failures and isinstance(sooner, (int, float)) and 0 < sooner < every:
            pause = sooner
        state.update(beat=time.time(), finished=time.time(), duration=time.time() - state["started"],
                     running=False, forced=False, next=time.time() + pause)
        await nap(state, pause)


def loop_problems() -> dict:
    """Loops whose task ended ('dead') or that have not finished a pass for too long ('stalled')."""
    now = time.time()
    return {name: "dead" if s["task"].done() else "stalled" for name, s in LOOPS.items()
            if s["task"].done() or now - s["beat"] > s["stale"]}


@asynccontextmanager
async def lifespan(_app):
    bootstrap_admin()
    conf.apply()  # settings saved from the Settings page win over the environment
    recall_hashes()
    for name, (step, every, stale, delay) in LOOP_PLAN.items():
        LOOPS[name] = {"beat": time.time(), "stale": stale + delay, "wake": asyncio.Event()}
        LOOPS[name]["task"] = asyncio.create_task(run_forever(name, step, every, delay))
    yield
    for state in LOOPS.values():
        state["task"].cancel()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

CSP = ("default-src 'self'; img-src 'self' data: https://s4.anilist.co https://img.anili.st; "
       "style-src 'self'; script-src 'self'; font-src 'self'; connect-src 'self'; worker-src 'self'; "
       "manifest-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
# Loaded by the reverse proxy into Kavita's and Komga's pages (docs/guide.md): their address in the proxy rarely
# changes with Lire's versions, so they are checked again on every load (ETag) instead of kept for a year.
PROXY_INJECTED = {"/static/kavita-overlay.js", "/static/kavita-overlay.css", "/static/reader-next.js"}

SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=(), browsing-topics=()",
}


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    request.state.user = None
    if path.startswith("/api/"):
        note_proxy(request)
    i18n.lang.set(i18n.pick(request.headers.get("x-lire-lang") or request.headers.get("accept-language")))
    if (path.startswith("/api/") and path not in ("/api/login", "/api/session", "/api/calendar.ics")
            and not path.startswith("/api/auth/oidc/")):  # the iCal feed carries its own token
        user = session_user(session_cookie(request))
        if not user and request.headers.get("x-api-key"):  # other tools: allowed routes only (system.API_ROUTES)
            user, denied = system.key_user(request)
            if denied:
                return denied
        if not user:
            return JSONResponse({"detail": "auth"}, status_code=401)
        if request.method in ("POST", "PUT", "DELETE") and request.headers.get("x-lire") != "1" and not user.get("api"):
            return JSONResponse({"detail": "csrf"}, status_code=403)
        if path.startswith("/api/admin/") and user["role"] != "admin":
            return JSONResponse({"detail": tr("admin_only")}, status_code=403)
        for searches, limit, window in RATE_LIMITS:
            if searches.match(path):
                key = f"{user['id']}:{searches.pattern}"
                if throttled(api_hits, key, limit, window):
                    return JSONResponse({"detail": tr("slow_down")}, status_code=429)
                api_hits[key].append(time.time())
        request.state.user = user
    response = await call_next(request)
    response.headers.update(SECURITY_HEADERS)
    if path in PROXY_INJECTED:  # an old copy kept by a browser would break the sign-in on the readers' pages
        response.headers["Cache-Control"] = "no-cache"
    elif path.startswith("/static/"):
        versioned = "v=" in request.url.query or path.startswith("/static/fonts/")
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if versioned else "public, max-age=3600"
    elif path.startswith("/api/") and not path.startswith("/api/cover/"):
        response.headers["Cache-Control"] = "no-store"
    return response


app.add_middleware(GZipMiddleware, minimum_size=600, compresslevel=6)


class ServiceDown(Exception):
    """A service Lire depends on does not answer. Becomes HTTP 502 {"detail": readable, "error": stable code}."""

    def __init__(self, code: str, exc: Exception | None = None):
        self.code, self.exc = code, exc

    @property
    def text(self):
        return down_words(self.code, self.exc)


SERVICES = {"anilist_down": "AniList", "kavita_down": "Kavita", "komga_down": "Komga", "prowlarr_down": "Prowlarr"}


def down_words(code: str, exc) -> str:
    """"X is not answering (ConnectError)", or what it did answer when it did."""
    if upstream.answered(exc):
        return tr("service_refused", service=SERVICES.get(code) or upstream.public(exc) or tr("a_service"), why=upstream.why(exc))
    return tr(code, err=exc.__class__.__name__ if exc else "")


def down_response(code: str, text: str, exc):
    """`answered`: the page shows the reason instead of "is not answering"."""
    said = upstream.answered(exc) or isinstance(exc, dlclients.ClientError) or \
        (isinstance(exc, svc.QbitDown) and exc.code != "client_down")  # a wrong password, a refused address...
    return JSONResponse({"detail": text, "error": code, **({"answered": True} if said else {})}, status_code=502)


class ReaderRefused(ServiceDown):
    """A reader that works said no: the message is its reason and what to do, never "not answering"."""

    def __init__(self, rd, exc: httpx.HTTPStatusError):
        super().__init__(f"{rd.name}_refused", exc)
        self.rd, self.cause = rd, exc
        self.status = 404 if exc.response.status_code == 404 else 409

    @property
    def text(self):
        if isinstance(self.cause, svc.KeyRefused):
            theirs = self.cause.key not in (None, "", komga.ADMIN, svc.KAVITA_KEY, komga.KOMGA_KEY)
            return tr("reader_key_refused" if theirs else "lire_key_refused", reader=self.rd.label)
        if self.status == 404:
            return tr("reader_missing", reader=self.rd.label)
        return tr("reader_refused", reader=self.rd.label, reason=svc.refusal(self.cause))


@app.exception_handler(ReaderRefused)
async def on_reader_refused(request: Request, exc: ReaderRefused):
    await forget_refused_key(request.state.user, exc.rd, exc.cause)
    return JSONResponse({"detail": exc.text, "error": exc.code}, status_code=exc.status)


@app.exception_handler(ServiceDown)
async def on_service_down(_request, exc: ServiceDown):
    return down_response(exc.code, exc.text, exc.exc)


@app.exception_handler(httpx.HTTPError)
async def on_upstream_error(request: Request, exc: httpx.HTTPError):
    """Safety net: an upstream failure no endpoint handled is a 502 naming the service, never a bare 500."""
    code, text = upstream_words(exc)
    if isinstance(exc, (svc.Unsupported, svc.NoClient)):  # nothing is down: that client cannot, or there is none
        return JSONResponse({"detail": text, "error": code}, status_code=409)
    log.warning("%s on %s: %r", code, request.url.path, exc)
    return down_response(code, text, exc.__cause__ if isinstance(exc, svc.ProwlarrDown) else exc)


def upstream_words(exc: httpx.HTTPError) -> tuple[str, str]:
    """(stable code, readable message) of an upstream failure, for an answer or for work that has none left."""
    if isinstance(exc, (svc.Unsupported, svc.NoClient, svc.QbitDown, dlclients.ClientError)):
        return dlclients.client_words(exc)
    if isinstance(exc, svc.ProwlarrDown):
        return "prowlarr_down", down_words("prowlarr_down", exc.__cause__ or exc)
    return "upstream_down", down_words("upstream_down", exc)


class Login(BaseModel):
    username: str = Field(max_length=60)
    password: str = Field(max_length=200)


@app.get("/api/session")
async def session(request: Request):
    user = session_user(session_cookie(request))
    out = {"auth": bool(user), "user": {"username": user["username"], "role": user["role"]} if user else None,
           "unread": notify.unread(user["id"]) if user else 0,
           "oidc": {"name": OIDC_NAME, "accounts": svc.pocket.enabled} if OIDC_ISSUER else None,
           "kavita_linked": bool(user and user["kavita_key"]), "sso_linked": bool(user and user["sso"])}
    if user:
        out.update(await reader_views(user))
    return out


async def reader_views(user) -> dict:
    """`reader`: the one this person reads in; `book_reader`: the one of their books, None when it is the same."""
    own, books_in = readers.for_user(user), readers.for_kind(user, "book")
    return {"reader": await reader_view(user, own), "book_reader": await reader_view(user, books_in) if books_in is not own else None}


async def reader_view(user, rd):
    """A reader this person reads in, the ones they can switch to, and how the page reaches it."""
    try:
        web = await rd.web_base()
        sso = await rd.sso_url() if OIDC_ISSUER else None
    except (httpx.HTTPError, ValueError):
        web, sso = "", None
    return {"name": rd.name, "label": rd.label, "choice": user["reader_choice"], "linked": bool(readers.key_of(user, rd)),
            "available": [{"name": r.name, "label": r.label} for r in readers.configured()],
            "web": web, "same_app": web.startswith("/"), "sso": sso,
            "komga_linked": bool(user["komga_key"])}


class ReaderChoice(BaseModel):
    reader: str | None = Field(default=None, max_length=16)


@app.put("/api/me/reader")
async def choose_reader(body: ReaderChoice, request: Request):
    """Read in Kavita or Komga (account menu); null goes back to the default of Settings."""
    choice = body.reader or None
    if choice is not None and choice not in readers.names():
        raise HTTPException(400, tr("no_such_reader"))
    user = request.state.user
    with db() as con:
        con.execute("UPDATE users SET reader = ? WHERE id = ?", (choice, user["id"]))
    log.info("%s now reads in %s", user["username"], choice or "the default reader")
    return await reader_views(get_user_by_id(user["id"]))


@app.post("/api/login")
async def login(body: Login, request: Request, response: Response):
    ip = client_ip(request)
    username = body.username.strip().lower()
    if throttled(attempts, ip, 8, 600) or throttled(user_failures, username, 10, 900):
        raise HTTPException(429, tr("too_many_tries"))
    with db() as con:
        row = con.execute("SELECT id, pw_hash, session_version FROM users WHERE username = ?", (username,)).fetchone()
    valid = await asyncio.to_thread(check_password, body.password.strip(), row[1] if row else DUMMY_HASH)
    if not row or not valid:
        attempts.setdefault(ip, []).append(time.time())
        user_failures.setdefault(username, []).append(time.time())
        log.warning("failed login for %r from %s", username[:40], ip)
        await asyncio.sleep(0.6)
        raise HTTPException(401, tr("bad_login"))
    attempts.pop(ip, None)
    user_failures.pop(username, None)
    asyncio.create_task(link_readers(row[0], username, body.password.strip()))
    secure = is_https(request)
    response.set_cookie(COOKIE_SECURE if secure else COOKIE_PLAIN, make_session(row[0], row[2]),
                        max_age=SESSION_DAYS * 86400, httponly=True, secure=secure, samesite="lax", path="/")
    return {"ok": True}


KEY_COLUMNS = {"kavita": "kavita_key", "komga": "komga_key"}


def store_key(uid: int, reader: str, key: str):
    with db() as con:
        con.execute(f"UPDATE users SET {KEY_COLUMNS[reader]} = ? WHERE id = ?", (key, uid))


async def link_readers(uid: int, username: str, password: str):
    """Lire and its readers share credentials for accounts made here: get each reader's key when it is missing or
    not taken any more (Kavita and Komga both hand one out against the twin account's password)."""
    with db() as con:
        row = con.execute("SELECT kavita_key, komga_key, role FROM users WHERE id = ?", (uid,)).fetchone()
    if not row or row[2] == "admin":
        return
    have = {"kavita": row[0], "komga": row[1]}
    for rd in readers.configured():
        if have[rd.name]:
            try:
                await rd.key_owner(have[rd.name])
                continue
            except (httpx.HTTPError, ValueError) as exc:
                if not await forget_refused_key(get_user_by_id(uid), rd, exc):
                    continue
        try:
            key = await rd.login_key(username, password)
        except httpx.HTTPError:
            key = None
        if not key and rd.name == "komga":  # an account from before Komga: its twin is made now, same password
            try:
                if await rd.find_user(komga.komga_email(username)) is None:
                    key = await rd.create_user(username, password)
                    log.info("komga account created for %s on sign-in", username)
            except httpx.HTTPError as exc:
                log.warning("komga account for %s: %r", username, exc)
        if key:
            store_key(uid, rd.name, key)
            log.info("%s key linked for %s", rd.name, username)



# ---------- Single sign-on (OpenID Connect, authorization code + PKCE) ----------

OIDC_ISSUER = os.environ.get("OIDC_ISSUER", "").rstrip("/")
OIDC_CLIENT_ID = os.environ.get("OIDC_CLIENT_ID", "")
OIDC_CLIENT_SECRET = os.environ.get("OIDC_CLIENT_SECRET", "")
OIDC_NAME = os.environ.get("OIDC_NAME", "SSO")
OIDC_COOKIE = "lire_oidc"
_oidc_meta: dict = {}


async def oidc_meta():
    if not _oidc_meta:
        r = await svc.http.get(f"{OIDC_ISSUER}/.well-known/openid-configuration", timeout=10)
        r.raise_for_status()
        _oidc_meta.update(r.json())
    return _oidc_meta


def oidc_redirect_uri(request: Request) -> str:
    base = svc.PUBLIC_URL or str(request.base_url).rstrip("/")
    return f"{base}/api/auth/oidc/callback"


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def login_error(code: str):
    return RedirectResponse(f"/?{urlencode({'login_error': code})}", status_code=303)


async def oidc_begin(request: Request, response: Response, link: str = "0") -> str:
    """Provider URL to send the browser to; the signed state cookie is set on `response`.
    `link` is "0" for a sign-in, or "<user id>:<session version>" when a signed-in user links their identity."""
    meta = await oidc_meta()
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    challenge = b64url(hashlib.sha256(verifier.encode()).digest())
    params = {"response_type": "code", "client_id": OIDC_CLIENT_ID, "redirect_uri": oidc_redirect_uri(request),
              "scope": "openid profile email", "state": state, "nonce": nonce,
              "code_challenge": challenge, "code_challenge_method": "S256"}
    payload = f"{state}.{verifier}.{int(time.time()) + 600}.{link}"
    response.set_cookie(OIDC_COOKIE, f"{payload}.{sign(payload)}", max_age=600, httponly=True,
                        secure=is_https(request), samesite="lax", path="/api/auth/oidc/")
    return f"{meta['authorization_endpoint']}?{urlencode(params)}"


@app.get("/api/auth/oidc/start")
async def oidc_start(request: Request):
    if not OIDC_ISSUER:
        raise HTTPException(404)
    response = RedirectResponse("/", status_code=303)
    try:
        response.headers["location"] = await oidc_begin(request, response)
    except httpx.HTTPError:
        return login_error("sso_down")
    return response


@app.post("/api/me/sso/link")
async def link_sso(request: Request, response: Response):
    """Start linking the signed-in account (any role) to the person's identity at the provider. The state is
    bound to this very session: the callback only links when the same session comes back with it."""
    if not OIDC_ISSUER:
        raise HTTPException(404)
    user = request.state.user
    try:
        return {"url": await oidc_begin(request, response, f"{user['id']}:{user['version']}")}
    except httpx.HTTPError as exc:
        raise ServiceDown("upstream_down", exc) from exc


@app.delete("/api/me/sso/link")
async def unlink_sso(request: Request):
    """Forget the linked identity; the password keeps working."""
    with db() as con:
        con.execute("UPDATE users SET oidc_sub = NULL WHERE id = ?", (request.state.user["id"],))
    return {"ok": True}


def sso_account(sub: str, username: str):
    """(id, session_version, username) of the account behind an identity provider subject, or None.

    Accounts are tied to the provider's immutable `sub`, never to a name the person can pick there. An unknown
    subject may claim, once, a member account that predates subject linking; it never gets an admin account
    or one made after that. Anyone else gets a new member under a free username."""
    if not sub:
        return None
    with db() as con:
        row = con.execute("SELECT id, session_version, username FROM users WHERE oidc_sub = ?", (sub,)).fetchone()
        if row:
            return row
        if not USERNAME_RE.match(username):
            return None
        row = con.execute("SELECT id, session_version, username FROM users WHERE username = ? AND sso_legacy = 1 "
                          "AND oidc_sub IS NULL AND role != 'admin'", (username,)).fetchone()
        if row:
            con.execute("UPDATE users SET oidc_sub = ?, sso_legacy = 0 WHERE id = ?", (sub, row[0]))
            log.info("account %s linked to its single sign-on identity", username)
            return row
        name, n = username, 1
        while con.execute("SELECT 1 FROM users WHERE username = ?", (name,)).fetchone():
            n += 1
            name = f"{username[:28]}-{n}"
        con.execute("INSERT INTO users (username, pw_hash, role, created_at, oidc_sub) VALUES (?,?,?,?,?)",
                    (name, hash_password(secrets.token_urlsafe(32)), "member", time.time(), sub))
        log.info("account %s created on first single sign-on", name)
        return con.execute("SELECT id, session_version, username FROM users WHERE oidc_sub = ?", (sub,)).fetchone()


@app.get("/api/auth/oidc/callback")
async def oidc_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    raw = request.cookies.get(OIDC_COOKIE) or ""
    parts = raw.split(".")
    if error or not code or len(parts) != 5:
        return login_error("sso_cancelled" if error else "sso_expired")
    cookie_state, verifier, exp, link, sig = parts
    if (not hmac.compare_digest(sig, sign(f"{cookie_state}.{verifier}.{exp}.{link}"))
            or not hmac.compare_digest(cookie_state, state) or int(exp) < time.time()):
        return login_error("sso_expired")
    current = session_user(session_cookie(request)) if link != "0" else None
    if link != "0" and (not current or f"{current['id']}:{current['version']}" != link):
        return login_error("sso_expired")  # a link request only counts for the session that started it
    try:
        meta = await oidc_meta()
        token = await svc.http.post(meta["token_endpoint"], auth=(OIDC_CLIENT_ID, OIDC_CLIENT_SECRET), timeout=15, data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": oidc_redirect_uri(request),
            "code_verifier": verifier})
        token.raise_for_status()
        # Claims come from the userinfo endpoint over TLS with the fresh access token (OIDC Core 3.1.3.7).
        info = await svc.http.get(meta["userinfo_endpoint"], timeout=15,
                                  headers={"Authorization": f"Bearer {token.json()['access_token']}"})
        info.raise_for_status()
        claims = info.json()
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("oidc callback: %s", exc)
        return login_error("sso_down")
    sub = str(claims.get("sub") or "").strip()
    if current:  # explicit link: the subject goes on the signed-in account, whatever name it has at the provider
        if not sub:
            return login_error("sso_user")
        with db() as con:
            if con.execute("SELECT 1 FROM users WHERE oidc_sub = ? AND id != ?", (sub, current["id"])).fetchone():
                raise HTTPException(409, tr("sso_taken"))
            con.execute("UPDATE users SET oidc_sub = ?, sso_legacy = 0 WHERE id = ?", (sub, current["id"]))
        log.info("account %s linked to a single sign-on identity by its owner", current["username"])
        response = RedirectResponse("/", status_code=303)
        response.delete_cookie(OIDC_COOKIE, path="/api/auth/oidc/")
        return response
    row = sso_account(sub, (claims.get("preferred_username") or "").strip().lower())
    if not row:
        return login_error("sso_user")
    log.info("single sign-on for %s", row[2])
    verified = claims.get("email_verified") in (True, "true")  # missing or "false" is not verified
    email = (claims.get("email") or "").strip().lower() if verified else ""
    with db() as con:
        con.execute("UPDATE users SET sso_email = ? WHERE id = ?", (email or None, row[0]))
    await komga_twin(row[0], row[2], email)
    await audiobookshelf.twin(row[0], row[2], email)  # only a provider-verified email makes one
    first, then = await after_sign_in()
    response = RedirectResponse(first, status_code=303)
    secure = is_https(request)
    response.set_cookie(COOKIE_SECURE if secure else COOKIE_PLAIN, make_session(row[0], row[1]),
                        max_age=SESSION_DAYS * 86400, httponly=True, secure=secure, samesite="lax", path="/")
    if then:  # Komga always lands on its home page: the overlay script sends the browser on from there
        response.set_cookie(NEXT_COOKIE, quote(then, safe=""), max_age=300, secure=secure, samesite="lax", path="/")
    response.delete_cookie(OIDC_COOKIE, path="/api/auth/oidc/")
    return response


NEXT_COOKIE = "lire_next"  # read by kavita-overlay.js on Komga's page; never secret, only a path on this host


async def komga_twin(uid: int, username: str, email: str):
    """A person who signs in through the provider and has no Komga key yet gets a Komga account under their
    provider email (so Komga's own sign-in finds it), with a key Lire keeps. An existing Komga account is left
    alone: its key comes from the reader's Komga session instead (POST /api/me/komga-key)."""
    user = get_user_by_id(uid)
    if not komga.komga.configured or not user or user["komga_key"] or user["role"] == "admin":
        return
    address = email or svc.kavita_email(username)
    try:
        if user["komga_twin"] == address and await komga.komga.find_user(address):  # made by Lire, its key was refused
            password = secrets.token_urlsafe(24)  # nobody knows the one it had
            await komga.komga.set_password(username, password, address)
            store_key(uid, "komga", await komga.komga.key_with_password(address, password))
        elif await komga.komga.find_user(address) is None:
            key = await komga.komga.create_user(username, secrets.token_urlsafe(24), email=address)
            with db() as con:  # Lire made it: removing the person removes it, never an account found there
                con.execute("UPDATE users SET komga_twin = ? WHERE id = ?", (address, uid))
            if key:
                store_key(uid, "komga", key)
                log.info("komga account created for %s on single sign-on", username)
    except httpx.HTTPError as exc:
        log.warning("komga account for %s: %s", username, exc)


async def after_sign_in() -> tuple[str, str | None]:
    """(where to go now, where to go after Komga) after single sign-on. Each reader that shares Lire's domain and
    the same provider is signed in on the way (silently: the provider session is fresh), so the reader opens
    straight away later. Komga comes first: it always lands on its home page, from where the overlay script
    sends the browser on (NEXT_COOKIE); Kavita's own returnUrl brings it back to Lire."""
    nxt = "/"
    if svc.kavita.configured:
        try:
            nxt = await svc.kavita.sso_url() or "/"
        except (httpx.HTTPError, ValueError):
            pass
    if komga.komga.configured:
        try:
            url = await komga.komga.sso_url()
            if url:
                return url, "/?signed=1" if nxt == "/" else nxt
        except (httpx.HTTPError, ValueError):
            pass
    return nxt, None


class KavitaKey(BaseModel):
    key: str = Field(min_length=8, max_length=128)


@app.post("/api/me/kavita-key")
async def link_kavita_key(body: KavitaKey, request: Request):
    """Store the reader's own Kavita key (read by the page from the Kavita session it shares the domain with)."""
    user = request.state.user
    try:
        owner = await svc.kavita.key_owner(body.key)
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(400) from exc
    if owner != user["username"].lower():
        raise HTTPException(403)
    store_key(user["id"], "kavita", body.key)
    log.info("kavita key linked for %s from the shared kavita session", user["username"])
    return {"ok": True}


@app.post("/api/me/komga-key")
async def link_komga_key(body: KavitaKey, request: Request):
    """Store the reader's own Komga key, made by the page from the Komga session it shares the domain with. The key
    must belong to this person's Komga account: their twin address, or the email their provider vouched for."""
    user = request.state.user
    if not komga.komga.configured:
        raise HTTPException(404)
    if body.key.strip() in ("", komga.ADMIN) or body.key == komga.KOMGA_KEY:
        raise HTTPException(400)  # stands for Lire's own credentials: never a reader's key
    try:
        owner = await komga.komga.key_owner(body.key)
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(400) from exc
    if owner not in {svc.kavita_email(user["username"]), (user["sso_email"] or "").lower()} - {""}:
        raise HTTPException(403)
    store_key(user["id"], "komga", body.key)
    log.info("komga key linked for %s from the shared komga session", user["username"])
    return {"ok": True}


@app.post("/api/logout")
async def logout(request: Request, response: Response):
    with db() as con:  # ends the session on every device: a copied cookie dies with it
        con.execute("UPDATE users SET session_version = session_version + 1 WHERE id = ?", (request.state.user["id"],))
    response.delete_cookie(COOKIE_SECURE, path="/", secure=True, httponly=True, samesite="lax")
    response.delete_cookie(COOKIE_PLAIN, path="/")
    return {"ok": True}


@app.get("/api/search")
async def search(q: str):
    q = q.strip()[:120]
    if len(q) < 2:
        return {"results": []}
    try:
        return {"results": await svc.search_series(q)}
    except httpx.HTTPError as exc:
        raise ServiceDown("anilist_down", exc) from exc


def release_key(raw):
    base = (raw.get("infoHash") or "").lower() or raw.get("guid") or raw.get("title")
    return hashlib.sha1(base.encode()).hexdigest()[:16]


def fresh_series(anilist_id: int, query: str, refresh: bool):
    hit = cache.get(anilist_id)
    if hit and not refresh and time.time() - hit["at"] < (UNNAMED_TTL if hit.get("unnamed") else CACHE_TTL) \
            and (not query or query in hit["queries"]):
        return hit
    return None


async def joined(key):
    """Wait for the live search of this series when one runs (live.py): its indexers are never asked twice."""
    if job := live.running(key):
        await job.task
        return not job.error
    return False


async def series_base(anilist_id: int, query: str):
    """(entry without its releases, search terms, release reader) of one manga."""
    hit, unnamed = cache.get(anilist_id), None
    card = await svc.series_card(anilist_id)
    try:
        fr, _ = await svc.french_titles(card)
        synopsis_fr = await svc.french_synopsis(card)
    except httpx.HTTPError as exc:  # its French title decides which volumes are owned and where files go
        log.warning("french titles of %s: %s", anilist_id, upstream.brief(exc))
        fr, synopsis_fr = monitor.known_french(anilist_id), ""
        unnamed = None if fr else exc
    queries = set((hit or {}).get("queries", set())) | ({query} if query else set())
    names = svc.match_aliases(card, fr, query)
    aliases = [alias_tokens(a) for a in names]
    loose = svc.loose_aliases(card, fr, names)
    authors = {t for name in card.get("authors") or [] for t in tokens(name) if len(t) > 2}
    complete = card.get("volumes") if card.get("status") == "FINISHED" else None
    entry = {"at": time.time(), "card": card, "fr": fr, "names": names, "queries": queries, "releases": [], "by_key": {},
             "folder": svc.folder_name(card, fr), "kind": "manga", "tag": kinds.tag("manga", anilist_id),
             "anilist_id": anilist_id, "synopsis_fr": synopsis_fr, "partial": False,
             "unnamed": unnamed}  # the failure that hides its French title, the one its volumes may be owned under
    return entry, svc.search_terms(card, fr, query), partial(analyse, aliases=aliases, lang=None, loose=loose,
                                                             authors=authors, complete=complete)


async def filled(entry, terms, read):
    """Search every term, wait for all the indexers and cache the entry."""
    raws, failed = await svc.prowlarr_many(terms)
    releases = [read(r) for r in raws]
    entry.update(at=time.time(), releases=releases, by_key={release_key(r.raw): r for r in releases},
                 partial=failed > 0, cut=getattr(raws, "cut", False))
    cache[kinds.get(entry["kind"]).cache_key(kinds.entry_ref(entry))] = entry
    return entry


async def load_series(anilist_id: int, query: str, refresh: bool):
    refresh = not await joined(anilist_id) and refresh
    return fresh_series(anilist_id, query, refresh) or await filled(*await series_base(anilist_id, query))


async def load_manga(ref, query, refresh, title=""):
    """The loader of the manga kind (kinds.py): an AniList id and the words it was found by, if any."""
    return await load_series(int(ref), query, refresh)


def comics_slug(query: str) -> str:
    return svc.slug(query) or "bd"


def fresh_comics(slug: str, refresh: bool):
    hit = cache.get(kinds.KINDS["comics"].cache_key(slug))
    return hit if hit and not refresh and time.time() - hit["at"] < CACHE_TTL else None


def comics_base(slug: str, query: str):
    """(entry without its releases, search terms, release reader) of one comic: its words are all there is."""
    hit = cache.get(kinds.KINDS["comics"].cache_key(slug))
    title = query.strip() or (hit or {}).get("card", {}).get("title") or slug.replace("-", " ")
    display = " ".join(w if w.isupper() else w[:1].upper() + w[1:] for w in title.split())
    card = {"id": slug, "title": display, "romaji": None, "english": None, "synonyms": [], "format": "COMIC",
            "status": None, "volumes": None, "chapters": None, "year": None, "cover": None, "color": None,
            "authors": [], "description": "", "country": None}
    entry = {"at": time.time(), "card": card, "fr": [], "names": [title], "queries": {title},
             "releases": [], "by_key": {}, "partial": False,
             "folder": svc.folder_name({"id": slug, "english": display}, []), "kind": "comics",
             "tag": kinds.tag("comics", slug), "anilist_id": None}
    return entry, [title], partial(analyse, aliases=[alias_tokens(title)], categories=kinds.KINDS["comics"].categories,
                                   lang=None)


async def load_comics(slug: str, query: str, refresh: bool):
    refresh = not await joined(kinds.KINDS["comics"].cache_key(slug)) and refresh
    return fresh_comics(slug, refresh) or await filled(*comics_base(slug, query))


async def load_comics_entry(ref, query, refresh, title=""):
    """The loader of the comics kind (kinds.py): the slug, and the words searched (else the title)."""
    return await load_comics(ref, query or title, refresh)


async def load_book(ref, query, refresh, title=""):
    """The loader of the book kind (kinds.py): an Open Library work (books.py)."""
    return await books.load_book(ref, query, refresh, title)


async def load_audiobook(ref, query, refresh, title=""):
    """The loader of the audiobook kind: the same work, searched among audiobook releases (books.py)."""
    return await books.load_book(ref, query, refresh, title, kind="audiobook")


async def load_magazine(ref, query, refresh, title=""):
    """The loader of the magazine kind (kinds.py): a Wikidata item or 'm:<slug>', '<ref>:hs' for its hors-série."""
    return await magazines.load(ref, query, refresh, title)


async def load_entry(kind, ref, query="", refresh=False, title=""):
    """The series entry of any kind, through the loader its kind names (looked up at call time, so a test can
    replace load_series)."""
    loader = kinds.get(kind).loader
    if not loader:  # a kind still being built has no series pages yet
        raise HTTPException(404)
    return await globals()[loader](ref, query, refresh, title)


def folder_for(entry, lang):
    """Series folder inside its language shelf: French title for French, English or romaji otherwise."""
    if kinds.get(entry["kind"]).folder == "localized" and lang != "fr":
        return svc.folder_name(entry["card"], [])
    if entry.get("folders"):  # books: the edition title of each language names its folder
        return entry["folders"].get(lang) or entry["folder"]
    return entry["folder"]


def in_lang(releases, lang):
    return [r for r in releases if lang in r.langs]


def availability(releases, current):
    """Languages with at least one seeded volume, plus the one being shown."""
    out = []
    for lang in LANGS:
        usable = [r for r in in_lang(releases, lang) if not r.reject]
        seeded = {v for r in usable if r.alive for v in r.volumes if v >= 1}
        if seeded or lang == current:
            out.append({"code": lang, "volumes": len(seeded), "releases": len(usable)})
    return sorted(out, key=lambda a: (-a["volumes"], LANGS.index(a["code"])))


class Ownership(tuple):
    """What `ownership` answers. `unknown`: the exception of a reader that could not say what it holds, else None:
    then the owned volumes are only those last known. Nothing may be chosen for the reader on that."""
    unknown = None


last_owned: dict[tuple, tuple[set, dict]] = {}  # (kind, ref, language) -> the last answer of the index reader


def reader_unknown(own):
    """ServiceDown when nobody could say what is owned, else None."""
    exc = getattr(own, "unknown", None)
    if exc and upstream.public(exc):  # MangaDex: the reader answered, but not for the French title
        return ServiceDown("upstream_down", exc)
    return reader_down(readers.index(), exc) if exc else None


async def in_reader(rd, entry, sh):
    """(owned volumes, {series id: name}) as the index reader lists them. Raises when it does not answer."""
    if not rd.configured or kinds.get(entry["kind"]).library == kinds.NO_LIBRARY:
        return set(), {}
    if not await rd.library(rd.lib_name(sh)):
        return set(), {}  # no library yet: nothing is owned
    owned, series = await rd.owned_volumes(entry["names"], rd.lib_name(sh), kinds.get(entry["kind"]).albums)
    if not series and (state := await rd.probe()).get("state") != "ok":  # "nothing" must be an answer, not a silence:
        raise upstream.BadAnswer(state["state"])  # the library is known from before, a failed search looks empty
    if not series and entry.get("unnamed"):
        raise entry["unnamed"]
    return owned, series


async def ownership(entry, lang=DEFAULT_LANG):
    """(owned, downloading, torrents by hash, {series id: name} in the index reader) of one series and language."""
    import completed
    sh, rd, unknown = shelf(entry["kind"], lang), readers.index(), None
    ref = (entry["kind"], str(kinds.entry_ref(entry)), lang)
    try:
        owned, kseries = await in_reader(rd, entry, sh)
        if len(last_owned) > 2000:
            last_owned.clear()
        last_owned[ref] = set(owned), kseries
    except httpx.HTTPError as exc:
        log.warning("owned volumes of %s: %s", entry["card"]["title"], upstream.brief(exc))
        unknown = exc
        owned, kseries = last_owned.get(ref) or (monitor.known_files(*ref), {})
        owned = set(owned)
    owned |= await asyncio.to_thread(monitor.known_owned, entry["kind"], entry["card"]["id"], lang)
    by_hash = {t["hash"].lower(): t for t in await svc.qbit.torrents()}
    downloading = set()
    for r in in_lang(entry["releases"], lang):
        t = by_hash.get(r.info_hash or "")
        if r.reject or not t:
            continue
        if release_state(t) == "done":
            owned |= {v for v in r.volumes if v >= 1}
        elif not completed.foreign(t, torrent_tags(t)):
            downloading |= {v for v in r.volumes if v >= 1}
    out = Ownership((owned, downloading - owned, by_hash, kseries))
    out.unknown = unknown
    return out


def release_state(t) -> str:
    import completed
    if not t:
        return "available"
    if completed.foreign(t, torrent_tags(t)):  # taking it has Lire import it
        return "available"
    return ("downloading" if t.get("progress", 0) < 1 else "awaiting" if completed.waiting(t, torrent_tags(t))
            else "done")


def release_view(key, r, vols, by_hash):
    t = by_hash.get(r.info_hash or "")
    return {
        "key": key, "title": r.title, "volumes": sorted(vols), "label": fmt_volumes(vols), "seeders": r.seeders,
        "size": r.size, "format": r.fmt, "official": r.official, "unofficial": r.unofficial, "variant": r.variant,
        "state": release_state(t),
        "progress": round(t.get("progress", 0), 3) if t else None,
    }


@app.get("/api/series/{anilist_id}")
async def series(anilist_id: int, request: Request, q: str = "", variant: str = "", refresh: bool = False,
                 rlang: str = "", progressive: bool = False):
    """`progressive`: answer at once with what is known; GET /api/live/manga/<id> then brings the rest (live.py)."""
    q = q.strip()[:120]
    try:
        if progressive:
            job, entry = live.running(anilist_id), fresh_series(anilist_id, q, refresh)
            if not job and not entry:
                base = await series_base(anilist_id, q)
                job = live.running(anilist_id) or live.start(*base, previous=cache.get(anilist_id))
            return await live.view(job, job.entry if job else entry, variant, rlang, request.state.user)
        entry = await load_series(anilist_id, q, refresh)
    except svc.ProwlarrDown:
        raise
    except httpx.HTTPError as exc:
        raise ServiceDown("search_down", exc) from exc
    return await series_view(entry, variant, rlang, request.state.user)


@app.get("/api/comics")
async def comics(q: str, request: Request, variant: str = "", refresh: bool = False, rlang: str = "",
                 progressive: bool = False):
    q = q.strip()[:120]
    if len(q) < 2:
        raise HTTPException(400, tr("two_letters"))
    if progressive:
        slug = comics_slug(q)
        key = kinds.KINDS["comics"].cache_key(slug)
        job, entry = live.running(key), fresh_comics(slug, refresh)
        if not job and not entry:
            job = live.start(*comics_base(slug, q), previous=cache.get(key))
        return await live.view(job, job.entry if job else entry, variant, rlang, request.state.user)
    try:
        entry = await load_comics(comics_slug(q), q, refresh)
    except svc.ProwlarrDown:
        raise
    except httpx.HTTPError as exc:
        raise ServiceDown("search_down", exc) from exc
    return await series_view(entry, variant, rlang, request.state.user)


async def reader_links(entry, lang, kseries, user):
    """[(id, name)] and the library id of this series in the reader this person reads in: the index reader's
    matches as they are, another reader is asked by the same names (its ids differ)."""
    rd, sh = readers.for_kind(user, entry["kind"]), shelf(entry["kind"], lang)
    links = kseries
    if kseries and rd is not readers.index():
        try:
            _, links = await rd.owned_volumes(entry["names"], rd.lib_name(sh), kinds.get(entry["kind"]).albums)
        except httpx.HTTPError as exc:
            log.warning("%s: %s", rd.name, exc)
            links = {}
    try:
        lib = await rd.library(rd.lib_name(sh)) if links else None
    except httpx.HTTPError as exc:  # the page works without its links
        log.warning("%s: %s", rd.name, exc)
        links, lib = {}, None
    return rd, links, lib


async def series_view(entry, variant, lang="", user=None):
    lang = pick_lang(lang)
    own = await ownership(entry, lang)
    owned, downloading, by_hash, kseries = own
    unknown = reader_unknown(own)
    releases, card = in_lang(entry["releases"], lang), entry["card"]
    chosen = variant or default_variant(releases)
    dead = failed_hashes()
    on_paper, digital = paper.marks(user, entry["kind"], card["id"], lang)
    skip = set() if digital else on_paper  # what this person has on paper is not chosen for them
    plan = build_plan([] if unknown else [r for r in releases if r.info_hash not in dead], chosen,
                      owned=owned | downloading | skip, known_volumes=card.get("volumes"), status=card.get("status"))
    keys = {id(r): k for k, r in entry["by_key"].items()}
    picked = {id(r) for r, _ in plan.picks}
    horizon = max([plan.horizon, *owned, *downloading, *on_paper])
    spines = [{"n": n, "state": "owned" if n in owned else "downloading" if n in downloading
              else "planned" if n in plan.covered - skip else "paper" if n in on_paper
              else "dead" if n in plan.dead else "missing", **({"paper": True} if n in on_paper else {})}
             for n in range(1, horizon + 1)]
    others = [release_view(keys[id(r)], r, r.volumes, by_hash) for r in releases
              if not r.reject and r.variant == chosen and id(r) not in picked]
    others.sort(key=lambda v: (v["state"] != "available", -v["seeders"], v["volumes"][:1]))
    summary = variants_summary(releases)
    rejected = Counter(r.reject for r in releases if r.reject and r.reject != "wrong_category")
    rd, links, lib = await reader_links(entry, lang, kseries, user)
    web = await rd.web_base()
    native = entry.get("synopsis_fr")
    synopsis, synopsis_lang, translating = localized_synopsis(
        {"synopsis": native or card["description"], "synopsis_lang": "fr" if native else "en",
         "synopsis_en": card["description"]}, i18n.lang.get())
    return {
        "synopsis": synopsis, "synopsis_lang": synopsis_lang, "translating": translating,
        "card": card, "fr": entry["fr"], "folder": folder_for(entry, lang), "variant": chosen,
        "lang": lang, "languages": availability(entry["releases"], lang),
        "follow": monitor.follow_state(entry["kind"], str(entry["card"]["id"]), lang),
        "variants": [{"name": k, "volumes": len(v["seeded"]), "active": k == chosen}
                     for k, v in sorted(summary.items(), key=lambda kv: (kv[0] != "Standard", -len(kv[1]["seeded"])))],
        "shelf": spines,
        "counts": {"owned": len(owned), "downloading": len(downloading), "planned": len(plan.covered),
                   "missing": len(plan.missing - on_paper), "dead": len(plan.dead - on_paper), "horizon": horizon,
                   "paper": len(on_paper), "have": len(owned | skip)},
        "paper": {"numbers": sorted(on_paper), "digital": digital} if user and entry["kind"] in paper.KINDS else None,
        "plan": {"picks": [release_view(keys[id(r)], r, vols, by_hash) for r, vols in plan.picks],
                 "size": plan.size, "label": fmt_volumes(plan.covered)},
        "others": others[:60], "others_total": sum(1 for v in others if v["volumes"]),  # the interactive search has them all
        "rejected": rejected.most_common(6),
        "found": len([r for r in releases if r.reject != "wrong_category"]),
        "partial": entry.get("partial", False),  # some searches failed: the list may be incomplete
        "cut": entry.get("cut", False),  # an indexer gave a full page only: it may have more
        "reader_unknown": unknown and tr("reader_unknown", why=unknown.text),  # then no plan: owned = last known
        "kavita": [{"id": sid, "name": name, "url": f"{web}{rd.series_path(lib, sid)}"}
                   for sid, name in links.items()],  # links into the person's reader (named "kavita" before 2.5)
        "kavita_same_app": web.startswith("/"), "reader": {"name": rd.name, "label": rd.label}, "kind": entry["kind"],
        "slug": entry["card"]["id"] if kinds.get(entry["kind"]).source == kinds.QUERY else None,
    }


class Grab(BaseModel):
    keys: list[str] = Field(min_length=1)  # at most download.grab_max: check_grab_size
    lang: str = Field(default="", max_length=8)
    background: bool = False  # several files: answer {"wanted": true} at once, GET /api/live/... brings the result


def check_grab_size(keys):
    asked, limit = len(dict.fromkeys(keys)), conf.get("download.grab_max")
    if asked > limit:
        raise HTTPException(422, tr("too_many_files", asked=asked, limit=limit))


def learn_hash(r, link) -> str | None:
    """The info hash of a release, read from its .torrent or magnet: what the indexer says may be missing, or the
    other hash of a hybrid torrent. Remembered, so the next search shows the release for what it is. An NZB has none."""
    found = dlclients.payload_hash(*link)
    if found and found != r.info_hash:
        r.info_hash = KNOWN_HASHES[release_id(r.raw)] = found
        with db() as con:
            con.execute("INSERT OR REPLACE INTO release_hashes VALUES (?,?,?)", (release_id(r.raw), found, time.time()))
    return r.info_hash


def recall_hashes():
    KNOWN_HASHES.clear()
    with db() as con:
        KNOWN_HASHES.update(con.execute("SELECT release_id, info_hash FROM release_hashes").fetchall())


def remember_grab(entry, r, user_id, folder, lang, override=False):
    """What tells the volumes of a download on its way, and who to tell once it is imported; its event too."""
    with db() as con:
        con.execute("DELETE FROM packed_pages WHERE info_hash = ?", ((r.info_hash or "").lower(),))  # asked for again
        con.execute("INSERT INTO grabs (anilist_id, series, folder, release, info_hash, volumes, created_at, user_id, cover)"
                    " VALUES (?,?,?,?,?,?,?,?,?)", (entry["anilist_id"], entry["card"]["title"], folder, r.title,
                                                  r.info_hash, fmt_volumes(r.volumes), time.time(), user_id,
                                                  entry["card"].get("cover")))
    events.emit("grabbed", series=entry["card"]["title"], volumes=fmt_volumes(r.volumes), release=r.title,
                info_hash=r.info_hash, user_id=user_id, kind=entry["kind"], lang=lang,
                ref=entry["anilist_id"] or entry["card"]["id"], indexer=r.raw.get("indexer"), size=r.size,
                **({"override": True} if override else {}))


async def add_release(entry, r, user_id, lang=DEFAULT_LANG, override=False, fetched=None):
    """Hand one release to its download client, remember the grab and record the event. `fetched`: its download link
    already read (fetch_all)."""
    target = shelf(entry["kind"], lang)
    folder = folder_for(entry, lang)
    save = f"{target['save']}/{folder}"
    kind, payload = fetched or await svc.fetch_torrent(r.raw["downloadUrl"])
    learn_hash(r, (kind, payload))  # without it the grab is never matched to its download again
    extra = conf.get("download.extra_tags").strip(" ,")
    # An audiobook lands straight in its work folder (no release folder) when that folder is still empty: nothing
    # there can be written over. Otherwise its release folder is lifted on import (book_tidy).
    work = target["local"] / folder
    flatten = kinds.get(entry["kind"]).flatten and not (work.is_dir() and any(work.iterdir()))
    await svc.qbit.add(kind, payload, save, f"lire,{entry['tag']},lire-lang-{lang}{',' + extra if extra else ''}",
                       category=target["category"], info_hash=r.info_hash, release=r.title, flatten=flatten)
    if r.info_hash and conf.get("download.top_priority"):
        try:
            await svc.qbit.top_priority([r.info_hash])
        except httpx.HTTPError:
            pass
    remember_grab(entry, r, user_id, folder, lang, override)


def failed_hashes() -> set:
    """Releases the watchdog set aside. The ban lifts after BLACKLIST_DAYS: a source that comes back is offered again."""
    with db() as con:
        return {row[0] for row in con.execute("SELECT info_hash FROM failed WHERE created_at > ?",
                                              (time.time() - FAILED_TTL,))}


@app.post("/api/series/{anilist_id}/grab")
async def grab(anilist_id: int, body: Grab, request: Request):
    entry = cache.get(anilist_id)
    if not entry:
        raise HTTPException(409, tr("reload_series"))
    check_grab_size(body.keys)
    if held := features.hold(entry, body.keys, request.state.user, pick_lang(body.lang)):  # member approval
        return held
    return await download(entry, body, request.state.user)


@app.post("/api/comics/{slug}/grab")
async def grab_comics(slug: str, body: Grab, request: Request):
    entry = cache.get(f"c:{slug}")
    if not entry:
        raise HTTPException(409, tr("reload_page"))
    check_grab_size(body.keys)
    if held := features.hold(entry, body.keys, request.state.user, pick_lang(body.lang)):  # member approval
        return held
    return await download(entry, body, request.state.user)


async def download(entry, body: Grab, user):
    """One file is sent before the answer. Several, when the caller can follow them, go on in the background: an
    indexer that spaces its requests makes them outlast a reverse proxy."""
    lang = pick_lang(body.lang)
    if body.background and (len(set(body.keys)) > 1 or set(body.keys) <= live.on_the_way(entry, user, lang)):
        return live.send(entry, body.keys, user, lang)
    return await grab_entry(entry, body.keys, user["id"], lang)


PATIENCE = 300  # seconds a background download may spend waiting on indexers that ask to slow down


async def fetch_all(releases, progress=None) -> dict:
    """{release id: its download link read, or the exception}, a few at a time: a series of forty volumes used to
    read them one after the other. `progress(read, total)` is told at the start and after each."""
    gate, read, deadline = asyncio.Semaphore(4), 0, time.monotonic() + PATIENCE
    if progress:
        progress(0, len(releases))

    async def one(r):
        nonlocal read
        async with gate:
            try:
                return await svc.fetch_patiently(r.raw["downloadUrl"], deadline)
            except Exception as exc:  # noqa: BLE001  reported for that release alone
                return exc
            finally:
                read += 1
                if progress:
                    progress(read, len(releases))

    return dict(zip([id(r) for r in releases], await asyncio.gather(*(one(r) for r in releases))))


def wake_scanner():
    """A download just started: the importer looks now, then often while something is on the way, and the watchdog
    reads its file list (a pack of books says which other books it brings before the next one is searched)."""
    for name in ("scanner", "watchdog"):
        if wake := LOOPS.get(name, {}).get("wake"):
            wake.set()


def link_words(exc) -> str:
    """Why the download link of a release gave no file."""
    if isinstance(exc, httpx.HTTPError):
        return tr("link_failed", why=upstream.why(exc))
    return tr("indexer_refused")


async def grab_entry(entry, keys, user_id, lang=DEFAULT_LANG, override=False, progress=None):
    target = shelf(entry["kind"], lang)
    rd = readers.index()
    if kinds.get(entry["kind"]).library == kinds.NO_LIBRARY:  # audiobooks: their folder is enough, Audiobookshelf
        if not mounted(entry["kind"]):  # gets its library at import time
            raise HTTPException(409, tr("no_books_folder"))
    else:
        try:
            refused = []
            library = await ensure_library(target, refused)
        except httpx.HTTPError as exc:
            raise reader_down(rd, exc) from exc
        if library is None and refused:
            raise HTTPException(409, tr("library_refused", reader=rd.label, library=rd.lib_name(target), reason=refused[0]))
        if library is None and (theirs := readers.named_otherwise(rd, target)):
            raise HTTPException(409, tr("library_other_name", reader=rd.label, library=rd.lib_name(theirs[0]),
                                        found=", ".join(theirs[1]), folder=rd.root(theirs[0])))
        if library is None:
            raise HTTPException(409, tr("no_library", reader=rd.label, library=rd.lib_name(target), folder=rd.root(target)))
    folder = folder_for(entry, lang)
    save = f"{target['save']}/{folder}"
    torrents = await svc.qbit.torrents()
    have = {t["hash"].lower() for t in torrents}
    added, skipped, errors = [], [], []
    chosen = [r for r in (entry["by_key"].get(k) for k in dict.fromkeys(keys))
              if r is not None and (override or not r.reject) and not (r.info_hash and r.info_hash in have)]
    links = await fetch_all(chosen, progress)
    for key in dict.fromkeys(keys):
        r = entry["by_key"].get(key)
        if r is None or (r.reject and not override):
            errors.append({"key": key, "error": tr("unknown_release")})
            continue
        if r.info_hash and r.info_hash in have:
            skipped.append(r.title)
            continue
        link = links[id(r)]
        if isinstance(link, Exception):
            log.warning("grab %s: %s", r.title, link)
            errors.append({"key": key, "title": r.title, "error": link_words(link)})
            continue
        try:
            announced = r.info_hash
            if learn_hash(r, link) in have:  # already there, seen only now that its hash is read
                skipped.append(r.title)
                continue
            if not override and r.info_hash != announced and r.info_hash in failed_hashes():  # known only now too
                errors.append({"key": key, "title": r.title, "error": tr("release_blocklisted")})
                continue
            await add_release(entry, r, user_id, lang, override=override, fetched=link)
            have.add(r.info_hash)  # the same torrent from another indexer is not sent again
            added.append(r.title)
        except Exception as exc:
            log.warning("grab %s: %r", r.title, exc)
            errors.append({"key": key, "title": r.title, "error": dlclients.client_words(exc)[1]})
    series_hashes = {r.info_hash for r in in_lang(entry["releases"], lang) if r.info_hash and not r.reject}
    stray = [t["hash"] for t in torrents if t["hash"].lower() in series_hashes
             and not t.get("apart") and not t.get("stays") and t.get("category") == target["category"]
             and (t.get("save_path") or "").rstrip("/") != save]
    if stray:
        try:
            await svc.qbit.move(stray, save, entry["kind"])
            await svc.qbit.add_tags(stray, f"lire,{entry['tag']},lire-lang-{lang}")
        except httpx.HTTPError as exc:
            log.warning("move: %s", exc)
            stray = []
    # Added by hand in a completed folder, where Lire moves nothing: taken here and tagged, it is imported from there.
    taken = {r.info_hash: r for r in map(entry["by_key"].get, keys) if r and r.info_hash and (override or not r.reject)}
    by_hand = [t for t in torrents if t["hash"].lower() in taken and (t.get("source") or t.get("stays"))
               and "lire" not in torrent_tags(t)]
    at = {t["hash"]: svc.qbit.placed_at(t, save, entry["kind"]) for t in by_hand}  # as its client names them
    there = [t["hash"] for t in by_hand if t.get("source") and t["saved"].rstrip("/") == at[t["hash"]][0]]
    mine = [t["hash"] for t in by_hand if t["hash"] in there
            and (t.get("guessed") or t.get("category") == target["category"])]
    for t in by_hand:
        if t["hash"] not in mine and (title := taken[t["hash"].lower()].title) in skipped:
            skipped.remove(title)
            where, category = at[t["hash"]]
            errors.append({"title": title, "error": tr("other_category" if t["hash"] in there else "saved_elsewhere",
                                                       client=t.get("client_name"), folder=where, category=category)})
    if mine:
        try:
            await svc.qbit.add_tags(mine, f"lire,{entry['tag']},lire-lang-{lang},{dlclients.APART_TAG}",
                                    category=target["category"])
            for h in mine:
                r = taken[h.lower()]
                remember_grab(entry, r, user_id, folder, lang, override)
                if r.title in skipped:
                    skipped.remove(r.title)
                added.append(r.title)
        except httpx.HTTPError as exc:
            log.warning("tags: %s", exc)
            for title in {taken[h.lower()].title for h in mine} & set(skipped):  # not taken: neither started nor there
                skipped.remove(title)
                errors.append({"title": title, "error": dlclients.client_words(exc)[1]})
    if added or mine:
        wake_scanner()
    return {"added": added, "skipped": skipped, "moved": len(stray), "errors": errors, "folder": folder}


# A download counts as stalled after this long without a single byte. Rare series often wait hours for a seed.
STALL_AFTER = float(os.environ.get("STALL_HOURS", "6")) * 3600
DEAD_AFTER = {"metaDL": float(os.environ.get("STALL_METADATA_HOURS", "1")) * 3600,
              dlclients.USENET_FAILED: 0}  # a usenet client gave up on the job: replaced at once
FAILED_TTL = float(os.environ.get("BLACKLIST_DAYS", "14")) * 86400
STALLED_TAG = "lire-stalled"
watch: dict[str, dict] = {}


def torrent_tags(t) -> set:
    return {x.strip() for x in (t.get("tags") or "").split(",") if x.strip()}


def series_tag(tags):
    return next((x for x in sorted(tags) if kinds.parse_tag(x)), None)


PICKED_TAG = "lire-picked"
ARCHIVES, DOCUMENTS = (".cbz", ".cbr", ".cb7"), (".pdf", ".epub")


def twin_documents(files) -> list[int]:
    """Indexes of PDF/EPUB files that duplicate a comic archive of the same tome (same folder and name)."""
    def split(name):
        stem, dot, ext = name.lower().rpartition(".")
        return stem, f"{dot}{ext}"
    archives = {split(f["name"])[0] for f in files if split(f["name"])[1] in ARCHIVES}
    return [f.get("index", i) for i, f in enumerate(files)
            if split(f["name"])[1] in DOCUMENTS and split(f["name"])[0] in archives]


async def skip_twin_documents(torrents):
    """Once per Lire download, as soon as its file list is known: never fetch the PDF copy of a CBZ tome, and note
    the other books of the series a pack of books brings."""
    for t in torrents:
        tags = torrent_tags(t)
        if series_tag(tags) is None or PICKED_TAG in tags or t.get("progress", 0) >= 1:
            continue
        try:
            files = await svc.qbit.files(t["hash"])
            if not files:
                continue  # magnet still fetching its metadata: next pass
            book = kinds.get(CATEGORY_KIND.get(t.get("category"))).folder == kinds.AUTHOR_TITLE
            if twins := (book_tidy.extra_formats(files) if book else twin_documents(files)):
                await svc.qbit.skip_files(t["hash"], twins)
                log.info("skipped %d PDF/EPUB copies in %s", len(twins), t.get("name"))
            also = await book_packs.coming(series_tag(tags), torrent_lang(t), [f["name"] for f in files]) if book else []
            await svc.qbit.add_tags([t["hash"]], ",".join([PICKED_TAG, *also]))
        except httpx.HTTPError as exc:
            log.warning("file pick %s: %r", t.get("name"), exc)


async def entry_for_tag(tag):
    kind, ref = kinds.parse_tag(tag)
    title = ""
    if kinds.get(kind).source == kinds.QUERY:  # searched again by the title of its last grab
        with db() as con:
            row = con.execute("SELECT series FROM grabs WHERE folder IS NOT NULL AND anilist_id IS NULL "
                              "AND series IS NOT NULL ORDER BY id DESC").fetchall()
        title = next((r[0] for r in row if comics_slug(r[0]) == ref), ref.replace("-", " "))
    return await load_entry(kind, ref, title, refresh=True)


def hashless(releases, h):
    """The release of a download grabbed before Lire read the hashes itself: the only one without a hash that has the
    title of the grab."""
    with db() as con:
        row = con.execute("SELECT release FROM grabs WHERE info_hash = ? ORDER BY id DESC LIMIT 1", (h,)).fetchone()
    found = [r for r in releases if row and r.info_hash is None and r.title == row[0]]
    return found[0] if len(found) == 1 else None


def adopt_grabs(torrents):
    """Grabs recorded without a hash (their indexer gave none, and Lire did not read it itself) find their download
    again: the one torrent Lire sent for that series under that very name. In doubt, nothing is written."""
    def plain(name):
        return re.sub(r"[\W_]+", "", re.sub(r"\.(?:cb[z7r]|pdf|epub|zip|rar)$", "", (name or "").casefold()))
    with db() as con:
        grabs: dict[tuple, list] = {}
        for gid, release, folder in con.execute("SELECT id, release, folder FROM grabs WHERE info_hash IS NULL"):
            grabs.setdefault((folder, plain(release)), []).append((gid, release))
        if not grabs:
            return
        followed = {row[0] for row in con.execute("SELECT info_hash FROM grabs WHERE info_hash IS NOT NULL")}
        orphans: dict[tuple, set] = {}
        for t in torrents:
            if series_tag(torrent_tags(t)) and t["hash"].lower() not in followed:
                orphans.setdefault((series_folder(t), plain(t.get("name"))), set()).add(t["hash"].lower())
        for key, rows in grabs.items():
            found = orphans.get(key, ())
            if not key[1] or len(found) != 1:
                continue
            [h] = found
            con.executemany("UPDATE grabs SET info_hash = ? WHERE id = ?", [(h, gid) for gid, _ in rows])
            con.executemany("UPDATE history SET info_hash = ? WHERE event = 'grabbed' AND info_hash IS NULL AND release = ?",
                            [(h, release) for release in {release for _, release in rows}])
            log.info("grab %s matched to its download again", rows[0][1])


async def replace_source(info_hash: str, torrents: list | None = None, user_id=None) -> dict:
    """Replace one download by the best live release(s) covering the same volumes.

    Works for any torrent Lire added; the watchdog calls it for stalled ones. Nothing downloaded is ever deleted:
    the replaced torrent is paused and tagged 'lire-stalled' in qBittorrent, where it can be resumed or removed by
    hand, and its release is set aside for BLACKLIST_DAYS. Calling it twice is safe: volumes another torrent of
    the series already brings (an interrupted earlier replacement included) are not grabbed again.

    `torrents` is an optional qBittorrent listing to reuse instead of fetching one. Returns
    {"replaced": bool, "added": [release titles], "reason": None or one of "unknown_torrent", "not_lire",
    "unknown_release", "no_alternative"}. Upstream failures raise (httpx.HTTPError, RuntimeError)."""
    h = info_hash.lower()
    by_hash = {t["hash"].lower(): t for t in (torrents if torrents is not None else await svc.qbit.torrents())}
    t = by_hash.get(h)
    if t is None:
        return {"replaced": False, "added": [], "reason": "unknown_torrent"}
    tag, lang = series_tag(torrent_tags(t)), torrent_lang(t)
    if tag is None:
        return {"replaced": False, "added": [], "reason": "not_lire"}
    entry = await entry_for_tag(tag)
    stalled = next((r for r in entry["releases"] if r.info_hash == h), None) or hashless(entry["releases"], h)
    if stalled is None or not stalled.volumes:
        return {"replaced": False, "added": [], "reason": "unknown_release"}
    added, links, dead = [], {}, failed_hashes()
    while True:  # planned again when a pick without a hash turns out to be a torrent already here or set aside
        releases = [r for r in in_lang(entry["releases"], lang) if not r.reject and r.info_hash != h]
        coming = [r for r in releases if r.info_hash in by_hash and STALLED_TAG not in torrent_tags(by_hash[r.info_hash])]
        missing = {v for v in stalled.volumes if v >= 1} - set().union(*[r.volumes for r in coming])
        if not missing:
            break
        others = [r for r in releases if r.info_hash not in dead and r.info_hash not in by_hash]
        everything = set().union(*[r.volumes for r in others], missing)
        plan = build_plan(others, stalled.variant, owned=everything - missing)
        if not plan.picks:
            return {"replaced": False, "added": [], "reason": "no_alternative"}
        for r in [r for r, _ in plan.picks if r.info_hash is None]:
            links[id(r)] = await svc.fetch_torrent(r.raw["downloadUrl"])
            learn_hash(r, links[id(r)])
        if any(r.info_hash and (r.info_hash in dead or r.info_hash in by_hash) for r, _ in plan.picks):
            continue
        for r in {r.info_hash or id(r): r for r, _ in plan.picks}.values():
            await add_release(entry, r, None, lang, fetched=links.get(id(r)))
            added.append(r.title)
        break
    await svc.qbit.stop([t["hash"]])
    await svc.qbit.add_tags([t["hash"]], STALLED_TAG)
    with db() as con:
        con.execute("DELETE FROM failed WHERE created_at <= ?", (time.time() - FAILED_TTL,))
    activity.block(h, stalled.title, user_id, reason="replaced" if user_id else "stalled", t=t)
    log.info("paused stalled %r, replaced by %s", stalled.title, added)
    return {"replaced": True, "added": added, "reason": None}


async def watchdog(torrents):
    """Replace downloads that stopped moving. Torrents paused by hand or already replaced are left alone."""
    now = time.time()
    alive = set()
    for t in torrents:
        tags = torrent_tags(t)
        h = t["hash"].lower()
        if (series_tag(tags) is None or t.get("progress", 0) >= 1 or STALLED_TAG in tags
                or t.get("state") in ("pausedDL", "stoppedDL")):
            continue
        alive.add(h)
        w = watch.setdefault(h, {"progress": t.get("progress", 0), "since": now, "retry": 0})
        if t.get("state") == "queuedDL":
            await svc.qbit.top_priority([t["hash"]])
            w["since"] = now
            continue
        if t.get("progress", 0) > w["progress"] + 0.0005 or t.get("dlspeed", 0) > 0:
            w.update(progress=t.get("progress", 0), since=now)
            continue
        limit = DEAD_AFTER.get(t.get("state"), STALL_AFTER)
        if now - w["since"] < limit or now < w["retry"]:
            continue
        first = not w["retry"]
        try:
            replaced = (await replace_source(t["hash"], torrents))["replaced"]  # tells the admins it was set aside
        except Exception as exc:
            log.warning("watchdog %s: %r", t.get("name"), exc)
            replaced = False
        if first:  # once per stalled download; the admins only hear of it when nothing could replace it
            events.emit("failed", series=series_folder(t), release=t.get("name"), info_hash=h, lang=torrent_lang(t),
                        kind=CATEGORY_KIND.get(t.get("category")), reason="stalled", state=t.get("state"),
                        hours=round((now - w["since"]) / 3600, 1), admins=not replaced, link="#/activite")
        if replaced:
            watch.pop(h, None)
        else:
            w["retry"] = now + max(3600, STALL_AFTER)
    for h in set(watch) - alive:
        watch.pop(h, None)


STATE_CODES = {
    "downloading": "downloading", "forcedDL": "downloading", "metaDL": "searching", "stalledDL": "waiting",
    "queuedDL": "queued", "checkingDL": "checking", "checkingUP": "checking", "pausedDL": "paused",
    "stoppedDL": "paused", "moving": "moving", "error": "error", "missingFiles": "missing",
    dlclients.USENET_FAILED: "error", dlclients.OFFLINE: "offline",
}
_shelved: dict[tuple, tuple[float, set]] = {}


async def shelved_folders(kind, lang=DEFAULT_LANG):
    """Folders the index reader has already indexed on one shelf, and the ones above them, refreshed every 8 seconds.
    None when it cannot tell: it does not answer, never lists this kind (audiobooks), or its library stands on another
    path than Settings say."""
    if kinds.get(kind).library == kinds.NO_LIBRARY:
        return None
    hit = _shelved.get((kind, lang))
    if hit and time.time() - hit[0] < 8:
        return hit[1]
    sh, rd = shelf(kind, lang), readers.index()
    folders = set()
    try:
        lib = await rd.library(rd.lib_name(sh))
        if lib and readers.misplaced(rd, sh):
            return None
        if lib:
            for s in await rd.recent_series(limit=EVERY_SERIES, library_id=lib):
                parts = readers.folder_of(rd, sh, s).split("/")
                folders |= {"/".join(parts[:n]) for n in range(kinds.get(kind).depth, len(parts) + 1)}
    except httpx.HTTPError:
        return hit[1] if hit else None
    _shelved[(kind, lang)] = (time.time(), folders)
    return folders


def landed(folder, kind, known) -> bool:
    """True when the reader shows the folder of a download: itself, or for one book of a saga
    ('<Author>/<Series>/<NN> - <Title>') the saga it is listed under."""
    return folder in known or "/".join(folder.split("/")[:kinds.get(kind).depth]) in known


@app.get("/api/downloads")
async def downloads():
    import completed
    torrents = [t for t in await svc.qbit.torrents(sort="added_on", reverse="true") if t.get("category") in CATEGORY_KIND]
    groups: dict[tuple, dict] = {}
    late = completed.lately(monitor.ARRIVING)
    for t in torrents:
        folder, lang = series_folder(t), torrent_lang(t)
        g = groups.setdefault((folder, lang), {"folder": folder, "kind": CATEGORY_KIND[t["category"]], "lang": lang,
                                               "cover": None, "mine": False, "recent": False, "pending": False, "size": 0, "done": 0, "speed": 0, "items": [], "added": 0, "eta": 0})
        progress = t.get("progress", 0)
        g["mine"] |= "lire" in torrent_tags(t)
        pending = completed.pending(t, torrent_tags(t))  # "awaiting" as in Activity, "importing" once they are here
        g["pending"] |= pending
        g["recent"] |= (not 0 < (t.get("completion_on") or 0) < time.time() - monitor.ARRIVING
                        or (dlclients.PLACED_TAG in torrent_tags(t) and t["hash"].lower() in late))
        g["size"] += t.get("size", 0)
        g["done"] += t.get("size", 0) * progress
        g["speed"] += t.get("dlspeed", 0)
        g["added"] = max(g["added"], t.get("added_on", 0))
        if progress < 1 and 0 < t.get("eta", 0) < 8640000:
            g["eta"] = max(g["eta"], t["eta"])
        state = "done" if progress >= 1 and t.get("state") != "moving" else STATE_CODES.get(t.get("state"), "waiting")
        state = "awaiting" if pending and t.get("awaiting") else state
        state = "error" if t.get("problem") else state
        g["items"].append({"name": t["name"], "progress": round(progress, 4), "state": state,
                           "speed": t.get("dlspeed", 0), "size": t.get("size", 0), "seeds": t.get("num_seeds", 0)})
    shelved = {key: await shelved_folders(*key) for key in {(g["kind"], g["lang"]) for g in groups.values()}}
    out = []
    for g in groups.values():
        g["progress"] = round(g["done"] / g["size"], 4) if g["size"] else 0
        states = {i["state"] for i in g["items"]}
        if g["progress"] >= 1:
            known = shelved.get((g["kind"], g["lang"]))
            # Only what Lire started is on its way to the library: it neither moves nor announces other torrents.
            # Past the time a reader takes to index it, it is not on its way any more (renamed since, for one).
            waited = g["mine"] and g["recent"] and known is not None and not landed(g["folder"], g["kind"], known)
            g["status"] = ("awaiting" if g["pending"] and states & {"awaiting", "error"}
                           else "importing" if waited or g["pending"] else "done")
        else:
            g["status"] = ("moving" if "moving" in states else "downloading" if g["speed"] > 0
                           else "searching" if states == {"searching"} else "waiting")
        g["cover"] = await art.cover_for(g["kind"], g["lang"], g["folder"])
        del g["done"], g["mine"], g["recent"], g["pending"]
        out.append(g)
    out.sort(key=lambda g: (g["status"] == "done", g["progress"] >= 1, -g["added"]))
    return {"groups": out, "offline": svc.qbit.offline()}




def under_way(s) -> bool:
    return progress_view(s, None, "")["status"] == "reading"


async def reading_states(series_list, api_key, rd):
    """Where this person stands in each (series, library id); None for one the reader does not answer about."""
    gate = asyncio.Semaphore(6)

    async def one(s, lib):
        async with gate:
            try:
                return await rd.reading_state(s, lib, api_key)
            except (httpx.HTTPError, KeyError):
                return None

    return await asyncio.gather(*(one(s, lib) for s, lib in series_list))


def progress_view(s, state, web):
    pages, read = s.get("pages") or 0, s.get("pagesRead") or 0
    status = "done" if pages and read >= pages else "reading" if read else "new"
    out = {"status": status, "volume": None, "page": 0, "pages": 0, "read_url": None, "cover": None}
    if state:
        if (state.get("of") or {}).get("id") is not None:  # the volume to pick up, for its own artwork
            out["cover"] = readers.volume_cover_url(state["of"], s.get("reader"))
        out.update(volume=state["volume"], page=state["page"], pages=state["pages"], read_url=f"{web}{state['path']}")
    return out


EVERY_SERIES = 100_000  # asked of a reader when the whole library is meant
POSITIONS = 60  # series whose exact position is read at once: each costs the reader a call or more


@app.get("/api/library")
async def library(request: Request, kind: str = kinds.DEFAULT):
    """Every series of one kind, all languages together, as the reader this person reads in lists them; each card
    knows its library and language. The listing says what is unread, under way or finished; the volume and page come
    with the first ones only (one more question to the reader per series), GET /api/library/positions has the others."""
    user, kind = request.state.user, kinds.pick(kind)
    rd = readers.for_kind(user, kind)
    key = readers.key_of(user, rd)
    items = []
    try:
        web = await rd.web_base()
        for lang in LANGS:
            sh = shelf(kind, lang)
            lib = await rd.library(rd.lib_name(sh))
            if not lib:
                continue
            items += [(s, lib, lang) for s in await rd.recent_series(limit=EVERY_SERIES, library_id=lib, api_key=key)]
        items.sort(key=lambda it: it[0].get("lastChapterAdded") or "", reverse=True)
        first = [(s, lib) for s, lib, _ in items[:POSITIONS] if under_way(s)] if key else []
        states = dict(zip([str(s["id"]) for s, _ in first], await reading_states(first, key, rd)))
    except httpx.HTTPError as exc:
        raise reader_down(rd, exc) from exc
    return {"can_delete": user["role"] == "admin", "same_app": web.startswith("/"), "kind": kind,
            "has_kavita": bool(key), "reader": {"name": rd.name, "label": rd.label},
            "series": [{"id": s["id"], "name": s["name"], "pages": s.get("pages", 0), "lib": lib,
                        "lang": None if lang == DEFAULT_LANG else lang,
                        "read": s.get("pagesRead", 0) if key else 0, "added": s.get("lastChapterAdded"),
                        "cover": readers.cover_url(s), "url": f"{web}{rd.series_path(lib, s['id'])}",
                        "progress": progress_view(s if key else {**s, "pagesRead": 0}, states.get(str(s["id"])), web)}
                       for s, lib, lang in items]}


@app.get("/api/library/positions")
async def library_positions(request: Request, ids: str = ""):
    """{series id: progress} of the series on screen (`ids`, comma separated, POSITIONS at most): the volume and page
    this person is at. A series the reader does not give is left out."""
    user = request.state.user
    rd = readers.by_id(user, ids.split(",")[0])  # one page, one kind: all of the same reader
    key, gate = readers.key_of(user, rd), asyncio.Semaphore(6)
    if not key:
        return {"positions": {}}

    async def one(series_id):
        async with gate:
            try:
                return await rd.series(series_id, key)
            except httpx.HTTPStatusError:  # gone, or not in this person's libraries
                return None

    try:
        web = await rd.web_base()
        asked = [i for i in dict.fromkeys(ids.split(",")) if rd.valid_id(i)][:POSITIONS]
        found = [s for s in await asyncio.gather(*(one(i) for i in asked)) if s]
    except httpx.HTTPError as exc:
        raise reader_down(rd, exc) from exc
    states = await reading_states([(s, s.get("libraryId")) for s in found], key, rd)
    return {"positions": {str(s["id"]): progress_view(s, state, web) for s, state in zip(found, states)}}


@app.get("/api/continue")
async def continue_reading(request: Request):
    """What this person is in the middle of: the reader's own "On deck", each card opening the reader at the right
    page, mixed with the audiobooks they are listening to in Audiobookshelf (most recent first)."""
    user = request.state.user
    reading = await reading_deck(user)
    try:
        heard = await books.listening_cards(user)
    except httpx.HTTPError as exc:  # listening is a bonus: the reading cards still show
        log.info("audiobookshelf progress: %r", exc)
        heard = []
    return {"series": books.mix_deck(reading, heard)}


async def reading_deck(user) -> list:
    """The deck of each reader this person reads in. One that is silent does not hide what the other says."""
    mine = [(rd, only) for rd, only in readers.all_for(user) if readers.key_of(user, rd)]
    found = await asyncio.gather(*(one_deck(user, rd, only) for rd, only in mine), return_exceptions=True)
    decks = [deck for deck in found if not isinstance(deck, Exception)]
    for exc in found:
        if isinstance(exc, Exception):
            if not decks or not isinstance(exc, ServiceDown):
                raise exc
            log.warning("continue reading, without one reader: %r", exc)
    if len(decks) < 2:
        return decks[0] if decks else []
    return sorted((card for deck in decks for card in deck), key=lambda card: -books.moment(card["at"]))


async def one_deck(user, rd, only) -> list:
    key = readers.key_of(user, rd)
    try:
        libs = {}
        for sh in shelves():
            lib = await rd.library(rd.lib_name(sh)) if sh["kind"] in only else None
            if lib:
                libs[lib] = sh
        deck = [s for s in await rd.on_deck(key, libs) if s.get("libraryId") in libs] if libs else []
        states = await asyncio.gather(*(rd.reading_state(s, s["libraryId"], key) for s in deck),
                                      return_exceptions=True)
        web = await rd.web_base()
    except httpx.HTTPError as exc:
        raise reader_down(rd, exc) from exc
    out = []
    for s, state in zip(deck, states):
        if isinstance(state, Exception):
            state = None
        sh = libs[s["libraryId"]]
        out.append({"id": s["id"], "name": s["name"], "kind": sh["kind"], "lib": s["libraryId"],
                    "lang": None if sh["lang"] == DEFAULT_LANG else sh["lang"],
                    "pages": s.get("pages", 0), "read": s.get("pagesRead", 0), "cover": readers.cover_url(s),
                    "progress": progress_view(s, state, web), "at": s.get("latestReadDate")})
    return out


@app.get("/api/discover")
async def discover(kind: str = kinds.DEFAULT):
    kind = kinds.pick(kind)
    if kinds.get(kind).source == kinds.OPENLIBRARY:
        return await books.discover(kind)
    if kinds.get(kind).source == kinds.WIKIDATA:  # magazines: the free ones (their search tab has its own rows)
        return {"free": [{k: p[k] for k in ("ref", "title", "publisher", "lang")} for p in magazines.FREE_PICKS]}
    if kinds.get(kind).source not in (kinds.QUERY, kinds.ANILIST):  # no other source yet
        return {}
    if kinds.get(kind).source == kinds.QUERY:  # no catalogue: curated picks and the latest uploads
        picks = [{**p, "cover": f"/api/picks/cover?id={p['cover']}"} for p in svc.COMICS_PICKS]
        try:
            news = await svc.latest_releases(kinds.get(kind).categories)
        except httpx.HTTPError as exc:
            log.warning("latest releases: %s", exc)
            return {"picks": picks, "news": [], "news_error": "prowlarr_down"}
        return {"picks": picks, "news": news}
    try:
        trending, popular = await asyncio.gather(svc.discover("trending"), svc.discover("popular"))
    except httpx.HTTPError as exc:
        raise ServiceDown("anilist_down", exc) from exc
    return {"trending": trending, "popular": popular}


details_cache: dict[str, tuple[float, dict]] = {}


async def anilist_id_for(series):
    folder = (series.get("folderPath") or "").rstrip("/").split("/")[-1]
    with db() as con:
        row = con.execute("SELECT anilist_id FROM grabs WHERE folder = ? ORDER BY id DESC LIMIT 1", (folder,)).fetchone()
    if row:
        return row[0]
    results = await svc.search_series(series["name"])
    return results[0]["id"] if results else None


async def series_details(series):
    cache_key = f"{series.get('reader') or 'kavita'}:{series['id']}"
    hit = details_cache.get(cache_key)
    if hit and time.time() - hit[0] < 86400:
        return hit[1]
    info = {"title": series["name"], "synopsis": "", "synopsis_lang": "fr", "authors": [], "year": None,
            "status": None, "volumes": None, "anilist_id": None}
    try:
        aid = await anilist_id_for(series)
        if aid:
            card = await svc.series_card(aid)
            try:
                fr_titles, _ = await svc.french_titles(card)
                synopsis = await svc.french_synopsis(card)
            except httpx.HTTPError as exc:  # shown without them this once, not kept
                log.warning("french titles of %s: %s", aid, upstream.brief(exc))
                fr_titles, synopsis, cache_key = [], "", None
            info.update(title=fr_titles[0] if fr_titles else series["name"], authors=card["authors"],
                        year=card["year"], status=card["status"], volumes=card["volumes"], anilist_id=aid,
                        synopsis=synopsis or card["description"], synopsis_lang="fr" if synopsis else "en",
                        synopsis_en=card["description"])
    except httpx.HTTPError as exc:
        log.warning("details %s: %s", series["name"], exc)
        return info
    if cache_key:
        details_cache[cache_key] = (time.time(), info)
    return info


translating: set[str] = set()


def cached_translation(key):
    with db() as con:
        row = con.execute("SELECT text FROM translations WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


async def translate_in_background(key, text, lang):
    if key in translating:
        return
    translating.add(key)
    try:
        out = await svc.translate(text, lang)
        if out:
            with db() as con:
                con.execute("INSERT OR REPLACE INTO translations (key, text, created_at) VALUES (?,?,?)",
                            (key, out, time.time()))
    finally:
        translating.discard(key)


def localized_synopsis(info, lang):
    """Synopsis in the reader's language: native source first, cached local translation next."""
    if lang != "fr" and info.get("synopsis_en"):  # the other languages start from the English text, not the French one
        info = {**info, "synopsis": info["synopsis_en"], "synopsis_lang": "en"}
    if info.get("synopsis_lang") == lang or not info.get("synopsis"):
        return info.get("synopsis", ""), info.get("synopsis_lang", lang), False
    key = f"{lang}:{hashlib.sha1(info['synopsis'].encode()).hexdigest()}"
    done = cached_translation(key)
    if done:
        return done, lang, False
    if svc.OLLAMA_URL:
        asyncio.create_task(translate_in_background(key, info["synopsis"], lang))
        return info["synopsis"], info["synopsis_lang"], True
    return info["synopsis"], info["synopsis_lang"], False


def user_reader(request: Request, series_id: str):
    """(reader, key) for a series id of a reader this person reads in; 404 for an id it cannot have made."""
    user = request.state.user
    rd = readers.by_id(user, series_id)
    if not rd.valid_id(series_id):
        raise HTTPException(404)
    return rd, readers.key_of(user, rd)


def library_shelf(rd, series, kind):
    """The shelf (kind and language) a series of a reader stands on, from its folder."""
    path = (series.get("folderPath") or "").rstrip("/") + "/"
    found = [sh for sh in shelves() if sh["kind"] == kind and path.startswith(rd.root(sh).rstrip("/") + "/")]
    return max(found, key=lambda sh: len(rd.root(sh)), default=shelf(kind))


@app.get("/api/library/{series_id}/details")
async def library_details(series_id: str, request: Request, kind: str = kinds.DEFAULT):
    rd, key = user_reader(request, series_id)
    try:
        series = await rd.series(series_id, key)
        if not key:
            series = {**series, "pagesRead": 0}
        lib = series.get("libraryId") or await rd.library(rd.lib_name(shelf(kind)))
        state = (await reading_states([(series, lib)], key, rd))[0] if key else None
        web = await rd.web_base()
    except httpx.HTTPError as exc:
        raise reader_down(rd, exc) from exc
    info = await series_details(series) if kind in kinds.by_source(kinds.ANILIST) else {
        "title": series["name"], "synopsis": "", "synopsis_lang": "fr", "authors": [], "year": None,
        "status": None, "volumes": None, "anilist_id": None}
    synopsis, synopsis_lang, pending = localized_synopsis(info, i18n.lang.get())
    info = {**info, "synopsis": synopsis, "synopsis_lang": synopsis_lang, "translating": pending}
    info.pop("synopsis_en", None)
    listen = await books.listen_link(series, rd) if kind == "book" else None  # its audiobook, when there is one
    return {**info, "id": series["id"], "name": series["name"], "pages": series.get("pages", 0),
            "cover": readers.cover_url(series), "url": f"{web}{rd.series_path(lib, series['id'])}",
            "reader": {"name": rd.name, "label": rd.label}, "progress": progress_view(series, state, web),
            "listen": listen, **await art.shelf_around(rd, series, library_shelf(rd, series, kind), info, request.state.user)}


def _within(path: str, base: str) -> bool:
    path = (path or "").rstrip("/")
    return path == base or path.startswith(base + "/")


async def strangers_in(rd, paths, target, rel) -> list[str]:
    """What the folder of a series holds that is not this series, by its name, then by the files its reader lists."""
    titles = [target.get(k) for k in ("name", "localizedName", "originalName")] + list(target.get("alternates") or [])
    for row in monitor.series_rows("WHERE kind = ? AND lang = ? AND folder = ?", (paths["kind"], paths["lang"], rel)):
        titles += [row["title"], *(row["names"] or [])]
    names = [n for n in dict.fromkeys(titles) if n and alias_tokens(n)]
    folder, author = paths["local"] / rel, None
    if kinds.get(paths["kind"]).depth > 1:  # '<Author>/<Title>'
        author = rel.split("/")[0]
        names += [rel.split("/")[-1]] if "/" in rel else []
    found = await asyncio.to_thread(tidy.strangers, folder, names, author)
    if found:
        base = f"{rd.root(paths).rstrip('/')}/{rel}/"
        try:
            files = [f.get("filePath") or "" for v in await rd.volumes(target["id"])
                     for c in v.get("chapters") or [] for f in c.get("files") or []]
        except httpx.HTTPError as exc:
            log.warning("delete %s: its files are not known: %r", rel, exc)
            return found
        ours = frozenset(unicodedata.normalize("NFC", f.removeprefix(base)) for f in files if f.startswith(base))
        found = await asyncio.to_thread(tidy.strangers, folder, names, author, ours)
    return found


def room(path: Path) -> int:
    """The bytes freed when a file or a folder goes: not a file with another hard link, nor what a link leads to."""
    stats = [p.lstat() for p in (path.rglob("*") if path.is_dir() else [path] if path.exists() else [])]
    return sum(s.st_size for s in stats if S_ISREG(s.st_mode) and s.st_nlink == 1)


@app.delete("/api/admin/library/{series_id}")
async def delete_series(series_id: str, request: Request, kind: str = kinds.DEFAULT, lang: str = ""):
    """Delete a series from the disk (its torrents too); the id is the one the admin's reader showed. Everything is
    checked before anything goes: the folder must be the series' own, in the reader's whole listing and on the disk.
    Never while files are being moved or copied: they would bring the folder back."""
    return await tidy.guarded(remove_series(series_id, request, kind, lang))


async def remove_series(series_id, request, kind, lang):
    paths = shelf(kinds.pick(kind), pick_lang(lang))
    rd, _ = user_reader(request, series_id)
    try:
        target = await rd.series(series_id)
        lib_id = await rd.library(rd.lib_name(paths))
        listed = await rd.recent_series(limit=EVERY_SERIES, library_id=lib_id)  # all of them: any may share the folder
    except httpx.HTTPError as exc:
        raise reader_down(rd, exc) from exc
    inside = (target.get("folderPath") or "").startswith(rd.root(paths).rstrip("/") + "/")
    rel = readers.folder_of(rd, paths, target) if inside else ""
    if not rel or any(part in ("", ".", "..") for part in rel.split("/")) \
            or str(series_id) not in {str(s["id"]) for s in listed}:  # a listing without it is not the whole one
        raise HTTPException(400, tr("not_in_library"))
    neighbours = [s["name"] for s in listed if str(s["id"]) != str(series_id)
                  and _within(readers.folder_of(rd, paths, s), rel)]
    local_root, local = paths["local"].resolve(), paths["local"] / rel
    if any((paths["local"] / part).is_symlink() for part in [rel, *map(str, PurePosixPath(rel).parents)][:-1]) \
            or local_root not in local.resolve().parents:  # a link leads to files kept elsewhere
        raise HTTPException(409, tr("path_refused"))
    if not neighbours and rel.count("/") + 1 < kinds.get(paths["kind"]).depth and local.is_dir():
        # An author's folder, not the book's: what else it holds (an audiobook, a book not indexed yet) must stay.
        neighbours = sorted(p.name for p in local.iterdir() if p.is_dir())
    if not neighbours and local.is_dir():  # what no reader lists yet, or lists elsewhere, only the disk tells
        neighbours = await strangers_in(rd, paths, target, rel)
    if neighbours:
        raise HTTPException(409, tr("shared_folder", folder=rel, names=", ".join(neighbours[:3])))

    save_path = f"{paths['save'].rstrip('/')}/{rel}"
    torrents = [t for t in await svc.qbit.torrents()
                if _within(t.get("save_path"), save_path) or _within(t.get("content_path"), save_path)]
    alone = local.is_dir()  # before the download client empties it
    own = [t for t in torrents if not t.get("apart")]
    freed = sum(t.get("size", 0) for t in own)
    if len(own) < len(torrents):  # copied from a completed folder: only the disk tells what goes
        try:
            freed = await asyncio.to_thread(room, local)
        except OSError as exc:
            log.warning("delete %s: %r", rel, exc)
            raise HTTPException(409, tr("up_readonly")) from exc
    if torrents:
        await svc.qbit.delete([t["hash"] for t in torrents])

    for _ in range(20 if own else 0):
        if not local.exists() or (local.is_dir() and not any(local.rglob("*.*"))):
            break
        await asyncio.sleep(0.5)
    try:
        if local.is_dir():
            await asyncio.to_thread(shutil.rmtree, local)
        else:  # Komga's one-shots: the series is one file of a folder it shares, only that file goes
            local.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("delete %s: %r", rel, exc)
        raise HTTPException(409, tr("up_readonly")) from exc
    for above in local.parents if alone else ():  # the author's folder goes with their last book
        if above.resolve() == local_root or not above.is_dir() or any(above.iterdir()):
            break
        above.rmdir()
    for each in readers.configured():
        try:
            await each.scan_library(each.lib_name(paths))
        except httpx.HTTPError as exc:
            log.warning("%s scan after delete: %s", each.name, exc)
    cache.clear()
    log.info("series %s (%s) deleted by %s, %d torrents", target.get("name"), rel,
             request.state.user["username"], len(torrents))
    events.emit("deleted", series=target.get("name"), user_id=request.state.user["id"], kind=kind,
                lang=pick_lang(lang), folder=rel, torrents=len(torrents), freed=freed)
    return {"name": target.get("name"), "torrents": len(torrents), "freed": freed}


class NewUser(BaseModel):
    username: str = Field(min_length=2, max_length=31)


@app.get("/api/admin/users")
async def list_users():
    with db() as con:
        rows = con.execute("""SELECT u.id, u.username, u.role, u.created_at,
                              (SELECT COUNT(*) FROM grabs g WHERE g.user_id = u.id)
                              FROM users u ORDER BY u.created_at""").fetchall()
    return {"users": [{"id": r[0], "username": r[1], "role": r[2], "created_at": r[3], "grabs": r[4]} for r in rows]}


async def sso_link(username: str):
    """Sign-in account at the identity provider and a one-time enrolment link (None when not configured)."""
    if not svc.pocket.enabled:
        return None, None
    try:  # the same placeholder email is the twin account's in Kavita and in Komga: one identity, three accounts
        user = await svc.pocket.ensure_user(username, svc.kavita_email(username))
        with db() as con:  # Pocket ID uses the user id as `sub`: an admin-made account is linked from the start
            con.execute("UPDATE OR IGNORE users SET oidc_sub = ?, sso_legacy = 0 WHERE username = ? "
                        "AND role != 'admin'", (user["id"], username))
        return await svc.pocket.login_link(user["id"]), None
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("sso account %s: %s", username, exc)
        return None, tr("sso_user_failed")


@app.post("/api/admin/users")
async def create_user(body: NewUser):
    username = body.username.strip().lower()
    if not USERNAME_RE.match(username):
        raise HTTPException(400, tr("bad_username"))
    with db() as con:
        if con.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            raise HTTPException(409, tr("user_exists", name=username))
    password = new_password()
    keys, notes = {}, []
    for rd in readers.configured():  # a twin account in every reader, with the same password
        try:
            keys[rd.name] = await rd.create_user(username, password)
        except httpx.HTTPStatusError as exc:
            notes.append(tr("reader_user_failed", reader=rd.label))
            log.warning("%s user %s: %s %s", rd.name, username, exc.response.status_code, exc.response.text[:200])
        except httpx.HTTPError as exc:
            notes.append(tr("reader_user_failed", reader=rd.label))
            log.warning("%s user %s: %r", rd.name, username, exc)
    with db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at, kavita_key, komga_key) VALUES (?,?,?,?,?,?)",
                    (username, hash_password(password), "member", time.time(), keys.get("kavita"), keys.get("komga")))
    link, sso_note = await sso_link(username)
    return {"username": username, "password": password, "kavita_note": " ".join(notes) or None, "sso_link": link,
            "sso_note": sso_note, "readers": [r.label for r in readers.configured()]}


@app.post("/api/admin/users/{uid}/sso-link")
async def user_sso_link(uid: int):
    user = get_user_by_id(uid)
    if not user:
        raise HTTPException(404, tr("no_such_user"))
    if not svc.pocket.enabled:
        raise HTTPException(404)
    link, note = await sso_link(user["username"])
    if not link:
        raise HTTPException(502, note)
    return {"username": user["username"], "sso_link": link}


@app.post("/api/admin/users/{uid}/password")
async def reset_user_password(uid: int):
    user = get_user_by_id(uid)
    if not user:
        raise HTTPException(404, tr("no_such_user"))
    password = new_password()
    notes = []
    for rd in readers.configured():  # the twin accounts follow, so the same password keeps opening every reader
        try:
            await rd.set_password(user["username"], password)
            key = await rd.login_key(user["username"], password)
        except httpx.HTTPError:
            notes.append(tr("reader_password_kept", reader=rd.label))
            continue
        if key:
            store_key(uid, rd.name, key)
    with db() as con:
        con.execute("UPDATE users SET pw_hash = ?, session_version = session_version + 1 WHERE id = ?",
                    (hash_password(password), uid))
    return {"username": user["username"], "password": password, "kavita_note": " ".join(notes) or None}


@app.delete("/api/admin/users/{uid}")
async def delete_user(uid: int, request: Request):
    user = get_user_by_id(uid)
    if not user:
        raise HTTPException(404, tr("no_such_user"))
    if user["id"] == request.state.user["id"] or user["role"] == "admin":
        raise HTTPException(400, tr("keep_admin"))
    kept = []  # where this person can still sign in
    for rd in readers.configured():
        try:
            if rd.name == "komga":
                gone = await rd.delete_user(user["username"], user["komga_twin"])
                theirs = user["sso_email"] if user["sso_email"] != user["komga_twin"] else None
                gone = gone and not (theirs and await rd.find_user(theirs))
            else:
                gone = await rd.delete_user(user["username"])
        except httpx.HTTPError as exc:
            log.warning("%s account removal %s: %r", rd.name, user["username"], exc)
            gone = False
        if not gone:
            kept.append(rd.label)
    if audiobookshelf.client.configured:
        try:
            if user["abs_id"]:  # only the twin Lire made, never an account found there
                await audiobookshelf.client.delete_user(user["abs_id"])
            elif await audiobookshelf.client.find_user(user["sso_email"]):
                kept.append(audiobookshelf.client.label)
        except httpx.HTTPError as exc:
            log.warning("audiobookshelf account removal %s: %r", user["username"], exc)
            kept.append(audiobookshelf.client.label)
    if svc.pocket.enabled:
        try:
            await svc.pocket.remove(user["username"])
        except httpx.HTTPError as exc:
            log.warning("sso account removal %s: %s", user["username"], exc)
            kept.append(OIDC_NAME)
    with db() as con:
        con.execute("DELETE FROM users WHERE id = ?", (uid,))
        con.execute("DELETE FROM notifications WHERE user_id = ?", (uid,))
        con.execute("DELETE FROM connections WHERE user_id = ?", (uid,))
        con.execute("DELETE FROM author_follows WHERE user_id = ?", (uid,))  # nobody left to approve for
        paper.forget(con, uid)
    note = tr("accounts_kept", name=user["username"], services=", ".join(kept)) if kept else None
    return {"ok": True, **({"note": note} if note else {})}


def make_thumbnail(content: bytes) -> bytes:
    with Image.open(io.BytesIO(content)) as image:
        image.draft("RGB", (400, 600))  # a JPEG is decoded at a fraction of its size: originals reach 10 Mpx
        image = image.convert("RGB")
        image.thumbnail((400, 600), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        image.save(out, "WEBP", quality=80, method=5)
    return out.getvalue()


PICK_COVERS = {p["cover"] for p in svc.COMICS_PICKS}


@app.get("/api/picks/cover")
async def one_pick_cover(id: int):
    return await pick_cover(id)


@app.get("/api/picks/cover/{cover_id}")  # its address before 3.0.2
async def pick_cover(cover_id: int):
    """Open Library artwork for the curated comics, cached as WebP (only ids from the list, never an open proxy)."""
    if cover_id not in PICK_COVERS:
        raise HTTPException(404)
    path = COVER_DIR / f"ol-{cover_id}.webp"
    if not path.exists():
        try:
            thumbnail = await asyncio.to_thread(make_thumbnail, await svc.openlibrary_cover(cover_id))
        except (httpx.HTTPError, OSError) as exc:
            raise HTTPException(404) from exc
        COVER_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(thumbnail)
        tmp.replace(path)
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "public, max-age=2592000, immutable"})


def volume_view(v, has_key, reader="kavita"):
    chapters = sorted(v.get("chapters") or [], key=lambda c: c.get("minNumber") or 0)
    number = v.get("minNumber") or 0
    return {"volumeId": v["id"], "number": number if 0 < number < 100000 else None, "name": v.get("name"),
            "pages": v.get("pages", 0), "read": v.get("pagesRead", 0) if has_key else 0,
            "cover": readers.volume_cover_url(v, reader),
            "chapters": [{"id": c["id"], "pages": c.get("pages", 0)} for c in chapters]}


async def volume_list(rd, series_id, key=None):
    """The volumes of a series in the order of its shelf."""
    out = [volume_view(v, bool(key), rd.name) for v in await rd.volumes(series_id, key) if v.get("chapters")]
    out.sort(key=lambda v: (v["number"] is None, v["number"] or 0, v["name"] or ""))
    return out


@app.get("/api/library/{series_id}/volumes")
async def library_volumes(series_id: str, request: Request):
    rd, key = user_reader(request, series_id)
    try:
        volumes = await volume_list(rd, series_id, key)
        return {"looking": jackets.look(rd, series_id, volumes), "volumes": art.place_strips(series_id, rd, volumes)}
    except httpx.HTTPError as exc:
        raise reader_down(rd, exc) from exc


class OpenAt(BaseModel):
    volumeId: int | str = Field(union_mode="left_to_right")
    page: int = Field(default=1, ge=1, le=100000)


@app.post("/api/library/{series_id}/open")
async def open_at(series_id: str, body: OpenAt, request: Request):
    """Reader URL for a volume at a given page; the reader's saved position is moved there first."""
    rd, key = user_reader(request, series_id)
    try:
        series = await rd.series(series_id, key)
        volume = next((v for v in await rd.volumes(series_id, key) if str(v["id"]) == str(body.volumeId)), None)
        if volume is None or not volume.get("chapters"):
            raise HTTPException(404)
        page, chapter = body.page - 1, None
        for chapter in sorted(volume["chapters"], key=lambda c: c.get("minNumber") or 0):
            if page < (chapter.get("pages") or 0):
                break
            page -= chapter.get("pages") or 0
        if not any(c.get("pages") for c in volume["chapters"]):  # just imported, or a file it cannot open
            raise HTTPException(409, tr("volume_not_ready", reader=rd.label))
        page = max(0, min(page, (chapter.get("pages") or 1) - 1))
        if key:
            await rd.save_progress(key, series_id, series["libraryId"], volume["id"], chapter["id"], page)
        web = await rd.web_base()
        path = await rd.open_path(series, volume, chapter, page)
    except httpx.HTTPError as exc:
        raise reader_down(rd, exc) from exc
    return {"url": f"{web}{path}"}


@app.delete("/api/library/{series_id}/progress")
async def reset_progress(series_id: str, request: Request):
    """Mark a series unread for this reader only: it leaves Continue reading, the files stay."""
    rd, key = user_reader(request, series_id)
    if not key:
        raise HTTPException(409, tr("no_reader_account", reader=rd.label))
    try:
        await rd.mark_unread(series_id, key)
    except httpx.HTTPError as exc:
        raise reader_down(rd, exc) from exc
    return {"ok": True}


@app.get("/healthz")
async def healthz():
    problems = loop_problems()
    if problems:
        return JSONResponse({"ok": False, "loops": problems}, status_code=503)
    return {"ok": True}


for router in (art.router, features.router, notify.router, tidy.router, wrapped.router, anilist.router,
               anilist_progress.router, related.router, paper.router, *monitor.ROUTERS, activity.router, live.router,
               conf.router, dlclients.router, system.router, updates.router, connect.router, manual_import.router,
               uploads.router, list_import.router, *books.ROUTERS, newsstand.router, magazines.router):  # before the SPA catch-all below
    app.include_router(router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/sw.js")
async def service_worker():
    return FileResponse(STATIC / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@app.get("/manifest.webmanifest")
async def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/{path:path}")
async def spa(path: str):
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
