"""AniList link: public lists only (mocked AniList answers), follows for trusted readers, requests for members."""
import asyncio
import time

import httpx
import pytest
from test_features import CSRF, as_user, lire  # noqa: F401  (fixture)
from test_follow import entry_from

USERS = {"reader_one": 5001}


def media(mid, title, status="CURRENT"):
    return {"status": status, "progressVolumes": 3,
            "media": {"id": mid, "status": "RELEASING", "volumes": None, "title": {"romaji": title, "english": None},
                      "coverImage": {"large": f"https://s4.anilist.co/{mid}.jpg"}}}


@pytest.fixture()
def al(lire, monkeypatch):  # noqa: F811
    main, features = lire
    import anilist
    global monitor
    import monitor
    anilist._lists.clear()
    lists = {"CURRENT": [media(30002, "Berserk"), media(30013, "One Piece")],
             "PLANNING": [media(30642, "Vagabond", "PLANNING")]}
    calls = []

    async def fake_anilist(query, variables):
        calls.append(variables)
        if "User(" in query:
            if variables["name"].lower() not in USERS:
                raise httpx.HTTPStatusError("404", request=httpx.Request("POST", "https://graphql.anilist.co"),
                                            response=httpx.Response(404))
            return {"User": {"id": USERS[variables["name"].lower()], "name": variables["name"].lower()}}
        assert variables["id"] == 5001 and "token" not in str(variables).lower()
        wanted = variables["status"]
        entries = [e for s in wanted for e in lists[s]]
        # a custom list repeats an entry: it must be counted once
        return {"MediaListCollection": {"lists": [{"entries": entries}, {"entries": entries[:1]}]}}

    monkeypatch.setattr(main.svc, "anilist", fake_anilist)
    return main, features, anilist, lists, calls


def link(client):
    return client.post("/api/anilist/link", json={"username": "Reader_One"}, headers=CSRF)


def test_link_validates_the_username(al):
    main, *_ = al
    admin, _ = as_user(main, "admin")
    assert admin.get("/api/anilist").json() == {"linked": False}
    assert admin.post("/api/anilist/link", json={"username": "no such"}, headers=CSRF).status_code == 400
    assert admin.post("/api/anilist/link", json={"username": "ghost"}, headers=CSRF).status_code == 404
    res = link(admin).json()
    assert res["linked"] and res["username"] == "reader_one" and res["anilist_id"] == 5001 and not res["sync"]


def test_lists_show_library_state(al):
    main, *_ = al
    admin, admin_id = as_user(main, "admin")
    link(admin)
    with main.db() as con:
        con.execute("INSERT INTO grabs (anilist_id, series, folder, created_at) VALUES (30013, 'One Piece', 'One Piece', 0)")
    data = admin.get("/api/anilist").json()
    current = {e["id"]: e for e in data["lists"]["current"]}
    assert len(data["lists"]["current"]) == 2 and current[30013]["state"] == "library"
    assert current[30002]["state"] == "missing" and current[30002]["progress"] == 3
    assert [e["id"] for e in data["lists"]["planning"]] == [30642]


def test_follow_everything_i_read(al):
    main, *_ = al
    admin, admin_id = as_user(main, "admin")
    link(admin)
    assert admin.post("/api/anilist/follow", json={"all_current": True}, headers=CSRF).json()["followed"] == 2
    rows = monitor.series_rows("ORDER BY ref")
    assert [(s["ref"], s["lang"], s["user_id"], s["monitored"], s["searched_at"]) for s in rows] == [
        ("30002", "fr", admin_id, 1, 0), ("30013", "fr", admin_id, 1, 0)]  # never searched: due at the next pass
    assert admin.post("/api/anilist/follow", json={"all_current": True}, headers=CSRF).json()["followed"] == 0
    assert {e["state"] for e in admin.get("/api/anilist").json()["lists"]["current"]} == {"followed"}
    one = admin.post("/api/anilist/follow", json={"ids": [30642]}, headers=CSRF).json()
    assert one["followed"] == 1


def test_member_gets_requests_not_follows(al, monkeypatch):
    main, features, anilist, _, _ = al
    entry = {**entry_from(main, ["Berserk - Tome 01 [CBZ]", "Berserk - Tome 02 [CBZ]"]), "queries": set()}

    async def fake_load(anilist_id, query, refresh):
        return entry

    async def fake_ownership(e, lang="fr"):
        return set(), set(), {}, {}

    monkeypatch.setattr(main, "load_series", fake_load)
    monkeypatch.setattr(main, "ownership", fake_ownership)
    member, member_id = as_user(main, "ami")
    link(member)
    single = member.post("/api/anilist/follow", json={"ids": [30002]}, headers=CSRF).json()
    assert single["request"]["status"] == "pending" and single["request"]["volumes"] == [1, 2]
    assert not monitor.series_rows()
    bulk = member.post("/api/anilist/follow", json={"all_current": True}, headers=CSRF).json()
    assert bulk == {"followed": 0, "queued": 2}
    asyncio.run(anilist.sync_pass())  # the sync task turns the queue into requests, two per pass
    assert anilist.link_of(member_id)["pending"] == []
    assert not monitor.series_rows()
    states = {e["id"]: e["state"] for e in member.get("/api/anilist").json()["lists"]["current"]}
    assert states[30002] == "requested"


def test_a_request_leaves_out_what_the_member_owns_elsewhere(al, monkeypatch):
    main, _, anilist, _, _ = al
    entry = {**entry_from(main, ["Berserk - Tome 01 [CBZ]", "Berserk - Tome 02 [CBZ]"]), "queries": set()}

    async def fake_load(anilist_id, query, refresh):
        return entry

    async def fake_ownership(e, lang="fr"):
        return set(), set(), {}, {}
    monkeypatch.setattr(main, "load_series", fake_load)
    monkeypatch.setattr(main, "ownership", fake_ownership)
    member, member_id = as_user(main, "ami")
    user = main.get_user_by_id(member_id)
    assert asyncio.run(anilist.request_series(user, 30002, "fr", upto=2)) is None
    assert asyncio.run(anilist.request_series(user, 30002, "fr", upto=1))["volumes"] == [2]


def test_queue_of_a_member_trusted_meanwhile_is_followed(al):
    main, _, anilist, _, _ = al
    admin, _ = as_user(main, "admin")
    member, member_id = as_user(main, "ami")
    link(member)
    assert member.post("/api/anilist/follow", json={"all_current": True}, headers=CSRF).json()["queued"] == 2
    assert admin.post(f"/api/admin/users/{member_id}/trusted", json={"trusted": True}, headers=CSRF).status_code == 200
    asyncio.run(anilist.sync_pass())
    assert anilist.link_of(member_id)["pending"] == []
    assert sorted((s["ref"], s["user_id"], s["monitored"]) for s in monitor.series_rows()) == [
        ("30002", member_id, 1), ("30013", member_id, 1)]


def test_sync_follows_only_new_current_series(al):
    main, _, anilist, lists, _ = al
    admin, admin_id = as_user(main, "admin")
    link(admin)
    res = admin.put("/api/anilist/settings", json={"sync": True, "lang": "en"}, headers=CSRF).json()
    assert res["sync"] and res["lang"] == "en"
    asyncio.run(anilist.sync_pass())
    assert not monitor.series_rows()  # not due yet, and nothing new
    lists["CURRENT"].append(media(30001, "Monster"))
    anilist.save(admin_id, last_sync=time.time() - 12 * 3600 - 1)
    asyncio.run(main.LOOP_PLAN["anilist"][0]())  # the sync runs in its own loop
    rows = monitor.series_rows()
    assert [(s["ref"], s["lang"], s["monitored"]) for s in rows] == [("30001", "en", 1)]
    assert anilist.link_of(admin_id)["last_result"]["followed"] == 1


def test_sync_failure_is_recorded_not_raised(al, monkeypatch):
    main, _, anilist, _, _ = al
    admin, admin_id = as_user(main, "admin")
    link(admin)
    admin.put("/api/anilist/settings", json={"sync": True}, headers=CSRF)
    anilist.save(admin_id, last_sync=0)

    async def down(query, variables):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(main.svc, "anilist", down)
    asyncio.run(anilist.sync_pass())
    assert anilist.link_of(admin_id)["last_result"]["error"] == "ConnectError"


def test_unlink_forgets_username_and_sync(al):
    main, _, anilist, _, _ = al
    admin, admin_id = as_user(main, "admin")
    link(admin)
    admin.put("/api/anilist/settings", json={"sync": True}, headers=CSRF)
    assert admin.delete("/api/anilist", headers=CSRF).json() == {"linked": False}
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM anilist_links").fetchone()[0] == 0
        columns = {r[1] for r in con.execute("PRAGMA table_info(anilist_links)")}
    assert not any("token" in c or "secret" in c for c in columns)  # public lists: nothing secret is stored
    assert admin.post("/api/anilist/follow", json={"all_current": True}, headers=CSRF).status_code == 404
