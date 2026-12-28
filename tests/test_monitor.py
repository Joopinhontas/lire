import asyncio
import hashlib
import json
import time

import pytest
from fastapi.testclient import TestClient
from test_follow import entry_from, raw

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
    assert [p["name"] for p in listing["profiles"]] == ["Standard", "Ebook", "Magazine", "CBZ only"]
    assert len(listing["release_profiles"]) == 1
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

    import importer
    local = tmp_path / "library"
    (local / "Berserk").mkdir(parents=True)
    old = local / "Berserk" / "Berserk T01.pdf"
    old.write_bytes(b"old")
    monkeypatch.setitem(main.KINDS["manga"], "local", local)
    calls = []

    async def nothing(*a, **k):
        return None

    async def no_files(h):
        return []

    async def scan_folder(folder):
        calls.append(sorted(p.name for p in (local / "Berserk").iterdir()))

    monkeypatch.setattr(main.svc.qbit, "files", no_files)
    monkeypatch.setattr(main.svc.qbit, "add_tags", nothing)
    monkeypatch.setattr(main.svc.kavita, "library", nothing)
    monkeypatch.setattr(main.svc.kavita, "scan_folder", scan_folder)
    torrent = {"hash": new_hash.upper(), "name": "Berserk - Tome 01 [CBZ]", "progress": 1, "category": "manga",
               "tags": "lire,lire-30002,lire-lang-fr", "save_path": "/data/manga/Berserk",
               "content_path": "/data/manga/Berserk/Berserk T01.cbz"}
    (local / "Berserk" / "Berserk T01.cbz").write_bytes(b"new")
    asyncio.run(importer.import_folder("manga", "fr", "Berserk", [torrent]))
    assert calls == [["Berserk T01.cbz", "Berserk T01.pdf.replaced"]]  # set aside before Kavita looks, never deleted
    assert (local / "Berserk" / "Berserk T01.pdf.replaced").read_bytes() == b"old"
    with monitor.db() as con:
        assert con.execute("SELECT status FROM upgrades").fetchone()[0] == "done"
        events = [r[0] for r in con.execute("SELECT event FROM history ORDER BY id")]
        told = con.execute("SELECT kind, title, body, link FROM notifications ORDER BY id").fetchall()
    assert events == ["imported", "upgraded"]
    assert told[-1] == ("upgraded", "Berserk", "1", f"#/series/{s['id']}")
    assert monitor.one_series(s["id"])["refreshed_at"] < time.time() - 3600  # refreshed soon, once Kavita indexed it


def test_upgrade_keeps_the_old_file_when_the_better_one_is_not_there(lire, monkeypatch, tmp_path):
    main, monitor, *_ = lire
    import importer
    local = tmp_path / "library"
    (local / "Berserk").mkdir(parents=True)
    old = local / "Berserk" / "Berserk T01.pdf"
    old.write_bytes(b"old")
    monkeypatch.setitem(main.KINDS["manga"], "local", local)
    s = add_series(monitor, kavita_id=7, volumes=[{"n": 1, "file": "/manga/Berserk/Berserk T01.pdf", "fmt": "pdf"}])
    with monitor.db() as con:
        con.execute("INSERT INTO upgrades (series_id, number, old_file, old_fmt, info_hash, release, created_at) "
                    "VALUES (?, 1, '/manga/Berserk/Berserk T01.pdf', 'pdf', 'ab', 'r', 0)", (s["id"],))
    sh = main.shelf("manga", "fr")
    assert asyncio.run(importer.finish_upgrades(sh, "Berserk", ["AB"])) == []  # nothing better: no "upgraded" is told
    assert old.read_bytes() == b"old"
    with monitor.db() as con:
        assert con.execute("SELECT status FROM upgrades").fetchone()[0] == "kept"


def test_upgrade_whose_download_vanished_frees_the_volume(lire):
    _, monitor, *_ = lire
    s = add_series(monitor, volumes=[{"n": 1, "file": "/manga/Berserk/Berserk T01.pdf", "fmt": "pdf"}])
    with monitor.db() as con:
        con.execute("INSERT INTO upgrades (series_id, number, info_hash, created_at) VALUES (?, 1, 'gone', 0)", (s["id"],))
    asyncio.run(monitor.drop_lost_upgrades())  # the fixture's qBittorrent holds no torrent
    with monitor.db() as con:
        assert con.execute("SELECT status FROM upgrades").fetchone()[0] == "failed"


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
                {"minNumber": 0, "maxNumber": 0, "chapters": [{"files": [{"filePath": "/manga/Berserk/extra.cbz"}]},
                                                              {"files": [{"filePath": "/manga/Berserk/guide.cbz"}]}]}]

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
    assert s["kavita_id"] == 44 and s["status"] == "RELEASING" and s["names"] and s["loose"] == 2
    assert set(vols) == {1, 2, 3, 4, 5} and vols[5]["release_date"] == "2026-09-01"
    assert vols[1]["has_file"] and vols[1]["fmt"] == "cbz" and vols[1]["file"].endswith("T01.cbz")
    assert monitor.volume_state(vols[5], True, set(), TODAY) == "unreleased"

    # A finished series: the original count is no proof for the French edition, it stays "total unknown".
    card.update(status="FINISHED", volumes=None, year=1989)
    asked = []

    async def mu(title, year=None):
        asked.append(year)
        return 8, True

    monkeypatch.setattr(rc, "mangaupdates_total", mu)
    asyncio.run(monitor.refresh_series(monitor.one_series(s["id"])))
    assert max(v["number"] for v in monitor.volume_rows(s["id"])) == 5 and monitor.one_series(s["id"])["total"] is None
    assert asked == [1989]

    ja = add_series(monitor, ref="30003", lang="ja", status="FINISHED")  # the Japanese shelf is the original
    asyncio.run(monitor.refresh_series(ja))
    assert max(v["number"] for v in monitor.volume_rows(ja["id"])) == 8 and monitor.one_series(ja["id"])["total"] == 8

    lone = add_series(monitor, ref="k44", title="Berserk.Tome.05.FR-Team", kavita_id=44)  # no entry found for it
    asyncio.run(monitor.refresh_series(lone))
    assert [v["number"] for v in monitor.volume_rows(lone["id"])] == [1, 5]  # its file, a dated one: no invented gaps


def test_edition_total_only_claims_what_is_proven(lire):
    _, monitor, *_ = lire
    total = monitor.edition_total
    assert total("fr", "FINISHED", 8, 8) == 8  # the translation visibly caught up
    assert total("fr", "FINISHED", 8, 5) is None and total("fr", "RELEASING", 8, 8) is None
    assert total("ja", "RELEASING", 8, 2) == 8
    assert total("ja", "FINISHED", 3, 5) is None  # more volumes than the count: a homonym
    assert total("fr", "FINISHED", None, 5) is None


def test_books_the_reader_filed_as_chapters_still_count_as_volumes(lire):
    main, *_ = lire

    def chapters(*names, special=False):
        return [{"minNumber": i, "isSpecial": special, "files": [{"filePath": f"/m/S/{n}"}]} for i, n in enumerate(names, 1)]

    named = [{"minNumber": -100000, "maxNumber": -100000, "chapters": chapters("Note [Team] - Tome #01 - [V3].cbz",
                                                                                 "Note [Team] - Tome #02 - [V3].cbz")}]
    assert main.svc.volume_files(named) == ({1: ["/m/S/Note [Team] - Tome #01 - [V3].cbz"],
                                             2: ["/m/S/Note [Team] - Tome #02 - [V3].cbz"]}, 0)
    albums = [{"minNumber": -100000, "maxNumber": -100000, "chapters": chapters("P - 01 - Un monde.cbr", "P - 02 - Vif.cbr")},
              {"minNumber": 100000, "maxNumber": 100000, "chapters": chapters("P - Le guide.cbz", special=True)}]
    assert main.svc.owned_numbers(albums, albums=True) == {1, 2} and main.svc.volume_files(albums, True)[1] == 1
    assert main.svc.volume_files(albums) == ({}, 3)  # manga shelf: a chapter number is a chapter
    mixed = albums + [{"minNumber": 1, "maxNumber": 1, "chapters": chapters("P T01.cbz")}]
    assert main.svc.owned_numbers(mixed, albums=True) == {1}  # issues next to real volumes stay issues


def test_books_without_a_number_are_counted_not_numbered(lire):
    main, monitor, *_ = lire
    files, loose = main.svc.volume_files([
        {"minNumber": 0, "maxNumber": 0, "chapters": [{"files": [{"filePath": "/c/P/one.cbz"}]},
                                                      {"files": [{"filePath": "/c/P/two.cbz"}]}]},
        {"minNumber": 100000, "maxNumber": 100000, "chapters": [{"files": [{"filePath": "/c/P/special.cbz"}]}]},
        {"minNumber": 2, "maxNumber": 3, "chapters": [{"files": [{"filePath": "/c/P/T02-03.cbz"}]}]}])
    assert files == {2: ["/c/P/T02-03.cbz"], 3: ["/c/P/T02-03.cbz"]} and loose == 3
    s = add_series(monitor, kind="comics", ref="punisher", title="Punisher", loose=3)
    assert monitor.series_view(s, [], set(), TODAY)["loose"] == 3


def test_learned_volumes_need_more_than_one_badly_named_release(lire):
    main, monitor, *_ = lire

    def rel(*volumes):
        r = release(main, "Berserk - Tome 01 [CBZ]")
        r.volumes = set(volumes)
        return r

    assert monitor.learned([rel(4)], 3) == {4}  # the very next volume
    assert monitor.learned([rel(48)], 3) == set()  # one release alone, far away
    assert monitor.learned([rel(48), rel(48)], 3) == {48}  # two agree
    assert monitor.learned([rel(*range(1, 13))], 3) == set(range(1, 13))  # a pack reaching back to known ground
    assert monitor.learned([rel(5), rel(4)], 3) == {4, 5}  # whatever the order
    assert monitor.learned([rel(20, 21, 22)], 3) == set()
    assert monitor.learned([rel(4), rel(500)], 3, cap=400) == {4}


def test_a_guide_is_not_the_series_it_is_about(lire):
    _, monitor, *_ = lire
    titles = ["One-Punch Man", "One Punch-Man", None]
    assert monitor.is_side_book("One-Punch Man - Le Guide officiel", titles)
    assert not monitor.is_side_book("One-Punch Man", titles)
    assert not monitor.is_side_book("Le Guide du mauvais père", ["Le Guide du mauvais père"])


def test_library_import_links_and_adds_unmonitored(lire, monkeypatch):
    main, monitor, *_ = lire
    followed = add_series(monitor, monitored=True, volumes=[])

    async def library(name):
        return {"Mangas": 1, "Comics & BD": 2}.get(name, 0)

    async def recent(limit=24, library_id=None, api_key=None):
        return {1: [{"id": 10, "name": "Berserk", "folderPath": "/manga/Berserk"},
                    {"id": 11, "name": "Vagabond", "folderPath": "/manga/Vagabond"},
                    {"id": 12, "name": "Mystery", "folderPath": "/manga/Mystery"},
                    {"id": 13, "name": "One.Punch.Man.Tome.35.FR-Team", "folderPath": "/manga/One-Punch Man/T35"},
                    {"id": 14, "name": "Les Carnets", "folderPath": "/manga/Les Carnets"},
                    {"id": 15, "name": "Akira - Edition Originale", "folderPath": "/manga/Akira"}],
                2: [{"id": 20, "name": "Blacksad", "folderPath": "/comics/Blacksad"}]}[library_id]

    async def anilist_id_for(k):  # a search always answers something, right or not
        return {"Vagabond": 656, "One.Punch.Man.Tome.35.FR-Team": 900, "Les Carnets": 700,
                "Akira - Edition Originale": 900}.get(k["name"])

    async def series_card(aid):
        titles = {656: "Vagabond", 900: "Outo One Operation", 700: "Notebooks", 664: "Akira", 665: "Akira Club"}
        return {"id": aid, "title": titles[aid], "synonyms": []}

    async def search_series(query):
        return [{"id": 665}, {"id": 664}] if query == "Akira" else []

    monkeypatch.setattr(main.svc, "search_series", search_series)

    async def french_titles(card):
        return (["Les Carnets"] if card["id"] == 700 else []), None

    monkeypatch.setattr(main.svc, "french_titles", french_titles)
    monkeypatch.setattr(main.svc.kavita, "library", library)
    monkeypatch.setattr(main.svc.kavita, "recent_series", recent)
    monkeypatch.setattr(main.svc, "series_card", series_card)
    monkeypatch.setattr(main, "anilist_id_for", anilist_id_for)
    assert asyncio.run(monitor.import_library()) == 0
    rows = {s["title"]: s for s in monitor.series_rows()}
    assert rows["Berserk"]["id"] == followed["id"] and rows["Berserk"]["kavita_id"] == 10 and rows["Berserk"]["monitored"]
    assert rows["Vagabond"]["ref"] == "656" and not rows["Vagabond"]["monitored"]
    assert rows["Mystery"]["ref"] == "k12" and not monitor.searchable(rows["Mystery"])
    assert rows["One.Punch.Man.Tome.35.FR-Team"]["ref"] == "k13"  # the entry found is another work: not linked
    assert rows["Les Carnets"]["ref"] == "700"  # known under its French title
    assert rows["Akira - Edition Originale"]["ref"] == "664"  # found again under its short name
    assert rows["Blacksad"]["kind"] == "comics" and rows["Blacksad"]["ref"] == "blacksad"
    assert rows["Blacksad"]["cover"].startswith("/api/cover/series?id=20")
    assert asyncio.run(monitor.import_library()) == 0 and len(monitor.series_rows()) == 7  # idempotent
    # a tidy merged series in Kavita: the stray volume's series is gone, Berserk has a new id

    async def merged(limit=24, library_id=None, api_key=None):
        rows = await recent(limit, library_id, api_key)
        return [({**k, "id": 30} if k["id"] == 10 else k) for k in rows if k["id"] != 13]

    monkeypatch.setattr(main.svc.kavita, "recent_series", merged)
    assert asyncio.run(monitor.import_library()) == 0
    rows = {s["title"]: s for s in monitor.series_rows()}
    assert "One.Punch.Man.Tome.35.FR-Team" not in rows  # listed from the library, gone with it
    assert rows["Berserk"]["kavita_id"] == 30 and rows["Berserk"]["monitored"]  # followed: kept and linked again


def test_import_resolves_a_few_manga_per_pass(lire, monkeypatch):
    main, monitor, *_ = lire

    async def library(name):
        return 1 if name == "Mangas" else 0

    async def recent(limit=24, library_id=None, api_key=None):
        return [{"id": i, "name": f"S{i}", "folderPath": f"/manga/S{i}"} for i in range(5)]

    async def anilist_id_for(k):
        return 100 + k["id"]

    async def series_card(aid):
        return {"id": aid, "title": f"S{aid - 100}"}

    monkeypatch.setattr(main.svc, "series_card", series_card)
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


def test_members_read_but_only_trusted_readers_act(lire, monkeypatch):
    main, monitor, *_ = lire
    s = add_series(monitor, volumes=[{"n": 1}])
    member, sid = as_user(main, "ami"), s["id"]
    assert member.get("/api/servarr/series").status_code == 200 and member.get(f"/api/servarr/series/{sid}").status_code == 200
    for path, body in ((f"/api/servarr/series/{sid}", {"monitored": False}), (f"/api/servarr/series/{sid}/refresh", {}),
                       (f"/api/servarr/series/{sid}/volumes", {"numbers": [1], "monitored": False}),
                       ("/api/admin/servarr/search-all", {}), ("/api/admin/servarr/bulk", {"ids": [sid], "monitored": False})):
        assert member.post(path, json=body, headers=CSRF).status_code == 403, path
        assert as_user(main, "admin").post(path, json=body).status_code == 403, path  # no CSRF header
        assert TestClient(main.app).post(path, json=body, headers=CSRF).status_code == 401, path
    assert monitor.one_series(sid)["monitored"]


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



def test_mangaupdates_homonym_from_another_year_is_ignored(lire, monkeypatch):
    main, _, _, rc, *_ = lire
    import httpx

    async def post(url, **kw):
        return httpx.Response(200, request=httpx.Request("POST", url), json={"results": [
            {"record": {"series_id": 1, "title": "Monster", "year": "2019"}},
            {"record": {"series_id": 2, "title": "Monster", "year": "1994"}}]})

    async def get(url, **kw):
        assert url.endswith("/2")
        return httpx.Response(200, request=httpx.Request("GET", url), json={"status": "18 Volumes (Complete)",
                                                                             "completed": True})

    monkeypatch.setattr(main.svc.http, "post", post)
    monkeypatch.setattr(main.svc.http, "get", get)
    assert asyncio.run(rc.mangaupdates_total("Monster", 1994)) == (18, True)
    assert asyncio.run(rc.mangaupdates_total("Monster", 2005)) == (None, None)


# ---------- Lists longer than a screen ----------

def test_wanted_by_series_leaves_nothing_out(lire, monkeypatch):
    main, monitor, _, rc, *_ = lire
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    for i in range(3):
        add_series(monitor, ref=f"9{i}", title=f"Velmora {i}", volumes=[{"n": n} for n in range(1, 501)])
    client = as_user(main, "ami")
    flat = client.get("/api/servarr/wanted").json()
    assert len(flat["items"]) == monitor.WANTED_MAX and flat["total"] == 1500  # cut, and the total says so
    got = client.get("/api/servarr/wanted?by=series").json()
    assert got["total"] == 1500 and [i["title"] for i in got["items"]] == ["Velmora 0", "Velmora 1", "Velmora 2"]
    assert all(i["numbers"] == list(range(1, 501)) and i["formats"] == [] for i in got["items"])


def test_a_magazine_with_a_thousand_issues_is_edited_and_searched_in_one_go(lire, monkeypatch):
    main, monitor, _, rc, *_ = lire
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    s = add_series(monitor, volumes=[{"n": n} for n in range(1, 1201)])
    entry = berserk(main, [])

    async def fake_load(*a, **k):
        return entry

    monkeypatch.setattr(main, "load_series", fake_load)
    admin, numbers = as_user(main, "admin"), list(range(1, 1201))
    res = admin.post(f"/api/servarr/series/{s['id']}/volumes", json={"numbers": numbers, "monitored": False}, headers=CSRF)
    assert res.status_code == 200 and not any(v["monitored"] for v in monitor.volume_rows(s["id"]))
    res = admin.post(f"/api/servarr/series/{s['id']}/search", json={"numbers": numbers}, headers=CSRF)
    assert res.status_code == 200
    beyond = list(range(1, monitor.NUMBERS_MAX + 2))  # still bounded
    for path, body in (("volumes", {"monitored": True}), ("search", {})):
        assert admin.post(f"/api/servarr/series/{s['id']}/{path}", json={"numbers": beyond, **body},
                          headers=CSRF).status_code == 422


def test_search_now_on_a_series_approved_for_someone_else_still_asks(lire, monkeypatch):
    main, monitor, _, rc, features, grabbed = lire
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('noa', 'x', 'member', 0)")
    s = add_series(monitor, volumes=[{"n": 1}], user_id=2)
    monkeypatch.setattr(features, "approved_before", lambda series: True)  # ami's request on it was approved
    entry = berserk(main, ["Berserk - Tome 01 [CBZ]"])
    result = asyncio.run(monitor.search_series(s, user=main.get_user_by_id(3), entry=entry))
    assert result["requested"] and not grabbed
    asyncio.run(monitor.search_series(s, user=main.get_user_by_id(2), entry=entry))  # ami's own: approved already
    assert grabbed[0]["titles"] == ["Berserk - Tome 01 [CBZ]"]
