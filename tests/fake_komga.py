"""An in-memory Komga answering the REST calls Lire makes, with Komga's shapes (checked against Komga 1.30.3).

It keeps libraries, series, books, accounts, API keys and per-account reading progress, so tests can follow a
whole flow (account creation, key minting, progress written then read back) instead of asserting on one call."""
import base64
import io
import json
import re
from urllib.parse import parse_qs

import httpx

BASE = "http://komga.test/komga"
ADMIN_KEY = "admin-key-0000000000000000000000"


def jpeg():
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (60, 90), (40, 40, 40)).save(out, "JPEG")
    return out.getvalue()


class FakeKomga:
    def __init__(self):
        self.libraries = [self.library_dto("LIBM", "Mangas", "/manga"), self.library_dto("LIBC", "Comics & BD", "/comics")]
        self.series, self.books, self.progress, self.thumbs = {}, {}, {}, {}
        self.users = {"UADMIN": {"id": "UADMIN", "email": "admin@example.org", "password": "admin-pass",
                                 "roles": ["ADMIN", "FILE_DOWNLOAD", "PAGE_STREAMING"]}}
        self.keys = {ADMIN_KEY: "UADMIN"}
        self.calls, self.scans, self.providers = [], [], []
        self.seq = 0

    @staticmethod
    def library_dto(lid, name, root):
        return {"id": lid, "name": name, "root": root, "importComicInfoBook": True, "scanCbx": True,
                "scanPdf": True, "scanEpub": True, "seriesCover": "FIRST", "hashFiles": True, "unavailable": False}

    def new_id(self, prefix):
        self.seq += 1
        return f"{prefix}{self.seq:04d}"

    def add_series(self, sid, lib, name, books, folder=None, genres=()):
        """books: [(book id, file name, pages)] or (book id, file name, pages, media status)."""
        root = next(lib_["root"] for lib_ in self.libraries if lib_["id"] == lib)
        url = f"{root}/{folder or name}"
        self.series[sid] = {"id": sid, "libraryId": lib, "name": name, "url": url, "created": "2026-01-01T00:00:00Z",
                            "lastModified": "2026-01-02T00:00:00Z", "deleted": False,
                            "metadata": {"title": name, "genres": list(genres), "alternateTitles": []}}
        for i, book in enumerate(books):
            bid, filename, pages, *status = book
            self.books[bid] = {"id": bid, "seriesId": sid, "libraryId": lib, "name": filename.rsplit(".", 1)[0],
                               "url": f"{url}/{filename}", "number": i + 1, "created": f"2026-01-0{min(i + 1, 9)}T00:00:00Z",
                               "deleted": False, "metadata": {"number": str(i + 1), "numberSort": float(i + 1)},
                               "media": {"status": status[0] if status else "READY", "pagesCount": pages,
                                         "mediaProfile": "EPUB" if filename.endswith(".epub") else "DIVINA",
                                         "epubDivinaCompatible": False}}

    def set_progress(self, user_id, book_id, page=None, completed=False, date="2026-03-01T10:00:00Z"):
        self.progress[(user_id, book_id)] = {"page": page or self.books[book_id]["media"]["pagesCount"],
                                             "completed": completed, "readDate": date}

    def on_deck(self, uid, libraries):
        """The next book of each series with a book read and none in progress; one deleted from disk stays listed."""
        out = []
        for sid, s in self.series.items():
            books = [b for b in self.books.values() if b["seriesId"] == sid]
            state = [self.progress.get((uid, b["id"])) for b in books]
            if (not libraries or s["libraryId"] in libraries) and any(state) and all(p is None or p["completed"] for p in state):
                out += [b for b, p in zip(books, state) if p is None][:1]
        return out

    # ---------- HTTP ----------

    def who(self, request):
        key = request.headers.get("x-api-key")
        if key:
            return self.keys.get(key)
        auth = request.headers.get("authorization", "")
        if auth.startswith("Basic "):
            email, _, password = base64.b64decode(auth[6:]).decode().partition(":")
            return next((u["id"] for u in self.users.values()
                         if u["email"].lower() == email.lower() and u["password"] == password), None)
        return None

    def book_dto(self, book, uid):
        return {**book, "readProgress": self.progress.get((uid, book["id"]))}

    def matches(self, item, cond, uid, kind):
        if "allOf" in cond:
            return all(self.matches(item, c, uid, kind) for c in cond["allOf"])
        if "anyOf" in cond:
            return any(self.matches(item, c, uid, kind) for c in cond["anyOf"])
        if "libraryId" in cond:
            return item["libraryId"] == cond["libraryId"]["value"]
        if "seriesId" in cond:
            return item["seriesId"] == cond["seriesId"]["value"]
        if "deleted" in cond:
            return item["deleted"] == (cond["deleted"]["operator"] == "isTrue")
        if "readStatus" in cond:
            p = self.progress.get((uid, item["id"]))
            status = "UNREAD" if not p else "READ" if p["completed"] else "IN_PROGRESS"
            return status == cond["readStatus"]["value"]
        raise AssertionError(f"condition not handled by the fake: {cond}")

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/komga/api")
        body = json.loads(request.content) if request.content and request.headers.get("content-type", "").startswith("application/json") else None
        self.calls.append((request.method, path, body))
        if path == "/v1/oauth2/providers":
            return httpx.Response(200, json=self.providers)
        uid = self.who(request)
        if uid is None:
            return httpx.Response(401, json={"error": "Unauthorized"})
        admin = "ADMIN" in self.users[uid]["roles"]
        m = request.method
        if path == "/v1/libraries" and m == "GET":
            return httpx.Response(200, json=self.libraries)
        if path == "/v1/libraries" and m == "POST":
            lib = {**self.library_dto(self.new_id("LIB"), body["name"], body["root"]), **body}
            self.libraries.append(lib)
            return httpx.Response(200, json=lib)
        if (hit := re.fullmatch(r"/v1/libraries/(\w+)/scan", path)) and m == "POST":
            self.scans.append(hit.group(1))
            return httpx.Response(202)
        if path in ("/v1/series/list", "/v1/books/list") and m == "POST":
            kind = "series" if "series" in path else "books"
            items = self.series.values() if kind == "series" else self.books.values()
            out = [i for i in items if self.matches(i, body["condition"], uid, kind)]
            if kind == "books":
                out = [self.book_dto(b, uid) for b in out]
                sort = parse_qs(request.url.query.decode()).get("sort", [""])[0]
                if sort.startswith("readProgress.readDate"):
                    out.sort(key=lambda b: (b["readProgress"] or {}).get("readDate") or "", reverse=True)
            return httpx.Response(200, json={"content": out, "totalElements": len(out)})
        if (hit := re.fullmatch(r"/v1/series/(\w+)", path)) and m == "GET":
            s = self.series.get(hit.group(1))
            return httpx.Response(200, json=s) if s else httpx.Response(404)
        if (hit := re.fullmatch(r"/v1/series/(\w+)/thumbnail", path)) and m == "GET":
            return httpx.Response(200, content=self.thumbs.get(hit.group(1)) or jpeg(),
                                  headers={"content-type": "image/jpeg"})
        if (hit := re.fullmatch(r"/v1/books/(\w+)/thumbnail", path)) and m == "GET" and hit.group(1) in self.books:
            return httpx.Response(200, content=jpeg(), headers={"content-type": "image/jpeg"})
        if (hit := re.fullmatch(r"/v1/series/(\w+)/thumbnails", path)) and m == "POST":
            assert b'name="file"' in request.content and request.url.params.get("selected") == "true"
            self.thumbs[hit.group(1)] = request.content
            return httpx.Response(200, json={"id": "T1", "selected": True})
        if (hit := re.fullmatch(r"/v1/series/(\w+)/read-progress", path)) and m == "DELETE":
            for bid, book in self.books.items():
                if book["seriesId"] == hit.group(1):
                    self.progress.pop((uid, bid), None)
            return httpx.Response(204)
        if path == "/v1/books/ondeck" and m == "GET":
            return httpx.Response(200, json={"content": self.on_deck(uid, request.url.params.get_list("library_id"))})
        if (hit := re.fullmatch(r"/v1/books/(\w+)", path)) and m == "GET":
            book = self.books.get(hit.group(1))
            return httpx.Response(200, json=self.book_dto(book, uid)) if book else httpx.Response(404)
        if (hit := re.fullmatch(r"/v1/books/(\w+)/read-progress", path)) and m == "DELETE":
            self.progress.pop((uid, hit.group(1)), None)
            return httpx.Response(204)
        if (hit := re.fullmatch(r"/v1/books/(\w+)/read-progress", path)) and m == "PATCH":
            book = self.books[hit.group(1)]
            if body.get("completed"):
                self.set_progress(uid, book["id"], completed=True)
            else:
                assert body["page"] >= 1
                media = book["media"]
                if media["mediaProfile"] == "EPUB" and not media["epubDivinaCompatible"]:
                    return httpx.Response(400, json={"message": "epub book is not Divina compatible"})
                self.set_progress(uid, book["id"], page=body["page"])
            return httpx.Response(204)
        if path == "/v2/users/me" and m == "GET":
            user = self.users[uid]
            return httpx.Response(200, json={"id": uid, "email": user["email"], "roles": user["roles"]})
        if path == "/v2/users/me/api-keys" and m == "POST":
            if request.headers.get("x-api-key"):
                return httpx.Response(403)
            key = f"key-{self.new_id('K')}-{uid}"
            self.keys[key] = uid
            return httpx.Response(200, json={"id": self.new_id("AK"), "key": key, "comment": body["comment"]})
        if not admin:
            return httpx.Response(403)
        if path == "/v2/users" and m == "GET":
            return httpx.Response(200, json=[{k: v for k, v in u.items() if k != "password"} for u in self.users.values()])
        if path == "/v2/users" and m == "POST":
            if any(u["email"].lower() == body["email"].lower() for u in self.users.values()):
                return httpx.Response(400, json={"message": "A user with this email already exists"})
            new = {"id": self.new_id("U"), "email": body["email"], "password": body["password"], "roles": body["roles"],
                   "shared": body.get("sharedLibraries")}
            self.users[new["id"]] = new
            return httpx.Response(201, json={k: v for k, v in new.items() if k != "password"})
        if (hit := re.fullmatch(r"/v2/users/(\w+)/password", path)) and m == "PATCH":
            self.users[hit.group(1)]["password"] = body["password"]
            return httpx.Response(204)
        if (hit := re.fullmatch(r"/v2/users/(\w+)", path)) and m == "DELETE":
            self.users.pop(hit.group(1))
            return httpx.Response(204)
        raise AssertionError(f"call not handled by the fake: {m} {path}")


def install(main, monkeypatch, fake=None):
    """Point the app's Komga client at a fake; returns the fake."""
    import komga
    fake = fake or FakeKomga()
    monkeypatch.setattr(komga, "KOMGA_URL", BASE)
    monkeypatch.setattr(komga, "KOMGA_KEY", ADMIN_KEY)
    monkeypatch.setattr(komga, "KOMGA_PUBLIC_URL", BASE)
    komga.komga.client = httpx.AsyncClient(base_url=f"{BASE}/api", transport=httpx.MockTransport(fake.handler))
    komga.komga.libraries.clear()
    komga._web.update(at=0.0, base=None)
    return fake
