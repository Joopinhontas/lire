import asyncio
import time

from test_features import CSRF, as_user, berserk, lire  # noqa: F401  (fixtures)
from test_watchdog import app_module  # noqa: F401  (fixture)


def inbox(main, username):
    with main.db() as con:
        return con.execute("SELECT n.kind, n.title, n.body, n.link FROM notifications n JOIN users u ON u.id = n.user_id "
                           "WHERE u.username = ? ORDER BY n.id", (username,)).fetchall()


# ---------- Events ----------

def test_member_request_flow_notifies_admins_then_the_member(lire, monkeypatch):  # noqa: F811
    main, _ = lire
    entry = berserk(main)

    async def fake_grab(*a, **k):
        return {"added": ["x"], "skipped": [], "moved": 0, "errors": [], "folder": "Berserk"}

    async def fake_load(*a, **k):
        return entry

    monkeypatch.setattr(main, "grab_entry", fake_grab)
    monkeypatch.setattr(main, "load_series", fake_load)
    member, _ = as_user(main, "ami")
    admin, _ = as_user(main, "admin")
    keys = list(entry["by_key"])
    rid = member.post("/api/series/30002/grab", json={"keys": keys[:1], "lang": "fr"}, headers=CSRF).json()["request"]["id"]
    member.post("/api/series/30002/grab", json={"keys": keys[1:2], "lang": "fr"}, headers=CSRF)  # merged: no second ping
    assert inbox(main, "admin") == [("request", "Berserk", "ami", "#/approbations")]
    assert admin.post(f"/api/admin/requests/{rid}/approve", headers=CSRF).status_code == 200
    kind, title, body, link = inbox(main, "ami")[0]
    assert (kind, title, body) == ("approved", "Berserk", "1-2") and link.startswith("#/serie/30002?")
    rid = member.post("/api/series/30002/grab", json={"keys": keys[2:3], "lang": "fr"}, headers=CSRF).json()["request"]["id"]
    admin.post(f"/api/admin/requests/{rid}/refuse", json={"reason": "already on paper"}, headers=CSRF)
    assert inbox(main, "ami")[-1][:3] == ("refused", "Berserk", "already on paper")


def test_landed_download_tells_the_reader_who_asked(app_module):  # noqa: F811
    main = app_module
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami','x','member',0)")
        uid = con.execute("SELECT id FROM users WHERE username = 'ami'").fetchone()[0]
        for h, vols in (("aa", "1-3"), ("bb", "5")):
            con.execute("INSERT INTO grabs (anilist_id, series, folder, release, info_hash, volumes, created_at, user_id) "
                        "VALUES (30002, 'Berserk', 'Berserk', 'r', ?, ?, 0, ?)", (h, vols, uid))
        con.execute("INSERT INTO grabs (anilist_id, series, folder, release, info_hash, volumes, created_at, user_id) "
                    "VALUES (30002, 'Berserk', 'Berserk', 'r', 'cc', '9', 0, NULL)")  # a watchdog grab: nobody to tell
    main.notify_landed(["AA", "BB", "CC"])
    assert inbox(main, "ami") == [("landed", "Berserk", "1-3, 5", "#/serie/30002?q=Berserk")]
    assert inbox(main, "admin") == []


def test_followed_series_and_set_aside_downloads(app_module, monkeypatch):  # noqa: F811
    main = app_module

    async def fake_replace(info_hash, torrents=None):
        return {"replaced": True, "added": ["other"], "reason": None}

    monkeypatch.setattr(main, "replace_source", fake_replace)
    torrent = {"hash": "a" * 40, "name": "Berserk T01", "tags": "lire, lire-1", "state": "stalledDL", "progress": 0.2,
               "dlspeed": 0, "category": "manga", "save_path": "/data/manga/Berserk"}
    asyncio.run(main.watchdog([torrent]))
    main.watch["a" * 40]["since"] -= 7 * 3600
    asyncio.run(main.watchdog([torrent]))
    assert inbox(main, "admin") == [("set_aside", "Berserk T01", "Berserk", "#/telechargements")]

    class R:
        title, size = "Berserk T42", 1

    release = R()

    async def fake_entry(f, refresh=True):
        return {"releases": [], "by_key": {"k": release}, "card": {}}

    async def fake_ownership(e, lang="fr"):
        return set(), set(), {}, {}

    async def fake_grab(*a, **k):
        return {"added": ["Berserk T42"], "skipped": [], "moved": 0, "errors": [], "folder": "Berserk"}

    monkeypatch.setattr(main, "entry_for_follow", fake_entry)
    monkeypatch.setattr(main, "ownership", fake_ownership)
    monkeypatch.setattr(main, "follow_plan", lambda *a: ([(release, {42})], []))
    monkeypatch.setattr(main, "grab_entry", fake_grab)
    with main.db() as con:
        con.execute("INSERT INTO follows (kind, ref, lang, title, baseline, user_id, created_at) "
                    "VALUES ('manga', '30002', 'fr', 'Berserk', 41, 1, 0)")
    main.cache.clear()
    asyncio.run(main.check_follow(main.follow_rows()[0]))
    assert inbox(main, "admin")[-1][:3] == ("follow", "Berserk", "42")


# ---------- API ----------

def test_a_reader_only_sees_and_marks_their_own(lire):  # noqa: F811
    main, _ = lire
    member, member_id = as_user(main, "ami")
    admin, admin_id = as_user(main, "admin")
    for n in range(25):
        main.notify.notify(member_id, "landed", f"Series {n}", "1", "#/")
    main.notify.notify(admin_id, "request", "Berserk", "ami", "javascript:alert(1)")
    first = member.get("/api/notifications").json()
    assert first["unread"] == 25 and first["more"] and len(first["items"]) == 20
    assert first["items"][0]["title"] == "Series 24"
    rest = member.get(f"/api/notifications?before={first['items'][-1]['id']}").json()
    assert len(rest["items"]) == 5 and not rest["more"]
    theirs = admin.get("/api/notifications").json()["items"]
    assert [i["title"] for i in theirs] == ["Berserk"] and theirs[0]["link"] == ""  # only in-app links survive
    assert member.post(f"/api/notifications/{theirs[0]['id']}/read", headers=CSRF).status_code == 404
    assert member.post(f"/api/notifications/{first['items'][0]['id']}/read", headers=CSRF).json() == {"unread": 24}
    assert member.get("/api/notifications/unread").json() == {"unread": 24}
    assert member.get("/api/session").json()["unread"] == 24
    assert member.post("/api/notifications/read-all", headers=CSRF).json() == {"unread": 0}
    assert admin.get("/api/notifications/unread").json() == {"unread": 1}
    assert member.post("/api/notifications/read-all").status_code == 403  # writes need the CSRF header


def test_old_notifications_are_pruned(app_module):  # noqa: F811
    main = app_module
    with main.db() as con:
        con.execute("INSERT INTO notifications (user_id, kind, title, created_at) VALUES (1, 'landed', 'old', ?)",
                    (time.time() - 91 * 86400,))
    main.notify.notify(1, "landed", "new")
    with main.db() as con:
        assert [r[0] for r in con.execute("SELECT title FROM notifications")] == ["new"]
