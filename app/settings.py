"""Settings stored in the database, on top of the environment.

Every field has an environment variable (or none) and a built-in default. A value saved from the Settings page
overrides both until it is reset; the page always shows where the current value comes from. Secrets (passwords,
API keys of other services) are write-only: the browser only ever learns whether one is set.

Other modules read values with `get(key)`. Fields with a target are pushed into the running modules by `apply()`
(at start and after every save), so a new Prowlarr address or qBittorrent password works without a restart."""
import json
import logging
import os
import re
import time

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from i18n import tr

router = APIRouter()
log = logging.getLogger("lire")


def core():
    import main
    return main


EVENTS = ("grabbed", "imported", "renamed", "failed", "blocklisted", "upgraded", "deleted", "removed",
          "request_approved", "request_refused")
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")

# key: (section, environment variable or None, type, default, options)
# types: str, url, path, secret, bool, int, float, csv (comma separated integers), choice (one of options)
FIELDS = {
    "media.naming": ("media", None, "str", "{series} T{volume:00}", None),
    "media.rename": ("media", None, "bool", False, None),
    "media.cleanup_empty": ("media", None, "bool", False, None),
    "media.pack_images": ("media", "PACK_IMAGES", "bool", True, None),
    "media.manga_save_root": ("media", "MANGA_SAVE_ROOT", "path", "/data/manga", None),
    "media.comics_save_root": ("media", "COMICS_SAVE_ROOT", "path", "/data/comics", None),
    "media.manga_kavita_root": ("media", "KAVITA_MANGA_ROOT", "path", "/manga", None),
    "media.comics_kavita_root": ("media", "KAVITA_COMICS_ROOT", "path", "/comics", None),
    "media.manga_library": ("media", "KAVITA_LIBRARY", "str", "Mangas", None),
    "media.comics_library": ("media", "KAVITA_COMICS_LIBRARY", "str", "Comics & BD", None),
    "media.kavita_url": ("media", "KAVITA_URL", "url", "", None),
    "media.kavita_key": ("media", "KAVITA_API_KEY", "secret", "", None),
    "indexers.prowlarr_url": ("indexers", "PROWLARR_URL", "url", "", None),
    "indexers.prowlarr_key": ("indexers", "PROWLARR_API_KEY", "secret", "", None),
    "indexers.search_categories": ("indexers", "PROWLARR_CATEGORIES", "csv", "7000", None),
    "indexers.manga_categories": ("indexers", "MANGA_CATEGORIES", "csv", "7030", None),
    "indexers.comics_categories": ("indexers", "COMICS_CATEGORIES", "csv", "7030", None),
    "download.qbit_url": ("download", "QBIT_URL", "url", "", None),
    "download.qbit_user": ("download", "QBIT_USER", "str", "", None),
    "download.qbit_password": ("download", "QBIT_PASSWORD", "secret", "", None),
    "download.manga_category": ("download", None, "str", "manga", None),
    "download.comics_category": ("download", None, "str", "comics", None),
    "download.top_priority": ("download", None, "bool", True, None),
    "download.extra_tags": ("download", None, "str", "", None),
    "download.stall_hours": ("download", "STALL_HOURS", "float", 6.0, None),
    "download.blocklist_days": ("download", "BLACKLIST_DAYS", "float", 14.0, None),
    **{f"connect.{e}": ("connect", None, "bool", True, None) for e in EVENTS},
    "general.log_level": ("general", "LOG_LEVEL", "choice", "INFO", LOG_LEVELS),
    "general.backup_every_hours": ("general", None, "float", 24.0, None),
    "general.backup_keep": ("general", None, "int", 7, None),
    "ui.language": ("ui", None, "choice", "", ("", "fr", "en")),
    "ui.date_format": ("ui", None, "choice", "short", ("short", "long", "iso")),
    "ui.first_day": ("ui", None, "choice", "monday", ("monday", "sunday")),
}
LIMITS = {"download.stall_hours": (0.5, 720), "download.blocklist_days": (0, 365),
          "general.backup_every_hours": (0, 720), "general.backup_keep": (1, 100)}
NAME_TOKENS = re.compile(r"\{(series|volume|volume:00|volume:000|lang|kind)\}")


def db():
    con = core().db()
    con.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL)")
    return con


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
    if kind == "path" and not value.startswith("/"):
        raise ValueError(key)
    if kind == "csv" and not re.fullmatch(r"\d{1,6}(\s*,\s*\d{1,6})*", value):
        raise ValueError(key)
    if kind == "choice" and value not in options:
        raise ValueError(key)
    if key == "media.naming" and (not NAME_TOKENS.search(value) or re.search(r"\{(?!(series|volume|volume:00|volume:000|lang|kind)\})", value)):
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
    import parse
    svc.PROWLARR_URL, svc.PROWLARR_KEY = values["indexers.prowlarr_url"], values["indexers.prowlarr_key"]
    svc.PROWLARR_CATEGORIES = values["indexers.search_categories"]
    for target, key in ((parse.MANGA_CATEGORIES, "indexers.manga_categories"),
                        (parse.COMICS_CATEGORIES, "indexers.comics_categories")):
        target.clear()  # in place: analyse() holds these very sets as default arguments
        target.update(int(c) for c in values[key].split(","))
    svc.QBIT_URL, svc.QBIT_USER, svc.QBIT_PASS = (values["download.qbit_url"], values["download.qbit_user"],
                                                  values["download.qbit_password"])
    if str(svc.qbit.client.base_url).rstrip("/") != f"{svc.QBIT_URL}/api/v2":
        svc.qbit.client.base_url = f"{svc.QBIT_URL}/api/v2"
        svc.qbit.client.headers["Referer"] = svc.QBIT_URL
        svc.qbit.client.cookies.clear()
    svc.KAVITA_URL, svc.KAVITA_KEY = values["media.kavita_url"], values["media.kavita_key"]
    if str(svc.kavita.client.base_url).rstrip("/") != f"{svc.KAVITA_URL}/api":
        svc.kavita.client.base_url = f"{svc.KAVITA_URL}/api"
        svc.kavita.libraries.clear()
        svc.kavita.tokens.clear()
    m.PACK_IMAGES = values["media.pack_images"]
    m.STALL_AFTER = values["download.stall_hours"] * 3600
    m.FAILED_TTL = values["download.blocklist_days"] * 86400
    for kind in ("manga", "comics"):
        m.KINDS[kind].update(save=values[f"media.{kind}_save_root"], kavita=values[f"media.{kind}_kavita_root"],
                             library=values[f"media.{kind}_library"], category=values[f"download.{kind}_category"])
    svc.MANGA_SAVE_ROOT, svc.COMICS_SAVE_ROOT = values["media.manga_save_root"], values["media.comics_save_root"]
    svc.KAVITA_MANGA_ROOT, svc.KAVITA_COMICS_ROOT = values["media.manga_kavita_root"], values["media.comics_kavita_root"]
    svc.KAVITA_LIBRARY, svc.KAVITA_COMICS_LIBRARY = values["media.manga_library"], values["media.comics_library"]
    m.CATEGORY_KIND.clear()
    m.CATEGORY_KIND.update({k["category"]: name for name, k in m.KINDS.items()})
    logging.getLogger("lire").setLevel(values["general.log_level"])
    secrets = [values[k] for k, f in FIELDS.items() if f[2] == "secret"]
    secrets += [os.environ.get("OIDC_CLIENT_SECRET", ""), os.environ.get("POCKET_ID_API_KEY", "")]
    m.redact.pattern = m.RedactSecrets(secrets).pattern


def format_name(pattern: str, series: str, volume: int, lang: str = "fr", kind: str = "manga") -> str:
    """File name (no extension) for one volume, from a pattern like '{series} T{volume:00}'.
    Only the tokens of NAME_TOKENS are replaced (never str.format: a pattern is user input)."""
    values = {"series": series, "volume": str(volume), "volume:00": f"{volume:02d}", "volume:000": f"{volume:03d}",
              "lang": lang, "kind": kind}
    name = NAME_TOKENS.sub(lambda mt: values[mt.group(1)], pattern)
    return re.sub(r'[\\/:*?"<>|]+', " ", name).strip() or f"{series} {volume}"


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
                "library": sh["library"], "local": str(sh["local"]), "exists": sh["local"].is_dir()}
               for sh in core().shelves()]
    return {"fields": [field_view(k, saved) for k in FIELDS], "events": EVENTS, "shelves": shelves}


class Values(BaseModel):
    values: dict[str, object] = Field(max_length=80)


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


class Preview(BaseModel):
    pattern: str = Field(max_length=200)


@router.post("/api/admin/settings/naming-preview")
async def naming_preview(body: Preview):
    try:
        pattern = convert("media.naming", body.pattern)
    except ValueError as exc:
        raise HTTPException(400, tr("bad_setting", field="media.naming")) from exc
    samples = [("One Piece", 1, "manga"), ("One Piece", 107, "manga"), ("Blacksad", 7, "comics")]
    return {"examples": [f"{format_name(pattern, s, v, kind=k)}.cbz" for s, v, k in samples]}


class Probe(BaseModel):
    url: str = Field(default="", max_length=300)
    user: str = Field(default="", max_length=120)
    secret: str = Field(default="", max_length=300)


async def test_service(service: str, url: str, user: str, secret: str) -> dict:
    """{"ok", "detail"} for one service with the given values (blank ones fall back to the current settings)."""
    svc, http = core().svc, core().svc.http
    try:
        if service == "prowlarr":
            r = await http.get(f"{url}/api/v1/system/status", headers={"X-Api-Key": secret}, timeout=10)
            if r.status_code == 401:
                return {"ok": False, "detail": "key_refused"}
            r.raise_for_status()
            return {"ok": True, "detail": "version", "version": r.json().get("version")}
        if service == "qbittorrent":
            async with httpx.AsyncClient(base_url=f"{url}/api/v2", timeout=10, headers={"Referer": url, **svc.UA}) as c:
                r = await c.post("/auth/login", data={"username": user, "password": secret})
                if r.status_code == 403 or r.text.strip() == "Fails.":
                    return {"ok": False, "detail": "login_refused"}
                r.raise_for_status()
                v = await c.get("/app/version")
                v.raise_for_status()
                return {"ok": True, "detail": "version", "version": v.text.strip()[:40]}
        if service == "kavita":
            r = await http.post(f"{url}/api/Plugin/authenticate", params={"apiKey": secret, "pluginName": "lire"},
                                timeout=10)
            if r.status_code in (400, 401):
                return {"ok": False, "detail": "key_refused"}
            r.raise_for_status()
            return {"ok": True, "detail": "connected"}
    except (httpx.HTTPError, ValueError) as exc:
        return {"ok": False, "detail": "unreachable", "error": exc.__class__.__name__}
    raise HTTPException(404)


PROBE_KEYS = {"prowlarr": ("indexers.prowlarr_url", None, "indexers.prowlarr_key"),
              "qbittorrent": ("download.qbit_url", "download.qbit_user", "download.qbit_password"),
              "kavita": ("media.kavita_url", None, "media.kavita_key")}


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
