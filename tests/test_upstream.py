"""What the other services answer: limits, refusals, sign-in pages, silences. Each has its own words, none passes for
"there is nothing" and none breaks the page."""
import asyncio
import time
from collections import Counter
from types import SimpleNamespace

import httpx
import pytest
from conftest import fresh_app
from fastapi.testclient import TestClient

CSRF = {"X-Lire": "1", "X-Lire-Lang": "en"}
PAGE = httpx.Response(200, html="<!doctype html><title>Sign in</title>")
CARD = {"id": 900001, "title": "Paper Orchard", "english": "Paper Orchard", "romaji": "Paper Orchard", "synonyms": [],
        "description": "", "volumes": 6, "status": "FINISHED"}


def release(n, indexer=1, **more):
    return {"title": f"Paper Orchard - Tome {n:02d} [CBZ] [FR]", "seeders": 5, "size": 10, "infoHash": f"{n:040x}",
            "indexerId": indexer, "categories": [7030], "downloadUrl": f"http://prowlarr.test/dl/{n}", **more}


class World:
    """The services around Lire, by host name: a function of the request each, and what they were asked."""

    def __init__(self, main):
        self.main, self.calls, self.shelf = main, Counter(), [1, 2, 3]
        self.indexers = [{"id": 1, "enable": True}]
        self.releases = [release(n) for n in range(1, 7)]
        self.answers = {"prowlarr.test": self.prowlarr, "kavita.test": self.kavita,
                        "api.mangadex.org": lambda r: httpx.Response(200, json={"data": []})}
        self.sent = []

    def __call__(self, request):
        self.calls[request.url.host, request.url.path] += 1
        answer = self.answers.get(request.url.host)
        if answer is None:
            raise httpx.ConnectError("nothing listens there", request=request)
        res = answer(request)
        return httpx.Response(res.status_code, headers=res.headers, content=res.content)

    def prowlarr(self, request):
        path = request.url.path
        if path == "/api/v1/indexer":
            return httpx.Response(200, json=self.indexers)
        if path == "/api/v1/search":
            return httpx.Response(200, json=self.releases)
        if path.startswith("/dl/"):
            return httpx.Response(302, headers={"location": f"magnet:?xt=urn:btih:{int(path[4:]):040x}"})
        return httpx.Response(404)

    def kavita(self, request):
        path = request.url.path.removeprefix("/api")
        if path == "/Library/libraries":
            return httpx.Response(200, json=[{"id": 1, "name": self.main.svc.KAVITA_LIBRARY}])
        if path == "/Search/search":
            return httpx.Response(200, json={"series": [{"seriesId": 7, "name": "Paper Orchard", "libraryId": 1}]
                                             if self.shelf else []})
        if path == "/Series/volumes":
            return httpx.Response(200, json=[{"minNumber": n, "maxNumber": n, "name": str(n), "chapters": []}
                                             for n in self.shelf])
        return httpx.Response(200, json={"token": "t", "username": "reader"})

    def down(self, host):
        self.answers.pop(host)

    def scenario(self, go, user="admin"):
        """Run go(client) in one event loop, where background work can live."""
        async def run():
            with self.main.db() as con:
                uid, version = con.execute("SELECT id, session_version FROM users WHERE username = ?", (user,)).fetchone()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(self.main.app), base_url="http://t", headers=CSRF,
                                         cookies={self.main.COOKIE_PLAIN: self.main.make_session(uid, version)}) as c:
                await go(c)
        asyncio.run(run())


@pytest.fixture()
def world(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path, PROWLARR_URL="http://prowlarr.test", KAVITA_URL="http://kavita.test")
    w = World(main)
    transport = httpx.MockTransport(w)
    import readers
    for client in (main.svc.http, main.svc.kavita.client, readers.get("komga").client):  # their own hooks stay
        monkeypatch.setattr(client, "_transport", transport)
        monkeypatch.setattr(client, "_mounts", {})

    async def card(anilist_id):
        return CARD

    async def torrents(**params):
        return []

    async def add(kind, payload, save, tags, **k):
        w.sent.append(k["release"])

    monkeypatch.setattr(main.svc, "series_card", card)
    monkeypatch.setattr(main.svc.qbit, "torrents", torrents)
    monkeypatch.setattr(main.svc.qbit, "add", add)
    monkeypatch.setattr(main, "wake_scanner", lambda: None)
    main.live.SETTLE = 0
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami', 'x', 'member', 0)")
    return w


def client_for(main, username="admin", **kw):
    with main.db() as con:
        uid, version = con.execute("SELECT id, session_version FROM users WHERE username = ?", (username,)).fetchone()
    client = TestClient(main.app, headers=CSRF, **kw)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(uid, version))
    return client


def notes(main, username="admin"):
    with main.db() as con:
        return con.execute("SELECT kind, body FROM notifications WHERE user_id = (SELECT id FROM users WHERE username = ?) "
                           "ORDER BY id", (username,)).fetchall()


def answers(status=200, **kw):
    return lambda request: httpx.Response(status, **kw)


# ---------- The reason shown is the true one ----------

@pytest.mark.parametrize("answer, said", [
    (answers(429), "too many requests"),
    (answers(401), "access refused (HTTP 401)"),
    (answers(200, html="<!doctype html><title>Sign in</title>"), "sign-in page"),
    (answers(302, headers={"location": "http://sso.test/login"}), "sign-in page"),
    (answers(200, content=b""), "sign-in page"),
    (answers(503), "HTTP error 503"),
])
def test_an_indexer_search_says_what_prowlarr_answered(world, answer, said):
    world.answers["prowlarr.test"] = answer
    r = client_for(world.main).get("/api/series/900001")
    assert r.status_code == 502 and r.json()["error"] == "prowlarr_down" and r.json()["answered"] is True
    assert said in r.json()["detail"] and "not answering" not in r.json()["detail"]


def test_a_service_that_is_down_is_still_not_answering(world):
    world.down("prowlarr.test")
    r = client_for(world.main).get("/api/series/900001")
    assert r.status_code == 502 and "not answering" in r.json()["detail"] and "answered" not in r.json()


def test_a_sign_in_page_in_front_of_anilist_is_not_a_server_error(world):
    world.answers["graphql.anilist.co"] = lambda r: PAGE
    r = client_for(world.main).get("/api/search?q=paper")
    assert r.status_code == 502 and "AniList" in r.json()["detail"] and "sign-in page" in r.json()["detail"]


@pytest.mark.parametrize("link, said", [
    (answers(429), "too many requests"), (answers(403), "access refused (HTTP 403)"), (answers(404), "HTTP error 404"),
])
def test_a_download_link_refused_by_the_indexer_says_why(world, link, said):
    client = client_for(world.main)
    page = client.get("/api/series/900001").json()
    whole = world.prowlarr
    world.answers["prowlarr.test"] = lambda r: link(r) if r.url.path.startswith("/dl/") else whole(r)
    res = client.post("/api/series/900001/grab", json={"keys": [page["plan"]["picks"][0]["key"]]}).json()
    assert not res["added"] and said in res["errors"][0]["error"] and "indexer" in res["errors"][0]["error"]


def test_a_download_client_that_fails_is_not_the_indexers_fault(world, monkeypatch):
    client = client_for(world.main)
    page = client.get("/api/series/900001").json()

    async def cut(*a, **k):
        raise httpx.ReadError("connection reset")
    monkeypatch.setattr(world.main.svc.qbit, "add", cut)
    res = client.post("/api/series/900001/grab", json={"keys": [page["plan"]["picks"][0]["key"]]}).json()
    assert "download client" in res["errors"][0]["error"] and "connection was cut" in res["errors"][0]["error"]


# ---------- Settings > Test reads the answer ----------

REAL = {"prowlarr": {"appName": "Prowlarr", "version": "2.0.1"}, "kavita": {"username": "a", "token": "t"},
        "komga": {"id": "1", "email": "a@home.test"}}


@pytest.mark.parametrize("service", REAL)
def test_the_test_button_wants_the_service_itself(world, service):
    client, url = client_for(world.main), {"url": "http://box.test", "secret": "k"}
    ask = lambda: client.post(f"/api/admin/settings/test/{service}", json=url).json()  # noqa: E731
    lists = ("/Users", "/libraries")  # what a reader is asked next: its rights, its libraries
    world.answers["box.test"] = lambda r: httpx.Response(200, json=[] if r.url.path.endswith(lists) else {
        **REAL[service], "roles": ["ADMIN"]})
    assert ask()["ok"] is True
    for wrong in (lambda r: PAGE, answers(200, json={"status": "UP"}), answers(200, json=[]), answers(200, content=b"")):
        world.answers["box.test"] = wrong
        res = ask()
        assert res["ok"] is False and res["detail"] == "not_service" and "sign-in page" in res["error"]
    world.answers["box.test"] = answers(429)
    assert ask()["detail"] == "not_service" and "too many requests" in ask()["error"]
    world.answers["box.test"] = answers(401)
    assert ask()["detail"] == "key_refused"
    world.down("box.test")
    assert ask() == {"ok": False, "detail": "unreachable", "error": "ConnectError"}


def test_another_servarr_on_the_port_is_not_prowlarr(world):
    world.answers["box.test"] = answers(200, json={"appName": "Otherr", "version": "4.0"})
    res = client_for(world.main).post("/api/admin/settings/test/prowlarr", json={"url": "http://box.test"}).json()
    assert res["ok"] is False and res["detail"] == "not_service"


@pytest.mark.parametrize("version, login, ok", [
    ("v5.0.2", "Ok.", True), ("5.1.0", "", True), ("<!doctype html>", "<!doctype html>", False), ("hello", "Ok.", False)])
def test_the_qbittorrent_test_reads_a_version(world, monkeypatch, version, login, ok):
    def box(request):
        return httpx.Response(200, text=login if request.url.path.endswith("/login") else version)
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(**kw, transport=httpx.MockTransport(box)))
    res = client_for(world.main).post("/api/admin/settings/test/qbittorrent", json={"url": "http://box.test"}).json()
    assert res["ok"] is ok and (ok or res["detail"] == "not_service")


# ---------- Too many requests: asked again, in the background, for a while ----------

@pytest.fixture()
def naps(world, monkeypatch):
    slept = []

    async def sleep(seconds, *a):
        slept.append(seconds)
    monkeypatch.setattr(world.main.svc, "asyncio", SimpleNamespace(**{**vars(asyncio), "sleep": sleep}))
    return slept


def busy_link(world, refusals, **headers):
    left = [refusals]

    def link(request):
        if left[0]:
            left[0] -= 1
            return httpx.Response(429, headers=headers)
        return httpx.Response(302, headers={"location": "magnet:?xt=urn:btih:" + "a" * 40})
    world.answers["prowlarr.test"] = link


def fetch(world, patient=True, seconds=300):
    async def go():
        world.main.svc.patient.set(patient)
        return await world.main.svc.fetch_patiently("http://prowlarr.test/dl/1", time.monotonic() + seconds)
    return asyncio.run(go())


def test_a_link_is_asked_again_when_the_indexer_allows_it(world, naps):
    busy_link(world, 2, **{"retry-after": "7"})
    assert fetch(world)[0] == "magnet" and naps == [7, 7]
    naps.clear()
    busy_link(world, 1)  # it gives no time
    assert fetch(world)[0] == "magnet" and naps == [world.main.svc.PAUSE]


@pytest.mark.parametrize("refusals, header, patient, seconds, asked", [
    (9, "2", True, 300, 3),     # it never gives in: a bounded number of tries
    (1, "3600", True, 300, 1),  # an hour: said at once, not waited for
    (1, "30", True, 10, 1),     # the batch has no such time left
    (1, "2", False, 300, 1),    # somebody waits for the page
])
def test_a_link_is_not_asked_for_ever(world, naps, refusals, header, patient, seconds, asked):
    busy_link(world, refusals, **{"retry-after": header})
    with pytest.raises(httpx.HTTPStatusError):
        fetch(world, patient, seconds)
    assert world.calls["prowlarr.test", "/dl/1"] == asked and len(naps) == asked - 1


def test_a_refusal_is_never_asked_again(world, naps):
    world.answers["prowlarr.test"] = answers(403)
    with pytest.raises(httpx.HTTPStatusError):
        fetch(world)
    assert world.calls["prowlarr.test", "/dl/1"] == 1 and not naps


def test_retry_after_is_a_number_or_a_date(world):
    from email.utils import formatdate

    import upstream
    said = lambda v: upstream.retry_after(httpx.Response(429, headers={"retry-after": v} if v else {}))  # noqa: E731
    assert said("12") == 12 and said("") is None and said("soon") is None
    assert 25 < said(formatdate(time.time() + 30, usegmt=True)) <= 30 and said(formatdate(0, usegmt=True)) == 0


# ---------- MangaDex: only real answers are kept ----------

def french(request):
    return httpx.Response(200, json={"data": [{"attributes": {
        "links": {"al": "900001"}, "title": {"en": "Paper Orchard"}, "altTitles": [{"fr": "Le Verger de papier"}],
        "description": {}}}]})


def test_a_failed_mangadex_answer_is_not_remembered(world):
    svc, fine = world.main.svc, world.answers["api.mangadex.org"]
    for bad in (answers(429), answers(500), lambda r: PAGE):
        world.answers["api.mangadex.org"] = bad
        with pytest.raises(httpx.HTTPError):
            asyncio.run(svc.french_titles(CARD))
    world.answers["api.mangadex.org"] = french
    assert "Le Verger de papier" in asyncio.run(svc.french_titles(CARD))[0]
    world.answers["api.mangadex.org"] = fine  # a real answer is kept
    assert "Le Verger de papier" in asyncio.run(svc.french_titles(CARD))[0]


def test_no_mangadex_entry_is_remembered_for_a_day(world):
    svc = world.main.svc
    assert asyncio.run(svc.french_titles(CARD))[0] == []
    asked = sum(world.calls.values())
    world.answers["api.mangadex.org"] = french  # added there meanwhile
    assert asyncio.run(svc.french_titles(CARD))[0] == [] and sum(world.calls.values()) == asked
    at, found = svc._mangadex_cache[CARD["id"]]
    svc._mangadex_cache[CARD["id"]] = (at - svc.MANGADEX_NONE - 1, found)
    assert "Le Verger de papier" in asyncio.run(svc.french_titles(CARD))[0]


def test_a_mangadex_outage_does_not_break_or_freeze_the_page(world):
    client = client_for(world.main)
    world.answers["api.mangadex.org"] = answers(500)
    page = client.get("/api/series/900001")
    assert page.status_code == 200 and page.json()["fr"] == []
    world.answers["api.mangadex.org"] = french
    assert client.get("/api/series/900001?refresh=true").json()["fr"][0] == "Le Verger de papier"


def test_a_series_owned_under_its_french_title_is_not_downloaded_again(world):
    """MangaDex fails on the very first visit: under the names left, the reader holds nothing."""
    client, whole = client_for(world.main), world.kavita
    world.shelf = [1, 2, 3, 4, 5, 6]

    def reader(request):  # knows the series by its French title only
        if request.url.path.endswith("/Search/search"):
            named = request.url.params["queryString"] == "Le Verger de papier"
            return httpx.Response(200, json={"series": [{"seriesId": 7, "name": "Le Verger de papier", "libraryId": 1}]
                                             if named else []})
        return whole(request)
    world.answers["kavita.test"] = reader
    world.answers["api.mangadex.org"] = answers(429)
    page = client.get("/api/series/900001").json()
    assert page["plan"]["picks"] == [] and "MangaDex" in page["reader_unknown"] and "Kavita" not in page["reader_unknown"]
    assert client.post("/api/servarr/follow", json={"kind": "manga", "ref": "900001"}).status_code == 502
    world.answers["api.mangadex.org"] = french
    page = client.get("/api/series/900001?refresh=true").json()
    assert page["reader_unknown"] is None and page["counts"]["owned"] == 6
    world.answers["api.mangadex.org"] = answers(429)
    world.main.svc._mangadex_cache.clear()  # a restart; its owned volumes are found under any name: they count
    world.answers["kavita.test"], world.shelf = whole, [1, 2]
    page = client.get("/api/series/900001?refresh=true").json()
    assert page["reader_unknown"] is None and page["plan"]["label"] == "3-6"


# ---------- Prowlarr results by pages ----------

def paged(world, sizes, supports=True):
    """The indexer gives a page of sizes[0] results, then sizes[1]..."""
    world.indexers = [{"id": 1, "enable": True, "supportsPagination": supports}]
    asked = []

    def prowlarr(request):
        if request.url.path == "/api/v1/indexer":
            return httpx.Response(200, json=world.indexers)
        asked.append(offset := int(request.url.params.get("offset", 0)))
        page = offset // 100
        return httpx.Response(200, json=[release(offset + n + 1) for n in range(sizes[page] if page < len(sizes) else 0)])
    world.answers["prowlarr.test"] = prowlarr
    return asked


@pytest.mark.parametrize("sizes, supports, offsets, cut", [
    ([40], True, [0], False),                          # all there is
    ([100, 30], True, [0, 100], False),                # a second page, the last one
    ([95, 0], True, [0, 100], False),                  # Prowlarr dropped a few itself: still a full page
    ([100] * 9, True, [0, 100, 200, 300, 400], True),  # endless: stops, and says so
    ([100, 100], False, [0], True),                    # no pages there: asking again would bring nothing
    ([50], False, [0], True),                          # the page size of many sites
    ([49], False, [0], False),
])
def test_results_are_read_by_pages_where_the_indexer_has_them(world, sizes, supports, offsets, cut):
    asked = paged(world, sizes, supports)
    found = asyncio.run(world.main.svc.prowlarr_search("paper orchard", None, 1))
    assert asked == offsets and found.cut is cut
    assert len(found) == sum(sizes[:len(offsets)]) == len({r["infoHash"] for r in found})


def test_a_failed_second_page_keeps_the_first(world):
    paged(world, [100])
    first = world.answers["prowlarr.test"]
    world.answers["prowlarr.test"] = lambda r: httpx.Response(429) if r.url.params.get("offset") else first(r)
    found = asyncio.run(world.main.svc.prowlarr_search("paper orchard", None, 1))
    assert len(found) == 100 and found.cut


def test_the_latest_uploads_are_one_page(world):
    asked = paged(world, [100, 100])
    asyncio.run(world.main.svc.prowlarr_search(""))
    assert asked == [0]


def test_the_page_says_when_a_list_looks_cut(world):
    client = client_for(world.main)
    paged(world, [100], supports=False)
    assert client.get("/api/series/900001").json()["cut"] is True
    paged(world, [6], supports=False)
    assert client.get("/api/series/900001?refresh=true").json()["cut"] is False


# ---------- A reader that does not say what it holds ----------

def silences(world):
    """The ways an index reader fails to answer, its library id known from before or not."""
    return {"stopped": lambda: world.down("kavita.test"),
            "sign-in page": lambda: world.answers.update({"kavita.test": lambda r: PAGE}),
            "error": lambda: world.answers.update({"kavita.test": answers(500)}),
            "key refused": lambda: world.answers.update({"kavita.test": answers(401)})}


@pytest.mark.parametrize("silence", ["stopped", "sign-in page", "error", "key refused"])
@pytest.mark.parametrize("fresh", [False, True])
def test_a_silent_reader_never_owns_nothing(world, silence, fresh):
    main, client = world.main, client_for(world.main)
    page = client.get("/api/series/900001").json()
    assert page["counts"]["owned"] == 3 and page["plan"]["label"] == "4-6" and not page["reader_unknown"]
    keys = [r["key"] for r in page["plan"]["picks"]]
    silences(world)[silence]()
    if fresh:
        main.svc.kavita.libraries.clear()
    page = client.get("/api/series/900001?refresh=true").json()
    assert page["counts"]["owned"] == 3 and page["plan"]["picks"] == []  # last known, and nothing chosen on it
    assert "Kavita" in page["reader_unknown"] and "nothing is chosen" in page["reader_unknown"]
    assert len([r for r in page["others"] if r["state"] == "available"]) == 6  # still there to pick by hand
    res = client.post("/api/series/900001/grab", json={"keys": keys})
    status, code = (409, "kavita_refused") if silence == "key refused" else (502, "kavita_down")
    assert res.status_code == status and res.json()["error"] == code and not world.sent
    assert client.post("/api/servarr/follow", json={"kind": "manga", "ref": "900001"}).status_code == status


def test_get_everything_is_refused_with_the_reason(world, monkeypatch):
    async def go(c):
        await c.get("/api/series/900001")
        world.down("kavita.test")
        gate, search = asyncio.Event(), world.main.svc.prowlarr_search

        async def later(*a, **k):
            await gate.wait()
            return await search(*a, **k)
        monkeypatch.setattr(world.main.svc, "prowlarr_search", later)
        page = (await c.get("/api/series/900001?refresh=true&progressive=true")).json()
        assert page["search"]["running"]
        assert (await c.post("/api/live/manga/900001/want", json={"lang": "fr"})).status_code == 200
        gate.set()
        while page["search"]["running"] or page["search"]["wanted"]:
            page = (await c.get(f"/api/live/manga/900001?since={page['search']['rev']}")).json()
        assert not world.sent and "Kavita" in page["search"]["result"]["errors"][0]["error"]
    world.scenario(go)
    assert [(k, "Kavita" in body) for k, body in notes(world.main)] == [("not_sent", True)]


def test_the_monitor_takes_nothing_while_the_reader_is_silent(world):
    main = world.main
    import monitor
    client = client_for(main)
    client.get("/api/series/900001")
    sid = client.post("/api/servarr/follow", json={"kind": "manga", "ref": "900001"}).json()["follow"]["id"]
    asyncio.run(monitor.refresh_series(monitor.one_series(sid)))
    assert {v["number"] for v in monitor.volume_rows(sid) if v["has_file"]} == {1, 2, 3}
    for silence in silences(world).values():
        silence()
        with pytest.raises((httpx.HTTPError, main.ServiceDown)):
            asyncio.run(monitor.refresh_series(monitor.one_series(sid)))
        assert {v["number"] for v in monitor.volume_rows(sid) if v["has_file"]} == {1, 2, 3}
        world.answers["kavita.test"] = world.kavita
    world.down("kavita.test")
    asyncio.run(monitor.search_pass(limit=None, gap=0))
    assert not world.sent


def test_after_a_restart_the_last_refresh_is_what_is_known(world):
    import monitor
    main, client = world.main, client_for(world.main)
    client.get("/api/series/900001")
    sid = client.post("/api/servarr/follow", json={"kind": "manga", "ref": "900001"}).json()["follow"]["id"]
    asyncio.run(monitor.refresh_series(monitor.one_series(sid)))
    main.last_owned.clear()
    world.down("kavita.test")
    assert client.get("/api/series/900001?refresh=true").json()["counts"]["owned"] == 3


@pytest.mark.parametrize("first_install", [True, False])
def test_a_reader_that_answers_nothing_still_plans(world, first_install):
    """A new series, or a reader without any library yet: "nothing" is its answer."""
    world.shelf = []
    if first_install:
        whole = world.kavita
        world.answers["kavita.test"] = lambda r: (httpx.Response(200, json=[]) if r.url.path.endswith("/libraries")
                                                  else whole(r))
    page = client_for(world.main).get("/api/series/900001").json()
    assert page["reader_unknown"] is None and page["counts"]["owned"] == 0 and page["plan"]["label"] == "1-6"


# ---------- Search limit and proxies ----------

def test_only_searches_and_refreshes_count_in_the_search_limit(world, monkeypatch):
    import monitor
    client = client_for(world.main)
    client.get("/api/series/900001")
    sid = client.post("/api/servarr/follow", json={"kind": "manga", "ref": "900001"}).json()["follow"]["id"]
    for _ in range(60):  # a page that follows a search, the list of series
        assert client.get(f"/api/servarr/series/{sid}").status_code == 200
        assert client.get("/api/servarr/series").status_code == 200
    assert client.post(f"/api/servarr/series/{sid}", json={"monitored": True}).status_code == 200

    async def found(s, *a):
        return {"at": 0, "grabbed": [], "upgraded": [], "review": [], "missing": [], "error": None}
    monkeypatch.setattr(monitor, "search_series", found)
    tries = [client.post(f"/api/servarr/series/{sid}/search", json={}).status_code for _ in range(41)]
    assert tries == [200] * 40 + [429]
    assert client.get(f"/api/servarr/series/{sid}").status_code == 200  # and the reading goes on


def proxy_items(client):
    return [i for i in client.get("/api/admin/system/health").json()["items"] if i["code"] == "proxy_untrusted"]


def test_a_proxy_that_is_not_declared_is_reported_and_the_lock_out_stays(world):
    main = world.main
    outside = client_for(main, client=("192.0.2.7", 40000))
    assert proxy_items(outside) == []  # no forwarding header: a browser of the local network
    outside.get("/api/session", headers={"X-Real-IP": "198.51.100.4"})
    assert proxy_items(outside) == [{"level": "warning", "code": "proxy_untrusted", "params": {"address": "192.0.2.7"}}]
    tries = [outside.post("/api/login", json={"username": "ami", "password": "no"},
                          headers={"X-Real-IP": f"198.51.100.{n}"}).status_code for n in range(9)]
    assert tries[-1] == 429  # a header anyone can write does not lift the protection
    main.untrusted_proxies["192.0.2.7"] -= 2 * 86400
    assert proxy_items(client_for(main)) == []  # fixed, or gone for a day


def test_a_declared_proxy_is_not_reported(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path, TRUSTED_PROXIES="127.0.0.0/8,192.0.2.0/24")
    client = client_for(main, client=("192.0.2.7", 40000))
    client.get("/api/session", headers={"X-Real-IP": "198.51.100.4"})
    assert proxy_items(client) == []
