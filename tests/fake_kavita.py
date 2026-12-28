"""An in-memory Kavita answering the REST calls Lire makes around accounts, libraries and "On deck", with Kavita's
shapes (checked against Kavita 0.8.9 and 0.9.2)."""
import json

import httpx

ADMIN_KEY = "k"  # KAVITA_API_KEY of conftest


class FakeKavita:
    def __init__(self, folders=()):
        """`folders`: what the container sees; Kavita still makes a library on anything else, and shows nothing."""
        self.folders = {"/manga", "/comics", "/books", "/magazines", *folders}
        self.libraries, self.series, self.deck = [], {}, []
        self.users = {1: {"id": 1, "username": "admin", "email": "admin@example.org", "roles": ["Admin"], "libraries": []}}
        self.keys = {ADMIN_KEY: 1}
        self.created, self.scans, self.calls = [], [], []
        self.delete_param = "userId"  # "username" before 0.9.2
        self.down = False
        self.search_down = False
        self.api_key = True  # False: 0.8.9, which signs in without it and wants it in the URL of pictures

    def add_library(self, name, folder, lid=None):
        lib = {"id": lid or len(self.libraries) + 1, "name": name, "type": 0, "folders": [folder], "libraryFileTypes": [1]}
        self.libraries.append(lib)
        return lib["id"]

    def add_user(self, username, email, roles=("Login",)):
        uid = max(self.users) + 1
        self.users[uid] = {"id": uid, "username": username, "email": email, "roles": list(roles), "libraries": []}
        self.keys[f"key-{uid}"] = uid
        return uid

    def handler(self, request: httpx.Request) -> httpx.Response:
        path, q, method = request.url.path.removeprefix("/api"), request.url.params, request.method
        body = json.loads(request.content) if request.content else None
        self.calls.append((method, path, dict(q), body))
        if self.down:
            return httpx.Response(503)
        if path == "/Plugin/authenticate":
            uid = self.keys.get(q["apiKey"])
            return httpx.Response(200, json={"username": self.users[uid]["username"], "token": f"jwt-{uid}"}) if uid \
                else httpx.Response(401)
        if path == "/Account/login":
            user = next((u for u in self.users.values() if u["username"] == body["username"]
                         and u.get("password") == body["password"]), None)
            if user is None:
                return httpx.Response(401)
            key = next(k for k, u in self.keys.items() if u == user["id"])
            return httpx.Response(200, json={"apiKey": key if self.api_key else None, "authKeys": [
                {"name": "image-only", "key": "covers"}, {"name": "opds", "key": key}]})
        if path == "/Library/scan-folder":  # answers the same when no library holds the folder
            self.scans.append(body["folderPath"])
            return httpx.Response(200)
        token = request.headers.get("authorization", "").removeprefix("Bearer jwt-")
        uid = self.keys.get(request.headers.get("x-api-key", "")) or (int(token) if token.isdigit() else None)
        if uid is None:
            return httpx.Response(401)
        if path == "/Library/libraries":
            return httpx.Response(200, json=self.libraries)
        if path == "/Search/search":
            if self.search_down:
                return httpx.Response(500)
            if not q["queryString"].strip():
                return httpx.Response(400, json={"errors": {"queryString": ["The queryString field is required."]}})
            found = [s for s in self.series.values() if q["queryString"].lower() in s["name"].lower()]
            return httpx.Response(200, json={"series": [{**s, "seriesId": s["id"]} for s in found]})
        if path.startswith("/image/"):
            if self.api_key or "apiKey" in q:
                return httpx.Response(200, content=b"png", headers={"content-type": "image/png"})
            return httpx.Response(400, json={"errors": {"apiKey": ["The apiKey field is required."]}})
        if path == "/Series/on-deck":
            found = [s for s in self.deck if not int(q["libraryId"]) or s["libraryId"] == int(q["libraryId"])]
            return httpx.Response(200, json=found[:int(q["PageSize"])])
        if path == "/Series/all-v2":
            lib = int(body["statements"][0]["value"])
            return httpx.Response(200, json=[s for s in self.series.values() if s["libraryId"] == lib][:int(q["PageSize"])])
        if path == "/Series/volumes":
            return httpx.Response(200, json=self.series[int(q["seriesId"])]["volumes"])
        if path.startswith("/Series/") and path.split("/")[-1].isdigit():
            found = self.series.get(int(path.split("/")[-1]))
            return httpx.Response(200, json=found) if found else httpx.Response(404)
        if "Admin" not in self.users[uid]["roles"]:
            return httpx.Response(403)
        if path == "/Users":
            return httpx.Response(200, json=list(self.users.values()))
        if path == "/Users/delete-user":
            if self.delete_param not in q:
                return httpx.Response(400, json={"errors": {self.delete_param: [f"The {self.delete_param} field is required."]}})
            gone = next(u for u in self.users.values() if q[self.delete_param] in (str(u["id"]), u["username"]))
            del self.users[gone["id"]]
            self.keys = {k: u for k, u in self.keys.items() if u != gone["id"]}
            return httpx.Response(200)
        if path == "/Library/list":
            parent = q["path"].rstrip("/")
            return httpx.Response(200, json=[{"name": f.rsplit("/", 1)[1], "fullPath": f} for f in sorted(self.folders)
                                             if f.rsplit("/", 1)[0] == parent])
        if path == "/Library/create":
            self.created.append(body)
            self.add_library(body["name"], body["folders"][0])
            return httpx.Response(200)
        if path == "/Library/scan":
            self.scans.append(int(q["libraryId"]))
            return httpx.Response(200)
        if path == "/Account/update":
            return httpx.Response(200)
        raise AssertionError(f"call not handled by the fake: {method} {path}")


def install(main, fake=None):
    """Point the app's Kavita client at a fake; returns the fake."""
    fake = fake or FakeKavita()
    main.svc.kavita.client = httpx.AsyncClient(base_url="http://x/api", transport=httpx.MockTransport(fake.handler))
    return fake
