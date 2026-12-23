import time

import httpx
import pytest
from fastapi.testclient import TestClient
from test_follow import entry_from

CSRF = {"X-Lire": "1"}


@pytest.fixture()
def lire(app_module, monkeypatch):  # noqa: F811
    main = app_module
    import features
    features._overview.clear()
    monkeypatch.delenv("MEMBER_APPROVAL", raising=False)
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at, kavita_key) "
                    "VALUES ('ami', 'x', 'member', 0, 'member-key')")
    return main, features


def as_user(main, username):
    with main.db() as con:
        uid, version = con.execute("SELECT id, session_version FROM users WHERE username = ?", (username,)).fetchone()
    client = TestClient(main.app)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(uid, version))
    return client, uid


def berserk(main):
    entry = entry_from(main, ["Berserk - Tome 01 [CBZ]", "Berserk - Tome 02 [CBZ]", "Berserk - Tome 03 [CBZ]"])
    entry.update(queries={"berserk"}, at=time.time())
    main.cache[30002] = entry
    return entry


# ---------- Member requests and approval ----------

def test_member_grab_becomes_pending_request(lire, monkeypatch):
    main, _ = lire
    entry = berserk(main)
    grabbed = []

    async def fake_grab(*a, **k):
        grabbed.append(a)
        return {"added": ["x"], "skipped": [], "moved": 0, "errors": [], "folder": "Berserk"}

    monkeypatch.setattr(main, "grab_entry", fake_grab)
    member, _ = as_user(main, "ami")
    keys = list(entry["by_key"])[:2]
    res = member.post("/api/series/30002/grab", json={"keys": keys, "lang": "fr"}, headers=CSRF)
    assert res.status_code == 200 and not grabbed
    req = res.json()["request"]
    assert req["status"] == "pending" and req["volumes"] == [1, 2] and req["username"] == "ami"
    # a second request on the same series merges into the pending one
    res = member.post("/api/series/30002/grab", json={"keys": list(entry["by_key"])[2:], "lang": "fr"}, headers=CSRF)
    assert res.json()["request"]["id"] == req["id"] and res.json()["request"]["volumes"] == [1, 2, 3]
    mine = member.get("/api/requests?kind=manga&ref=30002&lang=fr").json()
    assert mine["approval_required"] and [r["id"] for r in mine["requests"]] == [req["id"]]


def test_admin_and_trusted_member_grab_directly(lire, monkeypatch):
    main, _ = lire
    entry = berserk(main)
    grabbed = []

    async def fake_grab(e, keys, user_id, lang="fr"):
        grabbed.append(user_id)
        return {"added": ["x"], "skipped": [], "moved": 0, "errors": [], "folder": "Berserk"}

    monkeypatch.setattr(main, "grab_entry", fake_grab)
    admin, admin_id = as_user(main, "admin")
    member, member_id = as_user(main, "ami")
    key = next(iter(entry["by_key"]))
    assert "request" not in admin.post("/api/series/30002/grab", json={"keys": [key]}, headers=CSRF).json()
    assert admin.post(f"/api/admin/users/{member_id}/trusted", json={"trusted": True}, headers=CSRF).status_code == 200
    assert "request" not in member.post("/api/series/30002/grab", json={"keys": [key]}, headers=CSRF).json()
    assert grabbed == [admin_id, member_id]
    assert not member.get("/api/requests").json()["approval_required"]


def test_member_follow_needs_trust(lire, monkeypatch):
    main, _ = lire
    berserk(main)

    async def fake_ownership(e, lang="fr"):
        return set(), set(), {}, {}

    monkeypatch.setattr(main, "ownership", fake_ownership)
    admin, _ = as_user(main, "admin")
    member, member_id = as_user(main, "ami")
    body = {"kind": "manga", "ref": "30002", "lang": "fr"}
    assert member.post("/api/servarr/follow", json=body, headers=CSRF).status_code == 403
    assert admin.post(f"/api/admin/users/{member_id}/trusted", json={"trusted": True}, headers=CSRF).status_code == 200
    assert member.post("/api/servarr/follow", json=body, headers=CSRF).status_code == 200


def test_untrusted_member_follow_never_grabs(lire, monkeypatch):
    """A series a member monitored before approval was on (or before trust was removed) only makes a request."""
    import asyncio

    import monitor
    main, features = lire
    entry = berserk(main)
    grabbed = []

    async def fake_grab(*a, **k):
        grabbed.append(a)
        return {"added": [], "skipped": [], "moved": 0, "errors": [], "folder": "Berserk"}

    async def no_torrents(**params):
        return []

    monkeypatch.setattr(main, "grab_entry", fake_grab)
    monkeypatch.setattr(main.svc.qbit, "torrents", no_torrents)
    _, member_id = as_user(main, "ami")
    sid, _ = monitor.monitor_series("manga", "30002", "fr", title="Berserk", user_id=member_id)
    monitor.add_volumes(sid, {1}, True)
    result = asyncio.run(monitor.search_series(monitor.one_series(sid), entry=entry))
    assert not grabbed and not result["grabbed"] and result["requested"]
    assert [r["status"] for r in features.request_rows()] == ["pending"]


def test_approval_can_be_switched_off(lire, monkeypatch):
    main, _ = lire
    entry = berserk(main)
    monkeypatch.setenv("MEMBER_APPROVAL", "false")

    async def fake_grab(*a, **k):
        return {"added": ["x"], "skipped": [], "moved": 0, "errors": [], "folder": "Berserk"}

    monkeypatch.setattr(main, "grab_entry", fake_grab)
    member, _ = as_user(main, "ami")
    res = member.post("/api/series/30002/grab", json={"keys": list(entry["by_key"])[:1]}, headers=CSRF)
    assert res.json()["added"] == ["x"] and "request" not in res.json()


def test_member_cannot_reach_admin_routes(lire):
    main, _ = lire
    member, member_id = as_user(main, "ami")
    assert member.get("/api/admin/requests").status_code == 403
    assert member.post("/api/admin/requests/1/approve", headers=CSRF).status_code == 403
    assert member.post("/api/admin/requests/1/refuse", json={}, headers=CSRF).status_code == 403
    assert member.post(f"/api/admin/users/{member_id}/trusted", json={"trusted": True}, headers=CSRF).status_code == 403
    assert member.get("/api/admin/stalled").status_code == 403
    assert member.post("/api/admin/downloads/" + "a" * 40 + "/replace", headers=CSRF).status_code == 403
    assert TestClient(main.app).get("/api/stats").status_code == 401


def test_writes_need_the_csrf_header(lire):
    main, _ = lire
    admin, _ = as_user(main, "admin")
    member, member_id = as_user(main, "ami")
    assert admin.post("/api/admin/requests/1/approve").json() == {"detail": "csrf"}
    assert admin.post(f"/api/admin/users/{member_id}/trusted", json={"trusted": True}).status_code == 403
    assert member.delete("/api/requests/1").status_code == 403
    assert admin.post("/api/admin/downloads/" + "a" * 40 + "/replace").status_code == 403


def test_approve_runs_the_grab_for_the_member(lire, monkeypatch):
    main, _ = lire
    entry = berserk(main)
    calls = []

    async def fake_grab(e, keys, user_id, lang="fr"):
        calls.append((keys, user_id, lang))
        return {"added": [e["by_key"][k].title for k in keys], "skipped": [], "moved": 0, "errors": [], "folder": "Berserk"}

    member, member_id = as_user(main, "ami")
    keys = list(entry["by_key"])[:2]
    rid = member.post("/api/series/30002/grab", json={"keys": keys, "lang": "fr"}, headers=CSRF).json()["request"]["id"]
    monkeypatch.setattr(main, "grab_entry", fake_grab)
    admin, _ = as_user(main, "admin")
    queue = admin.get("/api/admin/requests").json()
    assert [r["id"] for r in queue["pending"]] == [rid] and queue["members"][0]["username"] == "ami"
    res = admin.post(f"/api/admin/requests/{rid}/approve", headers=CSRF)
    assert res.status_code == 200 and len(res.json()["added"]) == 2
    assert calls == [(keys, member_id, "fr")]
    assert res.json()["request"]["status"] == "approved"
    assert admin.post(f"/api/admin/requests/{rid}/approve", headers=CSRF).status_code == 409
    assert member.get("/api/requests").json()["requests"][0]["status"] == "approved"


def test_approve_keeps_request_when_nothing_starts(lire, monkeypatch):
    main, _ = lire
    entry = berserk(main)

    async def fake_grab(*a, **k):
        return {"added": [], "skipped": [], "moved": 0, "errors": [{"key": "k", "error": "x"}], "folder": "Berserk"}

    member, _ = as_user(main, "ami")
    rid = member.post("/api/series/30002/grab", json={"keys": list(entry["by_key"])[:1]}, headers=CSRF).json()["request"]["id"]
    monkeypatch.setattr(main, "grab_entry", fake_grab)
    admin, _ = as_user(main, "admin")
    assert admin.post(f"/api/admin/requests/{rid}/approve", headers=CSRF).status_code == 409
    assert admin.get("/api/admin/requests").json()["pending"][0]["id"] == rid


def test_refuse_with_reason_and_member_sees_it(lire):
    main, _ = lire
    entry = berserk(main)
    member, _ = as_user(main, "ami")
    rid = member.post("/api/series/30002/grab", json={"keys": list(entry["by_key"])[:1]}, headers=CSRF).json()["request"]["id"]
    admin, _ = as_user(main, "admin")
    res = admin.post(f"/api/admin/requests/{rid}/refuse", json={"reason": "Déjà en papier"}, headers=CSRF)
    assert res.json()["request"]["status"] == "refused"
    mine = member.get("/api/requests").json()["requests"][0]
    assert mine["status"] == "refused" and mine["reason"] == "Déjà en papier"
    assert member.delete(f"/api/requests/{rid}", headers=CSRF).status_code == 409


def test_member_cancels_only_own_pending_request(lire):
    main, _ = lire
    entry = berserk(main)
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('autre', 'x', 'member', 0)")
    member, _ = as_user(main, "ami")
    other, _ = as_user(main, "autre")
    rid = member.post("/api/series/30002/grab", json={"keys": list(entry["by_key"])[:1]}, headers=CSRF).json()["request"]["id"]
    assert other.delete(f"/api/requests/{rid}", headers=CSRF).status_code == 404
    assert other.get("/api/requests").json()["requests"] == []
    assert member.delete(f"/api/requests/{rid}", headers=CSRF).status_code == 200
    assert member.get("/api/requests").json()["requests"] == []


def test_unknown_release_is_refused(lire):
    main, _ = lire
    berserk(main)
    member, _ = as_user(main, "ami")
    assert member.post("/api/series/30002/grab", json={"keys": ["nope"]}, headers=CSRF).status_code == 400


# ---------- Reading stats and what comes next (Kavita mocked) ----------

def kavita_volume(vid, number, read, pages=100, when=""):
    return {"id": vid, "minNumber": number, "pages": pages, "pagesRead": read,
            "chapters": [{"id": vid * 10, "pages": pages, "pagesRead": read, "lastReadingProgressUtc": when}]}


def fake_kavita(main, monkeypatch, *, down=False):
    month = time.strftime("%Y-%m", time.gmtime())
    series = [
        {"id": 1, "name": "Berserk", "pages": 400, "pagesRead": 200, "coverImage": "c1"},
        {"id": 2, "name": "Akira", "pages": 200, "pagesRead": 200, "coverImage": "c2"},
        {"id": 3, "name": "Kingdom", "pages": 300, "pagesRead": 0},
    ]
    volumes = {
        1: [kavita_volume(11, 1, 100, when=f"{month}-02T10:00"), kavita_volume(12, 2, 100, when=f"{month}-03T10:00"),
            kavita_volume(14, 4, 0), kavita_volume(15, 5, 0)],
        2: [kavita_volume(21, 1, 100, when="2020-01-01T10:00"), kavita_volume(22, 2, 100, when="2020-01-02T10:00")],
    }
    seen_keys = set()

    async def library(name="Mangas"):
        if down:
            raise httpx.ConnectError("down")
        return 7 if name == "Mangas" else 0

    async def recent(limit=24, library_id=None, api_key=None):
        seen_keys.add(api_key)
        return series

    async def vols(series_id, api_key=None):
        seen_keys.add(api_key)
        return volumes.get(series_id, [])

    async def details(s):
        return {"title": s["name"], "volumes": 6 if s["id"] == 1 else 2, "anilist_id": 30002 if s["id"] == 1 else 88,
                "status": "FINISHED"}

    monkeypatch.setattr(main.svc.kavita, "library", library)
    monkeypatch.setattr(main.svc.kavita, "recent_series", recent)
    monkeypatch.setattr(main.svc.kavita, "volumes", vols)
    monkeypatch.setattr(main, "series_details", details)
    return seen_keys


def test_stats_from_the_readers_own_progress(lire, monkeypatch):
    main, _ = lire
    keys = fake_kavita(main, monkeypatch)
    member, _ = as_user(main, "ami")
    stats = member.get("/api/stats").json()
    assert stats == {"available": True, "volumes_month": 2, "pages": 400, "series_done": 1, "reading": 1,
                     "top": {"id": 1, "name": "Berserk", "pct": 50, "volume": 2, "cover": "/api/cover/series?id=1&v=c1"}}
    assert keys == {"member-key"}


def test_stats_when_kavita_is_down_or_unlinked(lire, monkeypatch):
    main, _ = lire
    fake_kavita(main, monkeypatch, down=True)
    member, _ = as_user(main, "ami")
    assert member.get("/api/stats").json() == {"available": False, "reason": "kavita_down"}
    with main.db() as con:
        con.execute("UPDATE users SET kavita_key = NULL WHERE username = 'ami'")
    assert member.get("/api/stats").json() == {"available": False, "reason": "no_kavita"}
    assert member.get("/api/resume").json() == {"series": []}


def test_resume_offers_next_volume_and_missing_ones(lire, monkeypatch):
    main, _ = lire
    fake_kavita(main, monkeypatch)
    member, _ = as_user(main, "ami")
    series = member.get("/api/resume").json()["series"]
    assert [s["id"] for s in series] == [1]  # Akira: everything read and nothing missing
    berserk_next = series[0]
    assert berserk_next["finished"] == 2 and berserk_next["at"]
    assert {k: berserk_next["next"][k] for k in ("volumeId", "number")} == {"volumeId": 14, "number": 4}
    assert berserk_next["next"]["cover"].startswith("/api/cover/volume?id=14&")
    assert berserk_next["missing"] == [3, 6]
    assert berserk_next["complete"].startswith("#/serie/30002?")


# ---------- Replace the source of one stuck download (qBittorrent mocked) ----------

STUCK = {"hash": "AB" * 20, "name": "Berserk T01", "category": "manga", "tags": "lire,lire-30002,lire-lang-fr",
         "save_path": "/data/manga/Berserk", "progress": 0.2, "state": "stalledDL", "dlspeed": 0, "num_seeds": 0}
MOVING = {**STUCK, "hash": "cd" * 20, "name": "Akira T01", "state": "downloading", "dlspeed": 5000}


def fake_qbit(main, monkeypatch, torrents):
    async def fake_torrents(**params):
        return torrents

    monkeypatch.setattr(main.svc.qbit, "torrents", fake_torrents)


def test_stalled_lists_only_stuck_lire_downloads(lire, monkeypatch):
    main, _ = lire
    fake_qbit(main, monkeypatch, [STUCK, MOVING, {**STUCK, "hash": "ef" * 20, "tags": ""}])
    admin, _ = as_user(main, "admin")
    items = admin.get("/api/admin/stalled").json()["items"]
    assert [(i["hash"], i["folder"], i["state"]) for i in items] == [("ab" * 20, "Berserk", "waiting")]


def test_replace_source_calls_the_watchdog_logic(lire, monkeypatch):
    main, _ = lire
    calls = []

    async def fake_replace(info_hash, torrents=None, user_id=None):
        calls.append(info_hash)
        return {"replaced": True, "added": ["Berserk T01-T03"], "reason": None}

    monkeypatch.setattr(main, "replace_source", fake_replace)
    main.watch["ab" * 20] = {"progress": 0.2, "since": 0, "retry": 0}
    admin, _ = as_user(main, "admin")
    res = admin.post(f"/api/admin/downloads/{'AB' * 20}/replace", headers=CSRF)
    assert res.json() == {"replaced": True, "added": ["Berserk T01-T03"]}
    assert calls == ["ab" * 20] and "ab" * 20 not in main.watch


def test_replace_source_without_alternative_or_unknown(lire, monkeypatch):
    main, _ = lire
    reasons = {"ab" * 20: "no_alternative", "ef" * 20: "not_lire", "12" * 20: "unknown_torrent", "34" * 20: "unknown_release"}

    async def no_luck(info_hash, torrents=None, user_id=None):
        return {"replaced": False, "added": [], "reason": reasons[info_hash]}

    monkeypatch.setattr(main, "replace_source", no_luck)
    admin, _ = as_user(main, "admin")
    assert admin.post(f"/api/admin/downloads/{'ab' * 20}/replace", headers=CSRF).status_code == 409
    assert admin.post(f"/api/admin/downloads/{'34' * 20}/replace", headers=CSRF).status_code == 409
    assert admin.post(f"/api/admin/downloads/{'ef' * 20}/replace", headers=CSRF).status_code == 404
    assert admin.post(f"/api/admin/downloads/{'12' * 20}/replace", headers=CSRF).status_code == 404
    assert admin.post("/api/admin/downloads/not-a-hash/replace", headers=CSRF).status_code == 400


def test_replace_source_when_qbittorrent_is_down(lire, monkeypatch):
    main, _ = lire

    async def down(**params):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(main.svc.qbit, "torrents", down)
    admin, _ = as_user(main, "admin")
    res = admin.post(f"/api/admin/downloads/{'ab' * 20}/replace", headers=CSRF)
    assert res.status_code == 502 and res.json()["error"] in ("qbittorrent_down", "upstream_down")
    assert admin.get("/api/admin/stalled").json() == {"available": False, "items": []}
