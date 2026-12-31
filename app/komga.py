"""Komga as a reader, next to (or instead of) Kavita. Same methods as services.Kavita, same shapes out.

Komga lists books, not volumes: every book of a series is read here and presented the way Lire already reads
Kavita's answers (a series with `pages`/`pagesRead`, volumes holding chapters), so the library, progress, stats, the
year in review and the tidy snapshot work on either reader without knowing which one answered:

    Komga book "Series T03.cbz"     -> volume 3 (minNumber 3), one chapter = the book
    Komga book "Series T01-T03.cbz" -> volume 1 to 3 (Kavita reads a range the same way)
    Komga book "Series SP01.cbz"    -> the specials volume (minNumber 100000, Kavita's number for specials)
    any other book                  -> the loose volume (minNumber -100000), its album number as chapter number

Volume numbers come from Lire's own parser (the one that names the files), never from Komga's `number`, which is
only a sort index ("SP01" sorts first and gets 1). Komga reading progress is the page on screen, 1-based: it is
`pagesRead` here, and a finished book counts all its pages.

Accounts: Komga identifies people by email. A reader's twin account uses the placeholder address Lire already gives
Kavita and Pocket ID (services.kavita_email), so one single sign-on identity matches all three. Komga hands out API
keys only to the signed-in user itself (POST /api/v2/users/me/api-keys): Lire mints a reader's key with the
password when it knows it (twin accounts it creates, password sign-in), otherwise the page asks Komga for one from
the reader's own Komga session (same domain) and Lire checks the key's owner before keeping it."""
import asyncio
import logging
import os
import re
import secrets
import time
from http.cookiejar import CookieJar, DefaultCookiePolicy
from pathlib import PurePosixPath
from urllib.parse import quote

import httpx
import upstream

from parse import parse_volumes

log = logging.getLogger("lire")
UA = {"User-Agent": "lire/1.0 (+https://github.com/Joopinhontas/lire)"}

KOMGA_URL = os.environ.get("KOMGA_URL", "").rstrip("/")
KOMGA_KEY = os.environ.get("KOMGA_API_KEY", "")
KOMGA_USER = os.environ.get("KOMGA_USER", "")
KOMGA_PASSWORD = os.environ.get("KOMGA_PASSWORD", "")
KOMGA_PUBLIC_URL = os.environ.get("KOMGA_PUBLIC_URL", "").rstrip("/") or KOMGA_URL
ADMIN = "lire-admin"  # stands for "Lire's own Komga credentials" where a reader key is expected
LOOSE, SPECIAL = -100000, 100000  # Kavita's volume numbers for loose chapters and for specials
_web = {"at": 0.0, "base": None}


def komga_email(username):
    import services
    return services.kavita_email(username)


def strip_series(stem, series):
    import tidy  # the file names Lire writes are parsed by the code that writes them
    return tidy.strip_series(stem, series)


def is_special(rest):
    import tidy
    return bool(tidy.SP_RE.fullmatch(rest)) or (not any(parse_volumes(rest)[:2]) and bool(
        tidy.SP_RE.match(rest) or set(tidy.HORS_SERIE_RE.sub(" hs ", rest).split()) & (tidy.SPECIAL_WORDS | {"annual"})))


def album_number(stem, rest):
    """The number of a book without a volume marker: the issue after '#' ("Weekly #3906 (2027-01)", of any length),
    else the first number after the series name. 12.1 stays 12.1, an issue of its own."""
    found = re.findall(r"#0*(\d{1,6}(?:\.\d(?!\d))?)", stem)
    if not found or not re.search(rf"(?<!\d)0*{re.escape(found[-1])}(?!\d)", rest):  # a '#' of the series name
        found = re.findall(r"(?<!\d)(?<!\d\.)0*(\d{1,3}(?:\.\d(?!\d))?)(?!\d)", rest)[:1]
    if not found:
        return 0
    return float(found[-1]) if "." in found[-1] else int(found[-1])


def chapter_of(book):
    """One Komga book as a Kavita chapter (its progress included). Komga keeps the page on screen (from 1), Kavita
    the pages read before it (from 0): page 40 on screen is 39 read, in both."""
    media, progress = book.get("media") or {}, book.get("readProgress") or {}
    pages = media.get("pagesCount") or 0
    read = (pages if progress.get("completed") else max(0, (progress.get("page") or 1) - 1)) if progress else 0
    return {"id": book["id"], "pages": pages, "pagesRead": min(read, pages) if pages else read,
            "files": [{"filePath": book.get("url") or ""}], "lastReadingProgressUtc": progress.get("readDate") or "",
            "title": book.get("name"), "profile": media.get("mediaProfile"),
            "epub": media.get("mediaProfile") == "EPUB" and not media.get("epubDivinaCompatible")}


def volumes_of(books, series_name):
    """Komga books of one series grouped into Kavita-shaped volumes, numbered by Lire's file name parser."""
    import services
    groups: dict[tuple, dict] = {}
    for book in sorted(books, key=lambda b: ((b.get("metadata") or {}).get("numberSort") or 0, b.get("name") or "")):
        stem = PurePosixPath(book.get("url") or book.get("name") or "").stem or book.get("name") or ""
        rest = strip_series(stem, series_name)
        chapter = chapter_of(book)
        numbers = [] if is_special(rest) else sorted(services.named_volumes(rest))
        if numbers:
            lo, hi = numbers[0], numbers[-1]
            chapter.update(minNumber=lo, isSpecial=False)
            key = tuple(numbers)
        elif is_special(rest):
            chapter.update(minNumber=0, isSpecial=True)
            lo = hi = SPECIAL
            key = ("special",)
        else:
            chapter.update(minNumber=album_number(stem, rest), isSpecial=False)
            lo = hi = LOOSE
            key = ("loose",)
        volume = groups.setdefault(key, {"id": book["id"], "minNumber": lo, "maxNumber": hi, "name": str(lo),
                                         "numbers": numbers, "lastModified": book.get("lastModified"), "chapters": []})
        volume["chapters"].append(chapter)
    out = []
    for volume in groups.values():
        chapters = volume["chapters"]
        volume["pages"] = sum(c["pages"] for c in chapters)
        volume["pagesRead"] = sum(c["pagesRead"] for c in chapters)
        out.append(volume)
    return out


def series_of(series, books):
    """A Komga series and its books as the series dict Lire reads from Kavita (pages, progress, cover version)."""
    pages = sum((b.get("media") or {}).get("pagesCount") or 0 for b in books)
    chapters = [chapter_of(b) for b in books]
    read = sum(c["pagesRead"] for c in chapters)
    statuses = {(b.get("media") or {}).get("status") for b in books}
    # A series has no cover only once every book was analysed and none could be read: pending books get one soon.
    cover = "" if books and statuses <= {"ERROR", "UNSUPPORTED"} else series.get("lastModified") or "komga"
    added = max([series.get("created") or ""] + [b.get("created") or "" for b in books])
    meta = series.get("metadata") or {}
    return {"id": series["id"], "name": series.get("name") or meta.get("title") or "", "libraryId": series.get("libraryId"),
            "folderPath": series.get("url") or "", "pages": pages, "pagesRead": read, "coverImage": cover,
            "lastChapterAdded": added, "latestReadDate": max((c["lastReadingProgressUtc"] for c in chapters), default=""),
            "deleted": bool(series.get("deleted")) or not books, "localizedName": meta.get("title") or "",
            "originalName": series.get("name") or "", "reader": "komga",
            "alternates": [t.get("title") for t in meta.get("alternateTitles") or [] if t.get("title")]}


def books_by_series(books):
    out: dict[str, list] = {}
    for book in books:
        out.setdefault(book.get("seriesId"), []).append(book)
    return out


class Komga:
    name, label = "komga", "Komga"

    def __init__(self):
        # No cookie jar: Komga answers a password sign-in with a session cookie, and a kept cookie would carry one
        # account's session into the next call made for another (a key, Lire's admin).
        self.client = httpx.AsyncClient(base_url=f"{KOMGA_URL}/api", timeout=30, headers=UA,
                                        cookies=CookieJar(DefaultCookiePolicy(allowed_domains=[])))
        self.libraries: dict[str, str] = {}
        self.roots: dict[str, list] = {}  # library name -> its folder as Komga sees it
        self.listed = 0.0

    @property
    def configured(self):
        return bool(KOMGA_URL and (KOMGA_KEY or (KOMGA_USER and KOMGA_PASSWORD)))

    def valid_id(self, value):
        return bool(re.fullmatch(r"[A-Za-z0-9]{1,40}", str(value)))

    def lib_name(self, sh):
        return sh["komga_library"]

    def root(self, sh):
        return sh["komga"]

    def auth(self, api_key=None):
        """Headers and basic auth for a reader key, or Lire's own credentials (api_key None or ADMIN)."""
        key = KOMGA_KEY if api_key in (None, "", ADMIN) else api_key
        if key:
            return {"headers": {"X-API-Key": key}}
        return {"auth": (KOMGA_USER, KOMGA_PASSWORD)}

    async def request(self, method, path, api_key=None, **kw):
        creds = self.auth(api_key)
        headers = {**kw.pop("headers", {}), **creds.get("headers", {}), "X-Requested-With": "XMLHttpRequest"}
        r = await self.client.request(method, path, headers=headers, auth=creds.get("auth"), **kw)
        if r.status_code == 401:
            import services
            raise services.KeyRefused(r, api_key)
        r.raise_for_status()
        return r

    async def search(self, kind, condition, api_key=None, sort=None):
        """Every series or book matching a search condition (POST /api/v1/<kind>/list, unpaged)."""
        params = {"unpaged": "true", **({"sort": sort} if sort else {})}
        r = await self.request("POST", f"/v1/{kind}/list", api_key, params=params, json={"condition": condition})
        return r.json().get("content") or []

    async def all_libraries(self):
        return (await self.request("GET", "/v1/libraries")).json()

    @staticmethod
    def folders(libs):
        """{library name: its folders} from Komga's list of libraries (one folder each)."""
        return {lib["name"]: [(lib.get("root") or "").replace("\\", "/").rstrip("/")] for lib in libs}

    async def library(self, name):
        import services
        if name not in self.libraries or time.time() - self.listed > services.LIBRARY_TTL:
            libs = await self.all_libraries()
            self.libraries = {lib["name"]: lib["id"] for lib in reversed(libs)}
            self.roots, self.listed = self.folders(libs), time.time()
        return self.libraries.get(name, 0)

    async def create_library(self, name, template, folder):
        """A library for a language shelf with the settings of an existing one. Komga libraries are open to every
        account that has "all libraries" (Lire's twins have), so nobody needs updating."""
        libs = await self.all_libraries()
        base = next((lib for lib in libs if lib["name"] == template), None)
        if base is None:  # nothing to copy settings from: Komga's own defaults would read the folder wrongly
            raise httpx.HTTPError(f"no Komga library named {template}")
        body = {k: v for k, v in base.items() if k not in ("id", "unavailable")}
        body.update(name=name, root=folder)
        await self.request("POST", "/v1/libraries", json=body)
        self.libraries.pop(name, None)
        return await self.library(name)

    async def new_library(self, name, folder, kind_library):
        """A library made from scratch. Komga has no library types: its defaults read EPUB, PDF and archives alike,
        and each work folder becomes a series (kind_library is Kavita's concern only)."""
        await self.request("POST", "/v1/libraries", json={"name": name, "root": folder})
        self.libraries.pop(name, None)
        return await self.library(name)

    async def scan_folder(self, folder):
        """Komga scans libraries, not folders: scan the one whose root holds this folder, else the one of its shelf
        (it stands on another path than Settings say)."""
        import readers
        folder = folder.rstrip("/")
        for lib in await self.all_libraries():
            root = (lib.get("root") or "").rstrip("/")
            if root and (folder == root or folder.startswith(root + "/")):
                await self.request("POST", f"/v1/libraries/{lib['id']}/scan")
                return
        sh = readers.shelf_of(self, folder)
        if sh and await self.library(self.lib_name(sh)):
            await self.scan_library(self.lib_name(sh))
        else:
            log.warning("komga: no library holds %s, nothing scanned", folder)

    async def scan_library(self, name):
        lib = await self.library(name)
        if lib:
            await self.request("POST", f"/v1/libraries/{lib}/scan")

    async def skip_loose_images(self, name):
        """Nothing to do: Komga only reads archives, PDF and EPUB, never a folder of loose images."""
        return False

    async def recent_series(self, limit=24, library_id=None, api_key=None):
        """Series of one library (the manga one by default), newest first, with this reader's progress."""
        lib = library_id or await self.library(self.manga_library_name())
        if not lib:
            return []
        cond = {"allOf": [{"libraryId": {"operator": "is", "value": lib}}, {"deleted": {"operator": "isFalse"}}]}
        series = await self.search("series", cond, api_key)
        books = books_by_series(await self.search("books", cond, api_key))
        out = [series_of(s, books.get(s["id"], [])) for s in series]
        out.sort(key=lambda s: s["lastChapterAdded"], reverse=True)
        return out[:limit]

    def manga_library_name(self):
        import main
        return main.shelf("manga")["komga_library"]

    async def series_books(self, series_id, api_key=None):
        cond = {"allOf": [{"seriesId": {"operator": "is", "value": str(series_id)}},
                          {"deleted": {"operator": "isFalse"}}]}
        return await self.search("books", cond, api_key, sort="metadata.numberSort,asc")

    async def series(self, series_id, api_key=None):
        s = (await self.request("GET", f"/v1/series/{series_id}", api_key)).json()
        return series_of(s, await self.series_books(series_id, api_key))

    async def volumes(self, series_id, api_key=None):
        s = (await self.request("GET", f"/v1/series/{series_id}", api_key)).json()
        folder = PurePosixPath(s.get("url") or "").name or s.get("name") or ""
        return volumes_of(await self.series_books(series_id, api_key), folder)

    async def metadata(self, series_id, api_key=None):
        meta = (await self.request("GET", f"/v1/series/{series_id}", api_key)).json().get("metadata") or {}
        return {"genres": [{"title": g} for g in meta.get("genres") or []]}

    async def owned_volumes(self, aliases, library_name, albums=False):
        """(owned volume numbers, {series id: name}) of the series of a library named like one of the aliases."""
        import services
        from parse import tokens
        lib = await self.library(library_name)
        if not lib:
            return set(), {}
        wanted = {" ".join(tokens(a)) for a in aliases}
        found = {}
        for s in await self.recent_series(limit=100000, library_id=lib):
            names = {" ".join(tokens(n or "")) for n in (s["name"], s["localizedName"], *s["alternates"])}
            if names & wanted:
                found[s["id"]] = s["name"]
        owned = set()
        for sid in found:
            owned |= services.owned_numbers(await self.volumes(sid), albums)
        return owned, found

    def book_path(self, chapter, page=None):
        mode = "read-epub" if chapter.get("epub") else "read"
        return f"/book/{chapter['id']}/{mode}" + (f"?page={page}" if page else "")

    def series_path(self, library_id, series_id):
        return f"/series/{series_id}"

    async def reading_state(self, series, library_id, api_key=None):
        """Where this reader stands in a series, and the reader path that reopens it there (Komga's reader resumes
        a book at its saved page by itself)."""
        import services
        vols = await self.volumes(series["id"], api_key)
        found = services.resume_point(vols)
        chapters = {c["id"]: c for v in vols for c in v.get("chapters") or []}
        if found is None:  # nothing read yet: the first numbered volume, else the first book
            ordered = sorted(vols, key=lambda v: (not 0 < v["minNumber"] < SPECIAL, v["minNumber"]))
            first = next((v for v in ordered if v.get("chapters")), None)
            if first is None:
                raise KeyError("no book")
            chapter = sorted(first["chapters"], key=lambda c: c.get("minNumber") or 0)[0]
            found = {"volume": services.volume_number(first), "page": 0, "pages": chapter["pages"],
                     "chapter": chapter["id"], "of": first}
        return {"volume": found["volume"], "page": found["page"], "pages": found["pages"], "of": found["of"],
                "path": self.book_path(chapters.get(found["chapter"], {"id": found["chapter"]}))}

    async def open_path(self, series, volume, chapter, page):
        return self.book_path(chapter, page + 1)

    async def save_progress(self, api_key, series_id, library_id, volume_id, chapter_id, page):
        """`page` counts pages read, like Kavita's (from 0); Komga keeps the page on screen (from 1) and marks a
        book read to the end as completed. It refuses a page number for an EPUB made of text (400), whose reader
        resumes at its own position: that one is left alone, or forgotten to open at the start."""
        book = (await self.request("GET", f"/v1/books/{chapter_id}", api_key)).json()
        media = book.get("media") or {}
        total = media.get("pagesCount") or 0
        done = total and page >= total
        if not done and media.get("mediaProfile") == "EPUB" and not media.get("epubDivinaCompatible"):
            if page == 0 and book.get("readProgress"):
                await self.request("DELETE", f"/v1/books/{chapter_id}/read-progress", api_key)
            return
        body = {"completed": True} if done else {"page": max(1, page + 1)}
        await self.request("PATCH", f"/v1/books/{chapter_id}/read-progress", api_key, json=body)

    async def mark_unread(self, series_id, api_key):
        await self.request("DELETE", f"/v1/series/{series_id}/read-progress", api_key)

    async def on_deck(self, api_key, libraries, limit=12):
        """Series of these libraries this reader is in the middle of, most recently read first: books in progress
        (Komga's "Keep reading"), then the next book of series read up to a point (Komga's "On deck")."""
        ours = {"anyOf": [{"libraryId": {"operator": "is", "value": lib}} for lib in libraries]}
        reading = await self.search("books", {"allOf": [
            ours, {"deleted": {"operator": "isFalse"}}, {"readStatus": {"operator": "is", "value": "IN_PROGRESS"}}]},
            api_key, sort="readProgress.readDate,desc")
        nxt = (await self.request("GET", "/v1/books/ondeck", api_key, params={
            "size": limit, "library_id": list(libraries)})).json().get("content") or []
        ids = [list(dict.fromkeys(b["seriesId"] for b in found))[:limit] for found in (reading, nxt)]
        gate = asyncio.Semaphore(6)

        async def one(sid):
            async with gate:
                try:
                    s = await self.series(sid, api_key)
                except httpx.HTTPStatusError:
                    return None
                return None if s["deleted"] else s

        deck = [s for s in await asyncio.gather(*(one(sid) for sid in dict.fromkeys(ids[0] + ids[1]))) if s]
        return sorted(deck, key=lambda s: s["latestReadDate"], reverse=True)[:limit]

    async def cover(self, series_id):
        r = await self.request("GET", f"/v1/series/{series_id}/thumbnail")
        return r.content, r.headers.get("content-type", "image/jpeg")

    async def volume_cover(self, volume_id):
        """A volume of Lire is named after its first Komga book (volumes_of): that book's own thumbnail."""
        r = await self.request("GET", f"/v1/books/{volume_id}/thumbnail")
        return r.content, r.headers.get("content-type", "image/jpeg")

    async def set_cover_url(self, series_id, url):
        """Komga takes an uploaded file, not a URL: fetch the artwork, then upload it as the series poster."""
        import services
        art = await services.http.get(url, timeout=30, follow_redirects=True)
        art.raise_for_status()
        await self.request("POST", f"/v1/series/{series_id}/thumbnails", params={"selected": "true"},
                           files={"file": ("cover.jpg", art.content, art.headers.get("content-type", "image/jpeg"))})

    # ---------- Accounts ----------

    async def find_user(self, email):
        users = (await self.request("GET", "/v2/users")).json()
        return next((u for u in users if (u.get("email") or "").lower() == email.lower()), None)

    async def key_with_password(self, email, password):
        """A new API key of this account, minted with its own password (Komga gives keys to their owner only)."""
        r = await self.client.post("/v2/users/me/api-keys", auth=(email, password),
                                   headers={"X-Requested-With": "XMLHttpRequest"},
                                   json={"comment": f"Lire {time.strftime('%Y-%m-%d %H:%M:%S')} {secrets.token_hex(2)}"})
        r.raise_for_status()
        return r.json().get("key")

    async def login_key(self, username, password):
        return await self.key_with_password(komga_email(username), password)

    async def create_user(self, username, password, email=None):
        """Twin account that reads every library; returns its API key."""
        email = email or komga_email(username)
        await self.request("POST", "/v2/users", json={
            "email": email, "password": password, "roles": ["FILE_DOWNLOAD", "PAGE_STREAMING"],
            "sharedLibraries": {"all": True, "libraryIds": []}})
        return await self.key_with_password(email, password)

    async def set_password(self, username, password, email=None):
        user = await self.find_user(email or komga_email(username))
        if user is None:
            raise httpx.HTTPStatusError("no such Komga account", request=None, response=httpx.Response(404))
        await self.request("PATCH", f"/v2/users/{user['id']}/password", json={"password": password})

    async def delete_user(self, username, email=None) -> bool:
        """Remove the accounts Lire made for this person, known by their addresses. False when one stays (an
        administrator now)."""
        gone = True
        for address in dict.fromkeys(filter(None, [komga_email(username), email])):
            user = await self.find_user(address)
            if user and "ADMIN" in (user.get("roles") or []):
                gone = False
            elif user:
                await self.request("DELETE", f"/v2/users/{user['id']}")
        return gone

    async def key_owner(self, key):
        """Email of the account a key belongs to (raises when Komga refuses the key). The admin sentinel and an
        empty key would be read as Lire's own credentials, so they belong to nobody."""
        if not key or key == ADMIN:
            raise ValueError("not a reader key")
        return ((await self.request("GET", "/v2/users/me", key)).json().get("email") or "").lower()

    async def probe(self, url="", user="", password="", key=""):
        """State of Komga with Lire's own account (or an address and account being tested): `admin`, may it scan and
        make libraries and accounts; `libraries`, the folder of each."""
        base = f"{url}/api" if url else ""
        how = ({"headers": {"X-API-Key": key}} if key else {"auth": (user, password)}) if url else self.auth()
        r = await self.client.get(f"{base}/v2/users/me", **how, timeout=8)
        if r.status_code in (401, 403):
            return {"state": "key_refused"}
        r.raise_for_status()
        me = r.json()
        upstream.expect(me, "email")
        if "ADMIN" not in (me.get("roles") or []):
            return {"state": "ok", "admin": False}
        libs = await self.client.get(f"{base}/v1/libraries", **how, timeout=8)
        libs.raise_for_status()
        return {"state": "ok", "admin": True, "libraries": self.folders(libs.json())}

    async def oidc_registration(self):
        """Registration id of Komga's single sign-on provider ('' when Komga has none)."""
        r = await self.client.get("/v1/oauth2/providers", timeout=5)
        r.raise_for_status()
        providers = r.json() or []
        return providers[0].get("registrationId") or "" if providers else ""

    async def web_base(self):
        """'/komga' when the reverse proxy serves Komga under Lire's own domain, else Komga's public URL."""
        import services
        if not services.PUBLIC_URL:
            return KOMGA_PUBLIC_URL
        if _web["base"] is not None and time.time() - _web["at"] < 120:
            return _web["base"]
        base = KOMGA_PUBLIC_URL
        try:
            async with httpx.AsyncClient(timeout=5) as probe:
                r = await probe.get(f"{services.PUBLIC_URL}/komga/actuator/health")
                if r.status_code == 200 and r.json().get("status") == "UP":
                    base = "/komga"
        except (httpx.HTTPError, ValueError):
            pass
        _web.update(at=time.time(), base=base)
        return base

    async def sso_url(self):
        """Path that signs the browser in to Komga through the shared provider, or None."""
        web = await self.web_base()
        if not web.startswith("/"):
            return None
        reg = await self.oidc_registration()
        return f"{web}/oauth2/authorization/{quote(reg)}" if reg else None


komga = Komga()
