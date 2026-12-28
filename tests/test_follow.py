import asyncio
import time

from fastapi.testclient import TestClient
from test_watchdog import berserk_entry


def raw(title, seeders=10, size=200_000_000, h=None):
    return {"title": title, "seeders": seeders, "size": size, "infoHash": h or title.encode().hex()[:40],
            "indexerId": 17, "categories": [7030], "downloadUrl": "http://prowlarr/" + title}


def entry_from(main, titles, volumes=None):
    releases = [main.analyse(raw(t), [main.alias_tokens("Berserk")], lang=None) for t in titles]
    return {"card": {"id": 30002, "title": "Berserk", "volumes": volumes, "status": "RELEASING"}, "kind": "manga",
            "releases": releases, "by_key": {main.release_key(r.raw): r for r in releases}, "fr": [],
            "folder": "Berserk", "names": ["Berserk"], "tag": "lire-30002", "anilist_id": 30002}


def test_series_view_for_a_series_already_in_kavita(app_module, monkeypatch):  # noqa: F811
    main = app_module
    entry = berserk_entry(main)

    async def fake_ownership(e, lang="fr"):
        return set(range(1, 42)), set(), {}, {3: "Berserk"}

    async def fake_library(name):
        return 2

    async def fake_web():
        return "/kavita"

    monkeypatch.setattr(main, "ownership", fake_ownership)
    monkeypatch.setattr(main.svc.kavita, "library", fake_library)
    monkeypatch.setattr(main.svc, "kavita_web_base", fake_web)
    entry["card"].update(id=30002, description="", volumes=43, status="RELEASING")
    view = asyncio.run(main.series_view(entry, "", "fr"))
    assert view["kavita"][0]["url"] == "/kavita/library/2/series/3"
    assert view["shelf"][0] == {"n": 1, "state": "owned"}
    assert view["follow"] is None


def test_a_long_list_of_other_releases_says_how_many_there_are(app_module, monkeypatch):  # noqa: F811
    main = app_module

    async def nothing_owned(e, lang="fr"):
        return set(), set(), {}, {}

    monkeypatch.setattr(main, "ownership", nothing_owned)
    entry = entry_from(main, [f"Berserk - Tome 01 [CBZ] [Team{n:03d}]" for n in range(90)])
    for n, r in enumerate(entry["releases"]):
        r.info_hash = f"{n:040x}"
    entry["by_key"] = {main.release_key({"infoHash": r.info_hash}): r for r in entry["releases"]}
    entry["card"].update(description="")
    view = asyncio.run(main.series_view(entry, "", "fr"))
    assert len(view["others"]) == 60 and view["others_total"] == 89  # one was picked


def client_for(main, username):
    with main.db() as con:
        uid, version = con.execute("SELECT id, session_version FROM users WHERE username = ?", (username,)).fetchone()
    client = TestClient(main.app, headers={"X-Lire": "1"})
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(uid, version))
    return client


def test_follow_button_monitors_the_volumes_to_come(app_module, monkeypatch):
    main = app_module
    import monitor
    entry = entry_from(main, ["Berserk - Tome 01 [CBZ]"])
    entry.update(queries={"berserk"}, at=time.time())
    main.cache[30002] = entry

    async def fake_ownership(e, lang="fr"):
        return {1, 2}, {3}, {}, {}

    monkeypatch.setattr(main, "ownership", fake_ownership)
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami', 'x', 'member', 0)")
    body = {"kind": "manga", "ref": "30002", "query": "berserk", "lang": "fr"}
    assert client_for(main, "ami").post("/api/servarr/follow", json=body).status_code == 403  # it grabs on its own
    assert not monitor.series_rows()
    admin = client_for(main, "admin")
    assert TestClient(main.app).post("/api/servarr/follow", json=body).status_code in (401, 403)
    res = admin.post("/api/servarr/follow", json=body)
    assert res.status_code == 200 and res.json()["follow"]["baseline"] == 3
    s = monitor.series_rows()[0]
    assert s["monitored"] and s["ref"] == "30002" and s["query"] == "berserk"
    assert [(v["number"], v["monitored"]) for v in monitor.volume_rows(s["id"])] == [(1, 0), (2, 0), (3, 0)]
    assert monitor.follow_state("manga", "30002", "fr") == {"id": s["id"], "baseline": 3}
    assert admin.post(f"/api/servarr/series/{s['id']}", json={"monitored": False}).status_code == 200  # unfollow
    assert monitor.follow_state("manga", "30002", "fr") is None
    assert admin.post("/api/servarr/follow", json=body).json()["follow"]["id"] == s["id"]  # again: the same series
