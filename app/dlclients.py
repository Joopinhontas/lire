"""Download clients, Sonarr style: any number of them, each with its own address, credentials, categories, save
folders and priority (Settings > Download clients). Torrents: qBittorrent, Transmission, Deluge (Web UI JSON-RPC),
rTorrent (XML-RPC, as ruTorrent exposes it). Usenet: SABnzbd and NZBGet, fed with the NZB results of Prowlarr's
newznab indexers.

The rest of Lire sees one object, `Downloads` (services.qbit, its historical name), shaped like qBittorrent's Web
API: `torrents()` lists every item of every enabled client as a qBittorrent-style dict, and each action takes
hashes and goes to the client holding them. Per client it translates:
- save folders: the client's folders (as the client sees them) <-> Lire's reference folders (Media management);
- categories: the client's category of a shelf <-> Lire's category of that shelf;
- tags: qBittorrent keeps them; for the others Lire keeps them in its database (client_items). A qBittorrent client can
  ask for the same (`tags_in_lire`): it only shows 'lire', which says that the torrent is Lire's, and the user's own;
- states: every client's states become qBittorrent's state codes.

A client that cannot do something raises Unsupported, and the callers degrade safely: a file a client cannot rename
inside a seeding torrent stays where it is (tidy skips it, seeding goes on), nothing is deleted or overwritten.
Usenet has no seeding: a finished job is moved by Lire from the client's folder into its series folder (`settle`),
and its files are renamed on disk like any file no torrent holds. A torrent of a shelf with a completed folder has a
`source` too: its files are there, not in the library, and Lire only reads them (completed.py). Every item a client
lists counts: when one does not answer while another does, what it last listed stays in the listing in the state
OFFLINE, and when Lire knows nothing of it the whole listing fails (ClientDown): a missing answer is never read as
"not downloading".

A torrent is known by one hash everywhere in Lire: the v1 one when it has it (hybrids included), else the v2 one cut
to 40 characters. Clients that list a hybrid under its v2 hash are translated (`present`)."""
import asyncio
import base64
import errno
import functools
import hashlib
import itertools
import logging
import os
import re
import shutil
import sqlite3
import time
import xmlrpc.client
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import kinds
import upstream
from i18n import tr

log = logging.getLogger("lire")
UA = {"User-Agent": "lire/1.0 (+https://github.com/Joopinhontas/lire)"}
TORRENT, USENET = "torrent", "usenet"
SHELVES = kinds.NAMES  # each has its own category and save folder columns in download_clients (db.CLIENT_COLUMNS)


def default_roots() -> dict:
    """Lire's reference save folder of each kind before Settings are read: /data/<dir> (audiobooks: the books
    folder)."""
    return {k.name: f"/data/{kinds.get(k.home).dir}" for k in kinds.KINDS.values()}
TIMEOUT = httpx.Timeout(30, connect=10)  # a machine that is off must not hold every page for half a minute
APART_TAG = "lire-apart"  # grabbed for a completed folder: its files are never Lire's, whatever the settings become
WROTE = 600  # seconds a tag Lire has just written counts whatever the client lists: it, or a proxy, may lag
PLACED_TAG = "lire-placed"  # its files were put in the library from a completed folder (completed.py)
# What Lire writes on a torrent for itself; any other tag, 'lire-later' say, is the user's.
OWN_RE = re.compile(r"lire-(scanned|picked|stalled|apart|placed|lang-[a-z]{2}|\d+|c-[a-z0-9-]+|m-(Q\d+|m:[a-z0-9-]+)(:hs)?|"
                    r"(a|b|with)-(OL\d+W|gb:[A-Za-z0-9_-]{6,20}))")
UNTIDY = 3600  # seconds before tags a client refused to move are tried again
UNUSED = 120  # seconds a tag has to be seen on no torrent before its name is deleted: a list may lag
INFINITE_ETA = 8640000  # qBittorrent's "unknown"
DONE_UP = "stoppedUP"  # a usenet job that finished: nothing to seed
USENET_FAILED = "failedDL"  # a usenet job the client gave up on (the watchdog replaces it at once)
OFFLINE = "offline"  # listed by a client that does not answer any more: what Lire last saw of it
RETRY_DOWN = 30  # seconds before a client that kept Lire waiting for nothing is asked again


class ClientDown(httpx.HTTPError):
    """A download client is unreachable, refuses the login or answers a server error. `code` says which: client_down,
    login_refused, banned, host_refused or certificate."""

    def __init__(self, message, code="client_down", client=""):
        super().__init__(message)
        self.code, self.client = code, client


class ClientError(httpx.HTTPError):
    """The client answered but refused the request (unknown item, a kind of torrent it does not take...)."""
    code = "client_refused"

    def __init__(self, message, client=""):
        super().__init__(message)
        self.client = client


class AlreadyAdded(ClientError):
    """The client already holds this torrent."""
    code = "already_added"


class BadRelease(ClientError):
    """What the indexer gave is no torrent, magnet or NZB: nothing was sent to a client."""
    code = "bad_release"


class Unsupported(httpx.HTTPError):
    """This client cannot do that (`action` names it); callers degrade instead of failing."""

    def __init__(self, client, action):
        super().__init__(f"{client} cannot {action}")
        self.client, self.action = client, action


class NoClient(httpx.HTTPError):
    """No enabled client takes this protocol."""

    def __init__(self, protocol):
        super().__init__(f"no enabled {protocol} client")
        self.protocol = protocol


def client_words(exc) -> tuple[str, str]:
    """(stable code, readable message) of anything a download client raised."""
    if isinstance(exc, Unsupported):
        return "client_cannot", tr("client_cannot", client=exc.client)
    if isinstance(exc, NoClient):
        return "no_client", tr("no_client")
    known = getattr(exc, "client", "")
    name = known or tr("download_client")
    if isinstance(exc, BadRelease):
        return exc.code, tr("indexer_refused")
    if isinstance(exc, ClientError):
        return exc.code, tr("client_already_added" if isinstance(exc, AlreadyAdded) else "client_refused",
                            client=name, err=str(exc))
    if isinstance(exc, ClientDown) and exc.code != "client_down":
        return exc.code, tr(f"client_{exc.code}", client=name)
    if not isinstance(exc, ClientDown) and upstream.answered(exc):  # it did answer, and said no
        return "client_refused", tr("client_refused", client=name, err=upstream.why(exc))
    err = str(exc) if isinstance(exc, ClientDown) and str(exc) else upstream.why(exc)
    return "qbittorrent_down", tr("qbittorrent_down", err=err if known in err else f"{known}, {err}")


@dataclass
class Config:
    id: int
    name: str
    kind: str
    url: str
    username: str = ""
    secret: str = ""
    enabled: bool = True
    priority: int = 1
    categories: dict = field(default_factory=lambda: {k.name: k.category for k in kinds.KINDS.values()})
    roots: dict = field(default_factory=default_roots)
    completed: dict = field(default_factory=dict)  # {shelf: folder its finished files are in, as Lire sees it}
    tags_in_lire: bool = False


# ---------- Small helpers ----------

MAX_VALUES = 3_000_000  # far above a torrent of a hundred thousand files; read in about a second


def _length(digits: bytes) -> int:
    """Length of a bencoded string. int() alone takes a negative one, which would walk backwards for ever."""
    if not digits.isdigit():
        raise ValueError(digits)
    return int(digits)


def _text(data: bytes, i: int) -> tuple[int, int]:
    """(start, end) of the bencoded string at i. Its length has a few digits: no need to look further for the colon."""
    colon = data.index(b":", i, i + 12)
    start = colon + 1
    return start, start + _length(data[i:colon])


def _skip(data: bytes, i: int) -> int:
    """End of the bencoded value starting at i. Counts the open lists instead of calling itself, and stops counting at
    some point: a hostile file nests as deep, and holds as many values, as it likes."""
    depth = 0
    for _ in range(MAX_VALUES):
        c = data[i:i + 1]
        if c == b"e" and depth:
            depth, i = depth - 1, i + 1
        elif c in (b"l", b"d"):
            depth, i = depth + 1, i + 1
        elif c == b"i":
            i = data.index(b"e", i, i + 24) + 1
        else:
            i = _text(data, i)[1]
        if i > len(data):
            raise ValueError("truncated")
        if not depth:
            return i
    raise ValueError("too many values")


def _fields(data: bytes, i: int) -> dict:
    """{key: (start, end of its value)} of the bencoded dictionary starting at i."""
    if data[i:i + 1] != b"d":
        raise ValueError("not a dictionary")
    i, found = i + 1, {}
    while data[i:i + 1] != b"e":
        if len(found) > 1000:  # a torrent has a dozen
            raise ValueError("too many keys")
        start, end = _text(data, i)
        i = _skip(data, end)
        found[data[start:end]] = (end, i)
    return found


@functools.lru_cache(8)  # asked at each step of a grab, and a big file takes a moment
def _identity(data: bytes) -> tuple[str | None, bool]:
    """(info hash of a .torrent, True when it is a v2 torrent without a v1 half); (None, False) when it is not one."""
    try:
        start, end = _fields(data, 0)[b"info"]
        info = _fields(data, start)
    except (ValueError, KeyError):
        return None, False
    v2 = data[slice(*info.get(b"meta version", (0, 0)))] == b"i2e" and b"pieces" not in info
    return hashlib.sha256(data[start:end]).hexdigest()[:40] if v2 else hashlib.sha1(data[start:end]).hexdigest(), v2


def torrent_hash(data: bytes) -> str | None:
    """Info hash (hex) of a .torrent file: v1, or v2 cut to 40 characters when it has no v1 half, as every client does.
    None when it is not a torrent."""
    return _identity(data)[0]


def magnet_hash(uri: str) -> str | None:
    """Info hash of a magnet, v1 first, like torrent_hash."""
    uri = unquote(uri or "")
    m = re.search(r"xt=urn:btih:([0-9a-z]+)", uri, re.I)
    if m:
        value = m.group(1)
        if re.fullmatch(r"[0-9a-f]{40}", value, re.I):
            return value.lower()
        if len(value) == 32:
            try:
                return base64.b32decode(value.upper()).hex()
            except ValueError:
                return None
        return None
    m = re.search(r"xt=urn:btmh:1220([0-9a-f]{64})\b", uri, re.I)  # 1220: a sha256 follows
    return m.group(1)[:40].lower() if m else None


def v2_only(kind, payload) -> bool:
    if kind == "magnet":
        return "xt=urn:btih:" not in unquote(payload).lower()
    return _identity(payload)[1]


def payload_hash(kind, payload):
    return magnet_hash(payload) if kind == "magnet" else torrent_hash(payload) if kind == "file" else None


def _within(path: str, base: str) -> bool:
    return path == base or path.startswith(base + "/")


def job_name(title: str) -> str:
    """A release title as a usenet job name. SABnzbd reads what follows a slash, "{{" or "password=" as the password,
    NZBGet keeps only what follows the last slash and refuses very long names."""
    name = re.sub(r"[\x00-\x1f\x7f]+", " ", title or "")
    name = re.sub(r"\s*[/\\]+\s*", " + ", name)  # the sign that changes no volume number ("1/3" is not "1 - 3")
    name = re.sub(r"\{\{|\}\}", " ", name)
    name = re.sub(r"(password)\s*=", r"\1 ", name, flags=re.I)
    name = re.sub(r"\s+", " ", re.sub(r"^( \+ )+|( \+ )+$", "", name)).strip(" .-")
    if len(name.encode()) > 200:  # the volume number is near the end: the middle goes
        head = name.encode()[:120].decode(errors="ignore").rpartition(" ")[0] or name[:30]
        tail = name.encode()[-75:].decode(errors="ignore").partition(" ")[2] or name[-18:]
        name = f"{head} {tail}"
    return name or "release"


def swap_root(path, src: dict, dst: dict, shelf=None):
    """`path` under one of the src roots (or its '-lang/<code>' siblings) rewritten under the same shelf's dst root.
    `shelf` wins when several share that folder. Paths elsewhere are returned unchanged."""
    if not path:
        return path
    p = path.rstrip("/") or "/"
    for kind, root in sorted(src.items(), key=lambda kv: (-len(kv[1] or ""), kv[0] != shelf)):
        root = (root or "").rstrip("/")
        if not root or kind not in dst:
            continue
        for suffix in ("-lang", ""):
            base = root + suffix
            if _within(p, base):
                return dst[kind].rstrip("/") + suffix + p[len(base):]
    return path


def _eta(seconds):
    return seconds if isinstance(seconds, (int, float)) and 0 < seconds < INFINITE_ETA else INFINITE_ETA


def _hms(text) -> int:
    try:
        parts = [int(x) for x in str(text).split(":")]
    except ValueError:
        return 0
    total = 0
    for p in parts:
        total = total * 60 + p
    return total


# ---------- The clients ----------

class Client:
    """One download program. Items are qBittorrent-shaped dicts plus 'remote' (the client's own id)."""
    kind, label, protocol = "", "", TORRENT
    native_tags = False  # True: the client keeps Lire's tags itself (qBittorrent)
    # pause, recheck, queue, move, rename (any path inside the save folder), rename_same_folder, files, skip_files,
    # delete_files (removing an item can take its downloaded data along)
    can: frozenset = frozenset()

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.http = httpx.AsyncClient(timeout=TIMEOUT, headers=UA, follow_redirects=False, event_hooks=upstream.API_HOOKS)

    def __repr__(self):
        return self.cfg.name

    def down(self, message, code="client_down"):
        return ClientDown(message, code, self.cfg.name)

    def refused(self, message, kind=ClientError):
        return kind(str(message)[:200], self.cfg.name)

    def lost(self, exc):
        """The ClientDown of a request that got no answer."""
        if "CERTIFICATE_VERIFY_FAILED" in str(exc):  # self-signed, most of the time
            return self.down("certificate not trusted", "certificate")
        return self.down(upstream.brief(exc))

    def check(self, r):
        """ClientDown for an answer that shuts Lire out, with the reason as precise as the client gives it."""
        if r.status_code == 421 or (r.status_code == 403 and re.search("hostname|whitelist", r.text[:600], re.I)):
            raise self.down(f"host refused, HTTP {r.status_code}", "host_refused")  # Transmission, SABnzbd
        if r.status_code in (401, 403):
            raise self.down(f"HTTP {r.status_code}", "login_refused")
        if r.status_code >= 500:
            raise self.down(f"HTTP {r.status_code}")
        return r

    def read(self, r):
        """The JSON of an answer; anything else comes from another program at that address."""
        try:
            return r.json()
        except (ValueError, upstream.BadAnswer) as exc:
            raise self.down(f"not {self.label}") from exc

    async def _send(self, method, url, **kw):
        try:
            r = await self.http.request(method, url, **kw)
        except httpx.HTTPError as exc:
            raise self.lost(exc) from exc
        return self.check(r)

    def no(self, action):
        raise Unsupported(self.cfg.name, action)

    async def version(self) -> str:
        raise NotImplementedError

    async def items(self) -> list:
        raise NotImplementedError

    async def add(self, kind, payload, save_path, tags, category, name=None) -> str | None:
        raise NotImplementedError

    async def delete(self, ids, files=True):
        raise NotImplementedError

    async def stop(self, ids):
        self.no("pause")

    async def start(self, ids):
        self.no("resume")

    async def recheck(self, ids):
        self.no("recheck")

    async def queue_move(self, ids, where):
        self.no("queue")

    async def top_priority(self, ids):
        self.no("queue")

    async def move(self, ids, location):
        self.no("move")

    async def rename_file(self, remote, old, new):
        self.no("rename")

    async def files(self, remote):
        return []

    async def skip_files(self, remote, indexes):
        self.no("skip_files")

    async def add_tags(self, ids, tags):
        self.no("tags")


class QBittorrent(Client):
    """qBittorrent Web API v2: the client Lire was built on, unchanged behind the interface. It names a hybrid torrent
    by its v2 hash and gives the v1 one beside it."""
    kind, label = "qbittorrent", "qBittorrent"
    native_tags = True
    can = frozenset({"pause", "recheck", "queue", "move", "rename", "files", "skip_files", "delete_files", "tags"})

    def __init__(self, cfg: Config):
        super().__init__(cfg)
        url = cfg.url.rstrip("/")
        self.client = httpx.AsyncClient(base_url=f"{url}/api/v2", timeout=TIMEOUT, headers={"Referer": url, **UA},
                                        event_hooks=upstream.API_HOOKS)
        self.lock = asyncio.Lock()

    async def login(self):
        r = await self.client.post("/auth/login", data={"username": self.cfg.username, "password": self.cfg.secret})
        if r.status_code == 403:  # a few wrong passwords, and qBittorrent shuts the address out for an hour
            raise self.down("banned, HTTP 403", "banned")
        if r.status_code == 401 or r.text.strip() == "Fails.":  # 401 since qBittorrent 5.2
            raise self.down("login refused", "login_refused")
        self.check(r).raise_for_status()

    async def call(self, method, path, **kw):
        try:
            r = await self.client.request(method, path, **kw)
            if r.status_code in (401, 403):  # signed out (qBittorrent 5.1 answers 401, older ones 403)
                async with self.lock:
                    await self.login()
                r = await self.client.request(method, path, **kw)
        except ClientDown:
            raise
        except httpx.HTTPError as exc:
            raise self.lost(exc) from exc
        self.check(r).raise_for_status()
        return r

    async def version(self):
        text = (await self.call("GET", "/app/version", timeout=8)).text.strip()
        if not re.match(r"v?\d", text):
            raise self.down("not qBittorrent")
        return text[:40]

    async def torrents(self, **params):
        return self.read(await self.call("GET", "/torrents/info", params=params))

    async def items(self):
        return [{**t, "remote": t["hash"], "hash": t.get("infohash_v1") or t["hash"],
                 "state": "metaDL" if t.get("state") == "forcedMetaDL" else t.get("state")}
                for t in await self.torrents()]

    async def add(self, kind, payload, save_path, tags, category="manga", name=None, flatten=False):
        """`flatten`: the files go straight into the save folder, without the release's own folder (an audiobook
        into its empty work folder)."""
        data = {"savepath": save_path, "category": category, "tags": tags, "autoTMM": "false",
                "contentLayout": "NoSubfolder" if flatten else "Subfolder"}
        files = None
        if kind == "magnet":
            data["urls"] = payload
        else:
            files = {"torrents": ("release.torrent", payload, "application/x-bittorrent")}
        try:
            answer = (await self.call("POST", "/torrents/add", data=data, files=files)).text.strip()
        except httpx.HTTPStatusError as exc:  # 409 since qBittorrent 5.2, 415: not a torrent
            answer = f"HTTP {exc.response.status_code}"
        h = payload_hash(kind, payload)
        if answer == "Fails." or answer.startswith("HTTP "):  # the same words for a torrent it holds and one it refuses
            held = h and any(t["hash"].lower() == h for t in await self.items())
            raise self.refused(answer, AlreadyAdded if held else ClientError)
        return h

    async def move(self, hashes, location):
        joined = "|".join(hashes)
        await self.call("POST", "/torrents/setAutoManagement", data={"hashes": joined, "enable": "false"})
        await self.call("POST", "/torrents/setLocation", data={"hashes": joined, "location": location})

    async def rename_file(self, info_hash, old, new):
        """Move one file of a torrent (paths relative to its save path); it keeps seeding from the new place.
        qBittorrent accepts '..' and would leave the save path: refused here."""
        if new.startswith("/") or ".." in new.split("/"):
            raise ValueError(f"path outside the torrent: {new}")
        await self.call("POST", "/torrents/renameFile", data={"hash": info_hash, "oldPath": old, "newPath": new})

    async def add_tags(self, hashes, tags):
        await self.call("POST", "/torrents/addTags", data={"hashes": "|".join(hashes), "tags": tags})

    async def remove_tags(self, hashes, tags):
        await self.call("POST", "/torrents/removeTags", data={"hashes": "|".join(hashes), "tags": ",".join(tags)})

    async def tags(self) -> list:
        return self.read(await self.call("GET", "/torrents/tags"))

    async def delete_tags(self, tags):
        """Out of qBittorrent's list, and off every torrent that would still carry them."""
        await self.call("POST", "/torrents/deleteTags", data={"tags": ",".join(tags)})

    async def files(self, info_hash):
        """Files of one torrent with their index; empty while a magnet has no metadata yet."""
        return self.read(await self.call("GET", "/torrents/files", params={"hash": info_hash}))

    async def skip_files(self, info_hash, indexes):
        await self.call("POST", "/torrents/filePrio",
                        data={"hash": info_hash, "id": "|".join(map(str, indexes)), "priority": "0"})

    async def top_priority(self, hashes):
        await self.call("POST", "/torrents/topPrio", data={"hashes": "|".join(hashes)})

    async def stop(self, hashes):
        """Pause torrents, their data stays ('stop' since qBittorrent 5, 'pause' before)."""
        data = {"hashes": "|".join(hashes)}
        try:
            await self.call("POST", "/torrents/stop", data=data)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise
            await self.call("POST", "/torrents/pause", data=data)

    async def start(self, hashes):
        """Resume torrents ('start' since qBittorrent 5, 'resume' before)."""
        data = {"hashes": "|".join(hashes)}
        try:
            await self.call("POST", "/torrents/start", data=data)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise
            await self.call("POST", "/torrents/resume", data=data)

    async def recheck(self, hashes):
        await self.call("POST", "/torrents/recheck", data={"hashes": "|".join(hashes)})

    async def queue_move(self, hashes, where):
        """Move in qBittorrent's queue: top, bottom, up or down (HTTP 409 when queueing is off)."""
        path = {"top": "topPrio", "bottom": "bottomPrio", "up": "increasePrio", "down": "decreasePrio"}[where]
        await self.call("POST", f"/torrents/{path}", data={"hashes": "|".join(hashes)})

    async def delete(self, hashes, files=True):
        """Remove torrents, with their files unless files=False. Only on an admin's explicit request, never for
        automatic clean-up."""
        await self.call("POST", "/torrents/delete", data={"hashes": "|".join(hashes),
                                                           "deleteFiles": "true" if files else "false"})


class Transmission(Client):
    """Transmission RPC. No categories or tags (Lire keeps them); a file is renamed only inside its own folder."""
    kind, label = "transmission", "Transmission"
    can = frozenset({"pause", "recheck", "queue", "move", "rename_same_folder", "files", "skip_files",
                     "delete_files"})
    FIELDS = ["hashString", "name", "status", "percentDone", "rateDownload", "rateUpload", "sizeWhenDone",
              "leftUntilDone", "eta", "addedDate", "doneDate", "peersSendingToUs", "peersGettingFromUs",
              "queuePosition", "uploadRatio", "downloadDir", "error", "metadataPercentComplete"]

    def __init__(self, cfg):
        super().__init__(cfg)
        url = cfg.url.rstrip("/")
        self.endpoint = url if url.endswith("/rpc") else f"{url}/transmission/rpc"
        self.session = ""

    async def rpc(self, method, **args):
        auth = (self.cfg.username, self.cfg.secret) if self.cfg.username else None
        for _ in range(2):
            r = await self._send("POST", self.endpoint, json={"method": method, "arguments": args}, auth=auth,
                                 headers={"X-Transmission-Session-Id": self.session})
            if r.status_code == 409:  # first call, or Transmission restarted: it hands out a new session id
                self.session = r.headers.get("X-Transmission-Session-Id", "")
                continue
            r.raise_for_status()
            body = self.read(r)
            if body.get("result") != "success":
                raise self.refused(body.get("result"))
            return body.get("arguments") or {}
        raise self.down("no session id")

    async def version(self):
        return str((await self.rpc("session-get", fields=["version"])).get("version", ""))[:40]

    @staticmethod
    def state(t):
        done = t["percentDone"] >= 1
        if t.get("error") in (3,):  # local error (disk...); 1 and 2 are warnings from the source
            return "error"
        return {0: "stoppedUP" if done else "stoppedDL", 1: "checkingUP" if done else "checkingDL",
                2: "checkingUP" if done else "checkingDL", 3: "queuedDL",
                4: "metaDL" if t.get("metadataPercentComplete", 1) < 1 else
                "downloading" if t.get("rateDownload") else "stalledDL",
                5: "queuedUP", 6: "uploading" if t.get("rateUpload") else "stalledUP"}.get(t["status"], "stalledDL")

    async def items(self):
        out = []
        for t in (await self.rpc("torrent-get", fields=self.FIELDS)).get("torrents", []):
            done = t["percentDone"] >= 1
            out.append({
                "remote": t["hashString"].lower(), "hash": t["hashString"].lower(), "name": t["name"],
                "category": "", "tags": "", "save_path": t["downloadDir"],
                "content_path": f"{t['downloadDir'].rstrip('/')}/{t['name']}", "progress": t["percentDone"],
                "state": self.state(t), "dlspeed": t.get("rateDownload", 0), "upspeed": t.get("rateUpload", 0),
                "size": t.get("sizeWhenDone", 0), "amount_left": t.get("leftUntilDone", 0), "eta": _eta(t.get("eta")),
                "added_on": t.get("addedDate", 0), "completion_on": t.get("doneDate", 0),
                "num_seeds": t.get("peersSendingToUs", 0), "num_complete": t.get("peersSendingToUs", 0),
                "num_leechs": t.get("peersGettingFromUs", 0),
                "priority": 0 if done else t.get("queuePosition", 0) + 1, "ratio": max(t.get("uploadRatio", 0), 0)})
        return out

    async def add(self, kind, payload, save_path, tags, category, name=None):
        args = {"download-dir": save_path, "paused": False}
        if kind == "magnet":
            args["filename"] = payload
        else:
            args["metainfo"] = base64.b64encode(payload).decode()
        res = await self.rpc("torrent-add", **args)
        if res.get("torrent-duplicate"):
            raise self.refused("duplicate torrent", AlreadyAdded)
        added = res.get("torrent-added") or {}
        return (added.get("hashString") or payload_hash(kind, payload) or "").lower() or None

    async def stop(self, ids):
        await self.rpc("torrent-stop", ids=list(ids))

    async def start(self, ids):
        await self.rpc("torrent-start", ids=list(ids))

    async def recheck(self, ids):
        await self.rpc("torrent-verify", ids=list(ids))

    async def queue_move(self, ids, where):
        await self.rpc(f"queue-move-{where}", ids=list(ids))

    async def top_priority(self, ids):
        await self.rpc("queue-move-top", ids=list(ids))

    async def delete(self, ids, files=True):
        await self.rpc("torrent-remove", ids=list(ids), **{"delete-local-data": bool(files)})

    async def move(self, ids, location):
        await self.rpc("torrent-set-location", ids=list(ids), location=location, move=True)

    async def rename_file(self, remote, old, new):
        """Transmission renames the last part of a path only: a file that changes folder stays where it is."""
        if old.rpartition("/")[0] != new.rpartition("/")[0]:  # "a.cbz" has the folder "", like "b.cbz"
            self.no("rename")
        await self.rpc("torrent-rename-path", ids=[remote], path=old, name=new.rsplit("/", 1)[-1])

    async def files(self, remote):
        found = (await self.rpc("torrent-get", ids=[remote], fields=["files", "fileStats"])).get("torrents", [])
        if not found:
            return []
        t = found[0]
        return [{"index": i, "name": f["name"], "size": f["length"],
                 "progress": (f["bytesCompleted"] / f["length"]) if f["length"] else 1,
                 "priority": 1 if s.get("wanted", True) else 0}
                for i, (f, s) in enumerate(zip(t.get("files", []), t.get("fileStats", [])))]

    async def skip_files(self, remote, indexes):
        await self.rpc("torrent-set", ids=[remote], **{"files-unwanted": list(indexes)})


class Deluge(Client):
    """Deluge 2 through its Web UI JSON-RPC (the Web UI password; the web UI must be connected to a daemon)."""
    kind, label = "deluge", "Deluge"
    can = frozenset({"pause", "recheck", "queue", "move", "rename", "files", "skip_files", "delete_files"})
    KEYS = ["name", "hash", "state", "progress", "download_payload_rate", "upload_payload_rate", "total_wanted",
            "total_done", "eta", "time_added", "completed_time", "num_seeds", "total_seeds", "num_peers", "queue",
            "ratio", "save_path", "is_finished"]

    def __init__(self, cfg):
        super().__init__(cfg)
        self.endpoint = f"{cfg.url.rstrip('/')}/json"
        self.ids = itertools.count(1)
        self.lock = asyncio.Lock()

    async def _call(self, method, params):
        r = await self._send("POST", self.endpoint, json={"method": method, "params": params, "id": next(self.ids)})
        r.raise_for_status()
        return self.read(r)

    async def login(self):
        body = await self._call("auth.login", [self.cfg.secret])
        if not body.get("result"):
            raise self.down("login refused", "login_refused")
        if not (await self._call("web.connected", [])).get("result"):
            hosts = (await self._call("web.get_hosts", [])).get("result") or []
            if not hosts:
                raise self.down("no daemon")
            await self._call("web.connect", [hosts[0][0]])

    async def rpc(self, method, *params):
        body = await self._call(method, list(params))
        if (body.get("error") or {}).get("code") in (1, 2):  # not signed in, or the web UI lost its daemon
            async with self.lock:
                await self.login()
            body = await self._call(method, list(params))
        if body.get("error"):
            text = str(body["error"].get("message"))
            raise self.refused(text, AlreadyAdded if "already in session" in text else ClientError)
        return body.get("result")

    async def version(self):
        return str(await self.rpc("daemon.get_version"))[:40]

    @staticmethod
    def state(t):
        finished = t.get("is_finished") or t.get("progress", 0) >= 100
        s = t.get("state")
        if s == "Downloading":
            if not t.get("total_wanted"):
                return "metaDL"
            return "downloading" if t.get("download_payload_rate") else "stalledDL"
        return {"Seeding": "uploading" if t.get("upload_payload_rate") else "stalledUP",
                "Paused": "pausedUP" if finished else "pausedDL", "Checking": "checkingUP" if finished else "checkingDL",
                "Allocating": "checkingDL", "Queued": "queuedUP" if finished else "queuedDL", "Error": "error",
                "Moving": "moving"}.get(s, "stalledDL")

    async def items(self):
        out = []
        for tid, t in ((await self.rpc("core.get_torrents_status", {}, self.KEYS)) or {}).items():
            done = t.get("total_done", 0)
            out.append({
                "remote": tid.lower(), "hash": tid.lower(), "name": t.get("name", ""), "category": "", "tags": "",
                "save_path": t.get("save_path", ""),
                "content_path": f"{t.get('save_path', '').rstrip('/')}/{t.get('name', '')}",
                "progress": t.get("progress", 0) / 100, "state": self.state(t),
                "dlspeed": t.get("download_payload_rate", 0), "upspeed": t.get("upload_payload_rate", 0),
                "size": t.get("total_wanted", 0), "amount_left": max(0, t.get("total_wanted", 0) - done),
                "eta": _eta(t.get("eta")), "added_on": int(t.get("time_added", 0)),
                "completion_on": int(t.get("completed_time", 0) or 0), "num_seeds": t.get("num_seeds", 0),
                "num_complete": max(t.get("total_seeds", 0), 0), "num_leechs": t.get("num_peers", 0),
                "priority": t.get("queue", -1) + 1 if t.get("queue", -1) >= 0 else 0,
                "ratio": max(t.get("ratio", 0), 0)})
        return out

    async def add(self, kind, payload, save_path, tags, category, name=None):
        # Deluge's own "Move completed to" would take the files out of the series folder.
        options = {"download_location": save_path, "add_paused": False, "move_completed": False}
        if kind == "magnet":
            tid = await self.rpc("core.add_torrent_magnet", payload, options)
        else:
            tid = await self.rpc("core.add_torrent_file", "release.torrent", base64.b64encode(payload).decode(),
                                 options)
        return (tid or payload_hash(kind, payload) or "").lower() or None

    async def stop(self, ids):
        await self.rpc("core.pause_torrents", list(ids))

    async def start(self, ids):
        await self.rpc("core.resume_torrents", list(ids))

    async def recheck(self, ids):
        await self.rpc("core.force_recheck", list(ids))

    async def queue_move(self, ids, where):
        await self.rpc(f"core.queue_{where}", list(ids))

    async def top_priority(self, ids):
        await self.rpc("core.queue_top", list(ids))

    async def delete(self, ids, files=True):
        await self.rpc("core.remove_torrents", list(ids), bool(files))

    async def move(self, ids, location):
        await self.rpc("core.move_storage", list(ids), location)

    async def files(self, remote):
        st = await self.rpc("core.get_torrent_status", remote, ["files", "file_progress", "file_priorities"]) or {}
        progress, prios = st.get("file_progress") or [], st.get("file_priorities") or []
        return [{"index": f["index"], "name": f["path"], "size": f["size"],
                 "progress": progress[n] if n < len(progress) else 0, "priority": prios[n] if n < len(prios) else 1}
                for n, f in enumerate(st.get("files") or [])]

    async def rename_file(self, remote, old, new):
        index = next((f["index"] for f in await self.files(remote) if f["name"] == old), None)
        if index is None:
            raise self.refused(f"no file {old}")
        await self.rpc("core.rename_files", remote, [[index, new]])

    async def skip_files(self, remote, indexes):
        prios = [f["priority"] for f in sorted(await self.files(remote), key=lambda f: f["index"])]
        for i in indexes:
            if 0 <= i < len(prios):
                prios[i] = 0
        await self.rpc("core.set_torrent_options", [remote], {"file_priorities": prios})


class RTorrent(Client):
    """rTorrent XML-RPC (ruTorrent's /RPC2). No rename, no move, no queue order; removing keeps the files."""
    kind, label = "rtorrent", "rTorrent"
    can = frozenset({"pause", "recheck", "files", "skip_files"})
    FIELDS = ("d.hash=", "d.name=", "d.state=", "d.is_active=", "d.complete=", "d.size_bytes=",
              "d.completed_bytes=", "d.down.rate=", "d.up.rate=", "d.ratio=", "d.directory=", "d.is_multi_file=",
              "d.hashing=", "d.load_date=", "d.timestamp.finished=", "d.peers_complete=", "d.peers_accounted=",
              "d.wanted_chunks=", "d.is_meta=")

    def __init__(self, cfg):
        super().__init__(cfg)
        url = cfg.url.rstrip("/")
        self.endpoint = url if re.search(r"/[^/:]+$", url.split("//", 1)[-1]) else f"{url}/RPC2"
        self.whole: dict[str, int] = {}  # {torrent: bytes it had when every file still wanted was found complete}

    async def call(self, method, *params):
        auth = (self.cfg.username, self.cfg.secret) if self.cfg.username else None
        r = await self._send("POST", self.endpoint, content=xmlrpc.client.dumps(params, method),
                             headers={"Content-Type": "text/xml"}, auth=auth)
        r.raise_for_status()
        try:
            return xmlrpc.client.loads(r.text)[0][0]
        except xmlrpc.client.Fault as exc:
            raise self.refused(exc.faultString) from exc
        except Exception as exc:  # noqa: BLE001  not XML-RPC at all: wrong address
            raise self.down("not XML-RPC") from exc

    async def version(self):
        return str(await self.call("system.client_version"))[:40]

    @staticmethod
    def state(row):
        (_, _, started, active, complete, size, _, down, up, *_rest) = row
        hashing = row[12]
        if hashing:
            return "checkingUP" if complete else "checkingDL"
        if not size:
            return "metaDL"
        if not started:
            return "stoppedUP" if complete else "stoppedDL"
        if row[18:] == [1]:  # a magnet still looking for its file list
            return "metaDL"
        if not active:
            return "pausedUP" if complete else "pausedDL"
        if complete:
            return "uploading" if up else "stalledUP"
        return "downloading" if down else "stalledDL"

    async def rows(self):
        return await self.call("d.multicall2", "", "main", *self.FIELDS)

    async def items(self):
        out = []
        for row in await self.rows():
            if not row[4] and row[6] and not row[12] and row[17:18] == [0] and await self.has_all(row):
                row[4] = 1  # what is left was skipped on purpose: rTorrent keeps it "incomplete" for ever
            h, name, _, _, complete, size, done, down, up, ratio, directory, multi = row[:12]
            save = directory.rstrip("/").rsplit("/", 1)[0] if multi else directory
            left = 0 if complete else max(0, size - done)
            out.append({
                "remote": h.lower(), "hash": h.lower(), "name": name, "category": "", "tags": "", "save_path": save,
                "content_path": directory if multi else f"{directory.rstrip('/')}/{name}",
                "progress": 1 if complete else (done / size) if size else 0, "state": self.state(row),
                "dlspeed": down, "upspeed": up,
                "size": size, "amount_left": left, "eta": _eta(left / down if down else 0),
                "added_on": row[13], "completion_on": row[14], "num_seeds": row[15], "num_complete": row[15],
                "num_leechs": max(0, row[16] - row[15]), "priority": 0, "ratio": ratio / 1000})
        return out

    async def has_all(self, row) -> bool:
        """True when every file not skipped is whole; asked again only when the torrent got more data."""
        h, done = row[0], row[6]
        if self.whole.get(h) != done:
            wanted = [f for f in await self.files(h, row) if f["priority"]]
            if not wanted or any(f["progress"] < 1 for f in wanted):
                return False
            self.whole[h] = done
        return True

    @staticmethod
    def quote(value: str) -> str:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    async def add(self, kind, payload, save_path, tags, category, name=None):
        h = payload_hash(kind, payload)
        if v2_only(kind, payload):  # some versions crash on it, the others drop it without a word
            raise self.refused("BitTorrent v2 torrent")
        if any(r[0].lower() == h for r in await self.rows()):  # loaded twice, rTorrent says nothing
            raise self.refused("duplicate torrent", AlreadyAdded)
        try:  # it creates only the last folder of a path, and a torrent whose folder is missing never starts
            await self.call("execute.throw", "", "mkdir", "-p", save_path)
        except ClientError as exc:  # no mkdir there: the folder may well exist already
            log.warning("%s: folder %s not created: %s", self.cfg.name, save_path, exc)
        commands = [f"d.directory.set={self.quote(save_path)}", f"d.custom1.set={self.quote(category)}"]
        if kind == "magnet":
            await self.call("load.start", "", payload, *commands)
        else:
            await self.call("load.raw_start", "", xmlrpc.client.Binary(payload), *commands)
        return h

    async def stop(self, ids):
        for h in ids:
            await self.call("d.stop", h.upper())

    async def start(self, ids):
        for h in ids:
            await self.call("d.start", h.upper())
            await self.call("d.resume", h.upper())

    async def recheck(self, ids):
        for h in ids:
            await self.call("d.check_hash", h.upper())

    async def top_priority(self, ids):
        return None  # no queue: every rTorrent download runs at once

    async def delete(self, ids, files=True):
        """d.erase drops the torrent; rTorrent itself never deletes data."""
        for h in ids:
            await self.call("d.erase", h.upper())

    async def files(self, remote, row=None):
        row = row or next((r for r in await self.rows() if r[0].lower() == remote.lower()), None)
        if row is None or row[18:] == [1]:  # a magnet still looking for its file list: its only "file" is itself
            return []
        # Its files are given inside its folder, and a release folder may well hold a single one.
        base = row[10].rstrip("/").rsplit("/", 1)[-1] + "/" if row[11] else ""
        rows = await self.call("f.multicall", remote.upper(), "", "f.path=", "f.size_bytes=", "f.completed_chunks=",
                               "f.size_chunks=", "f.priority=")
        return [{"index": i, "name": base + path, "size": size, "progress": (got / chunks) if chunks else 1,
                 "priority": prio} for i, (path, size, got, chunks, prio) in enumerate(rows)]

    async def skip_files(self, remote, indexes):
        for i in indexes:
            await self.call("f.priority.set", f"{remote.upper()}:f{i}", 0)
        await self.call("d.update_priorities", remote.upper())


class Sabnzbd(Client):
    """SABnzbd API (API key). Jobs land in the folder of their category; Lire moves them into the series folder."""
    kind, label, protocol = "sabnzbd", "SABnzbd", USENET
    can = frozenset({"pause", "queue", "delete_files"})

    def __init__(self, cfg):
        super().__init__(cfg)
        url = cfg.url.rstrip("/")
        self.endpoint = url if url.endswith("/api") else f"{url}/api"
        self.positions: dict[str, int] = {}

    async def api(self, mode, method="GET", files=None, **params):
        query = {"mode": mode, "output": "json", "apikey": self.cfg.secret, **params}
        r = await self._send(method, self.endpoint, params=query, files=files)
        r.raise_for_status()
        body = self.read(r)
        if isinstance(body, dict) and body.get("status") is False:
            err = str(body.get("error") or "refused")
            if "api key" in err.lower():
                raise self.down("key refused", "login_refused")
            raise self.refused(err)
        return body

    async def version(self):
        await self.api("queue", limit=1)  # the version answers without a key: this checks the key too
        return str((await self.api("version")).get("version", ""))[:40]

    async def items(self):
        queue = (await self.api("queue", limit=500)).get("queue", {})
        history = (await self.api("history", limit=250)).get("history", {})
        speed = float(queue.get("kbpersec") or 0) * 1024
        out, self.positions = [], {}
        for n, s in enumerate(queue.get("slots", [])):
            status = s.get("status", "")
            size, left = float(s.get("mb") or 0) * 2**20, float(s.get("mbleft") or 0) * 2**20
            running = status == "Downloading"
            self.positions[s["nzo_id"]] = n
            out.append({
                "remote": s["nzo_id"], "name": s.get("filename", ""), "category": s.get("cat", ""), "tags": "",
                "save_path": "", "content_path": "", "progress": float(s.get("percentage") or 0) / 100,
                "state": {"Downloading": "downloading" if speed else "stalledDL", "Paused": "pausedDL",
                          "Queued": "queuedDL", "Fetching": "metaDL", "Grabbing": "metaDL",
                          "Checking": "checkingDL", "Propagating": "queuedDL"}.get(status, "queuedDL"),
                "dlspeed": speed if running else 0, "upspeed": 0, "size": int(size), "amount_left": int(left),
                "eta": _eta(_hms(s.get("timeleft"))), "added_on": int(s.get("time_added") or 0), "completion_on": 0,
                "num_seeds": 0, "num_complete": 0, "num_leechs": 0, "priority": n + 1, "ratio": 0})
            if running:  # SABnzbd gives one speed for the whole queue: it goes to the job downloading
                speed = 0
        for s in history.get("slots", []):
            status = s.get("status", "")
            storage = s.get("storage") or ""
            ok, failed = status == "Completed", status == "Failed"
            out.append({
                "remote": s["nzo_id"], "name": s.get("name", ""), "category": s.get("category", ""), "tags": "",
                "save_path": storage.rstrip("/").rsplit("/", 1)[0] if storage else "", "content_path": storage,
                "progress": 0 if failed else 1, "state": DONE_UP if ok else USENET_FAILED if failed else "moving",
                "dlspeed": 0, "upspeed": 0, "size": int(s.get("bytes") or 0), "amount_left": 0, "eta": INFINITE_ETA,
                "added_on": int(s.get("completed") or 0) - int(s.get("download_time") or 0),
                "completion_on": int(s.get("completed") or 0), "num_seeds": 0, "num_complete": 0, "num_leechs": 0,
                "priority": 0, "ratio": 0, "error": s.get("fail_message") or ""})
        return out

    async def add(self, kind, payload, save_path, tags, category, name=None):
        if kind != "nzb":
            raise self.refused("not an NZB")
        name = job_name(name)
        params = {"cat": category, "priority": "-100", "nzbname": name}  # -100: the category's own priority
        res = await self.api("addfile", method="POST", files={"name": (f"{name}.nzb", payload, "application/x-nzb")},
                             **params)
        ids = res.get("nzo_ids") or []
        if not ids:
            raise self.refused("NZB refused")
        return ids[0]

    async def stop(self, ids):
        await self.api("queue", name="pause", value=",".join(ids))

    async def start(self, ids):
        await self.api("queue", name="resume", value=",".join(ids))

    async def queue_move(self, ids, where):
        if not self.positions:
            await self.items()
        last = max(self.positions.values(), default=0)
        for i in ids:
            now = self.positions.get(i, 0)
            to = {"top": 0, "bottom": last, "up": max(0, now - 1), "down": min(last, now + 1)}[where]
            await self.api("switch", value=i, value2=to)

    async def top_priority(self, ids):
        for i in ids:
            await self.api("queue", name="priority", value=i, value2="1")

    async def delete(self, ids, files=True):
        """From the queue and from the history; with files, only what SABnzbd still holds goes (a finished job
        Lire already moved into its series folder is not there any more)."""
        joined, flag = ",".join(ids), "1" if files else "0"
        refused = None
        for where in ("queue", "history"):  # it refuses the one that does not hold the job (any more)
            try:
                await self.api(where, name="delete", value=joined, del_files=flag)
            except ClientError as exc:
                refused = exc
        if refused and {t["remote"] for t in await self.items()} & set(ids):
            raise refused


class Nzbget(Client):
    """NZBGet JSON-RPC (control user and password). Removing a job keeps its files."""
    kind, label, protocol = "nzbget", "NZBGet", USENET
    can = frozenset({"pause", "queue"})
    WORKING = {"PP_QUEUED", "LOADING_PARS", "VERIFYING_SOURCES", "REPAIRING", "VERIFYING_REPAIRED", "RENAMING",
               "UNPACKING", "MOVING", "EXECUTING_SCRIPT", "PP_FINISHED"}

    def __init__(self, cfg):
        super().__init__(cfg)
        url = cfg.url.rstrip("/")
        self.endpoint = url if url.endswith("/jsonrpc") else f"{url}/jsonrpc"

    async def rpc(self, method, *params):
        r = await self._send("POST", self.endpoint, json={"method": method, "params": list(params)},
                             auth=(self.cfg.username, self.cfg.secret))
        r.raise_for_status()
        body = self.read(r)
        if body.get("error"):
            raise self.refused(body["error"].get("message") if isinstance(body["error"], dict) else body["error"])
        return body.get("result")

    async def version(self):
        return str(await self.rpc("version"))[:40]

    @staticmethod
    def size(item, key):
        return (item.get(f"{key}Hi", 0) << 32) + item.get(f"{key}Lo", 0)

    async def items(self):
        rate = (await self.rpc("status") or {}).get("DownloadRate", 0)
        out = []
        for n, g in enumerate(await self.rpc("listgroups", 0) or []):
            status = g.get("Status", "")
            size, left = self.size(g, "FileSize"), self.size(g, "RemainingSize")
            working = status in self.WORKING
            if left and self.size(g, "PausedSize") >= left:  # every file paused: NZBGet may still say DOWNLOADING
                status = "PAUSED"
            running = status == "DOWNLOADING"
            out.append({
                "remote": str(g["NZBID"]), "name": g.get("NZBName", ""), "category": g.get("Category", ""),
                "tags": "", "save_path": "", "content_path": g.get("FinalDir") or g.get("DestDir") or "",
                "progress": 1 if working else (1 - left / size) if size else 0,
                "state": "moving" if working else {"QUEUED": "queuedDL", "PAUSED": "pausedDL",
                                                   "DOWNLOADING": "downloading" if rate else "stalledDL",
                                                   "FETCHING": "metaDL"}.get(status, "queuedDL"),
                "dlspeed": rate if running else 0, "upspeed": 0, "size": size, "amount_left": left,
                "eta": _eta(left / rate if running and rate else 0), "added_on": 0, "completion_on": 0,
                "num_seeds": 0, "num_complete": 0, "num_leechs": 0, "priority": n + 1, "ratio": 0})
        for g in await self.rpc("history", False) or []:
            status = g.get("Status", "")
            if status.startswith("DELETED") or g.get("Kind", "NZB") != "NZB":
                continue
            ok = status.startswith(("SUCCESS", "WARNING"))
            final = g.get("FinalDir") or g.get("DestDir") or ""
            out.append({
                "remote": str(g["NZBID"]), "name": g.get("Name", ""), "category": g.get("Category", ""), "tags": "",
                "save_path": final.rstrip("/").rsplit("/", 1)[0] if final else "", "content_path": final,
                "progress": 1 if ok else 0, "state": DONE_UP if ok else USENET_FAILED, "dlspeed": 0, "upspeed": 0,
                "size": self.size(g, "FileSize"), "amount_left": 0, "eta": INFINITE_ETA, "added_on": 0,
                "completion_on": g.get("HistoryTime", 0), "num_seeds": 0, "num_complete": 0, "num_leechs": 0,
                "priority": 0, "ratio": 0})
        return out

    async def add(self, kind, payload, save_path, tags, category, name=None):
        if kind != "nzb":
            raise self.refused("not an NZB")
        # FORCE: what NZBGet takes for a duplicate (the same title from another indexer) would be dropped in silence,
        # and Lire asks for a release again only when the first one failed or a person wants it.
        nzb_id = await self.rpc("append", f"{job_name(name)}.nzb", base64.b64encode(payload).decode(), category,
                                0, False, False, "", 0, "FORCE", [])
        if not nzb_id or nzb_id <= 0:
            raise self.refused("NZB refused")
        return str(nzb_id)

    async def edit(self, command, param, ids):
        if not await self.rpc("editqueue", command, param, [int(i) for i in ids]):
            raise self.refused(f"{command} refused")

    async def queued(self, ids):
        """Those of these jobs still in the queue (a finished or failed one has nothing to pause)."""
        live = {str(g["NZBID"]) for g in await self.rpc("listgroups", 0) or []}
        return [i for i in ids if i in live]

    async def stop(self, ids):
        if live := await self.queued(ids):
            await self.edit("GroupPause", "", live)

    async def start(self, ids):
        if live := await self.queued(ids):
            await self.edit("GroupResume", "", live)

    async def queue_move(self, ids, where):
        command = {"top": "GroupMoveTop", "bottom": "GroupMoveBottom"}.get(where, "GroupMoveOffset")
        await self.edit(command, {"up": "-1", "down": "1"}.get(where, ""), ids)

    async def top_priority(self, ids):
        await self.edit("GroupSetPriority", "50", ids)

    async def delete(self, ids, files=True):
        """Out of the queue or the history; NZBGet's API never deletes finished files."""
        live = await self.queued(ids)
        if live:
            await self.edit("GroupFinalDelete", "", live)
        if done := [i for i in ids if i not in live]:
            try:
                await self.edit("HistoryFinalDelete", "", done)
            except ClientError:  # refused too when the job is already gone, which is what was asked
                if {str(g["NZBID"]) for g in await self.rpc("history", False) or []} & set(done):
                    raise


KINDS = {c.kind: c for c in (QBittorrent, Transmission, Deluge, RTorrent, Sabnzbd, Nzbget)}
ACTIONS = ("pause", "recheck", "queue", "move", "rename", "files", "skip_files", "delete_files")


def capabilities(kind: str) -> dict:
    """What the Settings page says a client can and cannot do."""
    cls = KINDS[kind]
    can = set(cls.can)
    rename = "full" if "rename" in can else "same_folder" if "rename_same_folder" in can else (
        "disk" if cls.protocol == USENET else "none")
    return {"kind": kind, "label": cls.label, "protocol": cls.protocol, "rename": rename,
            "can": sorted(a for a in ACTIONS if a in can), "cannot": sorted(a for a in ACTIONS if a not in can
                                                                         and a != "rename" and a != "files"),
            "user": kind not in ("sabnzbd", "deluge"), "secret": "api_key" if kind == "sabnzbd" else "password"}


# ---------- What Lire remembers of items in clients without tags ----------

class ItemStore:
    """Tags, Lire category and target folder of the items Lire added to clients that do not keep tags. Of the others, the
    tags Lire has just written (wrote), or all of its own, by the torrent's hash, when it keeps them itself (keep)."""
    COLS = ("remote_id", "info_hash", "category", "tags", "save_path", "moved_to")

    def __init__(self, db):
        self.db = db  # callable giving a sqlite3 connection (main.db)

    def load(self, client_id) -> dict:
        with self.db() as con:
            rows = con.execute(f"SELECT {', '.join(self.COLS)} FROM client_items WHERE client_id = ?",
                               (client_id,)).fetchall()
        return {r[0]: dict(zip(self.COLS, r)) for r in rows}

    def save(self, client_id, remote, **values):
        with self.db() as con:
            con.execute("INSERT OR IGNORE INTO client_items (client_id, remote_id, added_at) VALUES (?,?,?)",
                        (client_id, remote, time.time()))
            for key, value in values.items():
                if key in self.COLS[1:] or key == "added_at":
                    con.execute(f"UPDATE client_items SET {key} = ? WHERE client_id = ? AND remote_id = ?",
                                (value, client_id, remote))

    def add_tags(self, client_id, remotes, tags):
        known = self.load(client_id)
        for remote in remotes:
            have = [x for x in ((known.get(remote) or {}).get("tags") or "").split(",") if x]
            have += [x.strip() for x in tags.split(",") if x.strip() and x.strip() not in have]
            self.save(client_id, remote, tags=",".join(have))

    def wrote(self, client_id, remotes, tags):
        """Tags a client that keeps them has just accepted, for WROTE seconds: they outlive a restart."""
        now, new = time.time(), [x.strip() for x in tags.split(",") if x.strip()]
        with self.db() as con:
            con.execute("DELETE FROM client_items WHERE client_id = ? AND info_hash IS NULL AND category IS NULL "
                        "AND abs(? - added_at) > ?", (client_id, now, WROTE))
        known = self.just_wrote(client_id)
        for remote in remotes:
            have = known.get(remote, [])
            self.save(client_id, remote, tags=",".join(have + [x for x in new if x not in have]), added_at=now)

    def keep(self, client_id, h, tags, added_on=None):
        """`added_on`: the client's own date, which tells this torrent from the same one added again later."""
        self.save(client_id, h, info_hash=h, tags=",".join(tags), added_at=added_on)

    def kept(self, client_id) -> dict:
        """{hash: (tags, added_on)}"""
        with self.db() as con:
            rows = con.execute("SELECT info_hash, tags, added_at FROM client_items WHERE client_id = ? AND "
                               "info_hash IS NOT NULL", (client_id,)).fetchall()
        return {h: (split_tags(tags), added_on) for h, tags, added_on in rows}

    def just_wrote(self, client_id) -> dict:
        with self.db() as con:
            rows = con.execute("SELECT remote_id, tags FROM client_items WHERE client_id = ? AND info_hash IS NULL "
                               "AND category IS NULL AND abs(? - added_at) <= ?", (client_id, time.time(), WROTE)).fetchall()
        return {remote: [x for x in (tags or "").split(",") if x] for remote, tags in rows}

    def forget(self, client_id, remotes):
        with self.db() as con:
            con.executemany("DELETE FROM client_items WHERE client_id = ? AND remote_id = ?",
                            [(client_id, r) for r in remotes])


def split_tags(text) -> list:
    return [x.strip() for x in (text or "").split(",") if x.strip()]


def with_tags(item: dict, wrote) -> dict:
    have = split_tags(item.get("tags"))
    late = [x for x in wrote or () if x not in have]
    return {**item, "tags": ",".join(have + late)} if late else item


# ---------- All clients as one ----------

class Downloads:
    """Every enabled client behind qBittorrent's interface (see the module docstring)."""

    def __init__(self, store: ItemStore | None = None):
        self.clients: list[Client] = []
        self.roots = default_roots()  # Lire's reference save folders
        self.categories = {k.name: k.category for k in kinds.KINDS.values()}  # Lire's category of each shelf
        self.store = store
        self.where: dict[str, tuple[Client, str]] = {}
        self.seen: dict[int, list] = {}  # {client id: what it listed last}, for the time it does not answer
        self.lost: dict[int, tuple[float, ClientDown]] = {}  # {client id: (when, why)} it did not answer
        self.problems: dict[tuple, dict] = {}  # {(client id, job): why a finished job is not in its series folder}
        self.apart: set[tuple] = set()  # (client id, torrent) whose files are in a completed folder, only ever read
        self.awaiting: set[tuple] = set()  # (client id, torrent) finished, its files not in the completed folder yet
        self.untidy: dict[int, tuple[float, str]] = {}  # {client id: (not before, why)} its tags could not be moved
        self.unused: dict[int, dict] = {}  # {client id: {tag: since when no torrent shows it}}
        self.swept: set[int] = set()  # clients whose list of tags holds none of Lire's any more
        self.given: dict[tuple, float] = {}  # {(client id, hash): when its tags were written back}
        self.loader = None  # called once before first use when nothing configured the clients yet
        self.configured = False

    # --- configuration ---

    def configure(self, configs, roots=None, categories=None):
        """New client list; a client whose settings did not change keeps its connection (and session)."""
        old = {(c.cfg.id, c.kind): c for c in self.clients}
        self.roots = dict(roots or self.roots)
        self.categories = dict(categories or self.categories)
        clients = []
        for cfg in configs:
            same = old.get((cfg.id, cfg.kind))
            if same and same.cfg == cfg:
                clients.append(same)
            else:
                clients.append(KINDS[cfg.kind](cfg))
                self.seen.pop(cfg.id, None)
                self.lost.pop(cfg.id, None)
                self.swept.discard(cfg.id)
                self.unused.pop(cfg.id, None)
        self.untidy = {}  # saved settings: tried again at once
        self.clients, self.where, self.configured = clients, {}, True

    def ensure(self):
        if not self.configured and self.loader:
            self.loader()

    def enabled(self, protocol=None):
        self.ensure()
        return sorted((c for c in self.clients if c.cfg.enabled and (protocol is None or c.protocol == protocol)),
                      key=lambda c: (c.cfg.priority, c.cfg.id))

    def accepts(self, protocol) -> bool:
        return bool(self.enabled(protocol))

    def pick(self, protocol) -> Client:
        """The client a new download of this protocol goes to: highest priority (1 first), then oldest. One that did
        not answer lately is passed over when another does."""
        found = self.enabled(protocol)
        if not found:
            raise NoClient(protocol)
        return next((c for c in found if c.cfg.id not in self.lost), found[0])

    def first(self, kind="qbittorrent"):
        return next((c for c in self.clients if c.kind == kind), None)

    # --- listing ---

    def present(self, client, item, meta):
        """One item as the rest of Lire reads it: Lire's paths, category and tags, a 40-hex 'hash'."""
        c = client.cfg
        shelf = {cat: k for k, cat in c.categories.items() if cat}.get(item.get("category"))
        category = self.categories.get(shelf) if shelf else None
        shelf = self.shelf_of((meta or {}).get("category")) or shelf
        if meta and meta.get("category"):
            category = meta["category"]
        guessed = False
        if category is None and client.protocol == TORRENT and not client.native_tags:
            for k, root in c.roots.items():  # added by hand: its folder tells the shelf
                at, base = (item.get("save_path") or "").rstrip("/"), (root or "").rstrip("/")
                if root and (_within(at, base) or (c.completed.get(k) and _within(at, f"{base}-lang"))):
                    category, guessed = self.categories.get(k), True  # books and audiobooks may share that folder
        save = swap_root(item.get("save_path") or "", c.roots, self.roots, shelf)
        content = swap_root(item.get("content_path") or "", c.roots, self.roots, shelf)
        tags = item.get("tags", "") if client.native_tags else (meta or {}).get("tags") or ""
        source, source_root = self.kept_apart(client, item.get("save_path"), shelf, tags)
        state, h, problem = item.get("state"), (item.get("hash") or "").lower(), self.problems.get((c.id, item["remote"]))
        if client.protocol == TORRENT and meta and meta.get("info_hash"):
            h = meta["info_hash"]  # a hybrid torrent this client lists under its v2 hash
        if client.protocol == USENET:
            h = (meta or {}).get("info_hash") or hashlib.sha1(f"{c.id}:{item['remote']}".encode()).hexdigest()
            problem = problem if (problem or {}).get("code") == "not_packed" else None
            if meta and meta.get("save_path"):
                save = meta["save_path"]
                if meta.get("moved_to"):
                    content = meta["moved_to"]
                elif state == DONE_UP:
                    state = "moving"  # finished, not in its series folder yet: settle() moves it
                    problem = self.problems.get((c.id, item["remote"]))
        return {**item, "hash": h, "category": category or item.get("category") or "", "tags": tags,
                "save_path": save, "content_path": content, "state": state, "client": c.id, "client_name": c.name,
                "protocol": client.protocol, "problem": problem, "source": source, "saved": item.get("save_path") or "",
                "source_root": source_root, "guessed": guessed, "stays": self.keeps(client, shelf, item.get("save_path")),
                "apart": bool(source) or not {APART_TAG, PLACED_TAG}.isdisjoint(x.strip() for x in tags.split(",")),
                "awaiting": bool(source) and (c.id, item["remote"]) in self.awaiting}

    @staticmethod
    def kept_apart(client, save_path, shelf, tags):
        """(folder of its files as Lire sees it, completed folder it is in) for a torrent saved under a shelf with a
        completed folder, else (None, None). Its folder tells, not its category: a cross-seed of another category
        shares the files. One Lire imported without placing it was saved into the library itself, before the shelf
        had a completed folder: it stays as it was."""
        c, at = client.cfg, (save_path or "").rstrip("/")
        have = {x.strip() for x in tags.split(",")}
        if client.protocol != TORRENT or not c.completed or ("lire-scanned" in have and PLACED_TAG not in have):
            return None, None
        # The other languages are in the folder beside ('-lang'), as in the library; the deepest folder wins, as in
        # swap_root, then the torrent's own shelf among those that share it.
        under = [(len(base), k == shelf, k, suffix) for k, root in c.roots.items() if root.rstrip("/")
                 for suffix in ("", "-lang") if _within(at, base := root.rstrip("/") + suffix)]
        deepest = max((u[0] for u in under), default=0)
        found = max((u for u in under if u[0] == deepest and c.completed.get(u[2])), default=None)
        if not found:
            return None, None
        root = c.completed[found[2]] + found[3]
        return root + at[deepest:], root

    @staticmethod
    def keeps(client, shelf, save_path) -> bool:
        """The torrents of this shelf keep their files where the client has them: it has a completed folder for it, or
        for one that shares its save folder. A torrent of no shelf does too, outside the folders of all of them."""
        c, at = client.cfg, (save_path or "").rstrip("/")
        if client.protocol != TORRENT or not c.completed:
            return False
        if shelf:
            return any(c.completed.get(k) and root == c.roots.get(shelf) for k, root in c.roots.items())
        return not any(_within(at, root.rstrip("/") + suffix) for root in c.roots.values() for suffix in ("", "-lang"))

    def folder_of(self, client, save_path, shelf) -> str:
        """One of Lire's save folders as this client names it. Books and audiobooks share Lire's: when the files of the
        shelf stay with the client, its own folder for that shelf counts."""
        return swap_root(save_path, self.roots, client.cfg.roots, shelf if self.keeps(client, shelf, "") else None)

    def placed_at(self, t, save_path, shelf) -> tuple[str, str]:
        """(folder, category) as the client of this item names them, for one of Lire's save folders."""
        client = next(c for c in self.clients if c.cfg.id == t["client"])
        return self.folder_of(client, save_path, shelf), client.cfg.categories.get(shelf) or ""

    def shelf_of(self, category):
        """The shelf one of Lire's categories names."""
        return next((k for k, cat in self.categories.items() if category and cat == category), None)

    async def listing(self, client):
        """(what this client lists, the ClientDown it raised instead)."""
        cid, exc = client.cfg.id, None
        at, why = self.lost.get(cid, (0, None))
        if cid in self.seen and time.time() - at < RETRY_DOWN:
            exc = why  # no page waits for it again so soon
        else:
            asked = time.time()
            try:
                self.seen[cid] = await client.items()
                self.lost.pop(cid, None)
            except (httpx.HTTPError, NotImplementedError) as err:
                text = str(err) if isinstance(err, (ClientDown, NotImplementedError)) else upstream.brief(err)
                exc = ClientDown(f"{client.cfg.name}, {text}", getattr(err, "code", "client_down"), client.cfg.name)
                exc.__cause__ = err
                if cid not in self.lost:
                    log.warning("download client not answering: %s", exc)
                self.lost[cid] = (time.time() if time.time() - asked > 2 else 0, exc)
        meta = self.store.load(cid) if self.store and not client.native_tags else {}
        wrote = self.store.just_wrote(cid) if self.store and client.native_tags else {}
        kept = self.kept(client)
        found = [self.present(client, with_tags(it, wrote.get(it["remote"], []) + self.own(it, kept)), meta.get(it["remote"]))
                 for it in self.seen.get(cid, ())]
        raw = [it.get("content_path") for it in self.seen.get(cid, ())]
        there = {path for path, it in zip(raw, found) if path and it["apart"]}
        for path, it in zip(raw, found):  # a cross-seed of one kept apart shares its files, and has no tag of Lire
            it["apart"] |= path in there and "lire" not in [x.strip() for x in it["tags"].split(",")]
            (self.apart.add if it["apart"] else self.apart.discard)((cid, it["remote"]))
        if exc:
            found = [{**it, "state": OFFLINE, "dlspeed": 0, "upspeed": 0, "eta": INFINITE_ETA} for it in found]
        return found, exc

    # --- the tags of a client that has some, kept by Lire (Config.tags_in_lire) ---

    def kept(self, client) -> dict:
        """What Lire keeps itself of the torrents of this client (ItemStore.kept). One removed from the client and added
        again is another torrent, as it would be with its tags in the client."""
        if not self.store or not client.native_tags:
            return {}
        known = self.store.kept(client.cfg.id)
        for it in self.seen.get(client.cfg.id, ()):
            h, added_on, remote = it["hash"].lower(), it.get("added_on"), it["remote"].lower()
            if h not in known and remote in known:  # sent by its v2 hash alone: its metadata brought the v1
                known[h] = known.pop(remote)
                self.store.keep(client.cfg.id, h, *known[h])
                self.store.forget(client.cfg.id, [remote])
            if h in known and added_on and known[h][1] != added_on:
                tags, before = known.pop(h)
                if before:
                    self.store.forget(client.cfg.id, [h])
                else:  # seen for the first time since Lire sent it
                    self.store.keep(client.cfg.id, h, tags, added_on)
                    known[h] = (tags, added_on)
        return known

    @staticmethod
    def own(item, kept) -> list:
        """Only while the client shows 'lire': a torrent one takes it off is not Lire's any more."""
        return kept[h][0] if "lire" in split_tags(item.get("tags")) and (h := item["hash"].lower()) in kept else []

    async def move_tags(self):
        """Lire's tags of each client go where its setting says. Any pass can be cut short, or refused by the client: what
        is known counts from both sides until it is whole on the right one, and the next pass goes on from there."""
        for client in self.enabled(TORRENT):
            cid = client.cfg.id
            if (not client.native_tags or not self.store or cid in self.lost or cid not in self.seen
                    or time.time() < self.untidy.get(cid, (0,))[0]):
                continue
            try:
                await (self.take_tags if client.cfg.tags_in_lire else self.give_tags)(client)
                self.untidy.pop(cid, None)
            except (httpx.HTTPError, sqlite3.Error) as exc:
                if cid not in self.untidy:
                    log.warning("%s: its tags are not all moved: %r", client.cfg.name, exc)
                self.untidy[cid] = (time.time() + UNTIDY, str(exc) if isinstance(exc, ClientDown) else upstream.why(exc))

    async def take_tags(self, client):
        """From the client to the database, read back there before anything is removed."""
        cid, kept, wrote, left = client.cfg.id, self.kept(client), self.store.just_wrote(client.cfg.id), {}
        for it in self.seen[cid]:
            have, h = split_tags(it.get("tags")), it["hash"].lower()
            shown = [x for x in have if OWN_RE.fullmatch(x)]
            before = kept.get(h, ([], 0))[0]
            new = [x for x in dict.fromkeys(shown + wrote.get(it["remote"], [])) if x not in before]
            if "lire" in have and new:
                self.store.keep(cid, h, before + new, it.get("added_on"))
            if "lire" in have and shown:
                left.setdefault(tuple(sorted(shown)), []).append((it["remote"], h))
        saved = self.store.kept(cid)
        self.given = {k: at for k, at in self.given.items() if k[0] != cid}
        for tags, items in left.items():
            if ids := [remote for remote, h in items if h in saved and set(tags) <= set(saved[h][0])]:
                await client.remove_tags(ids, tags)
        if left:
            log.info("%s: the tags of %d torrents are kept by Lire now", client.cfg.name, sum(map(len, left.values())))
        if left or cid not in self.swept:
            self.swept.discard(cid)
            names = {x for x in await client.tags() if OWN_RE.fullmatch(x)}
            carried = [set(split_tags(it.get("tags"))) for it in await client.items()] if names else []
            late = [tags for remote, tags in wrote.items() if remote not in {i for ids in left.values() for i, _ in ids}]
            held = {x for tags, _ in saved.values() for x in tags}  # another name is the user's, whatever its shape
            before, now = self.unused.get(cid, {}), time.time()
            free = self.unused[cid] = {x: before.get(x, now) for x in (names & held) - set().union(*carried, *late)}
            if gone := sorted(x for x, since in free.items() if now - since >= UNUSED):
                await client.delete_tags(gone)
            if len(gone) == len(free) and not any("lire" in tags and names & tags for tags in carried):
                self.swept.add(cid)  # nothing left to wait for

    async def give_tags(self, client):
        """From the database to the client. A client that lists late may show them before they are written: they are only
        forgotten when it still does WROTE seconds later."""
        cid, kept, back = client.cfg.id, self.kept(client), {}
        for it in self.seen[cid] if kept else ():
            h = it["hash"].lower()
            if not (tags := self.own(it, kept)):
                continue
            at = self.given.get((cid, h))
            if at is None or abs(time.time() - at) > WROTE:
                if at and set(tags) <= set(split_tags(it.get("tags"))):
                    self.store.forget(cid, [h])
                    del self.given[cid, h]
                else:
                    back.setdefault(tuple(tags), []).append((it["remote"], h))
        for tags, items in back.items():
            await client.add_tags([remote for remote, _ in items], ",".join(tags))
            self.given.update({(cid, h): time.time() for _, h in items})
        if back:
            log.info("%s: the tags of %d torrents are written back", client.cfg.name, sum(map(len, back.values())))

    async def torrents(self, sort=None, reverse=None, **_params):
        """Every item of every enabled client. When one does not answer, what it last listed stands for it (state
        OFFLINE): the others go on, and nothing it holds is taken for missing. Raises ClientDown when none answers, or
        when one does not and Lire never saw what it holds (it started without it)."""
        clients = self.enabled()
        answers = await asyncio.gather(*(self.listing(c) for c in clients))
        failed = [(c, exc) for c, (_, exc) in zip(clients, answers) if exc]
        unknown = next((exc for c, exc in failed if c.cfg.id not in self.seen), None)
        if failed and (unknown or len(failed) == len(clients)):
            raise unknown or failed[0][1]
        out = [item for found, _ in answers for item in found]
        self.where = {item["hash"]: (c, item["remote"]) for c, (found, _) in zip(clients, answers) for item in found}
        if sort:
            out.sort(key=lambda t: t.get(sort) or 0, reverse=str(reverse).lower() == "true")
        return out

    def offline(self) -> list[str]:
        """Names of the enabled clients the last listing went without."""
        return [c.cfg.name for c in self.enabled() if c.cfg.id in self.lost]

    async def groups(self, hashes):
        """[(client, [its ids])] for these hashes; unknown ones are looked up once in a fresh listing."""
        wanted = [h.lower() for h in hashes]
        if any(h not in self.where for h in wanted):
            await self.torrents()
        out: dict = {}
        for h in wanted:
            if h in self.where:
                client, remote = self.where[h]
                out.setdefault(client, []).append(remote)
        return list(out.items())

    # --- actions (hashes are Lire's) ---

    async def add(self, kind, payload, save_path, tags, category="manga", info_hash=None, release=None, flatten=False):
        """Hand a release to the highest-priority client of its protocol ('nzb' is usenet, the rest torrents).
        `flatten` drops the release folder where the client can (qBittorrent); elsewhere the import lifts it. Returns
        the hash Lire knows it by."""
        protocol = USENET if kind == "nzb" else TORRENT
        h = (info_hash if protocol == USENET else payload_hash(kind, payload)) or None
        if protocol == TORRENT and h is None:
            raise BadRelease("no torrent in the answer of the indexer")
        client = self.pick(protocol)
        c = client.cfg
        shelf = self.shelf_of(category) or kinds.DEFAULT
        folder = self.folder_of(client, save_path, shelf)
        apart = bool(self.kept_apart(client, folder, shelf, "")[0])
        if apart:
            tags = f"{tags},{APART_TAG}"
        # An empty work folder in the library says nothing of the client's own: two releases must not share it there.
        layout = {"flatten": True} if flatten and not apart and isinstance(client, QBittorrent) else {}
        if self.store and client.native_tags and c.tags_in_lire:  # first: once sent, it may be there whatever happens
            before = self.store.kept(c.id).get(h)
            self.store.keep(c.id, h, [x for x in split_tags(tags) if OWN_RE.fullmatch(x)])
            tags = ",".join(x for x in split_tags(tags) if not OWN_RE.fullmatch(x))
        try:
            remote = await client.add(kind, payload, folder, tags,
                                      c.categories.get(shelf) or category, name=release, **layout)
        except ClientError as exc:  # refused: what Lire knew of it stands
            if self.store and client.native_tags and c.tags_in_lire:
                if before:
                    self.store.keep(c.id, h, *before)
                elif not isinstance(exc, AlreadyAdded):  # else it is there: another grab may just have brought it
                    self.store.forget(c.id, [h])
            raise
        h = (h or remote or "").lower() or None
        if remote and self.store and not client.native_tags:
            self.store.save(c.id, remote, info_hash=h, category=category, tags=tags, save_path=save_path)
        self.seen.pop(c.id, None)  # what it holds changed: should it stop now, Lire no longer knows what is in it
        log.info("%s: added to %s", release or "release", c.name)
        return h

    async def _each(self, hashes, action, *args):
        for client, ids in await self.groups(hashes):
            await getattr(client, action)(ids, *args)

    async def stop(self, hashes):
        await self._each(hashes, "stop")

    async def start(self, hashes):
        await self._each(hashes, "start")

    async def recheck(self, hashes):
        await self._each(hashes, "recheck")

    async def queue_move(self, hashes, where):
        await self._each(hashes, "queue_move", where)

    async def top_priority(self, hashes):
        """A nicety: clients without a queue are skipped."""
        for client, ids in await self.groups(hashes):
            if "queue" in client.can:
                await client.top_priority(ids)

    async def delete(self, hashes, files=True):
        """Remove items; their files go too only when asked and the client can (see Client.can), never those of a
        completed folder."""
        for client, ids in await self.groups(hashes):
            apart = [i for i in ids if (client.cfg.id, i) in self.apart]
            if apart:
                await client.delete(apart, files=False)
            if own := [i for i in ids if i not in apart]:
                await client.delete(own, files=files and "delete_files" in client.can)
            self.seen.pop(client.cfg.id, None)
            if self.store:
                self.store.forget(client.cfg.id, [*ids, *(h.lower() for h in hashes)])
            for remote in ids:
                self.awaiting.discard((client.cfg.id, remote))
                if client.protocol == TORRENT:
                    self.problems.pop((client.cfg.id, remote), None)
        for h in hashes:
            self.where.pop(h.lower(), None)

    async def move(self, hashes, location, shelf=None):
        for client, ids in await self.groups(hashes):
            if client.protocol == USENET and self.store:  # settle() puts it there once finished
                meta = self.store.load(client.cfg.id)
                if any((meta.get(i) or {}).get("moved_to") for i in ids):
                    client.no("move")
                for i in ids:
                    self.store.save(client.cfg.id, i, save_path=location)
                continue
            if any((client.cfg.id, i) in self.apart for i in ids):
                client.no("move")
            await client.move(ids, self.folder_of(client, location, shelf))

    async def rename_file(self, info_hash, old, new):
        if new.startswith("/") or ".." in new.split("/"):
            raise ValueError(f"path outside the torrent: {new}")
        for client, ids in await self.groups([info_hash]):
            if (client.cfg.id, ids[0]) in self.apart:
                client.no("rename")
            await client.rename_file(ids[0], old, new)

    async def files(self, info_hash):
        for client, ids in await self.groups([info_hash]):
            return await client.files(ids[0])
        return []

    async def skip_files(self, info_hash, indexes):
        for client, ids in await self.groups([info_hash]):
            if "skip_files" in client.can:
                await client.skip_files(ids[0], indexes)

    async def add_tags(self, hashes, tags, category=None):
        """`category`: Lire's own, remembered for a client that has none, where the folder alone told it."""
        groups = await self.groups(hashes)
        names = {self.where[h][1]: h for h in map(str.lower, hashes) if h in self.where}  # saved settings empty `where`
        for client, ids in groups:
            if client.native_tags:
                if not (ids := await self.keep_tags(client, ids, names, tags)):
                    continue
                await client.add_tags(ids, tags)
                # A torrent just taken over may still be moving: until the client shows all of it, it is not Lire's.
                if self.store and "lire" not in [x.strip() for x in tags.split(",")]:
                    self.store.wrote(client.cfg.id, ids, tags)
            elif self.store:
                self.store.add_tags(client.cfg.id, ids, tags)
                for i in ids if category else ():
                    self.store.save(client.cfg.id, i, category=category)

    async def keep_tags(self, client, ids, names, tags) -> list:
        """add_tags of the torrents whose tags Lire keeps; returns the others. `names`: {id: hash}"""
        cid, new, kept = client.cfg.id, split_tags(tags), self.kept(client)
        lires = {it["remote"] for it in self.seen.get(cid, ()) if "lire" in split_tags(it.get("tags"))}
        mine = [i for i in ids if self.store and (
            names[i] in kept or (client.cfg.tags_in_lire and ("lire" in new or i in lires)))]
        for i in mine:
            known, added_on = kept.get(names[i], ([], None))
            self.store.keep(cid, names[i], [*dict.fromkeys(known + [x for x in new if OWN_RE.fullmatch(x)])], added_on)
            self.given.pop((cid, names[i]), None)
        if mine and (shown := [x for x in new if not OWN_RE.fullmatch(x)]):
            await client.add_tags(mine, ",".join(shown))
        return [i for i in ids if i not in mine]

    async def settle(self, to_local):
        """Finished usenet jobs move from where their client left them into their series folder (Lire's own move:
        nothing seeds). Never overwrites: a taken name gets ' (2)'. `to_local` maps Lire's paths to its mounts.
        A job left where it is says why (`problems`, shown in the queue)."""
        if not self.store:
            return
        for client in self.enabled(USENET):
            c = client.cfg
            meta = self.store.load(c.id)
            try:
                items = await client.items()
            except httpx.HTTPError as exc:  # a client that does not answer only delays its own jobs
                log.warning("%s: finished jobs not checked: %r", c.name, exc)
                continue
            places: dict[str, list] = {}  # {folder: its jobs}: NZBGet gives two jobs of the same name one folder
            for item in items:
                if not (meta.get(item["remote"]) or {}).get("moved_to"):
                    places.setdefault((item.get("content_path") or "").rstrip("/"), []).append(item)
            self.problems = {k: v for k, v in self.problems.items()
                             if k[0] != c.id or v["code"] == "not_packed"}
            for path, jobs in places.items():
                ours = [i for i in jobs if i.get("state") == DONE_UP and (meta.get(i["remote"]) or {}).get("save_path")]
                if not ours or (path and any(i.get("state") not in (DONE_UP, USENET_FAILED) for i in jobs)):
                    continue  # nothing of Lire's, or a job still at work in there
                item, m = ours[0], meta[ours[0]["remote"]]
                src = to_local(swap_root(path, c.roots, self.roots, self.shelf_of(m.get("category"))))
                dst_dir = to_local(m["save_path"])
                done = functools.partial(self.settled, c.id, ours, m["save_path"].rstrip("/"))
                try:  # one job that cannot move never holds back the others
                    if src is None or dst_dir is None or not src.exists():
                        raise Stays("unseen_folder", "a folder Lire cannot see")
                    shared = (not (item.get("name") or "").strip() or any(p.startswith(path + "/") for p in places)
                              or path in {r.rstrip("/") for r in c.roots.values() if r})
                    if shared and dst_dir not in (src, src.parent):  # unless nothing has to move
                        raise Stays("shared_folder", "the folder of other downloads too")
                    await self.bring(src, dst_dir, f"{c.id}:{item['remote']}", done)
                    log.info("%s: %s is in %s", c.name, item["name"], dst_dir)
                except (OSError, shutil.Error, Stays) as exc:
                    log.warning("%s: %s stays in %s: %s", c.name, item.get("name"), path, exc)
                    for i in ours:
                        self.problems[(c.id, i["remote"])] = {"code": getattr(exc, "code", "not_moved"), "path": path}
                    continue
                if src.parent.name.startswith(item["name"]):  # SABnzbd names a file, not the folder it made for it
                    try:
                        src.parent.rmdir()
                    except OSError:  # not empty: left alone
                        pass

    def settled(self, client_id, jobs, save_path, name=""):
        for item in jobs:
            self.store.save(client_id, item["remote"], moved_to=f"{save_path}/{name}" if name else save_path)

    @staticmethod
    async def bring(src: Path, dst_dir: Path, key: str, done):
        """Put a finished job (file or folder) in its series folder under a free name. `done(name)` records it before
        anything goes at the source; without a name, the job already is that very folder."""
        if src == dst_dir:
            return done()
        if src.parent == dst_dir:
            return done(src.name)
        if src in dst_dir.parents:
            raise Stays("shared_folder", "the series folder is inside it")
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst, n = dst_dir / src.name, 2
        stem, ext = (src.stem, src.suffix) if src.is_file() else (src.name, "")  # a file keeps its extension last
        while dst.exists():
            dst, n = dst_dir / f"{stem} ({n}){ext}", n + 1
        # Beside the series folder and hidden, so that no pass of Lire or of a reader looks into a half made copy.
        part = dst_dir.parent / f".lire-{hashlib.sha1(key.encode()).hexdigest()[:16]}.part"
        copied = await asyncio.to_thread(relocate, src, dst, part)
        done(dst.name)
        if copied:
            await asyncio.to_thread(discard, src)


class Stays(Exception):
    """A finished usenet job is not moved: `code` says why."""

    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def discard(path: Path):
    """Remove what was copied elsewhere, or a copy that was cut short. Failing only leaves it there."""
    try:
        shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("%s not removed: %s", path, exc)


def relocate(src: Path, dst: Path, part: Path) -> bool:
    """Move src to dst, a free name. True when it was copied, because they are on two disks: src is then still there.
    The copy is made as `part` and takes its name once whole: one that is cut short (Lire stopped, disk full) never
    looks like a finished download, and the next pass starts it again."""
    try:
        os.rename(src, dst)
        return False
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
    discard(part)  # of an earlier pass that did not end
    try:
        if src.is_dir():
            shutil.copytree(src, part, symlinks=True)
        else:
            shutil.copy2(src, part)
        if dst.exists():  # taken while the copy went on: the next pass picks another name
            raise FileExistsError(errno.EEXIST, "name taken", str(dst))
        os.rename(part, dst)
    except (OSError, shutil.Error):
        discard(part)
        raise
    return True


# ---------- Settings > Download clients ----------

router = APIRouter()
COLS = ("id", "name", "kind", "enabled", "priority", "url", "username", "secret",
        *(f"{k}_{c}" for k in SHELVES for c in ("category", "root", "completed")), "tags_in_lire")
LEGACY = {"url": "download.qbit_url", "username": "download.qbit_user", "secret": "download.qbit_password"}


def core():
    import main
    return main


def rows() -> list[dict]:
    with core().db() as con:
        return [dict(zip(COLS, r)) for r in con.execute(f"SELECT {', '.join(COLS)} FROM download_clients "
                                                         "ORDER BY priority, id")]


def defaults():
    """Values a client field left empty falls back on: Lire's own folders and categories; for qBittorrent, the
    QBIT_* settings too (so a 2.4 installation keeps working from its environment)."""
    import settings as conf
    saved = conf.stored()
    return ({k: conf.get(f"media.{kinds.get(k).home}_save_root", saved) for k in SHELVES},
            {k: conf.get(f"download.{k}_category", saved) for k in SHELVES},
            {field: conf.get(key, saved) for field, key in LEGACY.items()})


def resolve(row, roots, cats, legacy) -> Config:
    inherit = legacy if row["kind"] == "qbittorrent" else {}
    return Config(id=row["id"], name=row["name"], kind=row["kind"], enabled=bool(row["enabled"]),
                  priority=row["priority"], url=(row["url"] or inherit.get("url") or "").rstrip("/"),
                  username=row["username"] or inherit.get("username") or "",
                  secret=row["secret"] or inherit.get("secret") or "",
                  categories={k: row[f"{k}_category"] or cats[k] for k in SHELVES},
                  roots={k: (row[f"{k}_root"] or roots[k]).rstrip("/") or "/" for k in SHELVES},
                  completed={k: row[f"{k}_completed"] for k in SHELVES if row[f"{k}_completed"]}
                  if KINDS[row["kind"]].protocol == TORRENT else {}, tags_in_lire=bool(row["tags_in_lire"]))


def apply():
    """Push the saved clients into services.qbit (at start and after every change)."""
    roots, cats, legacy = defaults()
    configs = [cfg for cfg in (resolve(r, roots, cats, legacy) for r in rows()) if cfg.url]
    core().svc.qbit.configure(configs, roots, cats)
    return configs


def secrets() -> list[str]:
    return [r["secret"] for r in rows() if r["secret"]]


def view(row, roots, cats, legacy):
    cfg = resolve(row, roots, cats, legacy)
    inherit = legacy if row["kind"] == "qbittorrent" else {}
    return {"id": row["id"], "name": row["name"], "kind": row["kind"], "protocol": KINDS[row["kind"]].protocol,
            "enabled": bool(row["enabled"]), "priority": row["priority"], "url": row["url"] or "",
            "username": row["username"] or "", "secret_set": bool(cfg.secret),
            "categories": {k: row[f"{k}_category"] or "" for k in SHELVES},
            "roots": {k: row[f"{k}_root"] or "" for k in SHELVES},
            "completed": {k: row[f"{k}_completed"] or "" for k in SHELVES}, "tags_in_lire": cfg.tags_in_lire,
            "inherited": {"url": "" if row["url"] else inherit.get("url") or "",
                          "username": "" if row["username"] else inherit.get("username") or "",
                          "categories": cats, "roots": roots}}


@router.get("/api/admin/download-clients")
async def list_clients():
    roots, cats, legacy = defaults()
    return {"clients": [view(r, roots, cats, legacy) for r in rows()],
            "kinds": [capabilities(k) for k in KINDS]}


class ClientBody(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    kind: str = Field(max_length=20)
    enabled: bool = True
    priority: int = Field(default=1, ge=1, le=50)
    url: str = Field(default="", max_length=300)
    username: str = Field(default="", max_length=120)
    secret: str = Field(default="", max_length=300)  # empty keeps the current one
    manga_category: str = Field(default="", max_length=60)
    comics_category: str = Field(default="", max_length=60)
    manga_root: str = Field(default="", max_length=300)
    comics_root: str = Field(default="", max_length=300)
    book_category: str = Field(default="", max_length=60)  # 2.6.0 kinds: sent once those kinds are enabled
    audiobook_category: str = Field(default="", max_length=60)
    magazine_category: str = Field(default="", max_length=60)
    book_root: str = Field(default="", max_length=300)
    audiobook_root: str = Field(default="", max_length=300)
    magazine_root: str = Field(default="", max_length=300)
    manga_completed: str = Field(default="", max_length=300)  # torrents: where Lire finds the finished files
    comics_completed: str = Field(default="", max_length=300)
    book_completed: str = Field(default="", max_length=300)
    audiobook_completed: str = Field(default="", max_length=300)
    magazine_completed: str = Field(default="", max_length=300)
    tags_in_lire: bool = False  # qBittorrent only


def in_library(path: str) -> bool:
    """A folder of the library, inside one or around one: its files would be imported over themselves. Another mount
    of a shelf, or of a folder above it, is told by its inode."""
    def ids(folder):  # of the folder, then of each one above it
        for each in (Path(folder), *Path(folder).parents):
            try:
                st = os.stat(each)
            except OSError:
                yield None
            else:
                yield (st.st_dev, st.st_ino) if st.st_ino else None

    real = os.path.realpath(path)
    above = list(ids(real))
    for shelf in {os.path.realpath(core().KINDS[kinds.get(k).home]["local"]) for k in SHELVES}:
        for s in (shelf, shelf + "-lang"):
            around = list(ids(s))
            if _within(real, s) or _within(s, real) or (around[0] and around[0] in above) \
                    or (above[0] and above[0] in around):
                return True
    return False


def checked(body: ClientBody) -> dict:
    """Column values of a client form; HTTPException(400) naming the first field that does not fit."""
    def bad(name):
        raise HTTPException(400, tr("bad_setting", field=name))
    if body.kind not in KINDS:
        bad("kind")
    values = {"name": body.name.strip(), "kind": body.kind, "enabled": int(body.enabled), "priority": body.priority}
    url = body.url.strip().rstrip("/")
    if url and not re.match(r"^https?://[^\s/]+", url):
        bad("url")
    values.update(url=url or None, username=body.username.strip() or None,
                  tags_in_lire=int(body.tags_in_lire and KINDS[body.kind].native_tags))
    for k in SHELVES:
        cat, root = getattr(body, f"{k}_category").strip(), getattr(body, f"{k}_root").strip()
        if cat and not re.fullmatch(r"[\w .+-]{1,60}", cat):
            bad(f"{k}_category")
        if root and not root.startswith("/"):
            bad(f"{k}_root")
        values[f"{k}_category"], values[f"{k}_root"] = cat or None, (root.rstrip("/") or "/") if root else None
        given = getattr(body, f"{k}_completed").strip()
        done = given.rstrip("/")
        # A client that saves at '/' has no folder for the shelf: its paths could not be read from the completed one.
        if given and (not done.startswith("/") or values[f"{k}_root"] == "/" or in_library(done)):
            bad(f"{k}_completed")
        values[f"{k}_completed"] = done or None
    if not values["name"]:
        bad("name")
    return values


def changed():
    import settings as conf
    conf.apply()  # clients, and their passwords in the log filter


@router.post("/api/admin/download-clients")
async def create_client(body: ClientBody):
    values = await asyncio.to_thread(checked, body)
    if not values["url"]:
        raise HTTPException(400, tr("bad_setting", field="url"))
    values["secret"] = body.secret or None
    with core().db() as con:
        cid = con.execute(f"INSERT INTO download_clients ({', '.join(values)}, created_at) VALUES "
                          f"({','.join('?' * len(values))}, ?)", (*values.values(), time.time())).lastrowid
    changed()
    log.info("download client %s (%s) added", values["name"], values["kind"])
    return {"id": cid, **(await list_clients())}


@router.put("/api/admin/download-clients/{cid}")
async def update_client(cid: int, body: ClientBody):
    values = await asyncio.to_thread(checked, body)
    if not values["url"] and not (values["kind"] == "qbittorrent" and defaults()[2].get("url")):
        raise HTTPException(400, tr("bad_setting", field="url"))  # nothing to fall back on
    if body.secret:
        values["secret"] = body.secret
    with core().db() as con:
        row = con.execute("SELECT kind FROM download_clients WHERE id = ?", (cid,)).fetchone()
        if not row:
            raise HTTPException(404)
        if row[0] != values["kind"]:
            raise HTTPException(400, tr("bad_setting", field="kind"))
        con.execute(f"UPDATE download_clients SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?",
                    (*values.values(), cid))
    changed()
    core().wake_scanner()  # its tags may have to move
    log.info("download client %s changed", values["name"])
    return await list_clients()


@router.delete("/api/admin/download-clients/{cid}")
async def delete_client(cid: int):
    """Lire forgets the client; what it downloaded stays in it and on disk."""
    with core().db() as con:
        if not con.execute("DELETE FROM download_clients WHERE id = ?", (cid,)).rowcount:
            raise HTTPException(404)
        con.execute("DELETE FROM client_items WHERE client_id = ?", (cid,))
    changed()
    log.info("download client %s removed", cid)
    return await list_clients()


class ClientProbe(ClientBody):
    id: int | None = None
    name: str = Field(default="test", max_length=40)


@router.post("/api/admin/download-clients/test")
async def test_client(body: ClientProbe):
    """Connect with the values of the form; blank ones fall back on the saved client (or its defaults)."""
    roots, cats, legacy = defaults()
    saved = next((r for r in rows() if r["id"] == body.id), None) if body.id else None
    values = await asyncio.to_thread(checked, body)  # its folders may be on a slow mount
    emptied = {k for k in body.model_fields_set if k.endswith("_completed")}  # no default to fall back on
    row = {**dict.fromkeys(COLS), **(saved or {}),
           **{k: v for k, v in values.items() if v is not None or k in emptied}, "id": 0}
    if body.secret:
        row["secret"] = body.secret
    cfg = resolve(row, roots, cats, legacy)
    if not cfg.url:
        return {"ok": False, "detail": "no_url"}
    client = KINDS[cfg.kind](cfg)
    try:
        version = await client.version()
        if unseen := await asyncio.to_thread(
                lambda: next((p for p in cfg.completed.values()
                              if not (os.path.isdir(p) and os.access(p, os.R_OK | os.X_OK))), None)):
            return {"ok": False, "detail": "completed_unseen", "error": unseen}
        return {"ok": True, "detail": "version", "version": version}
    except ClientDown as exc:
        code = "host_refused" if "host refused" in str(exc).lower() else exc.code
        return {"ok": False, "detail": "unreachable" if code == "client_down" else code, "error": str(exc)[:80]}
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        return {"ok": False, "detail": "unreachable", "error": exc.__class__.__name__}
