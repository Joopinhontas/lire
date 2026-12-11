import asyncio
import hashlib
import json
import time

import pytest
from fastapi.testclient import TestClient
from test_follow import entry_from, raw
from test_watchdog import app_module  # noqa: F401  (fixture)

CSRF = {"X-Lire": "1"}
TODAY = "2026-06-15"


@pytest.fixture()
def lire(app_module, monkeypatch):  # noqa: F811
    """main with monitor loaded, an empty qBittorrent and a recording grab."""
    main = app_module
    import features
    import monitor
    import profiles
    import releases_calendar as rc
    monkeypatch.delenv("MEMBER_APPROVAL", raising=False)
    grabbed = []

    async def no_torrents(**params):
        return []

    async def fake_grab(entry, keys, user_id, lang="fr"):
        titles = [entry["by_key"][k].title for k in keys]
        grabbed.append({"titles": titles, "user": user_id, "lang": lang})
        return {"added": titles, "skipped": [], "moved": 0, "errors": [], "folder": entry["folder"]}

    monkeypatch.setattr(main.svc.qbit, "torrents", no_torrents)
    monkeypatch.setattr(main, "grab_entry", fake_grab)
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami', 'x', 'member', 0)")
    return main, monitor, profiles, rc, features, grabbed


def add_series(monitor, ref="30002", title="Berserk", monitored=True, kind="manga", lang="fr", status="RELEASING",
               volumes=(), **extra):
    with monitor.db() as con:
        sid = con.execute("INSERT INTO series_monitor (kind, ref, lang, title, query, monitored, status, names, folder, "
                          "user_id, refreshed_at, added_at) VALUES (?,?,?,?,?,?,?,?,?,1,?,0)",
                          (kind, ref, lang, title, title, int(monitored), status, json.dumps([title]), title,
                           time.time())).lastrowid
        for v in volumes:
            con.execute("INSERT INTO series_volumes (series_id, number, monitored, release_date, has_file, file, fmt) "
                        "VALUES (?,?,?,?,?,?,?)", (sid, v["n"], int(v.get("monitored", True)), v.get("date"),
                                                   int(bool(v.get("file"))), v.get("file"), v.get("fmt")))
        for col, value in extra.items():
            con.execute(f"UPDATE series_monitor SET {col} = ? WHERE id = ?", (value, sid))
    return monitor.one_series(sid)


def as_user(main, username):
    with main.db() as con:
        uid, version = con.execute("SELECT id, session_version FROM users WHERE username = ?", (username,)).fetchone()
    client = TestClient(main.app)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(uid, version))
    return client


def states(monitor, sid, downloading=frozenset(), today=TODAY):
    s = monitor.one_series(sid)
    return {v["number"]: monitor.volume_state(v, s["monitored"], downloading, today) for v in monitor.volume_rows(sid)}


# ---------- Volume states ----------

def test_volume_states_and_release_day(lire):
    _, monitor, *_ = lire
    s = add_series(monitor, volumes=[{"n": 1, "file": "/manga/Berserk/T01.cbz", "fmt": "cbz"}, {"n": 2},
                                     {"n": 3, "monitored": False}, {"n": 4, "date": "2026-07-01"}, {"n": 5}])
    assert states(monitor, s["id"], {5}) == {1: "downloaded", 2: "missing", 3: "unmonitored", 4: "unreleased",
                                             5: "downloading"}
    assert states(monitor, s["id"], today="2026-07-01")[4] == "missing"  # out today: wanted from today
    unwatched = add_series(monitor, ref="1", title="Other", monitored=False, volumes=[{"n": 1}])
    assert states(monitor, unwatched["id"]) == {1: "unmonitored"}
    gaps = monitor.wanted_gaps(s["id"], today=TODAY)
    assert gaps["missing"] == [2, 5] and gaps["unreleased"] == [4]


def test_parse_label_round_trip(lire):
    main, monitor, *_ = lire
    assert monitor.parse_label(main.fmt_volumes({1, 2, 3, 5, 9, 10})) == {1, 2, 3, 5, 9, 10}
    assert monitor.parse_label("") == set() and monitor.parse_label("x, 4") == {4}


def test_downloading_comes_from_live_lire_torrents(lire, monkeypatch):
    main, monitor, *_ = lire
    with main.db() as con:
        con.execute("INSERT INTO grabs (anilist_id, folder, release, info_hash, volumes) VALUES (30002, 'Berserk', 'x', "
                    "'aa', '3-4')")
        con.execute("INSERT INTO grabs (anilist_id, folder, release, info_hash, volumes) VALUES (30002, 'Berserk', 'y', "
                    "'bb', '7')")
    torrents = [{"hash": "AA", "tags": "lire, lire-30002, lire-lang-fr", "category": "manga", "progress": 0.3},
                {"hash": "BB", "tags": "lire, lire-30002, lire-lang-fr, lire-stalled", "category": "manga", "progress": 0.1}]
    assert asyncio.run(monitor.downloading_map(torrents)) == {("lire-30002", "fr"): {3, 4}}


# ---------- Migration from follows ----------

def test_follows_become_monitored_series_once(lire):
    main, monitor, *_ = lire
    with main.db() as con:
        con.execute("INSERT INTO follows (kind, ref, query, lang, variant, title, baseline, user_id, created_at) "
                    "VALUES ('manga', '30002', 'berserk', 'fr', 'Perfect', 'Berserk', 3, 1, 5)")
    assert monitor.adopt_follows() == 1
    assert monitor.adopt_follows() == 0
    s = monitor.series_rows()[0]
    assert s["monitored"] and s["variant"] == "Perfect" and s["user_id"] == 1 and s["query"] == "berserk"
    vols = monitor.volume_rows(s["id"])
    assert [(v["number"], v["monitored"]) for v in vols] == [(1, 0), (2, 0), (3, 0)]  # old gaps were never grabbed
    monitor.follow_changed("manga", "30002", "fr", False)
    assert not monitor.one_series(s["id"])["monitored"]
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM follows").fetchone()[0] == 1  # nothing lost


def test_follow_endpoints_drive_monitoring(lire, monkeypatch):
    main, monitor, *_ = lire
    entry = entry_from(main, ["Berserk - Tome 01 [CBZ]"])
    entry.update(queries={"berserk"}, at=time.time())
    main.cache[30002] = entry

    async def fake_ownership(e, lang="fr"):
        return {1}, set(), {}, {}

    monkeypatch.setattr(main, "ownership", fake_ownership)
    admin = as_user(main, "admin")
    res = admin.post("/api/follows", json={"kind": "manga", "ref": "30002", "query": "berserk", "lang": "fr"},
                     headers=CSRF)
    assert res.status_code == 200
    s = monitor.series_rows()[0]
    assert s["monitored"] and s["ref"] == "30002"
    assert admin.delete(f"/api/follows/{res.json()['follow']['id']}", headers=CSRF).status_code == 200
    assert not monitor.one_series(s["id"])["monitored"]


# ---------- Profiles ----------

def release(main, title, seeders=10, size=200 * 2**20):
    return main.analyse(raw(title, seeders, size), [main.alias_tokens("Berserk")], lang=None)


def test_profile_rules(lire):
    main, _, profiles, *_ = lire
    prof = dict(profiles.DEFAULT_PROFILE, formats=["cbz", "cbr"], cutoff="cbz", min_seeders=2, max_mb=500, min_mb=10)
    assert profiles.rejection(release(main, "Berserk - Tome 01 [CBZ]"), prof, []) is None
    assert profiles.rejection(release(main, "Berserk - Tome 01 [PDF]"), prof, []) == "format"
    assert profiles.rejection(release(main, "Berserk - Tome 01 [CBZ]", seeders=1), prof, []) == "seeders"
    assert profiles.rejection(release(main, "Berserk - Tome 01 [CBZ]", size=900 * 2**20), prof, []) == "too_big"
    assert profiles.rejection(release(main, "Berserk - Tomes 01 à 10 [CBZ]", size=900 * 2**20), prof, []) is None
    assert profiles.rejection(release(main, "Berserk - Tome 01 [CBZ]", size=2**20), prof, []) == "too_small"
    rp = {"required": ["cbz"], "ignored": ["fan"], "preferred": [["officiel", 30]]}
    assert profiles.rejection(release(main, "Berserk - T43 [Fan] [CBZ]"), prof, [rp]) == "ignored"
    assert profiles.rejection(release(main, "Berserk - Tome 01 [CBR]"), prof, [rp]) == "required"
    assert profiles.rejection(release(main, "Berserk T01 Fan [CBZ]"), dict(prof, source="digital_only"), []) == "source"
    official = release(main, "Berserk - Tome 01 [CBZ] [Officiel]")
    plain = release(main, "Berserk - Tome 01 [CBZ]")
    assert profiles.weight(official, prof, [rp]) > profiles.weight(plain, prof, [rp])
    assert profiles.weight(plain, prof, []) > profiles.weight(release(main, "Berserk - Tome 01 [CBR]"), prof, [])
    assert profiles.meets_cutoff("cbz", prof) and not profiles.meets_cutoff("cbr", prof)
    assert profiles.meets_cutoff(None, prof)  # unknown files are left alone
    assert profiles.better(plain, "cbr", prof) and not profiles.better(plain, "cbz", prof)
    assert profiles.file_format("/manga/Berserk/Berserk T01.CBZ") == "cbz" and profiles.file_format("x.jpg") is None


def test_profiles_api(lire):
    main, monitor, profiles, *_ = lire
    admin, member = as_user(main, "admin"), as_user(main, "ami")
    body = {"name": "CBZ only", "formats": ["cbz"], "cutoff": "cbz", "upgrades": True, "source": "digital",
            "min_seeders": 3, "min_mb": 0, "max_mb": 400}
    assert member.post("/api/admin/profiles", json=body, headers=CSRF).status_code == 403
    pid = admin.post("/api/admin/profiles", json=body, headers=CSRF).json()["profile"]["id"]
    assert admin.post("/api/admin/profiles", json=body, headers=CSRF).status_code == 409
    assert admin.post("/api/admin/profiles", json={**body, "name": "x", "cutoff": "pdf"}, headers=CSRF).status_code == 400
    assert profiles.profile(pid)["upgrades"] and profiles.profile(pid)["max_mb"] == 400
    assert profiles.profile(999)["name"] == "Standard"  # a missing profile falls back to the first one
    rp = admin.post("/api/admin/release-profiles", json={"name": "No fan", "ignored": ["fan", " "],
                                                         "preferred": [["officiel", 20]]}, headers=CSRF).json()
    assert rp["release_profile"]["ignored"] == ["fan"]
    listing = member.get("/api/profiles").json()
    assert [p["name"] for p in listing["profiles"]] == ["Standard", "CBZ only"] and len(listing["release_profiles"]) == 1
    s = add_series(monitor, profile_id=pid)
    assert admin.delete(f"/api/admin/profiles/{pid}", headers=CSRF).status_code == 200
    assert monitor.one_series(s["id"])["profile_id"] is None
    only = listing["profiles"][0]["id"]
    assert admin.delete(f"/api/admin/profiles/{only}", headers=CSRF).status_code == 409


# ---------- Search ----------

def berserk(main, titles, volumes=None):
    entry = entry_from(main, titles, volumes)
    for r in entry["releases"]:  # test_follow.raw derives hashes from the first 20 characters only
        r.info_hash = hashlib.sha1(r.title.encode()).hexdigest()
    entry.update(queries={"berserk"}, at=time.time(), by_key={main.release_key({"infoHash": r.info_hash}): r
                                                             for r in entry["releases"]})
    return entry


def test_search_grabs_missing_volumes_and_learns_new_ones(lire, monkeypatch):
    main, monitor, _, rc, _, grabbed = lire
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    s = add_series(monitor, volumes=[{"n": 1, "file": "/manga/Berserk/T01.cbz", "fmt": "cbz"}, {"n": 2}])
    entry = berserk(main, ["Berserk - Tome 01 [CBZ]", "Berserk - Tome 02 [CBZ]", "Berserk - Tome 03 [CBZ]"])
    result = asyncio.run(monitor.search_series(s, entry=entry))
    assert result["grabbed"] == [2, 3] and grabbed[0]["user"] == 1
    assert sorted(grabbed[0]["titles"]) == ["Berserk - Tome 02 [CBZ]", "Berserk - Tome 03 [CBZ]"]
    vols = {v["number"]: v for v in monitor.volume_rows(s["id"])}
    assert set(vols) == {1, 2, 3} and vols[3]["monitored"] and vols[2]["grabbed_at"]
    assert monitor.one_series(s["id"])["searched_at"] > 0


def test_search_respects_profile_edition_and_blocklist(lire, monkeypatch):
    main, monitor, _, rc, _, grabbed = lire
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    s = add_series(monitor, variant="Perfect", volumes=[{"n": 1}, {"n": 2}])
    entry = berserk(main, ["Berserk - Tome 01 [CBZ]", "Berserk Perfect Edition - Tome 01 [PDF]",
                           "Berserk Perfect Edition - Tome 02 [CBZ]", "Berserk Perfect Edition - Tome 02 [CBR]"])
    dead = next(r for r in entry["releases"] if r.title.endswith("02 [CBZ]"))
    with main.db() as con:
        con.execute("INSERT INTO failed (info_hash, release, created_at) VALUES (?,?,?)", (dead.info_hash, dead.title,
                                                                                         time.time()))
    asyncio.run(monitor.search_series(s, entry=entry))
    # never the standard edition in a Perfect series, never the blocklisted release: the next best one instead
    assert sorted(grabbed[0]["titles"]) == ["Berserk Perfect Edition - Tome 01 [PDF]",
                                            "Berserk Perfect Edition - Tome 02 [CBR]"]


def test_big_pack_for_one_volume_waits_for_a_human(lire, monkeypatch):
    main, monitor, _, rc, _, grabbed = lire
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    owned = [{"n": n, "file": f"/manga/Berserk/T{n:02}.cbz", "fmt": "cbz"} for n in range(1, 10)]
    s = add_series(monitor, volumes=[*owned, {"n": 10}])
    entry = berserk(main, ["Berserk - Tomes 01 à 10 [CBZ]"])
    result = asyncio.run(monitor.search_series(s, entry=entry))
    assert not grabbed and result["review"][0]["volumes"] == [10]
    asyncio.run(monitor.search_series(s, numbers={10}, entry=entry))  # asked for by hand: the pack is fine
    assert grabbed[0]["titles"] == ["Berserk - Tomes 01 à 10 [CBZ]"]


def test_member_search_becomes_a_request(lire, monkeypatch):
    main, monitor, _, rc, features, grabbed = lire
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    s = add_series(monitor, volumes=[{"n": 1}])
    entry = berserk(main, ["Berserk - Tome 01 [CBZ]"])
    member = main.get_user_by_id(2)
    result = asyncio.run(monitor.search_series(s, user=member, entry=entry))
    assert not grabbed and result["requested"]
    assert features.request_rows()[0]["volumes"] == [1]


def test_upgrade_grab_then_old_file_set_aside_after_import(lire, monkeypatch, tmp_path):
    main, monitor, profiles, rc, _, grabbed = lire
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    with monitor.db() as con:
        pid = con.execute("INSERT INTO quality_profiles (name, formats, cutoff, upgrades) VALUES "
                          "('Best', '[\"cbz\", \"cbr\", \"pdf\"]', 'cbz', 1)").lastrowid
    s = add_series(monitor, profile_id=pid, kavita_id=7,
                   volumes=[{"n": 1, "file": "/manga/Berserk/Berserk T01.pdf", "fmt": "pdf"}])
    entry = berserk(main, ["Berserk - Tome 01 [CBR]", "Berserk - Tome 01 [CBZ]"])
    result = asyncio.run(monitor.search_series(s, entry=entry))
    assert result["upgraded"] == [1] and grabbed[0]["titles"] == ["Berserk - Tome 01 [CBZ]"]
    again = asyncio.run(monitor.search_series(monitor.one_series(s["id"]), entry=entry))
    assert again["upgraded"] == [] and len(grabbed) == 1  # one upgrade at a time
    new_hash = next(r for r in entry["releases"] if r.title.endswith("[CBZ]")).info_hash

    local = tmp_path / "library"
    (local / "Berserk").mkdir(parents=True)
    old = local / "Berserk" / "Berserk T01.pdf"
    old.write_bytes(b"old")
    monkeypatch.setattr(main, "LIBRARY_DIR", local)
    monkeypatch.setitem(main.KINDS["manga"], "local", local)
    listing = {"files": [{"filePath": "/manga/Berserk/Berserk T01.pdf"}]}

    async def kavita_volumes(sid, api_key=None):
        return [{"minNumber": 1, "maxNumber": 1, "chapters": [listing]}]

    async def refresh(s):
        return {}

    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(main.svc.kavita, "volumes", kavita_volumes)
    monkeypatch.setattr(main.svc.kavita, "scan_folder", nothing)
    monkeypatch.setattr(monitor, "refresh_series", refresh)
    torrents = [{"hash": new_hash.upper(), "progress": 0.5}]
    assert asyncio.run(monitor.finish_upgrades(torrents)) == 0  # still downloading
    torrents[0]["progress"] = 1
    assert asyncio.run(monitor.finish_upgrades(torrents)) == 0  # done, but Kavita has not imported it yet
    assert old.exists()
    listing["files"].append({"filePath": "/manga/Berserk/Berserk T01.cbz"})
    assert asyncio.run(monitor.finish_upgrades(torrents)) == 0  # listed, but the new file is not on disk: keep the old
    assert old.exists()
    (local / "Berserk" / "Berserk T01.cbz").write_bytes(b"new")
    assert asyncio.run(monitor.finish_upgrades(torrents)) == 1
    assert not old.exists() and (local / "Berserk" / "Berserk T01.pdf.replaced").read_bytes() == b"old"
    with monitor.db() as con:
        assert con.execute("SELECT status FROM upgrades").fetchone()[0] == "done"


def test_replace_hooks_win_over_the_default(lire, tmp_path):
    _, monitor, *_ = lire
    old, new = tmp_path / "a.pdf", tmp_path / "a.cbz"
    old.write_bytes(b"1")
    seen = []
    monitor.REPLACE_HOOKS.append(lambda o, n: seen.append((o, n)) or True)
    try:
        assert monitor.replace_file(old, new) and seen == [(old, new)] and old.exists()
    finally:
        monitor.REPLACE_HOOKS.clear()
    assert not monitor.replace_file(old, new) and old.exists()  # default: the new file is missing, nothing moves


# ---------- Scheduling ----------

def test_due_for_search_schedule(lire, monkeypatch):
    main, monitor, *_ = lire
    now = time.time()
    a = add_series(monitor, ref="1", title="A", volumes=[{"n": 1}], searched_at=now - 3600)
    b = add_series(monitor, ref="2", title="B", volumes=[{"n": 1}], searched_at=now - 2 * 86400)
    add_series(monitor, ref="3", title="C", status="FINISHED", volumes=[{"n": 1, "file": "x.cbz", "fmt": "cbz"}])
    d = add_series(monitor, ref="4", title="D", volumes=[], searched_at=0)  # continuing: its next volume may be out
    add_series(monitor, ref="5", title="E", monitored=False, volumes=[{"n": 1}])
    add_series(monitor, ref="k12", title="F", volumes=[{"n": 1}])  # never matched to an entry: not searchable
    assert [s["id"] for s in monitor.due_for_search()] == [d["id"], b["id"]]
    assert len(monitor.due_for_search(limit=1)) == 1
    with main.db() as con:  # the watchdog set aside a grab of A: A is due again at once
        con.execute("INSERT INTO grabs (anilist_id, folder, release, info_hash, volumes, created_at) VALUES "
                    "(1, 'A', 'A T01', 'cc', '1', ?)", (now,))
        con.execute("INSERT INTO failed (info_hash, release, created_at) VALUES ('cc', 'A T01', ?)", (now,))
    assert a["id"] in [s["id"] for s in monitor.due_for_search()]


def test_search_pass_is_staggered_and_survives_errors(lire, monkeypatch):
    _, monitor, *_ = lire
    add_series(monitor, ref="1", title="A", volumes=[{"n": 1}])
    add_series(monitor, ref="2", title="B", volumes=[{"n": 1}])
    add_series(monitor, ref="3", title="C", volumes=[{"n": 1}])
    order, naps = [], []

    async def fake_search(s, numbers=None, user=None, entry=None):
        order.append(s["title"])
        if s["title"] == "A":
            raise RuntimeError("indexer refused")

    real_sleep = asyncio.sleep

    async def nap(seconds):
        naps.append(seconds)
        await real_sleep(0)

    monkeypatch.setattr(monitor, "search_series", fake_search)
    monkeypatch.setattr(monitor.asyncio, "sleep", nap)
    asyncio.run(monitor.search_pass(limit=2))
    assert order == ["A", "B"] and naps == [monitor.SEARCH_GAP]
    failed = [s for s in monitor.series_rows() if s["title"] == "A"][0]
    assert failed["last_result"]["error"] == "RuntimeError" and failed["searched_at"] > 0


# ---------- RSS ----------

def test_rss_grabs_new_and_missing_volumes(lire, monkeypatch):
    main, monitor, _, rc, _, grabbed = lire
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    owned = [{"n": n, "file": f"T{n}.cbz", "fmt": "cbz"} for n in (1, 3)]
    add_series(monitor, volumes=[*owned, {"n": 2}])
    feed = [raw("Berserk - Tome 02 [CBZ]"), raw("Berserk - Tome 04 [CBZ]"), raw("Berserk - Tome 01 [CBZ]"),
            raw("Vagabond - Tome 02 [CBZ]"), raw("Berserk - Tomes 01 à 03 [CBZ]")]

    async def latest(term):
        assert term == ""
        return feed

    monkeypatch.setattr(main.svc, "prowlarr_search", latest)
    asyncio.run(monitor.rss_pass())
    assert sorted(grabbed[0]["titles"]) == ["Berserk - Tome 02 [CBZ]", "Berserk - Tome 04 [CBZ]"]
    assert grabbed[0]["user"] == 1
    asyncio.run(monitor.rss_pass())  # the same uploads are not looked at twice
    assert len(grabbed) == 1


# ---------- Refresh and library import ----------

def test_refresh_reads_files_dates_and_totals(lire, monkeypatch):
    main, monitor, _, rc, *_ = lire
    s = add_series(monitor, status="FINISHED", volumes=[{"n": 1}, {"n": 2}])
    card = {"id": 30002, "title": "Berserk", "romaji": "Berserk", "english": "Berserk", "synonyms": [],
            "status": "RELEASING", "volumes": None, "cover": "https://s4.anilist.co/x.jpg"}

    async def series_card(aid):
        return card

    async def french_titles(c):
        return [], None

    async def library(name):
        return 3

    async def owned(names, lib):
        return {1}, {44: "Berserk"}

    async def volumes(sid, api_key=None):
        assert sid == 44
        return [{"minNumber": 1, "maxNumber": 1, "chapters": [{"files": [{"filePath": "/manga/Berserk/T01.cbr"},
                                                                          {"filePath": "/manga/Berserk/T01.cbz"}]}]},
                {"minNumber": 0, "maxNumber": 0, "chapters": [{"files": [{"filePath": "/manga/Berserk/extra.cbz"}]}]}]

    async def dates(title, aliases, lang, variant):
        return {5: "2026-09-01"}

    for name, fn in (("series_card", series_card), ("french_titles", french_titles)):
        monkeypatch.setattr(main.svc, name, fn)
    for name, fn in (("library", library), ("owned_volumes", owned), ("volumes", volumes)):
        monkeypatch.setattr(main.svc.kavita, name, fn)
    monkeypatch.setattr(rc, "google_books", dates)
    asyncio.run(monitor.refresh_series(s))
    s = monitor.one_series(s["id"])
    vols = {v["number"]: v for v in monitor.volume_rows(s["id"])}
    assert s["kavita_id"] == 44 and s["status"] == "RELEASING" and s["names"]
    assert set(vols) == {1, 2, 3, 4, 5} and vols[5]["release_date"] == "2026-09-01"
    assert vols[1]["has_file"] and vols[1]["fmt"] == "cbz" and vols[1]["file"].endswith("T01.cbz")
    assert monitor.volume_state(vols[5], True, set(), TODAY) == "unreleased"

    card.update(status="FINISHED", volumes=None)

    async def mu(title):
        return 8, True

    monkeypatch.setattr(rc, "mangaupdates_total", mu)
    asyncio.run(monitor.refresh_series(monitor.one_series(s["id"])))
    assert max(v["number"] for v in monitor.volume_rows(s["id"])) == 8 and monitor.one_series(s["id"])["total"] == 8

    with monitor.db() as con:  # a homonym with fewer volumes than owned is not this series
        con.execute("UPDATE series_monitor SET total = NULL WHERE id = ?", (s["id"],))

    async def mu_short(title):
        return 1, True

    async def volumes_many(sid, api_key=None):
        return [{"minNumber": 3, "maxNumber": 3, "chapters": [{"files": [{"filePath": "/manga/Berserk/T03.cbz"}]}]}]

    monkeypatch.setattr(rc, "mangaupdates_total", mu_short)
    monkeypatch.setattr(main.svc.kavita, "volumes", volumes_many)
    asyncio.run(monitor.refresh_series(monitor.one_series(s["id"])))
    assert monitor.one_series(s["id"])["total"] is None


def test_library_import_links_and_adds_unmonitored(lire, monkeypatch):
    main, monitor, *_ = lire
    followed = add_series(monitor, monitored=True, volumes=[])

    async def library(name):
        return {"Mangas": 1, "Comics & BD": 2}.get(name, 0)

    async def recent(limit=24, library_id=None, api_key=None):
        return {1: [{"id": 10, "name": "Berserk", "folderPath": "/manga/Berserk"},
                    {"id": 11, "name": "Vagabond", "folderPath": "/manga/Vagabond"},
                    {"id": 12, "name": "Mystery", "folderPath": "/manga/Mystery"}],
                2: [{"id": 20, "name": "Blacksad", "folderPath": "/comics/Blacksad"}]}[library_id]

    async def anilist_id_for(k):
        return {"Vagabond": 656}.get(k["name"])

    monkeypatch.setattr(main.svc.kavita, "library", library)
    monkeypatch.setattr(main.svc.kavita, "recent_series", recent)
    monkeypatch.setattr(main, "anilist_id_for", anilist_id_for)
    assert asyncio.run(monitor.import_library()) == 0
    rows = {s["title"]: s for s in monitor.series_rows()}
    assert rows["Berserk"]["id"] == followed["id"] and rows["Berserk"]["kavita_id"] == 10 and rows["Berserk"]["monitored"]
    assert rows["Vagabond"]["ref"] == "656" and not rows["Vagabond"]["monitored"]
    assert rows["Mystery"]["ref"] == "k12" and not monitor.searchable(rows["Mystery"])
    assert rows["Blacksad"]["kind"] == "comics" and rows["Blacksad"]["ref"] == "blacksad"
    assert rows["Blacksad"]["cover"].startswith("/api/cover/20")
    assert asyncio.run(monitor.import_library()) == 0 and len(monitor.series_rows()) == 4  # idempotent


def test_import_resolves_a_few_manga_per_pass(lire, monkeypatch):
    main, monitor, *_ = lire

    async def library(name):
        return 1 if name == "Mangas" else 0

    async def recent(limit=24, library_id=None, api_key=None):
        return [{"id": i, "name": f"S{i}", "folderPath": f"/manga/S{i}"} for i in range(5)]

    async def anilist_id_for(k):
        return 100 + k["id"]

    monkeypatch.setattr(main.svc.kavita, "library", library)
    monkeypatch.setattr(main.svc.kavita, "recent_series", recent)
    monkeypatch.setattr(main, "anilist_id_for", anilist_id_for)
    assert asyncio.run(monitor.import_library(resolve_max=2)) == 3
    assert asyncio.run(monitor.import_library(resolve_max=2)) == 1
    assert asyncio.run(monitor.import_library(resolve_max=2)) == 0 and len(monitor.series_rows()) == 5


# ---------- API ----------

def test_series_index_detail_edit_and_bulk(lire, monkeypatch):
    main, monitor, _, rc, *_ = lire
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    a = add_series(monitor, volumes=[{"n": 1, "file": "T1.cbz", "fmt": "cbz"}, {"n": 2}, {"n": 3, "date": "2026-08-01"}])
    b = add_series(monitor, ref="2", title="Vagabond", monitored=False, status="FINISHED", volumes=[{"n": 1}])
    admin, member = as_user(main, "admin"), as_user(main, "ami")
    index = {s["title"]: s for s in member.get("/api/servarr/series").json()["series"]}
    assert index["Berserk"]["counts"]["missing"] == 1 and index["Berserk"]["counts"]["downloaded"] == 1
    assert index["Berserk"]["next"] == {"number": 3, "date": "2026-08-01"} and index["Vagabond"]["ended"]
    detail = member.get(f"/api/servarr/series/{a['id']}").json()
    assert [v["state"] for v in detail["volumes"]] == ["downloaded", "missing", "unreleased"] and not detail["can_edit"]
    assert member.post(f"/api/servarr/series/{a['id']}", json={"monitored": False}, headers=CSRF).status_code == 403
    res = admin.post(f"/api/servarr/series/{a['id']}/volumes", json={"numbers": [2], "monitored": False}, headers=CSRF)
    assert res.json()["volumes"][1]["state"] == "unmonitored"
    assert member.post("/api/admin/servarr/bulk", json={"ids": [b["id"]], "monitored": True},
                       headers=CSRF).status_code == 403
    assert admin.post("/api/admin/servarr/bulk", json={"ids": [a["id"], b["id"]], "monitored": True},
                      headers=CSRF).status_code == 200
    assert monitor.one_series(b["id"])["monitored"]
    assert admin.post("/api/admin/servarr/bulk", json={"ids": [b["id"]], "profile_id": 99},
                      headers=CSRF).status_code == 400
    assert member.get("/api/servarr/series/999").status_code == 404


def test_wanted_lists(lire, monkeypatch):
    main, monitor, profiles, rc, *_ = lire
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    with monitor.db() as con:
        pid = con.execute("INSERT INTO quality_profiles (name, formats, cutoff, upgrades) VALUES "
                          "('Best', '[\"cbz\", \"pdf\"]', 'cbz', 1)").lastrowid
    add_series(monitor, profile_id=pid, volumes=[{"n": 1, "file": "T1.pdf", "fmt": "pdf"}, {"n": 2},
                                                 {"n": 3, "date": "2027-01-01"}])
    add_series(monitor, ref="2", title="Off", monitored=False, volumes=[{"n": 1}])
    client = as_user(main, "ami")
    missing = client.get("/api/servarr/wanted").json()
    assert [(i["title"], i["number"]) for i in missing["items"]] == [("Berserk", 2)]
    cutoff = client.get("/api/servarr/wanted?kind=cutoff").json()
    assert [(i["number"], i["format"], i["cutoff"]) for i in cutoff["items"]] == [(1, "pdf", "cbz")]


def test_manual_search_endpoint(lire, monkeypatch):
    main, monitor, _, rc, _, grabbed = lire
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    s = add_series(monitor, monitored=False, volumes=[{"n": 1}, {"n": 2}])
    entry = berserk(main, ["Berserk - Tome 01 [CBZ]", "Berserk - Tome 02 [CBZ]"])

    async def fake_load(aid, query, refresh):
        assert refresh
        return entry

    monkeypatch.setattr(main, "load_series", fake_load)
    admin = as_user(main, "admin")
    res = admin.post(f"/api/servarr/series/{s['id']}/search", json={"numbers": [2]}, headers=CSRF)
    assert res.status_code == 200 and res.json()["result"]["grabbed"] == [2]
    assert grabbed[0]["titles"] == ["Berserk - Tome 02 [CBZ]"]
    k = add_series(monitor, ref="k5", title="Lost", volumes=[{"n": 1}])
    assert admin.post(f"/api/servarr/series/{k['id']}/search", json={}, headers=CSRF).status_code == 409


# ---------- Calendar ----------

def test_calendar_and_ical_feed(lire, monkeypatch):
    main, monitor, _, rc, *_ = lire
    add_series(monitor, title="Berserk; Deluxe", volumes=[{"n": 42, "date": "2026-07-03"}, {"n": 43, "date": "2027-02-01"},
                                                          {"n": 41, "date": "2026-07-04", "monitored": False}])
    add_series(monitor, ref="2", title="Off", monitored=False, volumes=[{"n": 1, "date": "2026-07-05"}])
    client = as_user(main, "ami")
    cal = client.get("/api/calendar?start=2026-07-01&end=2026-07-31").json()
    assert [(e["title"], e["number"]) for e in cal["events"]] == [("Berserk; Deluxe", 42)]
    everything = client.get("/api/calendar?start=2026-07-01&end=2026-07-31&unmonitored=true").json()
    assert len(everything["events"]) == 3
    assert client.get("/api/calendar?start=2020-01-01&end=2026-07-31").status_code == 400

    anonymous = TestClient(main.app)
    assert anonymous.get("/api/calendar").status_code == 401
    assert anonymous.get("/api/calendar.ics?token=nope").status_code == 404
    assert client.get("/api/me/ical").json() == {"active": False, "created_at": None}
    url = client.post("/api/me/ical", headers=CSRF).json()["url"]
    token = url.split("token=")[1]
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    feed = anonymous.get(f"/api/calendar.ics?token={token}")
    assert feed.status_code == 200 and feed.headers["content-type"].startswith("text/calendar")
    assert "SUMMARY:Berserk\\; Deluxe T42" in feed.text and "DTSTART;VALUE=DATE:20260703" in feed.text
    assert feed.text.startswith("BEGIN:VCALENDAR\r\n") and feed.text.endswith("END:VCALENDAR\r\n")
    renewed = client.post("/api/me/ical", headers=CSRF).json()["url"].split("token=")[1]
    assert anonymous.get(f"/api/calendar.ics?token={token}").status_code == 404  # the old link died
    assert client.delete("/api/me/ical", headers=CSRF).status_code == 200
    assert anonymous.get(f"/api/calendar.ics?token={renewed}").status_code == 404


def test_ics_folding_keeps_characters_whole(lire):
    _, _, _, rc, *_ = lire
    line = "SUMMARY:" + "é" * 80
    folded = rc.ics_fold(line)
    assert all(len(part.encode()) <= 75 for part in folded.split("\r\n"))
    assert folded.replace("\r\n ", "") == line


def test_google_books_dates_from_items(lire):
    main, _, _, rc, *_ = lire
    items = [{"volumeInfo": {"title": "Berserk", "subtitle": "Tome 42", "publishedDate": "2026-07-03"}},
             {"volumeInfo": {"title": "Berserk - Tome 43", "publishedDate": "2027"}},
             {"volumeInfo": {"title": "Berserk Perfect Edition - Tome 3", "publishedDate": "2026-01-01"}},
             {"volumeInfo": {"title": "Berserk of Gluttony - Tome 5", "publishedDate": "2026-01-01"}},
             {"volumeInfo": {"title": "Berserk T41", "publishedDate": "2025-12-01"}}]
    aliases = [main.alias_tokens("Berserk")]
    assert rc.dates_from_items(items, aliases) == {42: "2026-07-03", 41: "2025-12-01"}
    assert rc.dates_from_items(items, aliases, "Perfect") == {3: "2026-01-01"}


def test_release_date_lookup_failure_is_cached_quietly(lire, monkeypatch):
    main, _, _, rc, *_ = lire
    calls = []

    class Down:
        status_code = 429

        def raise_for_status(self):
            import httpx
            raise httpx.HTTPStatusError("quota", request=None, response=None)

    async def get(url, params=None, timeout=None):
        calls.append(params)
        return Down()

    monkeypatch.setattr(main.svc.http, "get", get)
    assert asyncio.run(rc.google_books("Berserk", [["berserk"]])) == {}
    assert asyncio.run(rc.google_books("Berserk", [["berserk"]])) == {}
    assert len(calls) == 1 and "key" not in calls[0]


def test_healthz_watches_the_monitor_loops(lire):
    main, *_ = lire
    assert {"monitor_refresh", "monitor_search", "monitor_rss"} <= set(main.LOOP_PLAN)
    assert "follow" not in main.LOOP_PLAN



def test_servarr_strings_have_french_and_english():
    import re
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "app" / "static" / "servarr.js").read_text(encoding="utf-8")
    fr, en = source.split("\n  en: {", 1)
    en = en.split("\n};", 1)[0]
    key = re.compile(r'^\s+"(srv\.[\w.]+)":', re.M)
    assert set(key.findall(fr)) == set(key.findall(en)) and len(key.findall(en)) > 100
    code = source.split("export const KEYS", 1)[1]
    assert set(re.findall(r'"(srv\.[\w.]+)"', code)) <= set(key.findall(en))  # every literal key exists
