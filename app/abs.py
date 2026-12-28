"""Audiobookshelf: where audiobooks are listened to, next to Kavita and Komga for reading. Same shape as the reader
clients (komga.py): an address and a key from Settings, `configured`, a probe, libraries made on first use.

What Lire asks of it (Audiobookshelf 2.26 and later: API keys made in its Settings, sent as a Bearer token):
- the library of each language shelf, made by Lire on first use: media type book, the Audible provider of the
  shelf's language, and `audiobooksOnly` on, so the work folders that hold only an ebook stay out of it (ebooks and
  audiobooks share the books folder: one folder per work, the audiobook and its ebook are one item). A library that
  was there before keeps its own settings;
- a scan after each import (`POST /api/libraries/<id>/scan`), then a match of the new item with the Audible
  provider, by ASIN when Lire knows it;
- the item of a work folder (its `relPath` is the folder), to link the book page and the library to it;
- the Audible data of a work (narrator, length, ASIN) through Audiobookshelf's own provider search: no key to type;
- each person's listening progress (`GET /api/users/<id>` returns it to the admin key), for "Continue";
- twin accounts, like Komga's: a person who signs in through the identity provider gets an Audiobookshelf account
  under the email the provider vouches for (`email_verified`), so Audiobookshelf's own single sign-on, matching
  existing users by email, finds it. An account that already has that email is theirs: it is used, never touched.

Nothing here deletes a file. The only account it removes is a twin it made itself (users.abs_id)."""
import logging
import os
import re
import secrets
import time

import httpx

log = logging.getLogger("lire")
UA = {"User-Agent": "lire/1.0 (+https://github.com/Joopinhontas/lire)"}
ABS_URL = os.environ.get("ABS_URL", "").rstrip("/")
ABS_KEY = os.environ.get("ABS_API_KEY", "")
ABS_PUBLIC_URL = os.environ.get("ABS_PUBLIC_URL", "").rstrip("/")  # the address browsers use, when it differs
ABS_LIBRARY = "Audiobooks"  # Settings > Media > Audiobookshelf (advanced)
ABS_ROOT = ""  # how Audiobookshelf sees the books folder; empty: the same path as Kavita (Settings, advanced)
# Audible region of each shelf language (Audiobookshelf's provider names); others search audible.com.
PROVIDERS = {"fr": "audible.fr", "en": "audible", "de": "audible.de", "es": "audible.es", "it": "audible.it",
             "ja": "audible.jp"}
USERS_TTL = 60  # seconds the account list is kept (Continue asks for it on every library visit)
ITEMS_TTL = 120
LIBRARY_TTL = 60  # seconds the library ids are kept: one deleted and made again gets another id
_cache: dict = {}


class Down(httpx.HTTPError):
    """Audiobookshelf is unreachable, refuses the key or answers a server error."""


def provider(lang) -> str:
    return PROVIDERS.get(lang, "audible")


def public_url() -> str:
    return ABS_PUBLIC_URL or ABS_URL


class Audiobookshelf:
    name, label = "abs", "Audiobookshelf"

    def __init__(self):
        self.client = httpx.AsyncClient(timeout=30, headers=UA, follow_redirects=False, trust_env=False)
        self.libraries: dict[str, str] = {}
        self.listed = 0.0

    @property
    def configured(self) -> bool:
        return bool(ABS_URL and ABS_KEY)

    def forget(self):
        """Settings changed: the next call reads libraries again."""
        self.libraries.clear()
        _cache.clear()

    def forget_items(self, lib):
        """A scan ran: the next items() asks again."""
        _cache.pop(("items", lib), None)

    async def call(self, method, path, *, url=None, key=None, **kw) -> httpx.Response:
        base = (url or ABS_URL).rstrip("/")
        headers = {"Authorization": f"Bearer {key or ABS_KEY}"}
        try:
            r = await self.client.request(method, f"{base}{path}", headers=headers, **kw)
        except httpx.HTTPError as exc:  # never the URL in the message: logs stay clean
            raise Down(exc.__class__.__name__) from exc
        if r.status_code in (401, 403) or r.status_code >= 500:
            raise Down(f"HTTP {r.status_code}")
        r.raise_for_status()
        return r

    async def json(self, method, path, **kw):
        r = await self.call(method, path, **kw)
        try:
            return r.json()
        except ValueError:
            return None

    # ---------- Probe ----------

    async def probe(self, url=None, key=None) -> dict:
        """ok (with the version), key_refused, or down. Used by Settings' Test button and System > Status."""
        base = (url or ABS_URL).rstrip("/")
        try:
            status = (await self.client.get(f"{base}/status", timeout=10)).json()
        except (httpx.HTTPError, ValueError) as exc:
            return {"state": "down", "error": exc.__class__.__name__}
        try:
            r = await self.client.get(f"{base}/api/libraries", timeout=10,
                                      headers={"Authorization": f"Bearer {key or ABS_KEY}"})
        except httpx.HTTPError as exc:
            return {"state": "down", "error": exc.__class__.__name__}
        if r.status_code in (401, 403):
            return {"state": "key_refused"}
        if r.status_code >= 400:
            return {"state": "down", "error": f"HTTP {r.status_code}"}
        version = str(status.get("serverVersion") or "")[:20]
        try:
            me = await self.client.get(f"{base}/api/me", timeout=10, headers={"Authorization": f"Bearer {key or ABS_KEY}"})
            admin = me.status_code != 200 or me.json().get("type") in (None, "root", "admin")
            libraries = self.folders(r.json().get("libraries") or [])
        except (httpx.HTTPError, ValueError) as exc:
            return {"state": "down", "error": exc.__class__.__name__}
        return {"state": "ok", "version": version, "admin": admin, "libraries": libraries}

    # ---------- Libraries ----------

    @staticmethod
    def folders(libs) -> dict:
        """{library name: its folders} from Audiobookshelf's list of libraries."""
        return {lib.get("name"): [(f.get("fullPath") or "").rstrip("/") for f in lib.get("folders") or []] for lib in libs}

    async def library(self, name) -> str | None:
        if name not in self.libraries or time.time() - self.listed > LIBRARY_TTL:
            data = await self.json("GET", "/api/libraries") or {}
            self.libraries = {lib.get("name"): lib.get("id") for lib in data.get("libraries") or []}
            self.listed = time.time()
        return self.libraries.get(name)

    async def ensure_library(self, name, folder, lang) -> str:
        """The library of a language shelf, made on first use. One that was there before keeps its settings: with
        `audiobooksOnly` switched on, the ebooks its owner put there would vanish."""
        lib = await self.library(name)
        if lib:
            return lib
        data = await self.json("POST", "/api/libraries", json={
            "name": name, "folders": [{"fullPath": folder}], "mediaType": "book", "provider": provider(lang),
            "settings": {"audiobooksOnly": True}}) or {}
        lib = data.get("id")
        if not lib:
            raise Down("library not created")
        self.libraries[name] = lib
        log.info("audiobookshelf library %s created on %s", name, folder)
        await self.grant(lib)
        return lib

    async def grant(self, lib):
        """A library made after the twins: each twin Lire made may listen to it too."""
        import main
        with main.db() as con:
            twins = [r[0] for r in con.execute("SELECT abs_id FROM users WHERE abs_id IS NOT NULL")]
        for uid in twins:
            try:
                data = await self.json("GET", f"/api/users/{uid}") or {}
                libs = list(dict.fromkeys([*(data.get("librariesAccessible") or []), lib]))
                await self.call("PATCH", f"/api/users/{uid}", json={"librariesAccessible": libs})
            except httpx.HTTPError as exc:
                log.warning("audiobookshelf library access for a twin: %r", exc)

    async def scan(self, lib):
        await self.call("POST", f"/api/libraries/{lib}/scan")

    # ---------- Items ----------

    async def items(self, lib) -> list:
        """Every audiobook of a library: id, folder (relPath), title, author, narrator, seconds, ASIN. An ebook alone
        in its folder is an item too when the library takes them: it is not one."""
        key = ("items", lib)
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ITEMS_TTL:
            return hit[1]
        out, page, seen = [], 0, 0
        while page < 50:
            data = await self.json("GET", f"/api/libraries/{lib}/items",
                                   params={"limit": 500, "page": page, "minified": 1}) or {}
            for it in data.get("results") or []:
                media = it.get("media") or {}
                seen += 1
                if media.get("numAudioFiles") == 0:
                    continue
                meta = media.get("metadata") or {}
                out.append({"id": it.get("id"), "folder": it.get("relPath") or "", "title": meta.get("title") or "",
                            "author": meta.get("authorName") or "", "narrator": meta.get("narratorName") or "",
                            "seconds": round(media.get("duration") or 0), "asin": meta.get("asin"),
                            "tracks": media.get("numAudioFiles") or media.get("numTracks") or 0})
            if seen >= (data.get("total") or 0) or not data.get("results"):
                break
            page += 1
        _cache[key] = (time.time(), out)
        return out

    async def item_for(self, lib, folder) -> dict | None:
        """The item of a work folder ('Author/Title'), None while Audiobookshelf has not scanned it."""
        folder = folder.strip("/")
        return next((it for it in await self.items(lib) if it["folder"].strip("/") == folder), None)

    async def match(self, item_id, lang, title="", author="", asin=None):
        """Fill an item's metadata from Audible: by ASIN when known, else by title and author."""
        body = {"provider": provider(lang), "title": title, "author": author, "overrideDefaults": False}
        if asin:
            body["asin"] = asin
        await self.call("POST", f"/api/items/{item_id}/match", json=body, timeout=90)
        _cache.clear()

    async def cover(self, item_id) -> bytes | None:
        r = await self.call("GET", f"/api/items/{item_id}/cover", params={"width": 400})
        return r.content if r.headers.get("content-type", "").startswith("image/") else None

    def item_url(self, item_id) -> str:
        return f"{public_url()}/item/{item_id}"

    # ---------- Audible data through Audiobookshelf ----------

    async def search_audible(self, title, author, lang) -> list:
        """Audible's audiobooks of a work: title, author, narrator, minutes, ASIN, series, year, abridged."""
        found = await self.json("GET", "/api/search/books", timeout=60,
                                params={"title": title, "author": author, "provider": provider(lang)})
        out = []
        for x in found if isinstance(found, list) else []:
            if not x.get("asin"):
                continue
            series = x.get("series") or []
            out.append({"title": x.get("title") or "", "author": x.get("author") or "", "asin": x["asin"],
                        "narrator": x.get("narrator") or "", "minutes": x.get("duration") or None,
                        "year": str(x.get("publishedYear") or "")[:4] or None, "abridged": bool(x.get("abridged")),
                        "series": (series[0] or {}).get("series") if isinstance(series, list) and series else None})
        return out

    # ---------- Accounts ----------

    async def users(self) -> list:
        hit = _cache.get("users")
        if hit and time.time() - hit[0] < USERS_TTL:
            return hit[1]
        data = await self.json("GET", "/api/users") or {}
        users = [{"id": u.get("id"), "username": u.get("username"), "email": (u.get("email") or "").lower(),
                  "type": u.get("type")} for u in data.get("users") or []]
        _cache["users"] = (time.time(), users)
        return users

    async def find_user(self, email) -> dict | None:
        email = (email or "").strip().lower()
        if not email:
            return None
        return next((u for u in await self.users() if u["email"] == email), None)

    async def create_user(self, username, email, libraries) -> str | None:
        """A listener account: its own progress, downloads allowed, no edits or deletes, only Lire's libraries. Its
        password is random and never kept: the person signs in through the identity provider."""
        taken = {u["username"] for u in await self.users()}
        name, n = username, 1
        while name in taken:
            n += 1
            name = f"{username[:28]}-{n}"
        data = await self.json("POST", "/api/users", json={
            "username": name, "email": email, "password": secrets.token_urlsafe(24), "type": "user",
            "isActive": True, "librariesAccessible": libraries,
            "permissions": {"download": True, "update": False, "delete": False, "upload": False,
                            "accessAllLibraries": False, "accessAllTags": True, "accessExplicitContent": True}}) or {}
        _cache.pop("users", None)
        return (data.get("user") or {}).get("id")

    async def delete_user(self, user_id):
        await self.call("DELETE", f"/api/users/{user_id}")
        _cache.pop("users", None)

    async def progress(self, user_id) -> list:
        """A person's listening progress, most recent first: item, seconds heard, length, finished."""
        data = await self.json("GET", f"/api/users/{user_id}") or {}
        out = [{"item": p.get("libraryItemId"), "at": p.get("lastUpdate") or 0, "time": p.get("currentTime") or 0,
                "duration": p.get("duration") or 0, "progress": p.get("progress") or 0,
                "finished": bool(p.get("isFinished")), "hidden": bool(p.get("hideFromContinueListening")),
                "title": p.get("displayTitle") or ""}
               for p in data.get("mediaProgress") or [] if p.get("mediaItemType", "book") == "book"]
        return sorted(out, key=lambda p: -p["at"])

    async def auth_settings(self) -> dict:
        return await self.json("GET", "/api/auth-settings") or {}


client = Audiobookshelf()


def safe_id(value) -> bool:
    """Audiobookshelf ids are UUIDs: anything else never reaches a URL."""
    return bool(re.fullmatch(r"[0-9a-fA-F-]{8,64}", str(value or "")))


# ---------- Shelves ----------

def root(sh) -> str:
    """The folder of a language shelf as Audiobookshelf sees it: the books folder of Kavita unless Settings say."""
    import main
    base = (ABS_ROOT or main.KINDS["book"]["kavita"]).rstrip("/")
    return base if sh["lang"] == main.DEFAULT_LANG else f"{base}-lang/{sh['lang']}"


def lib_name(sh) -> str:
    import main
    if sh["lang"] == main.DEFAULT_LANG:
        return ABS_LIBRARY
    return f"{ABS_LIBRARY} {main.LANG_LABEL.get(sh['lang'], sh['lang'].upper())}"


def library_problems(libraries) -> list:
    """[(health code, params)]: the audiobook libraries that do not stand on the books shelf itself. Audiobookshelf
    gives an item's folder from its library's: on the folder above or below, what Lire imports is never found."""
    for sh in audio_shelves():
        roots = [r or "/" for r in libraries.get(lib_name(sh)) or []]
        if roots and root(sh) not in roots:
            return [("library_root", {"library": lib_name(sh), "path": root(sh), "found": ", ".join(roots)})]
    return []


async def ensure_shelf(sh) -> str | None:
    """The library of a shelf (made on first use), None when Audiobookshelf is not set up."""
    if not client.configured:
        return None
    return await client.ensure_library(lib_name(sh), root(sh), sh["lang"])


async def scan_shelf(sh) -> str | None:
    lib = await ensure_shelf(sh)
    if lib:
        await client.scan(lib)
        client.forget_items(lib)
    return lib


async def item_of(sh, folder) -> dict | None:
    """The item of a work folder on a shelf, None when there is none or Audiobookshelf is not set up."""
    if not client.configured:
        return None
    lib = await client.library(lib_name(sh))
    return await client.item_for(lib, folder) if lib else None


# ---------- Accounts of Lire's people ----------

async def twin(uid, username, email) -> str | None:
    """Single sign-on brought a verified email: the person gets an Audiobookshelf account under it, unless one
    already has that email (theirs: used for progress, never changed). Returns the twin's id when one was made."""
    import main
    user = main.get_user_by_id(uid)
    if not client.configured or not email or not user or user["role"] == "admin" or user.get("abs_id"):
        return None
    try:
        if await client.find_user(email):
            return None
        main_lib = await ensure_shelf(audio_shelves()[0]) if main.mounted("audiobook") else None
        libraries = [lib for lib in [main_lib, *[await client.library(lib_name(sh)) for sh in audio_shelves()[1:]]]
                     if lib]
        made = await client.create_user(username, email, libraries)
    except httpx.HTTPError as exc:
        log.warning("audiobookshelf account for %s: %r", username, exc)
        return None
    if made:
        with main.db() as con:  # Lire made it: removing the person removes it, never an account found there
            con.execute("UPDATE users SET abs_id = ? WHERE id = ?", (made, uid))
        log.info("audiobookshelf account created for %s on single sign-on", username)
    return made


def audio_shelves():
    """Every language shelf of audiobooks, the default language first."""
    import main
    from parse import LANGS
    return [main.shelf("audiobook", lang) for lang in sorted(LANGS, key=lambda lg: lg != main.DEFAULT_LANG)]


async def account_of(user) -> str | None:
    """This person's Audiobookshelf account: the twin Lire made, else one whose email the provider vouched for."""
    if not client.configured or not user:
        return None
    if user.get("abs_id"):
        return user["abs_id"]
    found = await client.find_user(user.get("sso_email"))
    return found["id"] if found else None


async def listening(user, limit=12) -> list:
    """What this person is listening to, most recent first: Audiobookshelf items started and not finished."""
    uid = await account_of(user)
    if not uid:
        return []
    out = []
    for p in await client.progress(uid):
        if p["finished"] or p["hidden"] or not p["item"] or p["time"] <= 0:
            continue
        out.append(p)
        if len(out) >= limit:
            break
    return out
