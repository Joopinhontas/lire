"""Operations side: history, settings store, API key, queue actions, interactive search, backups, health."""
import asyncio
import os
import sqlite3
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from test_features import CSRF, as_user, berserk
from test_follow import raw

H1 = "a" * 40
H2 = "b" * 40


@pytest.fixture()
def ops(app_module, monkeypatch):  # noqa: F811
    main = app_module
    import activity
    import settings as conf
    import system
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami', 'x', 'member', 0)")
    return main, activity, conf, system


def admin(main):
    return as_user(main, "admin")[0]


# ---------- History ----------

def test_history_backfill_record_filters_and_pages(ops):
    main, activity, _, _ = ops
    with main.db() as con:  # rows from before the history table existed
        con.execute("INSERT INTO grabs (anilist_id, series, folder, release, info_hash, volumes, created_at, user_id) "
                    "VALUES (30002, 'Berserk', 'Berserk', 'Berserk T01', ?, '1', 100, 1)", (H1,))
        con.execute("INSERT INTO failed (info_hash, release, created_at) VALUES (?, 'Berserk T01', 200)", (H1,))
        con.execute("DROP TABLE history")
    import db
    import events
    db.reset()
    client = admin(main)
    items = client.get("/api/admin/history").json()["items"]
    assert [(i["event"], i["series"]) for i in items] == [("blocklisted", "Berserk"), ("grabbed", "Berserk")]
    assert items[1]["username"] == "admin" and items[1]["ref"] == "30002"
    for n in range(60):
        events.emit("imported", series=f"Akira {n}", info_hash=H2, kind="manga", volumes="1")
    events.emit("deleted", series="Monster", user_id=1, freed=10)
    page = client.get("/api/admin/history?event=imported&size=25&page=3").json()
    assert page["total"] == 60 and page["pages"] == 3 and len(page["items"]) == 10
    only = client.get("/api/admin/history?series=monst&user=1").json()["items"]
    assert [(i["event"], i["details"]) for i in only] == [("deleted", {"freed": 10})]
    assert client.get("/api/admin/history?user=system&event=grabbed").json()["total"] == 0
    today = time.strftime("%Y-%m-%d")
    assert client.get(f"/api/admin/history?since={today}&until={today}").json()["total"] == 61
    assert client.get("/api/admin/history?since=yesterday").status_code == 400
    every = ",".join([*main.conf.EVENTS, "x1", "x2", "x3", "x4", "x5"])  # more names than the filter accepts
    assert client.get(f"/api/admin/history?event={every}").json()["total"] == 63
    member, _ = as_user(main, "ami")
    assert member.get("/api/admin/history").status_code == 403


def test_grab_writes_history_and_extra_tags(ops, monkeypatch):
    main, activity, conf, _ = ops
    entry = berserk(main)

    async def fake_fetch(url):
        return "magnet", "magnet:?xt=urn:btih:x"

    added = []

    async def fake_add(kind, payload, save, tags, category="manga", **_release):
        added.append(tags)

    async def noop(*a, **k):
        return None

    monkeypatch.setattr(main.svc, "fetch_torrent", fake_fetch)
    monkeypatch.setattr(main.svc.qbit, "add", fake_add)
    monkeypatch.setattr(main.svc.qbit, "top_priority", noop)
    conf.put({"download.extra_tags": "seed-forever"})
    r = next(iter(entry["by_key"].values()))
    asyncio.run(main.add_release(entry, r, 1, "fr"))
    assert added == ["lire,lire-30002,lire-lang-fr,seed-forever"]
    asyncio.run(main.add_release(entry, r, 1, "fr", override=True))
    rows = admin(main).get("/api/admin/history?event=grabbed").json()["items"]
    assert len(rows) == 2 and rows[0]["volumes"] == "1" and rows[0]["release"] == r.title
    assert rows[0]["details"]["override"] is True and "override" not in rows[1]["details"]
    with main.db() as con:  # a grab made by hand rings nobody: whoever asked sees it happen
        assert not con.execute("SELECT COUNT(*) FROM notifications").fetchone()[0]


# ---------- Settings ----------

def test_settings_store_sources_and_secret_masking(ops):
    main, _, conf, _ = ops
    client = admin(main)
    fields = {f["key"]: f for f in client.get("/api/admin/settings").json()["fields"]}
    assert fields["download.qbit_url"]["source"] == "env" and fields["download.qbit_url"]["value"] == "http://x"
    assert fields["media.rename"] == {**fields["media.rename"], "source": "default", "value": False}
    secret = fields["download.qbit_password"]
    assert secret["set"] is True and "value" not in secret and "env_value" not in secret
    res = client.put("/api/admin/settings", json={"values": {"download.qbit_password": "s3cret-new-pass",
                                                             "download.qbit_url": "http://qb:8080/",
                                                             "indexers.manga_categories": "7030, 7020"}}, headers=CSRF)
    assert res.status_code == 200 and "s3cret-new-pass" not in res.text
    assert main.svc.QBIT_PASS == "s3cret-new-pass" and main.svc.QBIT_URL == "http://qb:8080"
    assert str(main.svc.qbit.first("qbittorrent").client.base_url) == "http://qb:8080/api/v2/"  # the first client follows
    import parse
    assert parse.MANGA_CATEGORIES == {7030, 7020}
    assert "s3cret-new-pass" not in client.get("/api/admin/settings").text
    assert main.redact.clean("login with s3cret-new-pass failed") == "login with [redacted] failed"
    # an empty secret keeps the current one; a bad value is refused and nothing is saved
    client.put("/api/admin/settings", json={"values": {"download.qbit_password": ""}}, headers=CSRF)
    assert conf.get("download.qbit_password") == "s3cret-new-pass"
    bad = client.put("/api/admin/settings", json={"values": {"download.stall_hours": "-3", "media.rename": True}},
                     headers=CSRF)
    assert bad.status_code == 400 and conf.get("media.rename") is False
    assert client.put("/api/admin/settings", json={"values": {"indexers.prowlarr_url": "ftp://x"}},
                      headers=CSRF).status_code == 400
    client.put("/api/admin/settings", json={"values": {"download.stall_hours": 2}}, headers=CSRF)
    assert main.STALL_AFTER == 7200
    reset = client.delete("/api/admin/settings/download.qbit_url", headers=CSRF).json()
    assert {f["key"]: f for f in reset["fields"]}["download.qbit_url"]["source"] == "env"
    assert main.svc.QBIT_URL == "http://x"
    member, _ = as_user(main, "ami")
    assert member.get("/api/admin/settings").status_code == 403
    assert member.get("/api/ui-settings").json() == {"language": "", "date_format": "short", "first_day": "monday"}


def test_runtime_options_live_in_settings_with_env_defaults(ops, monkeypatch):
    main, _, conf, _ = ops
    import features
    monkeypatch.setenv("WANTED_SEARCH_MAX", "7")
    monkeypatch.delenv("MEMBER_APPROVAL", raising=False)
    assert conf.get("indexers.search_max") == 7 and conf.get("media.rename") is False
    client = admin(main)
    put = lambda values: client.put("/api/admin/settings", json={"values": values}, headers=CSRF)  # noqa: E731
    assert put({"indexers.search_max": 500}).status_code == 400  # out of range
    assert put({"media.naming": "{series}"}).status_code == 400  # no such option: tidy owns the naming
    fields = {f["key"]: f for f in put({"indexers.search_max": 5, "lists.google_books_key": "g-secret",
                                        "general.member_approval": False}).json()["fields"]}
    assert conf.get("indexers.search_max") == 5 and conf.get("lists.google_books_key") == "g-secret"
    assert "g-secret" not in str(fields["lists.google_books_key"])
    assert set(k for k in fields if k.startswith("connect.")) == {f"connect.{e}" for e in conf.ADMIN_NEWS} | {
        "connect.readers", "connect.reader_ntfy_server"}  # the bell switches, and what readers may connect
    with main.db() as con:
        member = dict(zip(("id", "role", "trusted"), con.execute("SELECT id, role, trusted FROM users WHERE username = 'ami'").fetchone()))
    assert not features.needs_approval(member)
    put({"general.member_approval": None})
    assert features.needs_approval(member)


def test_the_size_of_a_download_is_a_setting(ops, monkeypatch):
    main, _, conf, _ = ops
    entry, sent = berserk(main), []
    entry["by_key"] = {f"k{n}": next(iter(entry["by_key"].values())) for n in range(401)}
    main.cache["c:berserk"] = entry

    async def fake_grab(e, keys, user_id, lang="fr"):
        sent.append(len(keys))
        return {"added": keys, "skipped": [], "moved": 0, "errors": [], "folder": "Berserk"}

    monkeypatch.setattr(main, "grab_entry", fake_grab)
    client = admin(main)

    def ask(n, lang="en", path="/api/series/30002/grab"):
        return client.post(path, json={"keys": list(entry["by_key"])[:n]}, headers={**CSRF, "X-Lire-Lang": lang})

    assert ask(60).status_code == 200 and sent == [60]
    for path in ("/api/series/30002/grab", "/api/comics/berserk/grab"):
        refused = ask(61, path=path)
        assert refused.status_code == 422 and "61" in refused.json()["detail"] and "60" in refused.json()["detail"]
    assert ask(61, "fr").json()["detail"].startswith("61 fichiers demandés, limite de 60") and sent == [60]
    monkeypatch.setenv("GRAB_MAX", "200")
    assert ask(200).status_code == 200 and ask(201).status_code == 422 and sent == [60, 200]
    for bad in ("0", "-5", "401", "many", "1.5"):
        monkeypatch.setenv("GRAB_MAX", bad)
        assert conf.get("download.grab_max") == 60
    put = lambda value: client.put("/api/admin/settings", json={"values": {"download.grab_max": value}}, headers=CSRF)  # noqa: E731
    assert [put(v).status_code for v in (0, 401, "many")] == [400, 400, 400]
    assert put(400).status_code == 200 and ask(400).status_code == 200 and ask(401).status_code == 422


def test_service_test_buttons(ops, monkeypatch):
    main, _, conf, _ = ops
    calls = []

    async def fake_get(url, **kw):
        calls.append((url, kw.get("headers")))
        if kw["headers"]["X-Api-Key"] == "wrong":
            return httpx.Response(401, request=httpx.Request("GET", url))
        return httpx.Response(200, json={"version": "2.0"}, request=httpx.Request("GET", url))

    monkeypatch.setattr(main.svc.http, "get", fake_get)
    client = admin(main)
    ok = client.post("/api/admin/settings/test/prowlarr", json={"url": "http://prowlarr:9696"}, headers=CSRF).json()
    assert ok == {"ok": True, "detail": "version", "version": "2.0"}
    assert calls[0] == ("http://prowlarr:9696/api/v1/system/status", {"X-Api-Key": "k"})  # saved key, never sent back
    assert client.post("/api/admin/settings/test/prowlarr", json={"secret": "wrong"},
                       headers=CSRF).json()["detail"] == "key_refused"
    down = client.post("/api/admin/settings/test/kavita", json={"url": "http://127.0.0.1:9"}, headers=CSRF).json()
    assert down["ok"] is False and down["detail"] == "unreachable"
    assert client.post("/api/admin/settings/test/other", json={}, headers=CSRF).status_code == 404


# ---------- API key ----------

def test_api_key_auth(ops):
    main, _, _, _ = ops
    client = admin(main)
    assert client.get("/api/admin/apikey").json()["set"] is False
    key = client.post("/api/admin/apikey", headers=CSRF).json()["key"]
    state = client.get("/api/admin/apikey").json()
    assert state["set"] and state["hint"] == key[-4:] and key not in client.get("/api/admin/apikey").text
    with sqlite3.connect(main.STATE_DIR / "lire.db") as con:
        assert key not in str(con.execute("SELECT value FROM settings").fetchall())  # only its hash is kept
    bot = TestClient(main.app)
    assert bot.get("/api/admin/history", headers={"X-Api-Key": key}).status_code == 200
    assert bot.get("/api/admin/users", headers={"X-Api-Key": key}).status_code == 403
    assert bot.get("/api/admin/settings", headers={"X-Api-Key": key}).status_code == 403
    assert bot.post("/api/admin/apikey", headers={"X-Api-Key": key}).status_code == 403
    assert bot.get("/api/admin/history", headers={"X-Api-Key": "nope"}).status_code == 401
    assert bot.get("/api/admin/history").status_code == 401
    doc = bot.get("/api/docs/openapi.json", headers={"X-Api-Key": key}).json()
    assert "/api/admin/history" in doc["paths"] and "/api/admin/users" not in doc["paths"]
    assert doc["components"]["securitySchemes"]["ApiKey"]["name"] == "X-Api-Key"
    member, _ = as_user(main, "ami")
    assert member.post("/api/admin/apikey", headers=CSRF).status_code == 403
    client.delete("/api/admin/apikey", headers=CSRF)
    assert bot.get("/api/admin/history", headers={"X-Api-Key": key}).status_code == 401


# ---------- Queue ----------

@pytest.fixture()
def fake_qb(ops, monkeypatch):
    main = ops[0]
    torrents = [
        {"hash": H1.upper(), "name": "Berserk T01", "category": "manga", "tags": "lire, lire-30002, lire-lang-fr",
         "progress": 0.5, "state": "downloading", "dlspeed": 1000, "eta": 60, "num_seeds": 3, "num_complete": 9,
         "save_path": "/data/manga/Berserk", "size": 100, "added_on": 2, "priority": 1},
        {"hash": H2, "name": "Akira T01", "category": "manga", "tags": "lire, lire-1, lire-scanned",
         "progress": 1, "state": "stalledUP", "save_path": "/data/manga/Akira", "size": 50, "added_on": 1},
        {"hash": "c" * 40, "name": "Linux ISO", "category": "linux", "progress": 0.1, "state": "downloading"},
    ]
    calls = []

    async def fake_torrents(**params):
        return torrents

    def recorder(name):
        async def call(hashes, *args, **kw):
            calls.append((name, hashes, args, kw))
        return call

    monkeypatch.setattr(main.svc.qbit, "torrents", fake_torrents)
    for name in ("delete", "start", "stop", "recheck", "queue_move"):
        monkeypatch.setattr(main.svc.qbit, name, recorder(name))
    with main.db() as con:
        con.execute("INSERT INTO grabs (anilist_id, series, folder, release, info_hash, volumes, created_at, user_id) "
                    "VALUES (30002, 'Berserk', 'Berserk', 'Berserk T01', ?, '1', 1, 1)", (H1,))
    return ops, torrents, calls


def test_queue_lists_lire_torrents(fake_qb):
    (main, *_), _, _ = fake_qb
    client = admin(main)
    items = client.get("/api/admin/queue").json()["items"]
    assert [(i["hash"], i["state"], i["series"], i["volumes"], i["user"]) for i in items] == [
        (H1, "downloading", "Berserk", "1", "admin")]
    every = client.get("/api/admin/queue?all=true").json()["items"]
    assert [i["state"] for i in every] == ["downloading", "done"] and every[0]["eta"] == 60


def test_a_finished_download_started_elsewhere_is_done(fake_qb):
    """Only Lire's own torrents get the "scanned" tag: one added by hand must not stay "importing" at 100 % forever."""
    (main, *_), torrents, _ = fake_qb
    mine, other = "e" * 40, "f" * 40
    for h, tags in ((mine, "lire, lire-30002"), (other, "")):
        torrents.append({"hash": h, "name": "Akira T01", "category": "manga", "tags": tags, "progress": 1,
                         "state": "queuedUP", "save_path": "/data/manga/Akira", "size": 10, "added_on": 4})
    states = {i["hash"]: i["state"] for i in admin(main).get("/api/admin/queue?all=true").json()["items"]}
    assert (states[mine], states[other]) == ("importing", "done")


def test_a_magazine_download_carries_its_ref_for_its_label(fake_qb):
    """Grabs keep an AniList id only: a magazine issue's queue row, removal and blocklist take the ref from its Lire
    tag, so the page reads it 'Hors-série 24' (the ':hs' track), not '#24'."""
    (main, activity, _, _), torrents, _ = fake_qb
    hs = "d" * 40
    torrents.append({"hash": hs, "name": "Byte Notes Hors-Serie N24 2025 FRENCH PDF", "category": "magazines",
                     "tags": "lire, lire-m-m:byte-notes:hs, lire-lang-fr", "progress": 0.2, "state": "downloading",
                     "save_path": "/data/magazines/Byte Notes", "size": 10, "added_on": 3})
    with main.db() as con:
        con.execute("INSERT INTO grabs (anilist_id, series, folder, release, info_hash, volumes, created_at, user_id) "
                    "VALUES (NULL, 'Byte Notes Hors-série', 'Byte Notes', 'Byte Notes HS 24', ?, '24', 1, 1)", (hs,))
    client = admin(main)
    row = next(i for i in client.get("/api/admin/queue").json()["items"] if i["hash"] == hs)
    assert (row["kind"], row["ref"], row["volumes"]) == ("magazine", "m:byte-notes:hs", "24")
    berserk_row = next(i for i in client.get("/api/admin/queue").json()["items"] if i["hash"] == H1)
    assert berserk_row["ref"] == 30002  # a manga keeps its AniList id
    res = client.post(f"/api/admin/queue/{hs}/remove", json={"delete_files": False, "blocklist": True}, headers=CSRF)
    assert res.status_code == 200
    items = client.get("/api/admin/history").json()["items"]
    assert [(i["event"], i["kind"], i["ref"]) for i in items[:2]] == [("removed", "magazine", "m:byte-notes:hs"),
                                                                      ("blocklisted", "magazine", "m:byte-notes:hs")]
    listed = client.get("/api/admin/blocklist").json()["items"]
    assert [(i["kind"], i["ref"], i["volumes"]) for i in listed] == [("magazine", "m:byte-notes:hs", "24")]


def test_queue_actions(fake_qb, monkeypatch):
    (main, activity, _, _), torrents, calls = fake_qb
    client = admin(main)
    assert client.post(f"/api/admin/queue/{H1}/action", json={"action": "resume"}, headers=CSRF).json() == {"ok": True}
    client.post(f"/api/admin/queue/{H1}/action", json={"action": "recheck"}, headers=CSRF)
    client.post(f"/api/admin/queue/{H1}/action", json={"action": "top"}, headers=CSRF)
    assert [(c[0], c[2]) for c in calls] == [("start", ()), ("recheck", ()), ("queue_move", ("top",))]
    assert client.post(f"/api/admin/queue/{H1}/action", json={"action": "explode"}, headers=CSRF).status_code == 422
    assert client.post("/api/admin/queue/not-a-hash/action", json={"action": "resume"}, headers=CSRF).status_code == 400
    assert client.post(f"/api/admin/queue/{'c' * 40}/action", json={"action": "resume"},
                       headers=CSRF).status_code == 404  # not one of Lire's categories

    async def refused(hashes, where):
        raise httpx.HTTPStatusError("409", request=httpx.Request("POST", "http://x"),
                                    response=httpx.Response(409))

    monkeypatch.setattr(main.svc.qbit, "queue_move", refused)
    assert client.post(f"/api/admin/queue/{H1}/action", json={"action": "up"}, headers=CSRF).status_code == 409
    calls.clear()
    res = client.post(f"/api/admin/queue/{H1}/remove", json={"delete_files": False, "blocklist": True}, headers=CSRF)
    assert res.status_code == 200
    assert calls == [("delete", [H1.upper()], (), {"files": False})]  # files kept unless asked
    assert H1 in main.failed_hashes()
    events = [i["event"] for i in client.get("/api/admin/history").json()["items"]]
    assert events[:2] == ["removed", "blocklisted"]
    client.post(f"/api/admin/queue/{H1}/remove", json={"delete_files": True}, headers=CSRF)
    assert calls[-1] == ("delete", [H1.upper()], (), {"files": True})
    member, _ = as_user(main, "ami")
    assert member.post(f"/api/admin/queue/{H1}/remove", json={}, headers=CSRF).status_code == 403


def test_blocklist_page(fake_qb):
    (main, activity, _, _), _, _ = fake_qb
    activity.block(H1, "Berserk T01", 1)
    with main.db() as con:
        con.execute("INSERT INTO failed (info_hash, release, created_at) VALUES (?, 'old', 1)", (H2,))
    client = admin(main)
    items = client.get("/api/admin/blocklist").json()["items"]
    assert [(i["hash"], i["series"], i["volumes"]) for i in items] == [(H1, "Berserk", "1")]  # expired one purged
    assert client.delete(f"/api/admin/blocklist/{H2}", headers=CSRF).status_code == 404
    assert client.delete(f"/api/admin/blocklist/{H1}", headers=CSRF).json() == {"ok": True}
    activity.block(H1, "Berserk T01", 1)
    activity.block(H2, "Akira T01", 1)
    assert client.delete("/api/admin/blocklist", headers=CSRF).json() == {"removed": 2}
    assert not main.failed_hashes()


# ---------- Interactive search ----------

def test_interactive_search_reasons_and_override(ops, monkeypatch):
    main, activity, _, _ = ops
    entry = berserk(main)
    extra = main.analyse(raw("Berserk - Tome 04 [CBZ]", seeders=0), [main.alias_tokens("Berserk")], lang=None)
    junk = main.analyse(raw("Berserk Art Book [CBZ]"), [main.alias_tokens("Berserk")], lang=None)
    for r in (extra, junk):
        entry["releases"].append(r)
        entry["by_key"][main.release_key(r.raw)] = r

    async def no_torrents(**params):
        return []

    async def fake_load(anilist_id, query, refresh):
        return entry

    grabs = []

    async def fake_grab(entry_, keys, uid, lang, override=False):
        grabs.append((keys, uid, override))
        return {"added": keys, "skipped": [], "moved": 0, "errors": [], "folder": "Berserk"}

    monkeypatch.setattr(main.svc.qbit, "torrents", no_torrents)
    monkeypatch.setattr(main, "load_series", fake_load)
    monkeypatch.setattr(main, "grab_entry", fake_grab)
    first = entry["releases"][0]
    activity.block(first.info_hash, first.title)
    client = admin(main)
    data = client.get("/api/releases?kind=manga&ref=30002&lang=fr").json()
    reasons = {r["title"]: r["reasons"] for r in data["releases"]}
    assert reasons["Berserk - Tome 02 [CBZ]"] == []
    assert reasons[first.title] == ["blocklisted"]
    assert reasons["Berserk - Tome 04 [CBZ]"] == ["no_seeders"]
    assert reasons["Berserk Art Book [CBZ]"] == ["spin_off"]
    assert data["releases"][0]["reasons"] == [] and data["can_override"] and not data["approval"]
    assert data["volumes"] == [1, 2, 3, 4]
    assert [r["title"] for r in client.get("/api/releases?ref=30002&volume=4").json()["releases"]] == [extra.title]
    activity.profile_checks.append(lambda r, ctx: ["too_big"] if r.title.endswith("02 [CBZ]") else [])
    try:
        assert {r["title"]: r["reasons"] for r in client.get("/api/releases?ref=30002").json()["releases"]}[
            "Berserk - Tome 02 [CBZ]"] == ["too_big"]
    finally:
        activity.profile_checks.clear()
    key_of = {r.title: k for k, r in entry["by_key"].items()}
    body = {"kind": "manga", "ref": "30002", "keys": [key_of[junk.title]], "lang": "fr"}
    refused = client.post("/api/releases/grab", json=body, headers=CSRF)
    assert refused.status_code == 409 and refused.json()["error"] == "needs_override" and not grabs
    assert client.post("/api/releases/grab", json={**body, "override": True}, headers=CSRF).status_code == 200
    assert grabs == [([key_of[junk.title]], 1, True)]
    # a member waiting on approval: no override, and a normal pick becomes a request
    member, _ = as_user(main, "ami")
    assert member.get("/api/releases?ref=30002").json()["approval"] is True
    assert member.post("/api/releases/grab", json={**body, "override": True}, headers=CSRF).status_code == 403
    req = member.post("/api/releases/grab", json={**body, "keys": [key_of["Berserk - Tome 02 [CBZ]"]]}, headers=CSRF)
    assert req.json()["request"]["status"] == "pending" and len(grabs) == 1


# ---------- Backups ----------

def test_backup_restore_and_retention(ops):
    main, _, conf, system = ops
    client = admin(main)
    name = client.post("/api/admin/system/backups", headers=CSRF).json()["name"]
    path = main.STATE_DIR / "backups" / name
    assert oct(os.stat(path).st_mode & 0o777) == "0o600"
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('later', 'x', 'member', 0)")
    assert client.get(f"/api/admin/system/backups/{name}").content[:16] == b"SQLite format 3\x00"
    res = client.post(f"/api/admin/system/backups/{name}/restore", headers=CSRF).json()
    assert res["saved_as"].endswith("-prerestore.db")
    with main.db() as con:
        assert not con.execute("SELECT 1 FROM users WHERE username = 'later'").fetchone()
    with sqlite3.connect(main.STATE_DIR / "backups" / res["saved_as"]) as con:  # the state before, kept aside
        assert con.execute("SELECT 1 FROM users WHERE username = 'later'").fetchone()
    broken = main.STATE_DIR / "backups" / "lire-20260101-000000.db"
    broken.write_bytes(b"not a database at all")
    assert client.post(f"/api/admin/system/backups/{broken.name}/restore", headers=CSRF).status_code == 400
    assert not client.get("/api/admin/system/backups/..%2Flire.db").content.startswith(b"SQLite")
    assert client.get("/api/admin/system/backups/lire.db").status_code == 404
    broken.unlink()
    conf.put({"general.backup_keep": 2})
    for n in range(3):
        mtime = time.time() - 100 + n
        made = system.make_backup(f"t{'abc'[n]}")
        os.utime(main.STATE_DIR / "backups" / made, (mtime, mtime))
    names = [b["name"] for b in client.get("/api/admin/system/backups").json()["items"]]
    assert len([n for n in names if not n.endswith("prerestore.db")]) <= 2 and res["saved_as"] in names
    member, _ = as_user(main, "ami")
    assert member.get("/api/admin/system/backups").status_code == 403


# ---------- Health, tasks, logs ----------

def test_health_checks(ops, monkeypatch, tmp_path):
    main, _, _, system = ops

    async def fake_services(fresh=False):
        return {"prowlarr": {"state": "ok", "issues": [{"type": "warning", "message": "Indexer A unavailable"}]},
                "qbittorrent": {"state": "down", "error": "ConnectError"}, "kavita": {"state": "key_refused"}}

    class Dead:
        def done(self):
            return True

    monkeypatch.setattr(system, "services", fake_services)
    monkeypatch.setattr(system, "disks", lambda: [{"label": "manga:fr", "path": "/library/manga", "total": 1e12,
                                                   "free": 2e8, "level": "error"}])
    main.LOOPS.clear()
    main.LOOPS["scanner"] = {"task": Dead(), "beat": time.time(), "stale": 900}
    items = admin(main).get("/api/admin/system/health").json()["items"]
    codes = {(i["code"], i["level"]) for i in items}
    assert {("prowlarr_issue", "warning"), ("service_down", "error"), ("key_refused", "error"),
            ("loop_dead", "error"), ("disk_low", "error"), ("library_missing", "error")} <= codes
    main.LOOPS.clear()


@pytest.mark.parametrize("free, total, level", [
    (0.98e9, 1e9, None), (0.2e9, 1e9, None), (0.19e9, 1e9, "warning"), (0.04e9, 1e9, "error"), (0, 1e9, "error"),
    (4e9, 20e9, None), (3.9e9, 20e9, "warning"), (0.9e9, 20e9, "error"),
    (5e9, 100e9, None), (4.9e9, 100e9, "warning"), (0.9e9, 100e9, "error"),
    (600e9, 10e12, None), (400e9, 10e12, "warning"), (0.9e9, 10e12, "error")])
def test_free_space_is_judged_by_the_size_of_the_disk(ops, free, total, level):
    assert ops[3].disk_level(free, total) == level


def test_an_empty_state_volume_of_1_gb_is_not_low(ops, monkeypatch):
    main, _, _, system = ops

    async def no_services(fresh=False):
        return {}

    monkeypatch.setattr(system, "services", no_services)
    client, usage = admin(main), system.shutil._ntuple_diskusage
    for free, level in ((981_000_000, None), (40_000_000, "error")):
        monkeypatch.setattr(system.shutil, "disk_usage", lambda path: usage(1_021_000_000, 1_021_000_000 - free, free))
        disks = client.get("/api/admin/system/status").json()["disks"]
        assert disks and {d["level"] for d in disks} == {level}
        low = [i["level"] for i in client.get("/api/admin/system/health").json()["items"] if i["code"] == "disk_low"]
        assert set(low) == ({level} if level else set())


def test_tasks_run_now_and_logs(ops):
    main, _, _, system = ops
    client = admin(main)

    async def run():
        main.LOOPS["anilist"] = {"beat": time.time(), "stale": 3600, "wake": asyncio.Event(), "running": False,
                                "task": asyncio.get_running_loop().create_future()}
        return main.LOOPS["anilist"]

    state = asyncio.run(run())
    assert client.post("/api/admin/system/tasks/anilist/run", headers=CSRF).json() == {"ok": True}
    assert state["wake"].is_set() and state["forced"]
    assert client.post("/api/admin/system/tasks/nope/run", headers=CSRF).status_code == 404
    names = [t["name"] for t in client.get("/api/admin/system/tasks").json()["items"]]
    assert names == list(main.LOOP_PLAN)
    main.LOOPS.clear()
    main.log.warning("kavita said no to apikey=abcdef123456 today")  # made up, gitleaks:allow
    main.log.info("plain info line")
    events = client.get("/api/admin/system/events").json()["items"]
    assert events[0]["message"] == "kavita said no to apikey=[redacted] today"
    logs = client.get("/api/admin/system/logs?level=WARNING").json()["items"]
    assert all(r["level"] in ("WARNING", "ERROR", "CRITICAL") for r in logs)
    assert "abcdef123456" not in client.get("/api/admin/system/logs.txt").text


def test_status(ops, monkeypatch):
    main, _, _, system = ops

    async def fake_services(fresh=False):
        return {"prowlarr": {"state": "ok"}}

    monkeypatch.setattr(system, "services", fake_services)
    s = admin(main).get("/api/admin/system/status").json()
    assert s["version"] == system.VERSION and s["db_size"] > 0 and s["uptime"] >= 0
    assert any(d["label"] == "state" for d in s["disks"])
