import asyncio
import time

from test_features import CSRF, as_user, berserk, lire  # noqa: F401  (fixtures)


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
    assert inbox(main, "admin") == [("request_created", "Berserk", "ami", "#/approbations")]
    assert admin.post(f"/api/admin/requests/{rid}/approve", headers=CSRF).status_code == 200
    kind, title, body, link = inbox(main, "ami")[0]
    assert (kind, title, body) == ("request_approved", "Berserk", "1-2") and link.startswith("#/serie/30002?")
    rid = member.post("/api/series/30002/grab", json={"keys": keys[2:3], "lang": "fr"}, headers=CSRF).json()["request"]["id"]
    admin.post(f"/api/admin/requests/{rid}/refuse", json={"reason": "already on paper"}, headers=CSRF)
    assert inbox(main, "ami")[-1][:3] == ("request_refused", "Berserk", "already on paper")
    with main.db() as con:  # the same events are the history, with who decided
        assert [r[0] for r in con.execute("SELECT event FROM history ORDER BY id")] == ["request_approved",
                                                                                       "request_refused"]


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
    import importer
    importer.landed(["AA", "BB", "CC"])
    assert inbox(main, "ami") == [("imported", "Berserk", "1-3, 5", "#/serie/30002?q=Berserk")]
    assert inbox(main, "admin") == []


def test_stalled_download_rings_the_admins_only_when_nothing_replaced_it(app_module, monkeypatch):  # noqa: F811
    main = app_module
    outcome = {"replaced": True}

    async def fake_replace(info_hash, torrents=None, user_id=None):
        return {"replaced": outcome["replaced"], "added": [], "reason": None}

    monkeypatch.setattr(main, "replace_source", fake_replace)

    def stall(h):
        torrent = {"hash": h, "name": "Berserk T01", "tags": "lire, lire-1", "state": "stalledDL", "progress": 0.2,
                   "dlspeed": 0, "category": "manga", "save_path": "/data/manga/Berserk"}
        asyncio.run(main.watchdog([torrent]))
        main.watch[h]["since"] -= 7 * 3600
        asyncio.run(main.watchdog([torrent]))
        return torrent

    stall("a" * 40)
    assert inbox(main, "admin") == []  # replaced: the history keeps it, nobody is disturbed
    outcome["replaced"] = False
    torrent = stall("b" * 40)
    assert inbox(main, "admin") == [("failed", "Berserk", "", "#/activite")]
    main.watch["b" * 40]["retry"] = 1  # the next try is due: no second event for the same stall
    asyncio.run(main.watchdog([torrent]))
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM history WHERE event = 'failed'").fetchone()[0] == 2


def test_events_are_history_and_respect_the_admin_switches(app_module):  # noqa: F811
    main = app_module
    import activity
    import events
    import settings
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami','x','member',0)")
        uid = con.execute("SELECT id FROM users WHERE username = 'ami'").fetchone()[0]
    activity.block("c" * 40, "Berserk T02", reason="stalled")
    activity.block("d" * 40, "Berserk T03", user_id=1)  # by hand: the admin knows
    assert inbox(main, "admin") == [("blocklisted", "Berserk T02", "", "#/activite/liste-noire")]
    settings.put({"connect.upgraded": False})
    rid = events.emit("upgraded", series="Berserk", volumes="4", users=[uid, None], admins=True, link="#/series/1")
    assert rid and inbox(main, "ami") == [("upgraded", "Berserk", "4", "#/series/1")] and len(inbox(main, "admin")) == 1
    with main.db() as con:
        assert [r[0] for r in con.execute("SELECT event FROM history ORDER BY id")] == ["blocklisted", "blocklisted",
                                                                                       "upgraded"]
    assert events.emit("renamed", series="x", kind=object()) is None  # never raises into the action it describes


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
