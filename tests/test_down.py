import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

CARD = {"id": 30002, "title": "Berserk", "english": "Berserk", "romaji": "Kenpuu Denki Berserk", "synonyms": [],
        "description": "", "volumes": 43, "status": "RELEASING"}


def refuse(request):
    raise httpx.ConnectError("nothing listens there")


@pytest.fixture()
def api(app_module, monkeypatch):  # noqa: F811
    main = app_module

    async def card(anilist_id):
        return CARD

    async def no_titles(c):
        return [], None

    async def no_synopsis(c):
        return ""

    async def nothing_owned(entry, lang="fr"):
        return set(), set(), {}, {}

    async def web():
        return "http://kavita.test"

    monkeypatch.setattr(main.svc, "series_card", card)
    monkeypatch.setattr(main.svc, "french_titles", no_titles)
    monkeypatch.setattr(main.svc, "french_synopsis", no_synopsis)
    monkeypatch.setattr(main.svc, "kavita_web_base", web)
    monkeypatch.setattr(main, "ownership", nothing_owned)
    client = TestClient(main.app, headers={"X-Lire": "1", "X-Lire-Lang": "en"})
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(1, 1))
    return main, client, monkeypatch


def test_qbittorrent_down_is_a_502_with_its_code(api):
    main, client, monkeypatch = api
    main.svc.qbit.ensure()  # the qBittorrent of QBIT_URL became the first download client
    monkeypatch.setattr(main.svc.qbit.first("qbittorrent"), "client",
                        httpx.AsyncClient(base_url="http://qbit.test/api/v2", transport=httpx.MockTransport(refuse)))
    r = client.get("/api/downloads")
    assert r.status_code == 502
    assert r.json() == {"detail": "The download client is not answering (qBittorrent, ConnectError).",
                        "error": "qbittorrent_down"}
    assert r.headers["x-content-type-options"] == "nosniff"


def test_qbittorrent_server_error_or_refused_login_counts_as_down(api):
    main, _, _ = api
    for status in (500, 403):
        qbit = main.svc.Qbit()
        qbit.client = httpx.AsyncClient(base_url="http://qbit.test/api/v2",
                                        transport=httpx.MockTransport(lambda request: httpx.Response(status)))
        with pytest.raises(main.svc.QbitDown):
            asyncio.run(qbit.torrents())


def test_prowlarr_down_is_not_an_empty_result(api):
    main, client, monkeypatch = api

    async def down(term):
        raise httpx.ConnectError("nothing listens there")

    monkeypatch.setattr(main.svc, "prowlarr_search", down)
    for path in ("/api/series/30002", "/api/comics?q=asterix"):
        r = client.get(path)
        assert r.status_code == 502 and r.json()["error"] == "prowlarr_down", path
    assert 30002 not in main.cache


def test_some_failed_searches_flag_the_result_as_partial(api):
    main, client, monkeypatch = api

    async def flaky(term):
        if term != "Berserk":
            raise httpx.ReadTimeout("slow indexer")
        return [{"title": "Berserk - Tome 01 [CBZ] [FR]", "seeders": 5, "size": 1, "infoHash": "a" * 40,
                 "indexerId": 1, "categories": [7030], "downloadUrl": "http://prowlarr.test/1"}]

    monkeypatch.setattr(main.svc, "prowlarr_search", flaky)
    r = client.get("/api/series/30002")
    assert r.status_code == 200 and r.json()["partial"] is True and r.json()["found"] == 1

    async def fine(term):
        return []

    monkeypatch.setattr(main.svc, "prowlarr_search", fine)
    assert client.get("/api/series/30002?refresh=true").json()["partial"] is False


def test_kavita_and_unhandled_upstream_errors_carry_a_code(api):
    main, client, monkeypatch = api

    async def down(*a, **k):
        raise httpx.ConnectError("nothing listens there")

    monkeypatch.setattr(main.svc.kavita, "volumes", down)
    r = client.get("/api/library/3/volumes")
    assert r.status_code == 502 and r.json() == {"detail": "Kavita is not answering (ConnectError).", "error": "kavita_down"}
    monkeypatch.setattr(main.svc.qbit, "torrents", down)
    r = client.get("/api/downloads")
    assert r.status_code == 502 and r.json()["error"] == "upstream_down"
