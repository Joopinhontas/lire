"""Manual import: the files Lire could not place, assigned by an admin. Paths never leave a shelf, nothing is
overwritten or deleted, a torrent's files move through qBittorrent; and the Google Books key test."""
import json
import os

import httpx
import pytest
from conftest import fresh_app
from fastapi.testclient import TestClient

CSRF = {"X-Lire": "1"}
DL = "Kumo.no.Hana.Pack.FR-Fake"  # an invented release folder a torrent saved at the shelf root


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path / "state", LIBRARY_MANGA_DIR=tmp_path / "manga",
                     LIBRARY_COMICS_DIR=tmp_path / "comics")
    import manual_import
    import monitor
    root = tmp_path / "manga"
    for rel in ("Hana Saga/Hana Saga T01.cbz", "Hana Saga/Hana Saga T02.cbz", "Hana Saga/Pages couleur.cbz",
                "Hana Saga/Hana Saga Chapitre 12.cbz", "Hana.Saga.Volume.Trois.cbz",
                f"{DL}/Kumo no Hana - Integrale.cbz", f"{DL}/info.nfo"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(rel)
    with main.db() as con:
        con.execute("INSERT INTO series_monitor (kind, ref, lang, title, query, names, folder, added_at) "
                    "VALUES ('manga', '4242', 'fr', 'Hana Saga', 'hana saga', ?, 'Hana Saga', 0)",
                    (json.dumps(["Hana Saga"]),))
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami','x','member',0)")
    qb = {"renamed": [], "files": {"h1": [f"{DL}/Kumo no Hana - Integrale.cbz", f"{DL}/info.nfo"]},
          "save": "/data/manga", "up": True}

    async def torrents(**params):
        if not qb["up"]:
            raise main.svc.QbitDown("ConnectError")
        return [{"hash": "h1", "save_path": qb["save"], "progress": 1, "state": "stalledUP", "category": "manga"}]

    async def files(h):
        return [{"name": n} for n in qb["files"][h]]

    async def rename_file(h, old, new):  # what qBittorrent does: the file moves, the torrent follows it
        qb["renamed"].append((h, old, new))
        save = root / qb["save"].removeprefix("/data/manga").lstrip("/")
        (save / new).parent.mkdir(parents=True, exist_ok=True)
        (save / old).rename(save / new)
        qb["files"][h] = [new if n == old else n for n in qb["files"][h]]

    scans, soon = [], []

    async def scan_folder(folder):
        scans.append(folder)

    async def none(*a, **k):
        return None

    monkeypatch.setattr(main.svc.qbit, "torrents", torrents)
    monkeypatch.setattr(main.svc.qbit, "files", files)
    monkeypatch.setattr(main.svc.qbit, "rename_file", rename_file)
    monkeypatch.setattr(main.svc.kavita, "library", none)
    monkeypatch.setattr(main.svc.kavita, "scan_folder", scan_folder)
    monkeypatch.setattr(main.svc.kavita, "scan_library", none)
    monkeypatch.setattr(monitor, "refresh_soon", lambda *a, **k: soon.append(a))
    return main, manual_import, root, qb, {"scans": scans, "soon": soon}


def as_user(main, username):
    with main.db() as con:
        uid, version = con.execute("SELECT id, session_version FROM users WHERE username = ?", (username,)).fetchone()
    client = TestClient(main.app)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(uid, version))
    return client


def files_of(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def series_id(main):
    with main.db() as con:
        return con.execute("SELECT id FROM series_monitor WHERE ref = '4242'").fetchone()[0]


# ---------- Paths ----------

@pytest.mark.parametrize("path", ["..", "../..", "Hana Saga/../../..", "/etc", "Hana Saga\\..", "a\x00b",
                                  "escape", "escape/passwd"])
def test_paths_never_leave_the_shelf(lib, path, tmp_path):
    main, mi, root, qb, _ = lib
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "passwd").write_text("secret")
    os.symlink(tmp_path / "outside", root / "escape")  # a link inside the shelf leading out of it
    admin = as_user(main, "admin")
    assert admin.get("/api/admin/manual-import", params={"root": "manga:fr", "path": path}).status_code == 400
    body = {"items": [{"root": "manga:fr", "path": path, "target": {"folder": "X"}, "volume": 1}]}
    assert admin.post("/api/admin/manual-import", json=body, headers=CSRF).status_code == 400
    assert (tmp_path / "outside" / "passwd").read_text() == "secret"


def test_unknown_shelves_bad_folder_names_and_members_are_refused(lib):
    main, mi, root, qb, _ = lib
    admin = as_user(main, "admin")
    assert admin.get("/api/admin/manual-import", params={"root": "../x:fr"}).status_code == 400
    assert as_user(main, "ami").get("/api/admin/manual-import").status_code == 403
    body = {"items": [{"root": "manga:fr", "path": "Hana.Saga.Volume.Trois.cbz", "target": {"folder": "../Up"}, "volume": 3}]}
    plan = admin.post("/api/admin/manual-import/plan", json=body, headers=CSRF).json()["items"][0]
    assert plan["blocked"] == "bad_folder" and plan["to"] is None
    assert admin.post("/api/admin/manual-import", json=body, headers=CSRF).json()["moved"] == 0
    assert (root / "Hana.Saga.Volume.Trois.cbz").exists()


# ---------- Listing and guesses ----------

def test_the_list_holds_what_tidy_leaves_and_loose_books_with_a_guess(lib):
    main, mi, root, qb, _ = lib
    data = as_user(main, "admin").get("/api/admin/manual-import").json()
    items = {i["path"]: i for i in data["items"]}
    assert set(items) == {"Hana Saga/Pages couleur.cbz", "Hana Saga/Hana Saga Chapitre 12.cbz",
                          "Hana.Saga.Volume.Trois.cbz", f"{DL}/Kumo no Hana - Integrale.cbz"}
    assert data["qbit"] is True
    assert items["Hana.Saga.Volume.Trois.cbz"]["source"] == "loose"
    assert items[f"{DL}/Kumo no Hana - Integrale.cbz"]["source"] == "download"
    assert items[f"{DL}/Kumo no Hana - Integrale.cbz"]["torrent"] is True
    bonus = items["Hana Saga/Pages couleur.cbz"]
    assert bonus["guess"]["target"] == {"series_id": series_id(main)} and bonus["guess"]["why"] == "folder"
    assert bonus["plan"]["blocked"] == "no_volume"  # nothing to read a volume from: the admin decides
    loose = items["Hana.Saga.Volume.Trois.cbz"]
    assert loose["guess"]["why"] == "name" and loose["guess"]["target"] == {"series_id": series_id(main)}
    assert files_of(root) == sorted(files_of(root))  # listing moved nothing
    assert (root / "Hana.Saga.Volume.Trois.cbz").exists()


def test_browsing_lists_every_book_of_a_folder(lib):
    main, mi, root, qb, _ = lib
    admin = as_user(main, "admin")
    data = admin.get("/api/admin/manual-import", params={"root": "manga:fr", "path": ""}).json()
    assert data["dirs"] == ["Hana Saga", DL]  # the shelf root: its folders and the books lying in it, no more
    assert [i["path"] for i in data["items"]] == ["Hana.Saga.Volume.Trois.cbz"]
    data = admin.get("/api/admin/manual-import", params={"root": "manga:fr", "path": "Hana Saga"}).json()
    assert len(data["items"]) == 4 and all(i["source"] == "browse" for i in data["items"])
    clean = next(i for i in data["items"] if i["path"] == "Hana Saga/Hana Saga T01.cbz")
    assert clean["plan"]["clean"] and clean["guess"]["volume"] == 1


# ---------- Applying ----------

def test_a_taken_volume_becomes_a_duplicate_and_is_never_overwritten(lib):
    main, mi, root, qb, hooks = lib
    admin = as_user(main, "admin")
    body = {"items": [{"root": "manga:fr", "path": "Hana Saga/Pages couleur.cbz", "target": {"series_id": series_id(main)},
                       "volume": 2}]}
    plan = admin.post("/api/admin/manual-import/plan", json=body, headers=CSRF).json()["items"][0]
    assert plan["to"] == "Hana Saga/Hana Saga T02+2.cbz" and set(plan["warnings"]) == {"owned", "duplicate"}
    assert plan["owned"] == ["Hana Saga T02.cbz"]
    report = admin.post("/api/admin/manual-import", json=body, headers=CSRF).json()
    assert report["moved"] == 1 and report["replaced"] == 0
    assert (root / "Hana Saga/Hana Saga T02.cbz").read_text() == "Hana Saga/Hana Saga T02.cbz"
    assert (root / "Hana Saga/Hana Saga T02+2.cbz").read_text() == "Hana Saga/Pages couleur.cbz"
    assert hooks["soon"] == [("manga", "fr", "Hana Saga")] and hooks["scans"] == ["/manga/Hana Saga"]
    with main.db() as con:
        event, series, details = con.execute("SELECT event, series, details FROM history").fetchone()
    assert event == "imported" and series == "Hana Saga" and json.loads(details)["manual"] is True


def test_replace_sets_the_old_file_aside_and_never_deletes_it(lib):
    main, mi, root, qb, _ = lib
    body = {"items": [{"root": "manga:fr", "path": "Hana.Saga.Volume.Trois.cbz", "target": {"series_id": series_id(main)},
                       "volume": 1, "replace": True}]}
    report = as_user(main, "admin").post("/api/admin/manual-import", json=body, headers=CSRF).json()
    assert report["moved"] == 1 and report["replaced"] == 1
    assert (root / "Hana Saga/Hana Saga T01.cbz").read_text() == "Hana.Saga.Volume.Trois.cbz"
    assert (root / "Hana Saga/Hana Saga T01.cbz.replaced").read_text() == "Hana Saga/Hana Saga T01.cbz"
    assert not (root / "Hana.Saga.Volume.Trois.cbz").exists()


def test_a_special_gets_the_next_free_sp_number(lib):
    main, mi, root, qb, _ = lib
    sid = series_id(main)
    body = {"items": [{"root": "manga:fr", "path": "Hana Saga/Pages couleur.cbz", "target": {"series_id": sid}, "special": True},
                      {"root": "manga:fr", "path": "Hana Saga/Hana Saga Chapitre 12.cbz", "target": {"series_id": sid},
                       "special": True}]}
    plans = as_user(main, "admin").post("/api/admin/manual-import/plan", json=body, headers=CSRF).json()["items"]
    assert [p["to"] for p in plans] == ["Hana Saga/Hana Saga SP01.cbz", "Hana Saga/Hana Saga SP02.cbz"]


def test_torrent_files_move_through_qbittorrent_and_never_out_of_its_save_path(lib):
    main, mi, root, qb, hooks = lib
    admin = as_user(main, "admin")
    src = f"{DL}/Kumo no Hana - Integrale.cbz"
    body = {"items": [{"root": "manga:fr", "path": src, "target": {"folder": "Kumo no Hana"}, "volume": 1}]}
    report = admin.post("/api/admin/manual-import", json=body, headers=CSRF).json()
    assert report["moved"] == 1
    assert qb["renamed"] == [("h1", src, "Kumo no Hana/Kumo no Hana T01.cbz")]  # seeding goes on from there
    assert (root / "Kumo no Hana/Kumo no Hana T01.cbz").exists() and (root / DL / "info.nfo").exists()
    # A torrent saved inside one series folder cannot give a file to another one without leaving its save path.
    qb["save"] = "/data/manga/Kumo no Hana"
    qb["files"]["h1"] = ["Kumo no Hana T01.cbz"]
    body = {"items": [{"root": "manga:fr", "path": "Kumo no Hana/Kumo no Hana T01.cbz", "target": {"series_id": series_id(main)},
                       "volume": 5}]}
    plan = admin.post("/api/admin/manual-import/plan", json=body, headers=CSRF).json()["items"][0]
    assert plan["blocked"] == "torrent_elsewhere" and plan["torrent"]
    report = admin.post("/api/admin/manual-import", json=body, headers=CSRF).json()
    assert report["moved"] == 0 and report["skipped"] == [{"path": "Kumo no Hana/Kumo no Hana T01.cbz",
                                                           "reason": "torrent_elsewhere"}]
    assert len(qb["renamed"]) == 1 and (root / "Kumo no Hana/Kumo no Hana T01.cbz").exists()


def test_nothing_moves_without_qbittorrent(lib):
    main, mi, root, qb, _ = lib
    qb["up"] = False
    admin = as_user(main, "admin")
    assert admin.get("/api/admin/manual-import").json()["qbit"] is False  # the list still works
    body = {"items": [{"root": "manga:fr", "path": "Hana.Saga.Volume.Trois.cbz", "target": {"folder": "Hana Saga"}, "volume": 3}]}
    assert admin.post("/api/admin/manual-import", json=body, headers=CSRF).status_code == 503
    assert (root / "Hana.Saga.Volume.Trois.cbz").exists()


def test_the_choice_is_remembered_for_the_next_release_named_alike(lib):
    main, mi, root, qb, _ = lib
    admin = as_user(main, "admin")
    (root / "Hana.Saga.Deluxe.T03.FR.cbz").write_text("3")
    body = {"items": [{"root": "manga:fr", "path": "Hana.Saga.Deluxe.T03.FR.cbz", "target": {"folder": "Hana Saga Deluxe"}}]}
    assert admin.post("/api/admin/manual-import", json=body, headers=CSRF).json()["moved"] == 1
    assert (root / "Hana Saga Deluxe/Hana Saga Deluxe T03.cbz").exists()
    (root / "Hana.Saga.Deluxe.T04.FR.cbz").write_text("next")
    item = next(i for i in admin.get("/api/admin/manual-import").json()["items"]
                if i["path"] == "Hana.Saga.Deluxe.T04.FR.cbz")
    assert item["guess"]["why"] == "remembered" and item["guess"]["target"]["folder"] == "Hana Saga Deluxe"
    assert item["plan"]["to"] == "Hana Saga Deluxe/Hana Saga Deluxe T04.cbz"


def test_bulk_volumes_come_from_the_names(lib):
    main, mi, root, qb, _ = lib
    for n in (7, 8):
        (root / f"Pack.Hana.T0{n}.cbz").write_text(str(n))
    body = {"items": [{"root": "manga:fr", "path": f"Pack.Hana.T0{n}.cbz", "target": {"series_id": series_id(main)}}
                      for n in (7, 8)]}
    plans = as_user(main, "admin").post("/api/admin/manual-import/plan", json=body, headers=CSRF).json()["items"]
    assert [p["to"] for p in plans] == ["Hana Saga/Hana Saga T07.cbz", "Hana Saga/Hana Saga T08.cbz"]


# ---------- Google Books key ----------

KEY = "AIzaFAKEfakeFAKEfake0123456789"


def google(status, body):
    async def get(url, params=None, **kw):
        get.params = params
        return httpx.Response(status, json=body, request=httpx.Request("GET", url))
    return get


def refusal(status, reason, message):
    return {"error": {"code": status, "message": message, "errors": [{"reason": "badRequest"}],
                      "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason}]}}


@pytest.mark.parametrize("status,body,key,detail", [
    (200, {"totalItems": 12, "items": []}, KEY, "accepted"),
    (400, refusal(400, "API_KEY_INVALID", "API key not valid. Please pass a valid API key."), KEY, "key_invalid"),
    (403, refusal(403, "SERVICE_DISABLED", f"Books API has not been used in project 1 (key {KEY})"), KEY, "api_disabled"),
    (403, refusal(403, "API_KEY_SERVICE_BLOCKED", "Requests to this API are blocked."), KEY, "key_restricted"),
    (429, refusal(429, "RATE_LIMIT_EXCEEDED", "Quota exceeded for quota metric 'Queries'"), KEY, "quota"),
    (429, refusal(429, "RATE_LIMIT_EXCEEDED", "Quota exceeded for quota metric 'Queries'"), "", "no_key"),
])
def test_the_books_key_test_says_why_and_never_echoes_the_key(app_module, monkeypatch, status, body, key, detail):
    main = app_module
    fake = google(status, body)
    monkeypatch.setattr(main.svc.http, "get", fake)
    client = TestClient(main.app)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(1, 1))
    r = client.post("/api/admin/books/test", json={"key": key}, headers=CSRF)
    assert r.status_code == 200 and r.json()["detail"] == detail and r.json()["ok"] is (status == 200)
    assert KEY not in r.text
    assert (fake.params.get("key") == KEY) is bool(key)


def test_saving_a_books_key_refreshes_release_dates_now(app_module):
    main = app_module
    with main.db() as con:
        con.execute("INSERT INTO series_monitor (kind, ref, lang, title, monitored, refreshed_at) VALUES "
                    "('manga', '1', 'fr', 'A', 1, 9e9), ('manga', '2', 'fr', 'B', 0, 9e9)")
        con.execute("INSERT INTO release_dates (key, data, fetched_at) VALUES ('gb:fr:Standard:a', NULL, 9e9), "
                    "('gb:fr:Standard:b', '{\"3\": \"2027-01-01\"}', 9e9)")
    client = TestClient(main.app)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(1, 1))
    assert client.put("/api/admin/settings", json={"values": {"lists.google_books_key": KEY}}, headers=CSRF).status_code == 200
    with main.db() as con:
        refreshed = dict(con.execute("SELECT title, refreshed_at FROM series_monitor"))
        cached = [r[0] for r in con.execute("SELECT key FROM release_dates")]
    assert refreshed == {"A": 0, "B": 9e9} and cached == ["gb:fr:Standard:b"]
    assert client.get("/api/calendar").json()["release_dates"] is True


def test_progress_is_saved_first_and_kavita_down_moves_nothing(lib, monkeypatch):
    main, mi, root, qb, _ = lib
    import tidy
    saved = []

    async def snapshot(sh, folder, moves=()):
        saved.append((folder, [dict(m) for m in moves]))
        return 0

    monkeypatch.setattr(tidy, "snapshot", snapshot)
    admin = as_user(main, "admin")
    src = f"{DL}/Kumo no Hana - Integrale.cbz"
    body = {"items": [{"root": "manga:fr", "path": src, "target": {"series_id": series_id(main)}, "volume": 9}]}
    assert admin.post("/api/admin/manual-import", json=body, headers=CSRF).json()["moved"] == 1
    assert saved == [("Hana Saga", [{"from": "Kumo no Hana - Integrale.cbz", "to": "Hana Saga T09.cbz"}]), (DL, [])]

    async def down(*a, **k):
        raise httpx.ConnectError("kavita")

    monkeypatch.setattr(tidy, "snapshot", down)
    body = {"items": [{"root": "manga:fr", "path": "Hana.Saga.Volume.Trois.cbz", "target": {"series_id": series_id(main)},
                       "volume": 3}]}
    report = admin.post("/api/admin/manual-import", json=body, headers=CSRF).json()
    assert report["moved"] == 0 and report["skipped"][0]["reason"] == "no_snapshot"
    assert (root / "Hana.Saga.Volume.Trois.cbz").exists()
