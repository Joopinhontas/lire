"""Live search (live.py): the page opens before the indexers answered, one search per series, download on arrival."""
import asyncio
import json
import time
from types import SimpleNamespace

import httpx
import pytest

from test_down import CARD, api  # noqa: F401  the fixture


def rel(n, seeders=5):
    return {"title": f"Berserk - Tome {n:02d} [CBZ] [FR]", "seeders": seeders, "size": 10, "infoHash": f"{n:040d}",
            "indexerId": 1, "categories": [7030], "downloadUrl": f"http://prowlarr.test/{n}"}


@pytest.fixture()
def web(api):  # noqa: F811
    """run(scenario): the scenario gets (main, client) in one event loop, where background searches can live."""
    main, sync_client, monkeypatch = api
    main.live.SETTLE = 0
    main.svc._indexers = (time.time(), [1, 2])
    client_args = {"headers": dict(sync_client.headers), "cookies": {main.COOKIE_PLAIN: main.make_session(1, 1)}}

    def run(scenario):
        async def go():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(main.app), base_url="http://t", **client_args) as c:
                return await scenario(main, c)
        return asyncio.run(go())
    return main, monkeypatch, run


def gated(monkeypatch, main, answers):
    """prowlarr_search answers indexer i with answers[i]: releases, None (set aside) or an exception; indexer 2 waits
    for the gate."""
    gate, calls = asyncio.Event(), []

    async def search(term, categories=None, indexer=None):
        calls.append((term, indexer))
        if indexer == 2:
            await gate.wait()
        res = answers[indexer]
        if isinstance(res, Exception):
            raise res
        return res

    monkeypatch.setattr(main.svc, "prowlarr_search", search)
    return gate, calls


def test_the_page_opens_first_then_fills_in(web):
    main, monkeypatch, run = web

    async def scenario(main, c):
        gate, calls = gated(monkeypatch, main, {1: [rel(1)], 2: [rel(1), rel(2)]})
        first = (await c.get("/api/series/30002?progressive=true")).json()
        assert first["card"]["title"] == "Berserk" and first["search"]["running"]
        page = first
        while page["found"] < 1:
            page = (await c.get(f"/api/live/manga/30002?since={page['search']['rev']}")).json()
        assert page["search"]["running"] and page["counts"]["planned"] == 1  # usable before the slow indexer
        gate.set()
        while page["search"]["running"]:
            page = (await c.get(f"/api/live/manga/30002?since={page['search']['rev']}")).json()
        assert page["counts"]["planned"] == 2 and page["found"] == 2 and page["partial"] is False
        assert page["search"]["done"] == page["search"]["total"] == len(calls)
        asked = len(calls)
        again = (await c.get("/api/series/30002?progressive=true")).json()  # cached: no new search
        assert again["found"] == 2 and not again["search"]["running"] and len(calls) == asked
    run(scenario)


def test_one_search_for_everyone(web):
    main, monkeypatch, run = web

    async def scenario(main, c):
        gate, calls = gated(monkeypatch, main, {1: [rel(1)], 2: [rel(2)]})
        await c.get("/api/series/30002?progressive=true")
        await c.get("/api/series/30002?progressive=true")
        blocking = asyncio.create_task(main.load_series(30002, "", True))  # monitoring, at the same time
        await asyncio.sleep(0.02)
        assert not blocking.done()
        gate.set()
        assert len((await blocking)["releases"]) == 2
        assert len(calls) == len(set(calls))
    run(scenario)


def test_refresh_keeps_the_page_usable_and_survives_an_outage(web):
    main, monkeypatch, run = web

    async def scenario(main, c):
        gated(monkeypatch, main, {None: [rel(1)]})
        old = await main.load_series(30002, "", False)
        gated(monkeypatch, main, {1: httpx.ConnectError("x"), 2: None})[0].set()
        page = (await c.get("/api/series/30002?progressive=true&refresh=true")).json()
        assert page["found"] == 1  # last results while it searches
        while page["search"]["running"]:
            page = (await c.get(f"/api/live/manga/30002?since={page['search']['rev']}")).json()
        assert main.cache[30002] is old and page["found"] == 1
    run(scenario)


def test_outage_on_a_first_visit_is_said_and_not_cached(web):
    main, monkeypatch, run = web

    async def scenario(main, c):
        gated(monkeypatch, main, {1: httpx.ConnectError("x"), 2: httpx.ReadTimeout("x")})[0].set()
        page = (await c.get("/api/series/30002?progressive=true")).json()
        while page["search"]["running"]:
            page = (await c.get(f"/api/live/manga/30002?since={page['search']['rev']}")).json()
        assert page["search"]["error"] == "prowlarr_down" and page["card"]["title"] == "Berserk"
        assert 30002 not in main.cache
    run(scenario)


def test_an_indexer_set_aside_is_not_a_failure(web):
    main, monkeypatch, run = web

    async def scenario(main, c):
        async def raws(terms):
            return [r async for r in main.svc.prowlarr_stream(terms)]
        gated(monkeypatch, main, {1: [rel(1)], 2: None})[0].set()
        page = (await c.get("/api/series/30002?progressive=true")).json()
        while page["search"]["running"]:
            page = (await c.get(f"/api/live/manga/30002?since={page['search']['rev']}")).json()
        assert page["found"] == 1 and page["partial"] is False and not page["search"]["error"]
        main.svc._indexers = (time.time(), [])  # Prowlarr would not list them: one search for all, as before
        monkeypatch.setattr(main.svc, "prowlarr_search", lambda term: asyncio.sleep(0, [rel(3)]))
        assert [len(r) for _, r in await raws(["a", "b"])] == [1, 1]
    run(scenario)


def test_get_everything_waits_for_the_last_indexer(web):
    main, monkeypatch, run = web
    grabbed = []

    async def fake_grab(entry, keys, uid, lang, override=False):
        grabbed.append(([entry["by_key"][k].title for k in keys], uid, lang))
        return {"added": keys, "skipped": [], "moved": 0, "errors": [], "folder": "Berserk"}
    monkeypatch.setattr(main, "grab_entry", fake_grab)

    async def scenario(main, c):
        gate, _ = gated(monkeypatch, main, {1: [rel(1), rel(3)], 2: [rel(2)]})
        page = (await c.get("/api/series/30002?progressive=true")).json()
        while page["found"] < 2:
            page = (await c.get(f"/api/live/manga/30002?since={page['search']['rev']}")).json()
        unticked = main.release_key(rel(3))
        for _ in range(2):  # a double tap is one download
            assert (await c.post("/api/live/manga/30002/want", json={"skip": [unticked]})).json() == {"wanted": True}
        assert not grabbed
        gate.set()
        while page["search"]["running"] or page["search"]["wanted"] or not page["search"]["result"]:
            page = (await c.get(f"/api/live/manga/30002?since={page['search']['rev']}")).json()
        assert [sorted(t[:15] for t in g[0]) for g in grabbed] == [["Berserk - Tome ", "Berserk - Tome "]]
        assert not any("Tome 03" in t for t in grabbed[0][0]) and len(page["search"]["result"]["added"]) == 2
        assert (await c.post("/api/live/manga/30002/want", json={})).status_code == 409  # over: a normal download
    run(scenario)


def test_get_everything_says_what_it_left_out(web):
    main, monkeypatch, run = web
    grabbed = []

    async def fake_grab(entry, keys, uid, lang, override=False):
        grabbed.append(len(keys))
        return {"added": keys, "skipped": [], "moved": 0, "errors": [], "folder": "Berserk"}
    monkeypatch.setattr(main, "grab_entry", fake_grab)

    async def scenario(main, c):
        for limit, sent, left in (("2", 2, 1), ("3", 3, 0)):
            monkeypatch.setenv("GRAB_MAX", limit)
            gate, _ = gated(monkeypatch, main, {1: [rel(1), rel(2), rel(3)], 2: []})
            page = (await c.get("/api/series/30002?progressive=true&refresh=true")).json()
            await c.post("/api/live/manga/30002/want", json={})
            gate.set()
            while page["search"]["running"] or not page["search"]["result"]:
                page = (await c.get(f"/api/live/manga/30002?since={page['search']['rev']}")).json()
            result = page["search"]["result"]
            assert grabbed.pop() == len(result["added"]) == sent
            assert [e["error"] for e in result["errors"]] == (
                ["limit of 2 per download, 1 of 3 files left: start again for the rest"] if left else [])
        with main.db() as con:  # what was sent did not fail
            assert con.execute("SELECT count(*) FROM notifications WHERE kind = 'failed'").fetchone()[0] == 0
    run(scenario)


def test_a_member_over_the_limit_can_ask_for_the_rest(web):
    main, monkeypatch, run = web
    monkeypatch.setenv("GRAB_MAX", "2")
    monkeypatch.delenv("MEMBER_APPROVAL", raising=False)
    with main.db() as con:
        uid = con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami', 'x', 'member', 0)").lastrowid

    async def scenario(main, c):
        c.cookies.set(main.COOKIE_PLAIN, main.make_session(uid, 1))
        gate, _ = gated(monkeypatch, main, {1: [rel(1), rel(2), rel(3)], 2: []})
        page = (await c.get("/api/series/30002?progressive=true")).json()
        await c.post("/api/live/manga/30002/want", json={})
        gate.set()
        while page["search"]["running"] or not page["search"]["result"]:
            page = (await c.get(f"/api/live/manga/30002?since={page['search']['rev']}")).json()
        result = page["search"]["result"]
        assert result["request"]["volumes"] == [1, 2] and [e["error"] for e in result["errors"]] == [
            "limit of 2 per request, 1 of 3 files not asked for: tick only those not requested yet, then ask again"]
        with main.db() as con:
            asked = json.loads(con.execute("SELECT keys FROM requests").fetchone()[0])
        rest = [r["key"] for r in page["plan"]["picks"] if r["state"] == "available" and r["key"] not in asked]
        again = (await c.post("/api/series/30002/grab", json={"keys": rest})).json()  # what the message advises
        assert again["request"]["id"] == result["request"]["id"] and again["request"]["volumes"] == [1, 2, 3]
    run(scenario)


def test_get_everything_with_nothing_to_get_tells_the_reader(web):
    main, monkeypatch, run = web

    async def scenario(main, c):
        gate, _ = gated(monkeypatch, main, {1: [], 2: []})
        page = (await c.get("/api/series/30002?progressive=true")).json()
        await c.post("/api/live/manga/30002/want", json={})
        gate.set()
        while page["search"]["running"] or not page["search"]["result"]:
            page = (await c.get(f"/api/live/manga/30002?since={page['search']['rev']}")).json()
        assert page["search"]["result"]["errors"][0]["title"] == "Berserk"
        with main.db() as con:
            told = con.execute("SELECT kind, body FROM notifications").fetchall()
            assert [kind for kind, _ in told] == ["not_sent"] and told[0][1]  # with the reason
    run(scenario)


def test_live_page_of_an_unknown_series(web):
    _, _, run = web

    async def scenario(main, c):
        assert (await c.get("/api/live/manga/1")).status_code == 409
        assert (await c.get("/api/live/nothing/1")).status_code == 404
    run(scenario)


def test_download_links_are_read_together_and_one_bad_link_stays_alone(web):
    main, monkeypatch, run = web
    now = peak = 0
    order = []

    async def fetch(url):
        nonlocal now, peak
        now += 1
        peak = max(peak, now)
        await asyncio.sleep(0.01)
        now -= 1
        if url.endswith("/3"):
            raise RuntimeError("gone")
        return "magnet", url

    async def add(entry, r, uid, lang, override=False, fetched=None):
        order.append(fetched[1][-1])

    async def library(*a):
        return {"id": 1}

    async def torrents(**k):
        return []
    monkeypatch.setattr(main.svc, "fetch_torrent", fetch)
    monkeypatch.setattr(main, "add_release", add)
    monkeypatch.setattr(main, "ensure_library", library)
    monkeypatch.setattr(main.svc.qbit, "torrents", torrents)

    async def scenario(main, c):
        gated(monkeypatch, main, {1: [rel(n) for n in range(1, 8)], 2: []})[0].set()
        monkeypatch.setattr(main.svc, "prowlarr_many", lambda terms: asyncio.sleep(0, ([rel(n) for n in range(1, 8)], 0)))
        entry = await main.load_series(30002, "", False)
        main.LOOPS["scanner"] = {"wake": asyncio.Event()}
        res = await main.grab_entry(entry, list(entry["by_key"]), 1)
        assert len(res["added"]) == 6 and len(res["errors"]) == 1
        assert order == ["1", "2", "4", "5", "6", "7"] and 1 < peak <= 4
        assert main.LOOPS["scanner"]["wake"].is_set()
    run(scenario)


def test_the_importer_looks_often_while_something_is_on_the_way(app_module, monkeypatch):
    main = app_module
    import importer
    importer.scan["tick"] = 1
    state = {"list": []}

    async def torrents(**k):
        return state["list"]
    monkeypatch.setattr(main.svc.qbit, "torrents", torrents)
    category = next(iter(main.CATEGORY_KIND))
    t = {"hash": "a" * 40, "category": category, "tags": "lire", "progress": 0.4, "state": "downloading", "dlspeed": 9}
    assert asyncio.run(importer.scanner_pass()) is None
    state["list"] = [t]
    assert asyncio.run(importer.scanner_pass()) == importer.SOON
    state["list"] = [{**t, "state": "stalledDL", "dlspeed": 0}]  # waiting for a source: no need to hurry
    assert asyncio.run(importer.scanner_pass()) is None

    full = []

    async def scan_library(name):
        full.append(name)

    async def imported(*a):
        return None
    monkeypatch.setattr(importer.readers.index(), "scan_library", scan_library)
    monkeypatch.setattr(importer, "import_folder", imported)
    done = {**t, "hash": "b" * 40, "progress": 1, "state": "uploading", "dlspeed": 0}
    state["list"] = [t, done]
    asyncio.run(importer.scanner_pass())
    once = len(full)
    asyncio.run(importer.scanner_pass())
    assert once and len(full) == once  # one full scan, not one every eight seconds
    state["list"] = [done]
    asyncio.run(importer.scanner_pass())
    assert len(full) == 2 * once  # and one at the end

    naps, real = [], asyncio.sleep

    async def fast(s):
        naps.append(s)
        await real(0)
    monkeypatch.setattr(main.asyncio, "sleep", fast)

    async def loop():
        task = asyncio.create_task(main.run_forever("t", lambda: real(0, 8), 45))
        while len(naps) < 3:
            await real(0)
        task.cancel()
    asyncio.run(loop())
    assert naps[1:3] == [8, 8]


@pytest.fixture()
def slow(web):
    """Three releases whose links are read one at a time: `bench.links.release()` lets one through."""
    main, monkeypatch, run = web
    bench = SimpleNamespace(links=asyncio.Semaphore(0), read=[], added=[], broken=set())

    async def fetch(url):
        await bench.links.acquire()
        bench.read.append(url[-1])
        if url[-1] in bench.broken:
            raise RuntimeError("gone")
        return "magnet", url

    async def add(entry, r, uid, lang, override=False, fetched=None):
        bench.added.append(fetched[1][-1])

    async def library(*a):
        return {"id": 1}

    async def torrents(**k):
        return []
    monkeypatch.setattr(main.svc, "fetch_torrent", fetch)
    monkeypatch.setattr(main, "add_release", add)
    monkeypatch.setattr(main, "ensure_library", library)
    monkeypatch.setattr(main.svc.qbit, "torrents", torrents)

    async def opened(c):
        """The series page, its search over, and the keys of its three releases."""
        gated(monkeypatch, main, {1: [rel(1), rel(2), rel(3)], 2: []})[0].set()
        page = (await c.get("/api/series/30002?progressive=true")).json()
        page = await until(c, page, lambda s: not s["running"])
        return page, [main.release_key(rel(n)) for n in (1, 2, 3)]

    async def until(c, page, done):
        async def follow(page):
            while not done(page["search"]):
                page = (await c.get(f"/api/live/manga/30002?since={page['search']['rev']}")).json()
                await asyncio.sleep(0)
            return page
        return await asyncio.wait_for(follow(page), 5)  # a result that never comes fails, it does not hang

    bench.run, bench.opened, bench.until, bench.monkeypatch = run, opened, until, monkeypatch
    return bench


def download(c, keys):
    """What the series page posts; a timeout would mean the answer waited for the links."""
    return asyncio.wait_for(c.post("/api/series/30002/grab", json={"keys": keys, "background": True}), 2)


def notes(main):
    with main.db() as con:
        return [tuple(row) for row in con.execute("SELECT kind, title, body FROM notifications")]


def test_a_download_of_several_files_answers_at_once_and_is_followed(slow):
    async def scenario(main, c):
        page, keys = await slow.opened(c)
        assert (await download(c, keys)).json() == {"wanted": True} and not slow.read
        page = await slow.until(c, page, lambda s: s["wanted"])
        assert page["search"]["sending"] == {"done": 0, "total": 3} and page["search"]["result"] is None
        slow.links.release()
        page = await slow.until(c, page, lambda s: s["sending"]["done"] == 1)
        reopened = (await c.get("/api/series/30002?progressive=true")).json()  # the reader left and came back
        assert reopened["search"]["wanted"] and reopened["search"]["sending"] == {"done": 1, "total": 3}
        slow.links.release()
        slow.links.release()
        page = await slow.until(c, page, lambda s: not s["wanted"])
        assert len(page["search"]["result"]["added"]) == 3 and page["search"]["sending"] is None
        assert slow.added == ["1", "2", "3"] and not notes(main)
        slow.links.release()  # one file: still sent before the answer
        assert (await download(c, keys[:1])).json()["added"] == ["Berserk - Tome 01 [CBZ] [FR]"]
        for _ in keys:  # a caller that does not ask for the background is answered as before
            slow.links.release()
        unasked = await asyncio.wait_for(c.post("/api/series/30002/grab", json={"keys": keys}), 2)
        assert len(unasked.json()["added"]) == 3
    slow.run(scenario)


def test_the_same_selection_sent_twice_is_one_download(slow):
    async def scenario(main, c):
        page, keys = await slow.opened(c)
        for body in (keys[:2], keys[:2], keys[1:2]):  # a double press, and a part of what is on its way
            assert (await download(c, body)).json() == {"wanted": True}
        other = await download(c, keys)
        assert other.status_code == 409 and "still sending" in other.json()["detail"]
        for _ in range(2):
            slow.links.release()
        await slow.until(c, page, lambda s: s["result"])
        assert slow.read == slow.added == ["1", "2"]
        for _ in keys:
            slow.links.release()
        assert (await download(c, keys)).json() == {"wanted": True}  # done: the next one is taken
        await slow.until(c, page, lambda s: s["result"] and len(s["result"]["added"]) == 3)
    slow.run(scenario)


def test_a_file_that_fails_is_named_on_the_page_and_in_the_notifications(slow):
    slow.broken.add("2")

    async def scenario(main, c):
        page, keys = await slow.opened(c)
        await download(c, keys)
        for _ in keys:
            slow.links.release()
        result = (await slow.until(c, page, lambda s: s["result"]))["search"]["result"]
        assert [(e["title"], e["error"]) for e in result["errors"]] == [
            ("Berserk - Tome 02 [CBZ] [FR]", "the indexer refused the download")]
        assert len(result["added"]) == 2
        assert notes(main) == [("not_sent", "Berserk", "the indexer refused the download (1): Berserk - Tome 02 [CBZ] [FR]")]
    slow.run(scenario)


def test_a_download_the_client_refuses_keeps_its_reason(slow):
    async def scenario(main, c):
        async def down(**k):
            raise main.svc.QbitDown("HTTP 502")

        page, keys = await slow.opened(c)
        slow.monkeypatch.setattr(main.svc.qbit, "torrents", down)
        await download(c, keys)
        result = (await slow.until(c, page, lambda s: s["result"]))["search"]["result"]
        said = "The download client is not answering (HTTP 502)."
        assert [e["error"] for e in result["errors"]] == [said]
        assert notes(main) == [("not_sent", "Berserk", f"{said} (1): Berserk")] and not slow.added
    slow.run(scenario)


def test_a_new_search_keeps_the_download_in_sight(slow):
    async def scenario(main, c):
        page, keys = await slow.opened(c)
        await download(c, keys)
        gate = gated(slow.monkeypatch, main, {1: [rel(1), rel(2), rel(3)], 2: []})[0]
        fresh = (await c.get("/api/series/30002?progressive=true&refresh=true")).json()  # "Search again"
        assert fresh["search"]["wanted"] and fresh["search"]["sending"]["total"] == 3
        everything = await c.post("/api/live/manga/30002/want", json={})  # "Get everything", from another tab
        assert everything.status_code == 409 and "still sending" in everything.json()["detail"]
        gate.set()
        for _ in keys:
            slow.links.release()
        fresh = await slow.until(c, fresh, lambda s: s["result"] and not s["running"])
        assert not fresh["search"]["wanted"] and len(fresh["search"]["result"]["added"]) == 3
    slow.run(scenario)


def test_files_already_in_the_client_are_not_counted(slow):
    async def scenario(main, c):
        async def held(**k):
            return [{"hash": rel(1)["infoHash"], "category": "other", "save_path": ""}]

        page, keys = await slow.opened(c)
        slow.monkeypatch.setattr(main.svc.qbit, "torrents", held)
        await download(c, keys)
        page = await slow.until(c, page, lambda s: (s["sending"] or {}).get("total") == 2)  # before any link is read
        assert page["search"]["sending"] == {"done": 0, "total": 2}
        for _ in range(2):
            slow.links.release()
        result = (await slow.until(c, page, lambda s: s["result"]))["search"]["result"]
        assert result["skipped"] == ["Berserk - Tome 01 [CBZ] [FR]"] and len(result["added"]) == 2
    slow.run(scenario)
