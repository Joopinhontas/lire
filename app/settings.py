"""Settings stored in the database, on top of the environment.

Every field has an environment variable (or none) and a built-in default. A value saved from the Settings page
overrides both until it is reset; the page always shows where the current value comes from. Secrets (passwords,
API keys of other services) are write-only: the browser only ever learns whether one is set.

Other modules read values with `get(key)`. Fields with a target are pushed into the running modules by `apply()`
(at start and after every save), so a new Prowlarr address or download client password works without a restart."""
import json
import logging
import os
import re
import time

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import kinds
import upstream
from i18n import LANGS, tr

router = APIRouter()
log = logging.getLogger("lire")


def core():
    import main
    return main


EVENTS = ("grabbed", "imported", "renamed", "failed", "blocklisted", "upgraded", "deleted", "removed",
          "request_approved", "request_refused")  # what the history records (events.emit)
ADMIN_NEWS = ("grabbed", "upgraded", "failed", "blocklisted", "request_created")  # what can ring the admins' bell
# The id of Lire's own application on AniList, through which readers send their progress. An id is public: signing in
# this way has no secret. Left empty on purpose, sending is not offered.
ANILIST_CLIENT = "62150"
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
READERS = ("kavita", "komga")

# key: (section, environment variable or None, type, default, options)
# types: str, url, path, secret, bool, int, float, csv (comma separated integers), choice (one of options)
FIELDS = {
    "media.rename": ("media", None, "bool", False, None),
    "media.pack_images": ("media", "PACK_IMAGES", "bool", True, None),
    "media.manga_save_root": ("media", "MANGA_SAVE_ROOT", "path", "/data/manga", None),
    "media.comics_save_root": ("media", "COMICS_SAVE_ROOT", "path", "/data/comics", None),
    "media.manga_kavita_root": ("media", "KAVITA_MANGA_ROOT", "path", "/manga", None),
    "media.comics_kavita_root": ("media", "KAVITA_COMICS_ROOT", "path", "/comics", None),
    "media.manga_library": ("media", "KAVITA_LIBRARY", "str", "Mangas", None),
    "media.comics_library": ("media", "KAVITA_COMICS_LIBRARY", "str", "Comics & BD", None),
    "media.kavita_url": ("media", "KAVITA_URL", "url", "", None),
    "media.kavita_key": ("media", "KAVITA_API_KEY", "secret", "", None),
    "media.default_reader": ("media", "DEFAULT_READER", "choice", "kavita", READERS),
    "media.book_reader": ("media", "BOOK_READER", "choice", "", ("", *READERS)),  # empty: the reader of everything else
    "media.komga_url": ("media", "KOMGA_URL", "url", "", None),
    "media.komga_key": ("media", "KOMGA_API_KEY", "secret", "", None),
    "media.komga_user": ("media", "KOMGA_USER", "str", "", None),
    "media.komga_password": ("media", "KOMGA_PASSWORD", "secret", "", None),
    "media.manga_komga_root": ("media", "KOMGA_MANGA_ROOT", "path", "", None),  # empty: the Kavita folder
    "media.comics_komga_root": ("media", "KOMGA_COMICS_ROOT", "path", "", None),
    "media.manga_komga_library": ("media", "KOMGA_LIBRARY", "str", "", None),  # empty: the Kavita name
    "media.comics_komga_library": ("media", "KOMGA_COMICS_LIBRARY", "str", "", None),
    # 2.6.0: books (ebooks and audiobooks share their folder) and magazines; shown once those kinds are enabled
    "media.book_save_root": ("media", "BOOKS_SAVE_ROOT", "path", "/data/books", None),
    "media.book_kavita_root": ("media", "KAVITA_BOOKS_ROOT", "path", "/books", None),
    "media.book_library": ("media", "KAVITA_BOOKS_LIBRARY", "str", "Books", None),
    "media.book_komga_root": ("media", "KOMGA_BOOKS_ROOT", "path", "", None),
    "media.book_komga_library": ("media", "KOMGA_BOOKS_LIBRARY", "str", "", None),
    "media.abs_url": ("media", "ABS_URL", "url", "", None),  # Audiobookshelf: audiobooks are listened to there
    "media.abs_key": ("media", "ABS_API_KEY", "secret", "", None),
    "media.abs_library": ("media", "ABS_LIBRARY", "str", "Audiobooks", None),
    "media.abs_root": ("media", "ABS_BOOKS_ROOT", "path", "", None),  # empty: the Kavita books folder
    "media.abs_public_url": ("media", "ABS_PUBLIC_URL", "url", "", None),  # the address browsers open; empty: abs_url
    "media.magazine_save_root": ("media", "MAGAZINES_SAVE_ROOT", "path", "/data/magazines", None),
    "media.magazine_kavita_root": ("media", "KAVITA_MAGAZINES_ROOT", "path", "/magazines", None),
    "media.magazine_library": ("media", "KAVITA_MAGAZINES_LIBRARY", "str", "Magazines", None),
    "media.magazine_komga_root": ("media", "KOMGA_MAGAZINES_ROOT", "path", "", None),
    "media.magazine_komga_library": ("media", "KOMGA_MAGAZINES_LIBRARY", "str", "", None),
    "indexers.prowlarr_url": ("indexers", "PROWLARR_URL", "url", "", None),
    "indexers.prowlarr_key": ("indexers", "PROWLARR_API_KEY", "secret", "", None),
    "indexers.search_categories": ("indexers", "PROWLARR_CATEGORIES", "csv", "7000", None),
    "indexers.manga_categories": ("indexers", "MANGA_CATEGORIES", "csv", "7030", None),
    "indexers.comics_categories": ("indexers", "COMICS_CATEGORIES", "csv", "7030", None),
    "indexers.book_categories": ("indexers", "BOOK_CATEGORIES", "csv", "7000,7020", None),
    "indexers.book_search_categories": ("indexers", "BOOK_SEARCH_CATEGORIES", "csv", "7000", None),
    "indexers.audiobook_categories": ("indexers", "AUDIOBOOK_CATEGORIES", "csv", "3030", None),
    "indexers.audiobook_search_categories": ("indexers", "AUDIOBOOK_SEARCH_CATEGORIES", "csv", "3030", None),
    "indexers.magazine_categories": ("indexers", "MAGAZINE_CATEGORIES", "csv", "7010", None),
    "indexers.magazine_search_categories": ("indexers", "MAGAZINE_SEARCH_CATEGORIES", "csv", "7010", None),
    "indexers.search_hours": ("indexers", "WANTED_SEARCH_HOURS", "float", 24.0, None),
    "indexers.search_max": ("indexers", "WANTED_SEARCH_MAX", "int", 3, None),
    "indexers.rss_minutes": ("indexers", "RSS_SYNC_MINUTES", "float", 30.0, None),
    "download.qbit_url": ("download", "QBIT_URL", "url", "", None),
    "download.qbit_user": ("download", "QBIT_USER", "str", "", None),
    "download.qbit_password": ("download", "QBIT_PASSWORD", "secret", "", None),
    "download.manga_category": ("download", None, "str", "manga", None),
    "download.comics_category": ("download", None, "str", "comics", None),
    "download.book_category": ("download", None, "str", "books", None),
    "download.audiobook_category": ("download", None, "str", "audiobooks", None),
    "download.magazine_category": ("download", None, "str", "magazines", None),
    "download.top_priority": ("download", None, "bool", True, None),
    "download.extra_tags": ("download", None, "str", "", None),
    "download.grab_max": ("download", "GRAB_MAX", "int", 60, None),
    "download.stall_hours": ("download", "STALL_HOURS", "float", 6.0, None),
    "download.blocklist_days": ("download", "BLACKLIST_DAYS", "float", 14.0, None),
    "lists.anilist_sync_hours": ("lists", "FOLLOW_INTERVAL_HOURS", "float", 12.0, None),
    "lists.anilist_client_id": ("lists", "ANILIST_CLIENT_ID", "str", ANILIST_CLIENT, None),
    "lists.google_books_key": ("lists", "GOOGLE_BOOKS_API_KEY", "secret", "", None),
    **{f"connect.{e}": ("connect", None, "bool", True, None) for e in ADMIN_NEWS},
    "connect.readers": ("connect", None, "bool", True, None),  # readers may add their own ntfy topic or Discord webhook
    "connect.reader_ntfy_server": ("connect", "READER_NTFY_SERVER", "url", "https://ntfy.sh", None),
    "general.member_approval": ("general", "MEMBER_APPROVAL", "bool", True, None),
    "general.log_level": ("general", "LOG_LEVEL", "choice", "INFO", LOG_LEVELS),
    "general.backup_every_hours": ("general", None, "float", 24.0, None),
    "general.backup_keep": ("general", None, "int", 7, None),
    "general.update_check": ("general", "UPDATE_CHECK", "bool", True, None),
    "ui.language": ("ui", None, "choice", "", ("", *LANGS)),
    "ui.date_format": ("ui", None, "choice", "short", ("short", "long", "iso")),
    "ui.first_day": ("ui", None, "choice", "monday", ("monday", "sunday")),
}
LIMITS = {"download.grab_max": (1, 400),  # as many as live.Want takes from the same page
          "download.stall_hours": (0.5, 720), "download.blocklist_days": (0, 365),
          "general.backup_every_hours": (0, 720), "general.backup_keep": (1, 100),
          "indexers.search_hours": (1, 720), "indexers.search_max": (1, 50), "indexers.rss_minutes": (5, 1440),
          "lists.anilist_sync_hours": (1, 720)}


def db():
    return core().db()


def stored() -> dict:
    with db() as con:
        return {k: json.loads(v) for k, v in con.execute("SELECT key, value FROM settings")}


def convert(key, raw):
    """Typed value of a field from a string or JSON value; ValueError when it does not fit."""
    _, _, kind, _, options = FIELDS[key]
    if kind == "bool":
        if isinstance(raw, bool):
            return raw
        if str(raw).strip().lower() in ("1", "true", "yes", "on"):
            return True
        if str(raw).strip().lower() in ("0", "false", "no", "off"):
            return False
        raise ValueError(key)
    if kind in ("int", "float"):
        value = int(raw) if kind == "int" else float(raw)
        low, high = LIMITS.get(key, (float("-inf"), float("inf")))
        if not low <= value <= high:
            raise ValueError(key)
        return value
    value = str(raw).strip()
    if len(value) > 500:
        raise ValueError(key)
    if kind == "url" and value and not re.match(r"^https?://[^\s/]+", value):
        raise ValueError(key)
    if kind == "path" and not value.startswith("/") and not (value == "" and FIELDS[key][3] == ""):
        raise ValueError(key)
    if kind == "csv" and not re.fullmatch(r"\d{1,6}(\s*,\s*\d{1,6})*", value):
        raise ValueError(key)
    if kind == "choice" and value not in options:
        raise ValueError(key)
    return value.rstrip("/") if kind in ("url", "path") and value != "/" else value


def env_value(key):
    env = FIELDS[key][1]
    if env and os.environ.get(env) not in (None, ""):
        try:
            return convert(key, os.environ[env])
        except ValueError:
            return FIELDS[key][3]
    return None


def get(key, saved=None):
    """Current value: saved override, then environment, then default."""
    saved = stored() if saved is None else saved
    if key in saved:
        return saved[key]
    value = env_value(key)
    return FIELDS[key][3] if value is None else value


def put(values: dict):
    """Save overrides (None removes one). Raises ValueError naming the first field that does not fit."""
    rows = []
    for key, raw in values.items():
        if key not in FIELDS:
            raise ValueError(key)
        rows.append((key, None if raw is None else json.dumps(convert(key, raw))))
    with db() as con:
        for key, value in rows:
            if value is None:
                con.execute("DELETE FROM settings WHERE key = ?", (key,))
            else:
                con.execute("INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES (?,?,?)",
                            (key, value, time.time()))
    apply()
    if "lists.google_books_key" in values:  # new key: release dates are read again now, not hours later
        import releases_calendar
        releases_calendar.key_changed()


def put_raw(key: str, value):
    """Internal values that are not on the page (the API key hash): stored as is, no field needed."""
    with db() as con:
        if value is None:
            con.execute("DELETE FROM settings WHERE key = ?", (key,))
        else:
            con.execute("INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES (?,?,?)",
                        (key, json.dumps(value), time.time()))


def get_raw(key: str, default=None):
    value = stored().get(key)
    return default if value is None else value


def apply():
    """Push the current values into the running modules."""
    m = core()
    saved = stored()
    svc, values = m.svc, {k: get(k, saved) for k in FIELDS}
    svc.PROWLARR_URL, svc.PROWLARR_KEY = values["indexers.prowlarr_url"], values["indexers.prowlarr_key"]
    svc.PROWLARR_CATEGORIES = values["indexers.search_categories"]
    for k in kinds.KINDS.values():  # categories accepted, then searched (each kind holds parse's sets)
        for target, key in ((k.categories, f"indexers.{k.name}_categories"),
                            (k.search, f"indexers.{k.name}_search_categories")):
            if target is not None and key in values:
                target.clear()  # in place: analyse() holds these very sets as default arguments
                target.update(int(c) for c in values[key].split(","))
    import newsstand
    newsstand.widen({k for k in FIELDS if values[k] != FIELDS[k][3]})  # the press categories the indexers declare
    svc.QBIT_URL, svc.QBIT_USER, svc.QBIT_PASS = (values["download.qbit_url"], values["download.qbit_user"],
                                                  values["download.qbit_password"])
    svc.KAVITA_URL, svc.KAVITA_KEY = values["media.kavita_url"], values["media.kavita_key"]
    if str(svc.kavita.client.base_url).rstrip("/") != f"{svc.KAVITA_URL}/api":
        svc.kavita.client.base_url = f"{svc.KAVITA_URL}/api"
        svc.kavita.libraries.clear()
        svc.kavita.tokens.clear()
    import komga
    komga.KOMGA_URL, komga.KOMGA_KEY = values["media.komga_url"], values["media.komga_key"]
    komga.KOMGA_USER, komga.KOMGA_PASSWORD = values["media.komga_user"], values["media.komga_password"]
    komga.KOMGA_PUBLIC_URL = os.environ.get("KOMGA_PUBLIC_URL", "").rstrip("/") or komga.KOMGA_URL
    if str(komga.komga.client.base_url).rstrip("/") != f"{komga.KOMGA_URL}/api":
        komga.komga.client.base_url = f"{komga.KOMGA_URL}/api"
        komga.komga.libraries.clear()
        komga._web.update(at=0.0, base=None)
    import abs as audiobookshelf
    before = (audiobookshelf.ABS_URL, audiobookshelf.ABS_KEY, audiobookshelf.ABS_LIBRARY)
    audiobookshelf.ABS_URL, audiobookshelf.ABS_KEY = values["media.abs_url"], values["media.abs_key"]
    audiobookshelf.ABS_LIBRARY = values["media.abs_library"] or "Audiobooks"
    audiobookshelf.ABS_ROOT = values["media.abs_root"]
    audiobookshelf.ABS_PUBLIC_URL = values["media.abs_public_url"].rstrip("/")
    if before != (audiobookshelf.ABS_URL, audiobookshelf.ABS_KEY, audiobookshelf.ABS_LIBRARY):
        audiobookshelf.client.forget()
    m.STALL_AFTER = values["download.stall_hours"] * 3600
    m.FAILED_TTL = values["download.blocklist_days"] * 86400
    for kind in kinds.NAMES:  # a kind sharing another's folders (audiobooks) takes that kind's fields
        home = kinds.get(kind).home
        m.KINDS[kind].update(save=values[f"media.{home}_save_root"], kavita=values[f"media.{home}_kavita_root"],
                             library=values[f"media.{home}_library"], category=values[f"download.{kind}_category"],
                             komga=values[f"media.{home}_komga_root"] or values[f"media.{home}_kavita_root"],
                             komga_library=values[f"media.{home}_komga_library"] or values[f"media.{home}_library"])
    svc.MANGA_SAVE_ROOT, svc.COMICS_SAVE_ROOT = values["media.manga_save_root"], values["media.comics_save_root"]
    svc.KAVITA_MANGA_ROOT, svc.KAVITA_COMICS_ROOT = values["media.manga_kavita_root"], values["media.comics_kavita_root"]
    svc.KAVITA_LIBRARY, svc.KAVITA_COMICS_LIBRARY = values["media.manga_library"], values["media.comics_library"]
    m.CATEGORY_KIND.clear()
    m.CATEGORY_KIND.update(m.category_kinds())
    logging.getLogger("lire").setLevel(values["general.log_level"])
    import dlclients
    dlclients.apply()  # Settings > Download clients (the first qBittorrent follows the fields above)
    secrets = [values[k] for k, f in FIELDS.items() if f[2] == "secret"] + dlclients.secrets()
    secrets += [os.environ.get("OIDC_CLIENT_SECRET", ""), os.environ.get("POCKET_ID_API_KEY", "")]
    import connect
    secrets += connect.secret_values()  # bot tokens and webhook addresses of the connections
    m.redact.pattern = m.RedactSecrets(secrets).pattern


# ---------- API ----------

def field_view(key, saved):
    section, env, kind, default, options = FIELDS[key]
    from_env = env_value(key)
    value = saved[key] if key in saved else from_env if from_env is not None else default
    source = "db" if key in saved else "env" if from_env is not None else "default"
    view = {"key": key, "section": section, "type": kind, "env": env, "source": source, "options": options}
    if kind == "secret":
        view["set"] = bool(value)
    else:
        view.update(value=value, default=default, env_value=from_env)
    return view


@router.get("/api/admin/settings")
async def read_settings():
    saved = stored()
    shelves = [{"kind": sh["kind"], "lang": sh["lang"], "save": sh["save"], "kavita": sh["kavita"],
                "library": sh["library"], "komga": sh["komga"], "komga_library": sh["komga_library"],
                "local": str(sh["local"]), "exists": sh["local"].is_dir()}
               for sh in core().shelves()]
    import readers
    return {"fields": [field_view(k, saved) for k in FIELDS], "events": EVENTS, "shelves": shelves,
            "readers": readers.names()}


class Values(BaseModel):
    values: dict[str, object] = Field(max_length=120)


@router.put("/api/admin/settings")
async def save_settings(body: Values):
    """Save some fields. A secret sent empty keeps its current value; null resets a field to its default."""
    values = {k: v for k, v in body.values.items() if not (k in FIELDS and FIELDS[k][2] == "secret" and v == "")}
    try:
        put(values)
    except ValueError as exc:
        raise HTTPException(400, tr("bad_setting", field=str(exc))) from exc
    log.info("settings changed: %s", ", ".join(sorted(values)))
    return await read_settings()


@router.delete("/api/admin/settings/{key}")
async def reset_setting(key: str):
    if key not in FIELDS:
        raise HTTPException(404)
    put({key: None})
    return await read_settings()


class Probe(BaseModel):
    url: str = Field(default="", max_length=300)
    user: str = Field(default="", max_length=120)
    secret: str = Field(default="", max_length=300)


async def test_service(service: str, url: str, user: str, secret: str) -> dict:
    """{"ok", "detail"} for one service with the given values (blank ones fall back to the current settings). The answer
    is read, not only its status: a sign-in page, or another service on that port, also answers 200."""
    svc, http = core().svc, core().svc.http
    try:
        if service == "prowlarr":
            r = await http.get(f"{url}/api/v1/system/status", headers={"X-Api-Key": secret}, timeout=10)
            if r.status_code == 401:
                return {"ok": False, "detail": "key_refused"}
            r.raise_for_status()
            about = r.json()
            if not isinstance(about, dict) or not about.get("version") or about.get("appName", "Prowlarr") != "Prowlarr":
                raise upstream.BadAnswer("not Prowlarr")
            return {"ok": True, "detail": "version", "version": about["version"]}
        if service == "qbittorrent":
            async with httpx.AsyncClient(base_url=f"{url}/api/v2", timeout=10, headers={"Referer": url, **svc.UA},
                                         event_hooks=upstream.API_HOOKS) as c:
                r = await c.post("/auth/login", data={"username": user, "password": secret})
                if r.status_code in (401, 403) or r.text.strip() == "Fails.":
                    return {"ok": False, "detail": "login_refused"}
                r.raise_for_status()
                v = await c.get("/app/version")
                v.raise_for_status()
                if not re.match(r"v?\d+\.\d", v.text.strip()):
                    raise upstream.BadAnswer("not qBittorrent")
                return {"ok": True, "detail": "version", "version": v.text.strip()[:40]}
        if service in ("kavita", "komga", "audiobookshelf"):
            return reader_result(service, await probe_reader(service, url, user, secret))
    except ValueError:  # not JSON
        return {"ok": False, "detail": "not_service", "error": tr("why_page")}
    except httpx.HTTPError as exc:
        return {"ok": False, "detail": "not_service" if upstream.answered(exc) else "unreachable",
                "error": upstream.brief(exc)}
    raise HTTPException(404)


async def probe_reader(service, url, user, secret) -> dict:
    if service == "audiobookshelf":
        import abs as audiobookshelf
        return await audiobookshelf.client.probe(url, secret)
    import readers
    if service == "komga":  # an API key, or else the account and password
        return await readers.get(service).probe(url, user=user, password=get("media.komga_password"), key=secret)
    return await readers.get(service).probe(url, key=secret)


def reader_result(service, found) -> dict:
    """The answer of the Test button for a reader: reached, with the rights Lire needs, on libraries it knows. What is
    wrong with them carries the code and params of System > Health."""
    import system
    if found["state"] == "key_refused":
        return {"ok": False, "detail": "key_refused"}
    if found["state"] != "ok":
        return {"ok": False, "detail": "unreachable", "error": found.get("error", "")}
    if found.get("admin") is False:
        return {"ok": False, "detail": "not_admin", "params": {"service": service}}
    for code, params in system.library_problems(service, found.get("libraries")):
        return {"ok": False, "detail": code, "params": {"service": service, **params}}
    return {"ok": True, "detail": "version" if found.get("version") else "connected", "version": found.get("version")}


PROBE_KEYS = {"prowlarr": ("indexers.prowlarr_url", None, "indexers.prowlarr_key"),
              "qbittorrent": ("download.qbit_url", "download.qbit_user", "download.qbit_password"),
              "kavita": ("media.kavita_url", None, "media.kavita_key"),
              "komga": ("media.komga_url", "media.komga_user", "media.komga_key"),
              "audiobookshelf": ("media.abs_url", None, "media.abs_key")}


@router.post("/api/admin/settings/test/{service}")
async def test_settings(service: str, body: Probe):
    if service not in PROBE_KEYS:
        raise HTTPException(404)
    url_key, user_key, secret_key = PROBE_KEYS[service]
    try:
        url = convert(url_key, body.url) if body.url else get(url_key)
    except ValueError as exc:
        raise HTTPException(400, tr("bad_setting", field=url_key)) from exc
    if not url:
        return {"ok": False, "detail": "no_url"}
    user = body.user or (get(user_key) if user_key else "")
    return await test_service(service, url, user, body.secret or get(secret_key))


@router.get("/api/ui-settings")
async def ui_settings():
    """Display preferences every signed-in reader gets (language default, date format, first day of week)."""
    return {"language": get("ui.language"), "date_format": get("ui.date_format"), "first_day": get("ui.first_day")}
