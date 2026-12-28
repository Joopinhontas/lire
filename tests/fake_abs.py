"""An in-memory Audiobookshelf answering the REST calls Lire makes, with Audiobookshelf's shapes (checked against
Audiobookshelf 2.38.0).

It keeps libraries, items, accounts with their listening progress and the Audible search answers, so tests can
follow a whole flow: a library made on first use, a scan that finds the work folders on disk (audio files only,
`audiobooksOnly`), the item matched on Audible, a twin account made on single sign-on, its progress read back."""
import io
import json
import re
import uuid
from pathlib import Path
from urllib.parse import parse_qs

import httpx

BASE = "http://abs.test"
KEY = "abs-admin-key-000000000000"
AUDIO = (".m4b", ".mp3", ".m4a", ".flac", ".opus", ".ogg")


def jpeg():
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (60, 60), (30, 30, 30)).save(out, "JPEG")
    return out.getvalue()


class FakeAbs:
    def __init__(self, disk: dict | None = None):
        """`disk` maps an Audiobookshelf folder ('/books') to the local folder a scan reads."""
        self.disk = disk or {}
        self.libraries, self.items = {}, {}
        self.users = {"root": {"id": "root", "username": "root", "email": None, "type": "root",
                               "librariesAccessible": [], "mediaProgress": []}}
        self.audible = {}  # title -> Audible answers of /api/search/books
        self.matched, self.scans, self.calls = [], [], []
        self.match_existing_by = "email"
        self.down = False
        self.key_of = "root"  # whose API key Lire was given

    # ---------- what a test sets up ----------

    def listen(self, user_id, item_id, current, duration, at_ms, finished=False):
        self.users[user_id]["mediaProgress"].append({
            "id": f"{user_id}-{item_id}", "libraryItemId": item_id, "episodeId": None, "mediaItemType": "book",
            "duration": duration, "progress": current / duration if duration else 0, "currentTime": current,
            "isFinished": finished, "hideFromContinueListening": False, "lastUpdate": at_ms,
            "displayTitle": self.items[item_id]["media"]["metadata"]["title"] if item_id in self.items else "?"})

    def add_user(self, username, email):
        uid = str(uuid.uuid4())
        self.users[uid] = {"id": uid, "username": username, "email": email, "type": "user",
                           "librariesAccessible": [], "mediaProgress": []}
        return uid

    # ---------- scan ----------

    def scan(self, lib_id):
        lib = self.libraries[lib_id]
        self.scans.append(lib_id)
        for folder in lib["folders"]:
            local = self.disk.get(folder["fullPath"])
            if not local or not Path(local).is_dir():
                continue
            for work in sorted(p for p in Path(local).glob("*/*") if p.is_dir() and not p.name.startswith(".")):
                files = [f for f in work.rglob("*") if f.suffix.lower() in AUDIO
                         and not any(x.startswith(".") for x in f.relative_to(work).parts)]
                if not files and lib["settings"].get("audiobooksOnly"):
                    continue  # an ebook-only folder is not an item
                rel = work.relative_to(local).as_posix()
                if any(it["relPath"] == rel and it["libraryId"] == lib_id for it in self.items.values()):
                    continue
                iid = str(uuid.uuid4())
                self.items[iid] = {"id": iid, "libraryId": lib_id, "relPath": rel, "path": f"{folder['fullPath']}/{rel}",
                                   "media": {"duration": 3600.0 * len(files), "numAudioFiles": len(files),
                                             "numTracks": len(files),
                                             "metadata": {"title": work.name, "authorName": work.parent.name,
                                                          "narratorName": "", "seriesName": "", "asin": None}}}

    # ---------- the REST API ----------

    def handler(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        self.calls.append((method, path))
        if self.down:
            return httpx.Response(503)
        if path == "/status":
            return httpx.Response(200, json={"app": "audiobookshelf", "serverVersion": "2.38.0", "isInit": True})
        if request.headers.get("authorization") != f"Bearer {KEY}":
            return httpx.Response(401, text="Unauthorized")
        body = json.loads(request.content) if request.content else {}
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        if path == "/api/me":
            return httpx.Response(200, json=self.users[self.key_of])
        if self.users[self.key_of]["type"] == "user" and method != "GET":
            return httpx.Response(403)
        if path == "/api/libraries" and method == "GET":
            return httpx.Response(200, json={"libraries": list(self.libraries.values())})
        if path == "/api/libraries" and method == "POST":
            lid = str(uuid.uuid4())
            self.libraries[lid] = {"id": lid, "name": body["name"], "folders": body["folders"],
                                   "mediaType": body["mediaType"], "provider": body.get("provider"),
                                   "settings": body.get("settings") or {}}
            return httpx.Response(200, json=self.libraries[lid])
        m = re.fullmatch(r"/api/libraries/([\w-]+)(/scan|/items)?", path)
        if m and m.group(1) in self.libraries:
            lib = self.libraries[m.group(1)]
            if m.group(2) == "/scan":
                self.scan(lib["id"])
                return httpx.Response(200, text="OK")
            if m.group(2) == "/items":
                found = [it for it in self.items.values() if it["libraryId"] == lib["id"]]
                limit, page = int(q.get("limit", 0) or 0), int(q.get("page", 0) or 0)
                part = found[page * limit:(page + 1) * limit] if limit else found
                return httpx.Response(200, json={"results": part, "total": len(found), "limit": limit, "page": page})
            if method == "PATCH":
                lib["settings"].update((body.get("settings") or {}))
            return httpx.Response(200, json=lib)
        m = re.fullmatch(r"/api/items/([\w-]+)/(match|cover)", path)
        if m and m.group(1) in self.items:
            if m.group(2) == "cover":
                return httpx.Response(200, content=jpeg(), headers={"content-type": "image/jpeg"})
            self.matched.append((m.group(1), body))
            meta = self.items[m.group(1)]["media"]["metadata"]
            if body.get("asin"):
                meta["asin"] = body["asin"]
            return httpx.Response(200, json={"updated": True})
        if path == "/api/search/books":
            return httpx.Response(200, json=self.audible.get(q.get("title"), []))
        if path == "/api/auth-settings":
            return httpx.Response(200, json={"authActiveAuthMethods": ["local", "openid"],
                                             "authOpenIDMatchExistingBy": self.match_existing_by})
        if path == "/api/users" and method == "GET":
            return httpx.Response(200, json={"users": [{k: v for k, v in u.items() if k != "mediaProgress"}
                                                       for u in self.users.values()]})
        if path == "/api/users" and method == "POST":
            uid = self.add_user(body["username"], body.get("email"))
            self.users[uid].update(librariesAccessible=body.get("librariesAccessible") or [],
                                   permissions=body.get("permissions") or {}, password=body.get("password"))
            return httpx.Response(200, json={"user": {**self.users[uid], "token": "never-logged"}})
        m = re.fullmatch(r"/api/users/([\w-]+)", path)
        if m and m.group(1) in self.users:
            u = self.users[m.group(1)]
            if method == "DELETE":
                del self.users[m.group(1)]
                return httpx.Response(200, json={"success": True})
            if method == "PATCH":
                u.update(body)
            return httpx.Response(200, json=u)
        return httpx.Response(404, text="Not Found")


def install(monkeypatch, fake=None, disk=None):
    """Point abs.py at a FakeAbs (configured: address and key set). Saving settings afterwards resets the address:
    install after settings.put."""
    import importlib
    client = importlib.import_module("abs")
    fake = fake or FakeAbs(disk)
    monkeypatch.setattr(client, "ABS_URL", BASE)
    monkeypatch.setattr(client, "ABS_KEY", KEY)
    monkeypatch.setattr(client, "ABS_PUBLIC_URL", "https://listen.example")
    monkeypatch.setattr(client.client, "client", httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)))
    client.client.forget()
    return fake
