"""Magazines end to end (magazines.py): the page, following (new issues only, or a free magazine's whole back
catalogue), the expected issue, the hooks into refresh, search, RSS, tidy and the calendar. Made-up titles only;
no network: the indexers, Wikidata and the publishers' feeds are replaced."""
import asyncio
import json
import sqlite3
from pathlib import Path

import pytest
from conftest import fresh_app
from test_monitor import CSRF, as_user, lire  # noqa: F401  (fixture)

MONTHS = {1: "Janvier", 3: "Mars", 5: "Mai", 7: "Juillet", 9: "Septembre", 11: "Novembre"}
TODAY = "2026-02-15"


def run(coro):
    return asyncio.run(coro)


def raw(title, seeders=8, size=40_000_000, n=[0]):  # noqa: B006  (a counter for unique hashes)
    n[0] += 1
    return {"title": title, "seeders": seeders, "size": size, "infoHash": f"{n[0]:040x}", "categories": [{"id": 7010}],
            "indexerId": 1, "downloadUrl": f"http://x/{n[0]}", "protocol": "torrent"}


def byte_notes_releases():
    """N°130 (May 2024) to N°140 (January 2026), every two months, one missing on the indexers (N°135), a pack of
    older issues, a hors-série and a sibling magazine that must not count."""
    out = []
    for i, n in enumerate(range(130, 141)):
        if n == 135:
            continue
        month = 5 + 2 * i
        year, month = 2024 + (month - 1) // 12, (month - 1) % 12 + 1
        out.append(raw(f"Byte Notes N°{n} {MONTHS[month]} {year} FRENCH PDF"))
    out.append(raw("Byte Notes N°120 à 129 FRENCH PDF", size=300_000_000))
    out.append(raw("Byte Notes Hors-Série N°25 2025 FRENCH PDF"))
    out.append(raw("Byte Notes Pro N°12 2026 FRENCH PDF"))  # a sibling
    return out


@pytest.fixture()
def mags(lire, monkeypatch, tmp_path):  # noqa: F811
    main, monitor, profiles, rc, features, grabbed = lire
    import feeds
    import magazines
    import wikidata
    monkeypatch.setitem(main.KINDS["magazine"], "local", tmp_path / "magazines")
    (tmp_path / "magazines").mkdir()
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    card = {"ref": "Q1", "title": "Byte Notes", "aliases": [], "issn": ["1234-5678"], "publisher": "Éditions Exemple",
            "cadence_days": None, "website": None, "feed": None, "lang": "fr", "logo": None}
    sibling = {**card, "ref": "Q2", "title": "Byte Notes Pro", "issn": []}

    async def entity(ref, lang="fr"):
        return {"Q1": card, "Q2": sibling}.get(ref)

    async def search(name, lang="fr", limit=10):
        return [card, sibling]
    searched = []

    async def indexers(terms):
        searched.append(list(terms))
        return byte_notes_releases()
    monkeypatch.setattr(wikidata, "entity", entity)
    monkeypatch.setattr(wikidata, "search", search)
    monkeypatch.setattr(magazines, "indexer_search", indexers)
    kicked = []
    monkeypatch.setattr(magazines, "kick", kicked.append)

    async def no_scan(sh, folder):
        return None
    monkeypatch.setattr(magazines, "scan_readers", no_scan)
    return main, monitor, magazines, feeds, rc, grabbed, kicked, searched


def issues_of(page):
    return {i["key"]: i["state"] for y in page["years"] for i in y["issues"]}


# ---------- The kind is on ----------

def test_magazines_are_a_kind_with_a_page_and_free_picks(mags):
    main, monitor, magazines, *_ = mags
    assert "magazine" in main.kinds.enabled() and main.CATEGORY_KIND["magazines"] == "magazine"
    assert run(main.discover("magazine"))["free"][0]["ref"] == "m:paged-out"
    entry = run(main.load_entry("magazine", "Q1", "Byte Notes"))
    assert entry["kind"] == "magazine" and entry["tag"] == "lire-m-Q1" and entry["folder"] == "Byte Notes"
    hs = run(main.load_entry("magazine", "Q1:hs"))
    assert hs["tag"] == "lire-m-Q1:hs" and hs["card"]["title"] == "Byte Notes Hors-série" and hs["folder"] == "Byte Notes"
    assert main.kinds.parse_tag("lire-m-Q1:hs") == ("magazine", "Q1:hs")


def test_the_page_says_it_in_one_line_and_draws_the_issues_by_year(mags):
    main, *_ = mags
    admin = as_user(main, "admin")
    page = admin.get("/api/magazines/Q1", params={"q": "Byte Notes"}).json()
    assert page["card"]["title"] == "Byte Notes" and page["card"]["publisher"] == "Éditions Exemple"
    assert page["source"] == "indexers" and page["follow"] is None and page["card"]["numbering"] == "number"
    s = page["summary"]
    assert (s["count"], s["first"], s["last"], s["cadence_days"], s["lang"]) == (20, 120, 140, 61, "fr")
    states = issues_of(page)
    assert states[140] == "planned" and states[135] == "missing" and 12 not in states  # a hole; the sibling's N°12 is not ours
    assert [y["year"] for y in page["years"]][:3] == [2026, 2025, 2024] and page["years"][-1]["year"] is None
    assert page["expected"]["key"] == 141 and page["expected"]["date"] == "2026-03-03" and states[141] == "expected"
    assert page["hs_link"] == {"ref": "Q1:hs", "count": 1} and page["parent"] is None  # a link, not a second button
    assert page["back"]["count"] == 20 and page["back"]["size"] > 0 and "hs" not in page["back"]  # this track only
    hs = admin.get("/api/magazines/Q1:hs").json()  # the hors-série have their own page
    assert hs["ref"] == "Q1:hs" and hs["card"]["title"] == "Byte Notes Hors-série" and hs["card"]["numbering"] == "number"
    assert hs["parent"] == {"ref": "Q1", "title": "Byte Notes"} and hs["hs_link"] is None and hs["expected"] is None
    assert issues_of(hs) == {25: "planned"} and hs["years"][0]["issues"][0]["label"] == "Hors-série 25"
    assert hs["back"]["count"] == 1 and 0 < hs["back"]["size"] < page["back"]["size"]
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM series_monitor").fetchone()[0] == 0  # looking saves nothing


def test_following_takes_new_issues_only_and_expects_the_next_one(mags):
    main, monitor, magazines, feeds, rc, grabbed, *_ = mags
    admin = as_user(main, "admin")
    admin.get("/api/magazines/Q1", params={"q": "Byte Notes"})
    res = admin.post("/api/magazines/Q1/follow", json={"lang": "fr", "query": "Byte Notes"}, headers=CSRF).json()
    assert res["back"] is False and res["follow"]["monitored"]
    s = monitor.series_rows("WHERE kind = 'magazine' AND ref = 'Q1'")[0]
    vols = {v["number"]: v for v in monitor.volume_rows(s["id"])}
    assert not any(vols[n]["monitored"] for n in range(120, 141) if n != 135)  # the back catalogue stays put
    assert vols[141]["source"] == "expected:2026-04-02" and vols[141]["release_date"] == "2026-03-03"
    assert vols[130]["release_date"] == "2024-05-01"
    state = lambda today: monitor.volume_state(vols[141], True, set(), today)  # noqa: E731
    assert state("2026-03-10") == "unreleased"  # expected date passed, half a cadence not yet
    assert state("2026-04-03") == "missing"
    assert monitor.series_rows("WHERE ref = 'Q1:hs'")[0]["monitored"]
    page = admin.get("/api/magazines/Q1").json()
    assert page["follow"]["monitored"] and issues_of(page)[141] == "expected"
    evts = rc.events("2026-03-01", "2026-03-31")
    assert [(e["label"], e["expected"], e["state"]) for e in evts] == [("#141", True, "unreleased")]
    assert "SUMMARY:Byte Notes #141" in rc.ics(evts)


def test_back_issues_are_fetched_one_track_at_a_time(mags, monkeypatch):
    """'Get back issues' on the magazine page takes its numbered issues only; the hors-série page has its own."""
    main, monitor, magazines, *_ = mags
    searched = []

    async def search(s):
        searched.append(s["ref"])
    monkeypatch.setattr(magazines, "search", search)
    admin = as_user(main, "admin")
    admin.get("/api/magazines/Q1", params={"q": "Byte Notes"})
    res = admin.post("/api/magazines/Q1/back", json={"lang": "fr"}, headers=CSRF).json()
    assert res["back"] is True  # not followed yet: followed with the back issues of this track
    main_row = monitor.series_rows("WHERE ref = 'Q1'")[0]
    hs_row = monitor.series_rows("WHERE ref = 'Q1:hs'")[0]
    wanted = lambda row: {v["number"] for v in monitor.volume_rows(row["id"]) if v["monitored"]}  # noqa: E731
    assert {130, 140} <= wanted(main_row) and wanted(hs_row) == set()  # the hors-série stay put
    assert admin.post("/api/magazines/Q1:hs/back", json={"lang": "fr"}, headers=CSRF).json() == {"back": True}
    assert wanted(hs_row) == {25} and searched == ["Q1:hs"]
    assert admin.get("/api/magazines/Q1:hs").json()["follow"]["monitored"]


def test_a_member_waiting_on_approval_cannot_follow(mags, monkeypatch):
    main, monitor, magazines, *_ = mags
    import features
    monkeypatch.setattr(features, "needs_approval", lambda user: user["role"] != "admin")
    with main.db() as con:
        con.execute("UPDATE users SET session_version = 0 WHERE username = 'ami'")
    ami = as_user(main, "ami")
    ami.get("/api/magazines/Q1", params={"q": "Byte Notes"})
    assert ami.post("/api/magazines/Q1/follow", json={"lang": "fr"}, headers=CSRF).status_code == 403
    held = ami.post("/api/magazines/Q1/back", json={"lang": "fr"}, headers=CSRF).json()
    assert held["request"]  # the back issues become a request for an admin
    with main.db() as con:
        kind, ref = con.execute("SELECT kind, ref FROM requests").fetchone()
    assert (kind, ref) == ("magazine", "Q1")


# ---------- Hooks: search, RSS, refresh, tidy ----------

def test_search_grabs_missing_issues_with_the_smallest_set_of_releases(mags):
    main, monitor, magazines, feeds, rc, grabbed, *_ = mags
    admin = as_user(main, "admin")
    admin.get("/api/magazines/Q1", params={"q": "Byte Notes"})
    admin.post("/api/magazines/Q1/follow", json={"lang": "fr"}, headers=CSRF)
    s = monitor.series_rows("WHERE ref = 'Q1'")[0]
    with main.db() as con:
        con.execute("UPDATE series_volumes SET monitored = 1 WHERE series_id = ? AND number IN (121, 122, 139)", (s["id"],))
    result = run(monitor.search_series(monitor.one_series(s["id"])))
    assert result["grabbed"] == [139] and result["review"][0]["volumes"] == [121, 122]  # a pack mostly unwanted waits
    assert grabbed[-1]["titles"] == ["Byte Notes N°139 Novembre 2025 FRENCH PDF"]
    forced = run(monitor.search_series(monitor.one_series(s["id"]), numbers={121, 122}))
    assert forced["grabbed"] == [121, 122]
    hs = monitor.series_rows("WHERE ref = 'Q1:hs'")[0]
    run(monitor.search_series(monitor.one_series(hs["id"])))
    assert {v["number"] for v in monitor.volume_rows(hs["id"])} == {25}  # the hors-série row never takes N°118...


def test_rss_takes_the_new_issue_of_a_followed_magazine(mags):
    main, monitor, magazines, *_ = mags
    admin = as_user(main, "admin")
    admin.get("/api/magazines/Q1", params={"q": "Byte Notes"})
    admin.post("/api/magazines/Q1/follow", json={"lang": "fr"}, headers=CSRF)
    s = monitor.series_rows("WHERE ref = 'Q1'")[0]
    import profiles
    prof, rps = profiles.profile(None, "magazine"), profiles.release_profiles(True)
    fresh = [raw("Byte Notes N°141 Mars 2026 FRENCH PDF"), raw("Byte Notes Pro N°13 FRENCH PDF"),
             raw("Byte Notes N°100 FRENCH PDF")]
    hits = monitor.rss_matches(s, fresh, set(), 141, prof, rps)
    assert [(r.title, new) for r, new in hits] == [("Byte Notes N°141 Mars 2026 FRENCH PDF", {141})]


def test_refresh_reads_the_folder_and_tidy_names_issues_for_the_readers(mags):
    main, monitor, magazines, *_ = mags
    import tidy
    admin = as_user(main, "admin")
    admin.get("/api/magazines/Q1", params={"q": "Byte Notes"})
    admin.post("/api/magazines/Q1/follow", json={"lang": "fr"}, headers=CSRF)
    sh = main.shelf("magazine", "fr")
    folder = sh["local"] / "Byte Notes"
    (folder / "Byte.Notes.N139.Novembre.2025.FRENCH.PDF").mkdir(parents=True)
    (folder / "Byte.Notes.N139.Novembre.2025.FRENCH.PDF" / "Byte Notes 139.pdf").write_bytes(b"%PDF")
    (folder / "Byte Notes Hors-Serie N25.pdf").write_bytes(b"%PDF")
    (folder / "Byte Notes #140 (2026-01).pdf").write_bytes(b"%PDF")
    (folder / "cover.jpg").write_bytes(b"x")
    plan = tidy.folder_plan(sh, "Byte Notes", {}, set())
    assert sorted((m["from"], m["to"]) for m in plan["moves"]) == [
        ("Byte Notes Hors-Serie N25.pdf", "Byte Notes Hors-série #025.pdf"),
        ("Byte.Notes.N139.Novembre.2025.FRENCH.PDF/Byte Notes 139.pdf", "Byte Notes #139 (2025-11).pdf")]
    assert plan["clean"] == 1 and plan["dirs"] == ["Byte.Notes.N139.Novembre.2025.FRENCH.PDF"]
    run(tidy.apply_plan(sh, plan, {}))
    again = tidy.folder_plan(sh, "Byte Notes", {}, set())
    assert again["moves"] == [] and again["clean"] == 3  # idempotent
    s = monitor.series_rows("WHERE ref = 'Q1'")[0]
    run(monitor.refresh_series(s))
    owned = {v["number"] for v in monitor.volume_rows(s["id"]) if v["has_file"]}
    assert owned == {139, 140}
    hs = monitor.series_rows("WHERE ref = 'Q1:hs'")[0]
    run(monitor.refresh_series(hs))
    assert {v["number"] for v in monitor.volume_rows(hs["id"]) if v["has_file"]} == {25}
    page = admin.get("/api/magazines/Q1").json()
    assert issues_of(page)[139] == "owned" and issues_of(admin.get("/api/magazines/Q1:hs").json())[25] == "owned"


def test_a_folder_found_on_disk_becomes_an_unfollowed_magazine(mags):
    main, monitor, magazines, *_ = mags
    sh = main.shelf("magazine", "fr")
    (sh["local"] / "Revue Libre").mkdir()
    (sh["local"] / "Revue Libre" / "Revue Libre #202603 (2026-03).pdf").write_bytes(b"%PDF")
    (sh["local"] / ".lire-feed").mkdir()
    run(magazines.import_folders())
    rows = monitor.series_rows("WHERE kind = 'magazine'")
    assert [(r["ref"], r["title"], r["monitored"], r["card"]["numbering"]) for r in rows] == [
        ("m:revue-libre", "Revue Libre", False, "date")]
    run(monitor.refresh_series(rows[0]))
    assert [v["number"] for v in monitor.volume_rows(rows[0]["id"]) if v["has_file"]] == [202603]
    run(magazines.import_folders())
    assert len(monitor.series_rows("WHERE kind = 'magazine'")) == 1


def test_plans_renumber_issue_keys_and_back():
    import parse_mag
    from parse import Release
    releases = []
    for title, keys in (("a", {202601}), ("b", {202601, 202602, 202603}), ("c", {202603})):
        r = Release(title=title, seeders=5, size=10, info_hash=title * 40, indexer_id=1, categories={7010})
        r.volumes, r.langs = keys, {"fr"}
        releases.append(r)
    import magazines
    picks, covered, dead, size = magazines.plan(releases, owned={202602})
    assert covered == {202601, 202602, 202603} and not dead and parse_mag.width(covered) == 6
    assert [r.title for r, _ in picks] == ["b"] and size == 10


# ---------- Free magazines: the whole back catalogue ----------

FEED_ITEMS = [{"url": f"https://zine.example/ZineHebdo_00{n}.pdf", "title": f"Zine Hebdo #{n}", "date": d, "size": 1000}
              for n, d in ((3, "2026-01-20"), (2, "2025-10-01"), (1, "2025-07-01"))]


def test_a_free_magazine_fetches_its_whole_back_catalogue_once(mags, monkeypatch, tmp_path):
    main, monitor, magazines, feeds, rc, grabbed, kicked, searched = mags
    reads = []

    async def read(feed, etag="", modified=""):
        reads.append(feed["url"])
        return {"status": 200, "items": [dict(i) for i in FEED_ITEMS], "title": "Zine Hebdo", "mode": "rss",
                "etag": '"e1"', "modified": ""}

    async def sizes(items, limit=40):
        return None
    fetched = []

    async def fetch_issue(url, work, convert, key, series):
        fetched.append(key)
        work.mkdir(parents=True, exist_ok=True)
        f = work / Path(url).name
        f.write_bytes(b"%PDF")
        return [f]
    monkeypatch.setattr(feeds, "read", read)
    monkeypatch.setattr(feeds, "sizes", sizes)
    monkeypatch.setattr(feeds, "fetch_issue", fetch_issue)
    admin = as_user(main, "admin")
    page = admin.get("/api/magazines/m:paged-out").json()
    assert page["source"] == "free" and not searched  # never the indexers
    assert page["back"] == {"count": 3, "size": 3000} and set(issues_of(page).values()) <= {"planned", "expected"}
    assert page["feed"] == "https://pagedout.institute/rss.xml"  # admins see the address
    res = admin.post("/api/magazines/m:paged-out/follow", json={}, headers=CSRF).json()
    assert res["back"] is True and kicked  # free: everything, fetched right away
    s = monitor.series_rows("WHERE ref = 'm:paged-out'")[0]
    assert s["lang"] == "en" and all(v["monitored"] for v in monitor.volume_rows(s["id"]))
    got = run(magazines.feed_series(s, force=True, limit=10))
    assert sorted(got) == [1, 2, 3] and sorted(fetched) == [1, 2, 3]
    folder = main.shelf("magazine", "en")["local"] / "Paged Out!"
    assert sorted(p.name for p in folder.iterdir()) == ["Paged Out! #001 (2025-07).pdf", "Paged Out! #002 (2025-10).pdf",
                                                        "Paged Out! #003 (2026-01).pdf"]
    assert run(magazines.feed_series(monitor.one_series(s["id"]), force=True)) == []  # never twice
    with main.db() as con:
        assert {r[0] for r in con.execute("SELECT status FROM feed_items")} == {"done"}
        history = con.execute("SELECT event, kind, details FROM history WHERE event = 'imported'").fetchall()
    assert history and history[0][1] == "magazine" and json.loads(history[0][2])["source"] == "feed"
    card = monitor.one_series(s["id"])["card"]
    assert card["feed_etag"] == '"e1"' and card["feed_at"]
    page = admin.get("/api/magazines/m:paged-out").json()
    assert {k: v for k, v in issues_of(page).items() if v != "expected"} == {1: "owned", 2: "owned", 3: "owned"}
    assert page["back"]["count"] == 0


def test_a_refused_item_is_not_tried_again(mags, monkeypatch):
    main, monitor, magazines, feeds, *_ = mags

    async def read(feed, etag="", modified=""):
        return {"status": 200, "items": [dict(FEED_ITEMS[0])], "title": "", "mode": "rss", "etag": "", "modified": ""}

    async def sizes(items, limit=40):
        return None
    calls = []

    async def fetch_issue(url, work, convert, key, series):
        calls.append(url)
        raise feeds.Refused("too_big")
    monkeypatch.setattr(feeds, "read", read)
    monkeypatch.setattr(feeds, "sizes", sizes)
    monkeypatch.setattr(feeds, "fetch_issue", fetch_issue)
    admin = as_user(main, "admin")
    admin.get("/api/magazines/m:phrack")
    admin.post("/api/magazines/m:phrack/follow", json={}, headers=CSRF)
    s = monitor.series_rows("WHERE ref = 'm:phrack'")[0]
    assert run(magazines.feed_series(s, force=True)) == [] and len(calls) == 1
    assert run(magazines.feed_series(s, force=True)) == [] and len(calls) == 1
    with main.db() as con:
        assert con.execute("SELECT status FROM feed_items").fetchone()[0] == "refused:too_big"


def test_only_admins_add_a_feed_by_its_address(mags, monkeypatch):
    main, monitor, magazines, feeds, *_ = mags

    modes = []

    async def read(feed, etag="", modified=""):
        modes.append(feed["mode"])
        return {"status": 200, "items": [dict(i) for i in FEED_ITEMS], "title": "Zine Hebdo", "mode": "rss",
                "etag": "", "modified": ""}

    async def sizes(items, limit=40):
        return None
    monkeypatch.setattr(feeds, "read", read)
    monkeypatch.setattr(feeds, "sizes", sizes)
    body = {"url": "https://zine.example/rss.xml"}
    assert as_user(main, "ami").post("/api/admin/magazines/feed/preview", json=body, headers=CSRF).status_code == 403
    admin = as_user(main, "admin")
    preview = admin.post("/api/admin/magazines/feed/preview", json=body, headers=CSRF).json()
    assert (preview["title"], preview["count"], preview["first"], preview["last"], preview["size"]) == (
        "Zine Hebdo", 3, 1, 3, 3000)
    added = admin.post("/api/admin/magazines/feed", json=body, headers=CSRF).json()
    assert added == {"ref": "m:zine-hebdo", "lang": "en"}
    assert modes[:2] == ["auto", "auto"] and set(modes[2:]) == {"rss"}  # once known, the mode it was found in
    s = monitor.series_rows("WHERE ref = 'm:zine-hebdo'")[0]
    assert s["monitored"] and s["card"]["feed"] == {"url": "https://zine.example/rss.xml", "mode": "rss"}

    async def refuse(feed, etag="", modified=""):
        raise feeds.Refused("private_address")
    monkeypatch.setattr(feeds, "read", refuse)
    bad = admin.post("/api/admin/magazines/feed/preview", json={"url": "http://192.168.1.2/rss"}, headers=CSRF)
    assert bad.status_code == 400 and "privée" in bad.json()["detail"]


# ---------- Upgrading from 2.5.0 ----------

def test_a_2_5_0_database_opens_with_magazines_on(tmp_path, monkeypatch):
    v250 = (Path(__file__).parent / "fixtures" / "db-2.5.0.sql").read_text(encoding="utf-8")
    old = sqlite3.connect(tmp_path / "lire.db")
    old.executescript(v250)
    old.close()
    main = fresh_app(monkeypatch, tmp_path)
    import magazines
    import monitor
    monkeypatch.setitem(main.KINDS["magazine"], "local", tmp_path / "magazines")
    with main.db() as con:
        uid, version = con.execute("SELECT id, session_version FROM users WHERE role = 'admin'").fetchone()
    from fastapi.testclient import TestClient
    client = TestClient(main.app)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(uid, version))
    home = client.get("/api/magazines/home")
    assert home.status_code == 200 and [p["ref"] for p in home.json()["free"]] == [
        "m:paged-out", "m:poc-gtfo", "m:phrack"]
    run(magazines.import_folders())  # no magazines folder yet: nothing, no error
    assert not monitor.series_rows("WHERE kind = 'magazine'")
    assert all(s["kind"] in ("manga", "comics") for s in monitor.series_rows())


def test_holes_between_known_issues_show_as_not_found():
    import magazines as mg
    import parse_mag
    assert mg.gaps({118, 119, 121, 124}, parse_mag.NUMBER) == [120, 122, 123]
    assert mg.gaps({202511, 202602}, parse_mag.DATE) == [202512, 202601]
    assert mg.gaps({1, 140}, parse_mag.NUMBER) == []  # more holes than issues: misread numbers, not holes


def test_manual_import_names_a_loose_file_as_an_issue(mags, monkeypatch):
    main, monitor, magazines, *_ = mags
    import manual_import

    async def nothing(*a, **k):
        return []

    monkeypatch.setattr(manual_import.monitor, "refresh_soon", lambda *a, **k: None)
    monkeypatch.setattr(main.svc.qbit, "torrents", nothing)
    for name in ("library", "scan_folder", "scan_library"):  # no Kavita here: no progress to keep, nothing to scan
        monkeypatch.setattr(main.svc.kavita, name, nothing)
    admin = as_user(main, "admin")
    admin.get("/api/magazines/Q1", params={"q": "Byte Notes"})
    admin.post("/api/magazines/Q1/follow", json={"lang": "fr"}, headers=CSRF)
    sh = main.shelf("magazine", "fr")
    (sh["local"] / "Byte.Notes.N137.Mai.2025.FRENCH.pdf").write_bytes(b"%PDF")
    (sh["local"] / "scan maison.pdf").write_bytes(b"%PDF")
    sid = monitor.series_rows("WHERE ref = 'Q1'")[0]["id"]
    hs_id = monitor.series_rows("WHERE ref = 'Q1:hs'")[0]["id"]
    items = [{"root": "magazine:fr", "path": "Byte.Notes.N137.Mai.2025.FRENCH.pdf", "target": {"series_id": sid}},
             {"root": "magazine:fr", "path": "scan maison.pdf", "target": {"series_id": hs_id}, "volume": 26},
             {"root": "magazine:fr", "path": "scan maison.pdf", "target": {"series_id": sid}}]
    plan = admin.post("/api/admin/manual-import/plan", json={"items": items}, headers=CSRF).json()["items"]
    assert plan[0]["to"].startswith("Byte Notes/Byte Notes #137") and plan[0]["to"].endswith(".pdf")
    assert plan[0]["volume"] == 137 and not plan[0]["blocked"]
    assert plan[1]["to"] == "Byte Notes/Byte Notes Hors-série #026.pdf"
    assert plan[2]["blocked"] == "no_volume"  # no issue in the name and none given: the admin says which
    report = admin.post("/api/admin/manual-import", json={"items": items[:1]}, headers=CSRF).json()
    assert report["moved"] == 1 and (sh["local"] / plan[0]["to"]).is_file()


def test_issue_numbers_read_the_same_everywhere(mags):
    main, monitor, magazines, *_ = mags
    import kinds
    import manual_import
    assert kinds.volumes_text("magazine", {130, 132, 133}, "Q1") == "#130, #132-#133"
    assert kinds.volumes_text("magazine", "202603", "m:revue") == "03/2026"
    assert kinds.volumes_text("magazine", {24}, "Q1:hs") == "Hors-série 24"
    assert kinds.volumes_text("magazine", {24}, "m:x:hs", "en") == "Special 24"
    assert kinds.volumes_text("manga", {1, 2, 3, 5}) == "1-3, 5"  # the other kinds are untouched
    admin = as_user(main, "admin")
    admin.get("/api/magazines/Q1", params={"q": "Byte Notes"})
    admin.post("/api/magazines/Q1/follow", json={"lang": "fr"}, headers=CSRF)
    s = monitor.series_rows("WHERE ref = 'Q1'")[0]
    sh = main.shelf("magazine", "fr")
    # the manual import suggestion reads a magazine name with the magazine parser, not the manga one
    g = manual_import.guess(sh, "Byte.Notes.N137.Mai.2025.FRENCH.pdf", monitor.series_rows(), {})
    assert g["volume"] == 137 and g["target"] == {"series_id": s["id"]}


# ---------- Double issues, siblings, empty files ----------

def followed(monitor, main, numbering="date", **card):
    """A followed 'Byte Notes' that takes its new issues; returns a function giving its row as it is now."""
    from test_monitor import add_series
    s = add_series(monitor, ref="Q1", title="Byte Notes", kind="magazine", lang="fr")
    card = {"id": "Q1", "title": "Byte Notes", "aliases": [], "lang": "fr", "numbering": numbering, **card}
    with main.db() as con:
        con.execute("UPDATE series_monitor SET card = ?, names = '[\"Byte Notes\"]', monitor_new = 1, folder = 'Byte Notes' "
                    "WHERE id = ?", (json.dumps(card), s["id"]))
    return lambda: monitor.one_series(s["id"])


def rss(monitor, row, title):
    import profiles
    s = row()
    missing = {v["number"] for v in monitor.volume_rows(s["id"]) if v["monitored"] and not v["has_file"]}
    hits = monitor.rss_matches(s, [raw(title)], missing, 0, profiles.profile(None, "magazine"), [])
    return [sorted(new) for _, new in hits]


def test_a_double_issue_across_a_year_does_not_stop_the_next_ones(mags):
    main, monitor, *_ = mags
    row = followed(monitor, main)
    assert rss(monitor, row, "Byte Notes - Décembre-Janvier 2026 FRENCH PDF") == [[202512]]
    assert rss(monitor, row, "Byte Notes - Février 2026 FRENCH PDF") == [[202602]]
    assert rss(monitor, row, "Byte Notes - Mars 2026 FRENCH PDF") == [[202603]]


def test_a_double_issue_filed_a_year_late_stays_owned_and_stops_nothing(mags):
    """202612 was the key of 'Décembre-Janvier 2026': the file has that name, the grab history says what it is."""
    main, monitor, magazines, *_ = mags
    import events
    import tidy
    row = followed(monitor, main)
    folder = main.shelf("magazine", "fr")["local"] / "Byte Notes"
    folder.mkdir()
    (folder / "Byte Notes #202612 (2026-12).pdf").write_bytes(b"%PDF")
    title = "Byte Notes - Décembre-Janvier 2026 FRENCH PDF"
    events.emit("grabbed", series="Byte Notes", volumes="202612", release=title, kind="magazine", ref="Q1", lang="fr")
    sid = row()["id"]
    with main.db() as con:
        con.execute("INSERT INTO series_volumes (series_id, number, monitored, release_date, has_file, file, grabbed_at) "
                    "VALUES (?, 202612, 1, '2026-12-01', 1, ?, 1767000000)",
                    (sid, str(folder / "Byte Notes #202612 (2026-12).pdf")))
    assert rss(monitor, row, "Byte Notes - Février 2026 FRENCH PDF") == [[202602]]  # even before the next refresh
    run(monitor.refresh_series(row()))
    vols = {v["number"]: v for v in monitor.volume_rows(sid)}
    assert vols[202512]["has_file"] and vols[202512]["grabbed_at"] and 202612 not in vols
    assert rss(monitor, row, title) == []  # owned: not downloaded again
    plan = tidy.folder_plan(main.shelf("magazine", "fr"), "Byte Notes", {}, set())
    assert [m["to"] for m in plan["moves"]] == ["Byte Notes #202512 (2025-12).pdf"]
    run(tidy.apply_plan(main.shelf("magazine", "fr"), plan, {}))
    (folder / "Byte Notes #202612 (2026-12).pdf").write_bytes(b"%PDF")  # the real one, a year later
    events.emit("grabbed", series="Byte Notes", volumes="202612", release="Byte Notes - Décembre 2026 FRENCH PDF",
                kind="magazine", ref="Q1", lang="fr")
    run(monitor.refresh_series(row()))
    assert {v["number"] for v in monitor.volume_rows(sid) if v["has_file"]} == {202512, 202612}
    assert tidy.folder_plan(main.shelf("magazine", "fr"), "Byte Notes", {}, set())["moves"] == []


def test_an_owned_issue_without_history_keeps_its_key(mags):
    main, monitor, *_ = mags
    row = followed(monitor, main)
    folder = main.shelf("magazine", "fr")["local"] / "Byte Notes"
    folder.mkdir()
    for name in ("Byte Notes #202612 (2026-12).pdf", "Byte Notes - Juillet-Août 2025.pdf", "Byte Notes - Jan-Dec 2024.pdf"):
        (folder / name).write_bytes(b"%PDF")
    run(monitor.refresh_series(row()))
    assert {v["number"] for v in monitor.volume_rows(row()["id"]) if v["has_file"]} == {202401, 202507, 202612}
    assert rss(monitor, row, "Byte Notes - Mars 2026 FRENCH PDF") == [[202603]]


def test_an_issue_learned_a_year_late_is_forgotten_by_the_next_search(mags, monkeypatch):
    main, monitor, magazines, *_ = mags

    async def indexers(terms):
        return [raw(f"Byte Notes - {m} FRENCH PDF") for m in ("Décembre-Janvier 2026", "Novembre 2025", "Octobre 2025")]
    monkeypatch.setattr(magazines, "indexer_search", indexers)
    row = followed(monitor, main)
    magazines.add_issues(row()["id"], {202611: None, 202612: "2026-12-01"}, False)
    run(monitor.search_series(row()))
    numbers = {v["number"] for v in monitor.volume_rows(row()["id"])}
    assert {202510, 202511, 202512} <= numbers and not numbers & {202611, 202612}


def test_rss_knows_the_other_magazines_a_search_met(mags, monkeypatch):
    main, monitor, magazines, *_ = mags
    import wikidata
    row = followed(monitor, main, "number")
    title = "Byte Notes Hors-Série Cuisine N°4 FRENCH PDF"
    other = {"ref": "Q3", "title": "Byte Notes Hors-Série Cuisine", "aliases": []}

    async def found(name, lang="fr", limit=10):
        return [other]

    async def down(name, lang="fr", limit=10):
        return None
    monkeypatch.setattr(wikidata, "search", found)
    run(monitor.search_series(row()))
    assert row()["card"]["siblings"] == ["Byte Notes Hors-Série Cuisine"]
    monkeypatch.setattr(wikidata, "search", down)
    run(monitor.search_series(row()))
    assert row()["card"]["siblings"] == ["Byte Notes Hors-Série Cuisine"]  # kept while Wikidata is down
    import profiles
    hs, prof = {**row(), "ref": "Q1:hs"}, profiles.profile(None, "magazine")
    assert magazines.rss_matches(hs, [raw(title)], {4}, 0, prof, []) == []
    plain = {**hs, "card": {**hs["card"], "siblings": []}}
    assert [new for _, new in magazines.rss_matches(plain, [raw(title)], {4}, 0, prof, [])] == [{4}]
    assert rss(monitor, row, "Byte Notes et Jardin N°150 Mars 2026 FRENCH PDF") == []
    assert rss(monitor, row, "Byte Notes N°150 - 2026 FRENCH PDF") == [[150]]


def test_an_empty_file_is_not_an_issue_owned(mags):
    main, monitor, *_ = mags
    row = followed(monitor, main, "number")
    folder = main.shelf("magazine", "fr")["local"] / "Byte Notes"
    folder.mkdir()
    (folder / "Byte Notes #130.pdf").write_bytes(b"")
    (folder / "Byte Notes #131.pdf").write_bytes(b"%PDF")
    run(monitor.refresh_series(row()))
    assert {v["number"] for v in monitor.volume_rows(row()["id"]) if v["has_file"]} == {131}
    assert (folder / "Byte Notes #130.pdf").exists()


# ---------- One file, several issues ----------

def shelf_with(main, *names):
    folder = main.shelf("magazine", "fr")["local"] / "Byte Notes"
    folder.mkdir(exist_ok=True)
    for name in names:
        (folder / name).write_bytes(b"%PDF")
    return folder


def owned_of(monitor, sid):
    return {v["number"] for v in monitor.volume_rows(sid) if v["has_file"]}


@pytest.mark.parametrize("name, keys, tidy_name", [
    ("Byte Notes N°130-131 Juillet-Août 2026.pdf", {130, 131}, "Byte Notes #130-131.pdf"),
    ("Byte Notes N°130 & 131.pdf", {130, 131}, "Byte Notes #130-131.pdf"),
    ("Byte.Notes.N130_131.FRENCH.pdf", {130, 131}, "Byte Notes #130-131.pdf"),
    ("Byte Notes Issues 120, 121, 122.pdf", {120, 121, 122}, "Byte Notes #120-122.pdf"),
    ("Byte Notes 130-131.pdf", {130, 131}, "Byte Notes #130-131.pdf"),
    ("Byte Notes #130-2026.pdf", {130}, "Byte Notes #130.pdf"),
    ("Byte Notes N°130 - 2026.pdf", {130}, "Byte Notes #130.pdf")])
def test_a_file_with_several_issues_owns_them_all(mags, name, keys, tidy_name):
    main, monitor, *_ = mags
    import tidy
    row = followed(monitor, main, "number")
    shelf_with(main, name)
    run(monitor.refresh_series(row()))
    assert owned_of(monitor, row()["id"]) == keys
    sh = main.shelf("magazine", "fr")
    plan = tidy.folder_plan(sh, "Byte Notes", {}, set())
    assert [m["to"] for m in plan["moves"]] == [tidy_name] and not plan["unmapped"]
    run(tidy.apply_plan(sh, plan, {}))
    assert tidy.folder_plan(sh, "Byte Notes", {}, set())["moves"] == []
    run(monitor.refresh_series(row()))
    assert owned_of(monitor, row()["id"]) == keys


@pytest.mark.parametrize("numbers", ["N°130-131", "N°130 & 131"])
def test_a_double_issue_is_grabbed_once(mags, monkeypatch, numbers):
    main, monitor, magazines, feeds, rc, grabbed, *_ = mags
    title = f"Byte Notes {numbers} Janvier-Février 2026 FRENCH PDF"

    async def indexers(terms):
        return [raw(title), raw("Byte Notes N°129 Décembre 2025 FRENCH PDF")]
    monkeypatch.setattr(magazines, "indexer_search", indexers)
    row = followed(monitor, main, "number")
    magazines.add_issues(row()["id"], {130: None, 131: None}, True)
    run(monitor.search_series(row()))
    assert [g["titles"] for g in grabbed] == [[title]]
    grabbed.clear()
    shelf_with(main, title + ".pdf")
    run(monitor.refresh_series(row()))
    run(monitor.search_series(row()))
    assert grabbed == [] and rss(monitor, row, title) == []


def test_a_double_issue_filed_under_its_first_number_owns_both(mags):
    main, monitor, *_ = mags
    import events
    import tidy
    from test_monitor import add_series
    row = followed(monitor, main, "number")
    hs = add_series(monitor, ref="Q1:hs", title="Byte Notes Hors-série", kind="magazine", lang="fr")
    with main.db() as con:
        con.execute("UPDATE series_monitor SET card = ?, folder = 'Byte Notes' WHERE id = ?",
                    (json.dumps(row()["card"]), hs["id"]))
    for ref, volumes, title in (("Q1", "130", "N°130 & 131"), ("Q1", "120", "N°120 & 121"), ("Q1", "110", "N°110"),
                                ("Q1", "100", "N°100 & 101"), ("Q1", "100", "N°100"),
                                ("Q1:hs", "25", "HS 25-26")):
        events.emit("grabbed", series="Byte Notes", volumes=volumes, release=f"Byte Notes {title} FRENCH PDF",
                    kind="magazine", ref=ref, lang="fr")
    # 121 has a file of its own: '#120' is then the first of two files; 100 was grabbed alone too: nothing says 101
    shelf_with(main, "Byte Notes #130 (2026-01).pdf", "Byte Notes #120.pdf", "Byte Notes #121.pdf", "Byte Notes #110.pdf",
               "Byte Notes #100.pdf", "Byte Notes Hors-série #025.pdf")
    for sid in (row()["id"], hs["id"]):
        run(monitor.refresh_series(monitor.one_series(sid)))
    assert owned_of(monitor, row()["id"]) == {100, 110, 120, 121, 130, 131} and owned_of(monitor, hs["id"]) == {25, 26}
    moves = tidy.folder_plan(main.shelf("magazine", "fr"), "Byte Notes", {}, set())["moves"]
    assert sorted((m["from"], m["to"]) for m in moves) == [
        ("Byte Notes #130 (2026-01).pdf", "Byte Notes #130-131.pdf"),
        ("Byte Notes Hors-série #025.pdf", "Byte Notes Hors-série #025-026.pdf")]


def test_manual_import_keeps_both_issues_and_never_sets_a_double_aside_for_one(mags, monkeypatch):
    main, monitor, *_ = mags
    import manual_import

    async def nothing(*a, **k):
        return []
    monkeypatch.setattr(main.svc.qbit, "torrents", nothing)
    row = followed(monitor, main, "number")
    shelf_with(main, "Byte Notes #140-141.pdf", "Byte Notes #150.pdf", "Byte Notes #151.pdf")
    sh = main.shelf("magazine", "fr")
    names = ("Byte Notes N130-131.pdf", "Byte Notes N140.pdf", "Byte Notes N150 & 151.pdf")
    for name in names:
        (sh["local"] / name).write_bytes(b"%PDF")
    assert manual_import.guess(sh, names[0], monitor.series_rows(), {})["volume"] == 130
    items = [{"root": "magazine:fr", "path": n, "target": {"series_id": row()["id"]}, "volume": v, "replace": True}
             for n, v in zip(names, (130, 140, 150))]
    items.append({**items[0], "volume": 7})
    plan = as_user(main, "admin").post("/api/admin/manual-import/plan", json={"items": items}, headers=CSRF).json()["items"]
    assert [p["to"] for p in plan] == ["Byte Notes/Byte Notes #130-131.pdf", "Byte Notes/Byte Notes #140.pdf",
                                       "Byte Notes/Byte Notes #150-151.pdf", "Byte Notes/Byte Notes #007.pdf"]
    assert plan[0]["label"] == "#130-131" and not plan[0]["warnings"]
    assert not plan[1]["replace"] and plan[1]["warnings"] == ["owned"]  # 141 would be lost
    assert plan[2]["replace"] and plan[2]["owned"] == ["Byte Notes #150.pdf", "Byte Notes #151.pdf"]


def test_a_free_magazine_waits_while_its_shelf_is_away(mags, monkeypatch):
    import magazines
    import monitor
    fetched, lost = [], [True]

    async def feed_series(s, **kw):
        fetched.append(s["title"])

    async def shelf_lost(kind, lang):
        return lost[0]
    monkeypatch.setattr(magazines, "rows", lambda *a, **k: [{"monitored": 1, "card": {"feed": "x"}, "ref": "m:byte", "lang": "fr", "title": "Byte Notes"}])
    monkeypatch.setattr(magazines, "feed_series", feed_series)
    monkeypatch.setattr(monitor, "shelf_lost", shelf_lost)
    run(magazines.feeds_pass())
    assert not fetched
    lost[0] = False
    run(magazines.feeds_pass())
    assert fetched == ["Byte Notes"]
