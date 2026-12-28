"""Download clients, Sonarr style: any number of them, each with its own address, credentials, categories, save
folders and priority (Settings > Download clients). Torrents: qBittorrent, Transmission, Deluge (Web UI JSON-RPC),
rTorrent (XML-RPC, as ruTorrent exposes it). Usenet: SABnzbd and NZBGet, fed with the NZB results of Prowlarr's
newznab indexers.

The rest of Lire sees one object, `Downloads` (services.qbit, its historical name), shaped like qBittorrent's Web
API: `torrents()` lists every item of every enabled client as a qBittorrent-style dict, and each action takes
hashes and goes to the client holding them. Per client it translates:
- save folders: the client's folders (as the client sees them) <-> Lire's reference folders (Media management);
- categories: the client's category of a shelf <-> Lire's category of that shelf;
- tags: qBittorrent keeps them; for the others Lire keeps them in its database (client_items);
- states: every client's states become qBittorrent's state codes.

A client that cannot do something raises Unsupported, and the callers degrade safely: a file a client cannot rename
inside a seeding torrent stays where it is (tidy skips it, seeding goes on), nothing is deleted or overwritten.
Usenet has no seeding: a finished job is moved by Lire from the client's folder into its series folder (`settle`),
and its files are renamed on disk like any file no torrent holds. Every item a client lists counts: a client that
does not answer makes the whole listing fail (ClientDown), so a missing answer is never read as "not downloading"."""
import asyncio
import base64
import hashlib
import itertools
import logging
import re
import shutil
import time
import xmlrpc.client
from dataclasses import dataclass, field

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import kinds
from i18n import tr

log = logging.getLogger("lire")
UA = {"User-Agent": "lire/1.0 (+https://github.com/Joopinhontas/lire)"}
TORRENT, USENET = "torrent", "usenet"
SHELVES = kinds.NAMES  # each has its own category and save folder columns in download_clients (db.CLIENT_COLUMNS)


def default_roots() -> dict:
    """Lire's reference save folder of each kind before Settings are read: /data/<dir> (audiobooks: the books
    folder)."""
    return {k.name: f"/data/{kinds.get(k.home).dir}" for k in kinds.KINDS.values()}
INFINITE_ETA = 8640000  # qBittorrent's "unknown"
DONE_UP = "stoppedUP"  # a usenet job that finished: nothing to seed
USENET_FAILED = "failedDL"  # a usenet job the client gave up on (the watchdog replaces it at once)


class ClientDown(httpx.HTTPError):
    """A download client is unreachable, refuses the login or answers a server error."""


class ClientError(httpx.HTTPError):
    """The client answered but refused the request (bad torrent, unknown item...)."""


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


# ---------- Small helpers ----------

def _length(digits: bytes) -> int:
    """Length of a bencoded string. int() alone takes a negative one, which would walk backwards for ever."""
    if not digits.isdigit():
        raise ValueError(digits)
    return int(digits)


def _skip(data: bytes, i: int) -> int:
    """End of the bencoded value starting at i."""
    c = data[i:i + 1]
    if c == b"i":
        return data.index(b"e", i) + 1
    if c in (b"l", b"d"):
        i += 1
        while data[i:i + 1] != b"e":
            i = _skip(data, i)
        return i + 1
    colon = data.index(b":", i)
    return colon + 1 + _length(data[i:colon])


def torrent_hash(data: bytes) -> str | None:
    """Info hash (v1, hex) of a .torrent file; None when it is not one."""
    try:
        if data[:1] != b"d":
            return None
        i = 1
        while data[i:i + 1] != b"e":
            colon = data.index(b":", i)
            n = _length(data[i:colon])
            key, i = data[colon + 1:colon + 1 + n], colon + 1 + n
            end = _skip(data, i)
            if key == b"info":
                return hashlib.sha1(data[i:end]).hexdigest()
            i = end
    except (ValueError, IndexError, RecursionError):
        return None
    return None


def magnet_hash(uri: str) -> str | None:
    m = re.search(r"xt=urn:btih:([0-9a-zA-Z]+)", uri or "")
    if not m:
        return None
    value = m.group(1)
    if len(value) == 40:
        return value.lower()
    if len(value) == 32:
        try:
            return base64.b32decode(value.upper()).hex()
        except ValueError:
            return None
    return None


def payload_hash(kind, payload):
    return magnet_hash(payload) if kind == "magnet" else torrent_hash(payload) if kind == "file" else None


def _within(path: str, base: str) -> bool:
    return path == base or path.startswith(base + "/")


def swap_root(path, src: dict, dst: dict):
    """`path` under one of the src roots (or its '-lang/<code>' siblings) rewritten under the same shelf's dst root.
    Paths elsewhere are returned unchanged."""
    if not path:
        return path
    p = path.rstrip("/") or "/"
    for kind, root in sorted(src.items(), key=lambda kv: -len(kv[1] or "")):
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
        self.http = httpx.AsyncClient(timeout=30, headers=UA, follow_redirects=False)

    def __repr__(self):
        return self.cfg.name

    async def _send(self, method, url, **kw):
        try:
            r = await self.http.request(method, url, **kw)
        except httpx.HTTPError as exc:
            raise ClientDown(exc.__class__.__name__) from exc
        if r.status_code == 403 and "hostname" in r.text[:300].lower():  # SABnzbd's host name check
            raise ClientDown("host refused, HTTP 403")
        if r.status_code in (401, 403) or r.status_code >= 500:
            raise ClientDown(f"HTTP {r.status_code}")
        return r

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
    """qBittorrent Web API v2: the client Lire was built on, unchanged behind the interface."""
    kind, label = "qbittorrent", "qBittorrent"
    native_tags = True
    can = frozenset({"pause", "recheck", "queue", "move", "rename", "files", "skip_files", "delete_files", "tags"})

    def __init__(self, cfg: Config):
        super().__init__(cfg)
        url = cfg.url.rstrip("/")
        self.client = httpx.AsyncClient(base_url=f"{url}/api/v2", timeout=30, headers={"Referer": url, **UA})
        self.lock = asyncio.Lock()

    async def login(self):
        r = await self.client.post("/auth/login", data={"username": self.cfg.username, "password": self.cfg.secret})
        r.raise_for_status()

    async def call(self, method, path, **kw):
        try:
            r = await self.client.request(method, path, **kw)
            if r.status_code in (401, 403):  # signed out (qBittorrent 5.1 answers 401, older ones 403)
                async with self.lock:
                    await self.login()
                r = await self.client.request(method, path, **kw)
        except httpx.HTTPError as exc:
            raise ClientDown(exc.__class__.__name__) from exc
        if r.status_code == 403 and "hostname" in r.text[:300].lower():  # SABnzbd's host name check
            raise ClientDown("host refused, HTTP 403")
        if r.status_code in (401, 403) or r.status_code >= 500:
            raise ClientDown(f"HTTP {r.status_code}")
        r.raise_for_status()
        return r

    async def version(self):
        return (await self.call("GET", "/app/version", timeout=8)).text.strip()[:40]

    async def torrents(self, **params):
        return (await self.call("GET", "/torrents/info", params=params)).json()

    async def items(self):
        return [{**t, "remote": t["hash"]} for t in await self.torrents()]

    async def add(self, kind, payload, save_path, tags, category="manga", name=None, flatten=False):
        """`flatten`: the files go straight into the save folder, without the release's own folder (an audiobook
        into its empty work folder)."""
        data = {"savepath": save_path, "category": category, "tags": tags, "autoTMM": "false",
                "contentLayout": "NoSubfolder" if flatten else "Subfolder"}
        if kind == "magnet":
            data["urls"] = payload
            await self.call("POST", "/torrents/add", data=data)
        else:
            await self.call("POST", "/torrents/add", data=data,
                            files={"torrents": ("release.torrent", payload, "application/x-bittorrent")})
        return payload_hash(kind, payload)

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

    async def files(self, info_hash):
        """Files of one torrent with their index; empty while a magnet has no metadata yet."""
        return (await self.call("GET", "/torrents/files", params={"hash": info_hash})).json()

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
            body = r.json()
            if body.get("result") != "success":
                raise ClientError(str(body.get("result"))[:200])
            return body.get("arguments") or {}
        raise ClientDown("no session id")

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
        added = res.get("torrent-added") or res.get("torrent-duplicate") or {}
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
        return r.json()

    async def login(self):
        body = await self._call("auth.login", [self.cfg.secret])
        if not body.get("result"):
            raise ClientDown("login refused")
        if not (await self._call("web.connected", [])).get("result"):
            hosts = (await self._call("web.get_hosts", [])).get("result") or []
            if not hosts:
                raise ClientDown("no daemon")
            await self._call("web.connect", [hosts[0][0]])

    async def rpc(self, method, *params):
        body = await self._call(method, list(params))
        if (body.get("error") or {}).get("code") in (1, 2):  # not signed in, or the web UI lost its daemon
            async with self.lock:
                await self.login()
            body = await self._call(method, list(params))
        if body.get("error"):
            raise ClientError(str(body["error"].get("message"))[:200])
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
        options = {"download_location": save_path, "add_paused": False}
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
            raise ClientError(f"no file {old}")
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
              "d.hashing=", "d.load_date=", "d.timestamp.finished=", "d.peers_complete=", "d.peers_accounted=")

    def __init__(self, cfg):
        super().__init__(cfg)
        url = cfg.url.rstrip("/")
        self.endpoint = url if re.search(r"/[^/:]+$", url.split("//", 1)[-1]) else f"{url}/RPC2"

    async def call(self, method, *params):
        auth = (self.cfg.username, self.cfg.secret) if self.cfg.username else None
        r = await self._send("POST", self.endpoint, content=xmlrpc.client.dumps(params, method),
                             headers={"Content-Type": "text/xml"}, auth=auth)
        r.raise_for_status()
        try:
            return xmlrpc.client.loads(r.text)[0][0]
        except xmlrpc.client.Fault as exc:
            raise ClientError(exc.faultString[:200]) from exc
        except Exception as exc:  # noqa: BLE001  not XML-RPC at all: wrong address
            raise ClientDown("not XML-RPC") from exc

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
        if not active:
            return "pausedUP" if complete else "pausedDL"
        if complete:
            return "uploading" if up else "stalledUP"
        return "downloading" if down else "stalledDL"

    async def items(self):
        out = []
        for row in await self.call("d.multicall2", "", "main", *self.FIELDS):
            h, name, _, _, complete, size, done, down, up, ratio, directory, multi = row[:12]
            save = directory.rstrip("/").rsplit("/", 1)[0] if multi else directory
            left = max(0, size - done)
            out.append({
                "remote": h.lower(), "hash": h.lower(), "name": name, "category": "", "tags": "", "save_path": save,
                "content_path": directory if multi else f"{directory.rstrip('/')}/{name}",
                "progress": (done / size) if size else 0, "state": self.state(row), "dlspeed": down, "upspeed": up,
                "size": size, "amount_left": left, "eta": _eta(left / down if down else 0),
                "added_on": row[13], "completion_on": row[14], "num_seeds": row[15], "num_complete": row[15],
                "num_leechs": max(0, row[16] - row[15]), "priority": 0, "ratio": ratio / 1000})
        return out

    @staticmethod
    def quote(value: str) -> str:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    async def add(self, kind, payload, save_path, tags, category, name=None):
        commands = [f"d.directory.set={self.quote(save_path)}", f"d.custom1.set={self.quote(category)}"]
        if kind == "magnet":
            await self.call("load.start", "", payload, *commands)
        else:
            await self.call("load.raw_start", "", xmlrpc.client.Binary(payload), *commands)
        return payload_hash(kind, payload)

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

    async def files(self, remote):
        rows = await self.call("f.multicall", remote.upper(), "", "f.path=", "f.size_bytes=", "f.completed_chunks=",
                               "f.size_chunks=", "f.priority=")
        multi = len(rows) > 1 or (rows and "/" in rows[0][0])
        base = ""
        if multi:
            for t in await self.items():
                if t["remote"] == remote.lower():
                    base = t["content_path"].rstrip("/").rsplit("/", 1)[-1] + "/"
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
        body = r.json()
        if isinstance(body, dict) and body.get("status") is False:
            err = str(body.get("error") or "refused")
            if "api key" in err.lower():
                raise ClientDown("key refused")
            raise ClientError(err[:200])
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
            raise ClientError("not an NZB")
        params = {"cat": category, "priority": "-100"}  # -100: the category's own priority
        if name:
            params["nzbname"] = name
        res = await self.api("addfile", method="POST", files={"name": (f"{name or 'release'}.nzb", payload,
                                                                         "application/x-nzb")}, **params)
        ids = res.get("nzo_ids") or []
        if not ids:
            raise ClientError("NZB refused")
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
        await self.api("queue", name="delete", value=joined, del_files=flag)
        await self.api("history", name="delete", value=joined, del_files=flag)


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
        body = r.json()
        if body.get("error"):
            raise ClientError(str(body["error"].get("message") if isinstance(body["error"], dict) else body["error"])[:200])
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
            raise ClientError("not an NZB")
        nzb_id = await self.rpc("append", f"{name or 'release'}.nzb", base64.b64encode(payload).decode(), category,
                                0, False, False, "", 0, "SCORE", [])
        if not nzb_id or nzb_id <= 0:
            raise ClientError("NZB refused")
        return str(nzb_id)

    async def edit(self, command, param, ids):
        if not await self.rpc("editqueue", command, param, [int(i) for i in ids]):
            raise ClientError(f"{command} refused")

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
            await self.edit("HistoryFinalDelete", "", done)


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
    """Tags, Lire category and target folder of the items Lire added to clients that do not keep tags."""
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
                if key in self.COLS[1:]:
                    con.execute(f"UPDATE client_items SET {key} = ? WHERE client_id = ? AND remote_id = ?",
                                (value, client_id, remote))

    def add_tags(self, client_id, remotes, tags):
        known = self.load(client_id)
        for remote in remotes:
            have = [x for x in ((known.get(remote) or {}).get("tags") or "").split(",") if x]
            have += [x.strip() for x in tags.split(",") if x.strip() and x.strip() not in have]
            self.save(client_id, remote, tags=",".join(have))

    def forget(self, client_id, remotes):
        with self.db() as con:
            con.executemany("DELETE FROM client_items WHERE client_id = ? AND remote_id = ?",
                            [(client_id, r) for r in remotes])


# ---------- All clients as one ----------

class Downloads:
    """Every enabled client behind qBittorrent's interface (see the module docstring)."""

    def __init__(self, store: ItemStore | None = None):
        self.clients: list[Client] = []
        self.roots = default_roots()  # Lire's reference save folders
        self.categories = {k.name: k.category for k in kinds.KINDS.values()}  # Lire's category of each shelf
        self.store = store
        self.where: dict[str, tuple[Client, str]] = {}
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
        """The client a new download of this protocol goes to: highest priority (1 first), then oldest."""
        found = self.enabled(protocol)
        if not found:
            raise NoClient(protocol)
        return found[0]

    def first(self, kind="qbittorrent"):
        return next((c for c in self.clients if c.kind == kind), None)

    # --- listing ---

    def present(self, client, item, meta):
        """One item as the rest of Lire reads it: Lire's paths, category and tags, a 40-hex 'hash'."""
        c = client.cfg
        shelf = {cat: k for k, cat in c.categories.items() if cat}.get(item.get("category"))
        category = self.categories.get(shelf) if shelf else None
        if meta and meta.get("category"):
            category = meta["category"]
        if category is None and client.protocol == TORRENT and not client.native_tags:
            for k, root in c.roots.items():  # added by hand: its folder tells the shelf
                if root and _within((item.get("save_path") or "").rstrip("/"), root.rstrip("/")):
                    category = self.categories.get(k)
        save = swap_root(item.get("save_path") or "", c.roots, self.roots)
        content = swap_root(item.get("content_path") or "", c.roots, self.roots)
        state, h = item.get("state"), (item.get("hash") or "").lower()
        if client.protocol == USENET:
            h = (meta or {}).get("info_hash") or hashlib.sha1(f"{c.id}:{item['remote']}".encode()).hexdigest()
            if meta and meta.get("save_path"):
                save = meta["save_path"]
                if meta.get("moved_to"):
                    content = meta["moved_to"]
                elif state == DONE_UP:
                    state = "moving"  # finished, not in its series folder yet: settle() moves it
        tags = item.get("tags", "") if client.native_tags else (meta or {}).get("tags") or ""
        return {**item, "hash": h, "category": category or item.get("category") or "", "tags": tags,
                "save_path": save, "content_path": content, "state": state, "client": c.id, "client_name": c.name,
                "protocol": client.protocol}

    async def listing(self, client):
        try:
            raw = await client.items()
        except (ClientDown, NotImplementedError) as exc:
            raise ClientDown(f"{client.cfg.name}, {exc}") from exc
        except httpx.HTTPError as exc:
            raise ClientDown(f"{client.cfg.name}, {exc.__class__.__name__}") from exc
        meta = self.store.load(client.cfg.id) if self.store and not client.native_tags else {}
        return [self.present(client, it, meta.get(it["remote"])) for it in raw]

    async def torrents(self, sort=None, reverse=None, **_params):
        """Every item of every enabled client. Raises ClientDown when any of them does not answer."""
        lists = await asyncio.gather(*(self.listing(c) for c in self.enabled()))
        out = [item for found in lists for item in found]
        self.where = {item["hash"]: (c, item["remote"]) for c, found in zip(self.enabled(), lists) for item in found}
        if sort:
            out.sort(key=lambda t: t.get(sort) or 0, reverse=str(reverse).lower() == "true")
        return out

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
        `flatten` drops the release folder where the client can (qBittorrent); elsewhere the import lifts it."""
        protocol = USENET if kind == "nzb" else TORRENT
        client = self.pick(protocol)
        c = client.cfg
        shelf = next((k for k, cat in self.categories.items() if cat == category), kinds.DEFAULT)
        layout = {"flatten": True} if flatten and isinstance(client, QBittorrent) else {}
        remote = await client.add(kind, payload, swap_root(save_path, self.roots, c.roots), tags,
                                  c.categories.get(shelf) or category, name=release, **layout)
        if remote and self.store and not client.native_tags:
            self.store.save(c.id, remote, info_hash=(info_hash or remote).lower(), category=category, tags=tags,
                            save_path=save_path)
        log.info("%s: added to %s", release or "release", c.name)
        return remote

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
        """Remove items; their files go too only when asked and the client can (see Client.can)."""
        for client, ids in await self.groups(hashes):
            await client.delete(ids, files=files and "delete_files" in client.can)
            if self.store and not client.native_tags:
                self.store.forget(client.cfg.id, ids)
        for h in hashes:
            self.where.pop(h.lower(), None)

    async def move(self, hashes, location):
        for client, ids in await self.groups(hashes):
            if client.protocol == USENET and self.store:  # settle() puts it there once finished
                meta = self.store.load(client.cfg.id)
                if any((meta.get(i) or {}).get("moved_to") for i in ids):
                    client.no("move")
                for i in ids:
                    self.store.save(client.cfg.id, i, save_path=location)
                continue
            await client.move(ids, swap_root(location, self.roots, client.cfg.roots))

    async def rename_file(self, info_hash, old, new):
        if new.startswith("/") or ".." in new.split("/"):
            raise ValueError(f"path outside the torrent: {new}")
        for client, ids in await self.groups([info_hash]):
            await client.rename_file(ids[0], old, new)

    async def files(self, info_hash):
        for client, ids in await self.groups([info_hash]):
            return await client.files(ids[0])
        return []

    async def skip_files(self, info_hash, indexes):
        for client, ids in await self.groups([info_hash]):
            if "skip_files" in client.can:
                await client.skip_files(ids[0], indexes)

    async def add_tags(self, hashes, tags):
        for client, ids in await self.groups(hashes):
            if client.native_tags:
                await client.add_tags(ids, tags)
            elif self.store:
                self.store.add_tags(client.cfg.id, ids, tags)

    async def settle(self, to_local):
        """Finished usenet jobs move from where their client left them into their series folder (Lire's own move:
        nothing seeds). Never overwrites: a taken name gets ' (2)'. `to_local` maps Lire's paths to its mounts."""
        for client in self.enabled(USENET):
            if not self.store:
                return
            meta = self.store.load(client.cfg.id)
            try:
                items = await client.items()
            except httpx.HTTPError as exc:  # a client that does not answer only delays its own jobs
                log.warning("%s: finished jobs not checked: %r", client.cfg.name, exc)
                continue
            for item in items:
                m = meta.get(item["remote"])
                if not m or m.get("moved_to") or not m.get("save_path") or item.get("state") != DONE_UP:
                    continue
                src = to_local(swap_root(item.get("content_path") or "", client.cfg.roots, self.roots))
                dst_dir = to_local(m["save_path"])
                if src is None or dst_dir is None or not src.exists():
                    log.warning("%s: %s finished in %s, a folder Lire cannot see", client.cfg.name, item["name"],
                                item.get("content_path"))
                    continue
                if src == dst_dir:  # the job's own folder is the series folder: already in place
                    self.store.save(client.cfg.id, item["remote"], moved_to=m["save_path"].rstrip("/"))
                    continue
                if src.parent == dst_dir:
                    dst = src
                else:
                    dst = dst_dir / src.name
                    n = 2
                    while dst.exists():
                        dst, n = dst_dir / f"{src.name} ({n})", n + 1
                    try:  # one job that cannot move (rights, a folder inside itself) never holds back the others
                        dst_dir.mkdir(parents=True, exist_ok=True)
                        await asyncio.to_thread(shutil.move, str(src), str(dst))
                    except (OSError, shutil.Error) as exc:
                        log.warning("%s: %s not moved into %s: %s", client.cfg.name, item["name"], dst_dir, exc)
                        continue
                    log.info("%s: %s moved into %s", client.cfg.name, item["name"], dst_dir)
                self.store.save(client.cfg.id, item["remote"], moved_to=f"{m['save_path'].rstrip('/')}/{dst.name}")


# ---------- Settings > Download clients ----------

router = APIRouter()
COLS = ("id", "name", "kind", "enabled", "priority", "url", "username", "secret",
        *(f"{k}_{c}" for k in SHELVES for c in ("category", "root")))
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
                  roots={k: (row[f"{k}_root"] or roots[k]).rstrip("/") or "/" for k in SHELVES})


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
    values.update(url=url or None, username=body.username.strip() or None)
    for k in SHELVES:
        cat, root = getattr(body, f"{k}_category").strip(), getattr(body, f"{k}_root").strip()
        if cat and not re.fullmatch(r"[\w .+-]{1,60}", cat):
            bad(f"{k}_category")
        if root and not root.startswith("/"):
            bad(f"{k}_root")
        values[f"{k}_category"], values[f"{k}_root"] = cat or None, (root.rstrip("/") or "/") if root else None
    if not values["name"]:
        bad("name")
    return values


def changed():
    import settings as conf
    conf.apply()  # clients, and their passwords in the log filter


@router.post("/api/admin/download-clients")
async def create_client(body: ClientBody):
    values = checked(body)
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
    values = checked(body)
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
    values = checked(body)
    row = {**dict.fromkeys(COLS), **(saved or {}), **{k: v for k, v in values.items() if v is not None}, "id": 0}
    if body.secret:
        row["secret"] = body.secret
    cfg = resolve(row, roots, cats, legacy)
    if not cfg.url:
        return {"ok": False, "detail": "no_url"}
    client = KINDS[cfg.kind](cfg)
    try:
        return {"ok": True, "detail": "version", "version": await client.version()}
    except ClientDown as exc:
        text = str(exc).lower()
        refused = any(w in text for w in ("401", "403", "refused"))
        detail = "host_refused" if "host refused" in text else "login_refused" if refused else "unreachable"
        return {"ok": False, "detail": detail, "error": str(exc)[:80]}
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        return {"ok": False, "detail": "unreachable", "error": exc.__class__.__name__}
