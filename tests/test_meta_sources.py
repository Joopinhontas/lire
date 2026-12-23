"""Metadata sources of books, audiobooks and magazines (meta.py and its clients), on answers recorded from the real
services on 2026-12-12 (tests/fixtures/meta/; Google Books refuses keyless requests, so its file follows the
documented volume shape with made-up books). No network: every request goes to a mock that also checks Lire
names itself."""
import asyncio
import json
import time
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

FIXTURES = Path(__file__).parent / "fixtures" / "meta"
UA = "Lire (+https://github.com/Joopinhontas/lire)"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def run(coro):
    return asyncio.run(coro)


class Sources:
    """Answers each source's endpoints from the recorded files and keeps every request."""

    def __init__(self):
        self.calls, self.down = [], set()

    def __call__(self, request: httpx.Request):
        assert request.headers["user-agent"] == UA
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        host, path = request.url.host, request.url.path
        self.calls.append((host, path, q))
        if host in self.down:
            return httpx.Response(503, text="<html>busy</html>")
        if host == "openlibrary.org":
            if path == "/search.json":
                return httpx.Response(200, json=load("ol_author_new.json" if "author_key" in q else "ol_search.json"))
            files = {"/search/authors.json": "ol_search_authors.json", "/works/OL27482W.json": "ol_work.json",
                     "/works/OL27482W/editions.json": "ol_editions.json", "/authors/OL26320A.json": "ol_author.json",
                     "/authors/OL26320A/works.json": "ol_author_works.json"}
            return httpx.Response(200, json=load(files[path])) if path in files else httpx.Response(404, json={})
        if host == "www.wikidata.org":
            if q["action"] == "wbsearchentities":
                return httpx.Response(200, json=load("wd_search.json"))
            known = {**load("wd_entity.json")["entities"], **load("wd_labels.json")["entities"]}
            ids = q["ids"].split("|")
            return httpx.Response(200, json={"entities": {i: known.get(i, {"id": i, "missing": ""}) for i in ids},
                                             "success": 1})
        if host == "www.googleapis.com":
            return httpx.Response(200, json=load("gb_volumes.json"))
        if host == "gutendex.com":
            return httpx.Response(200, json=load("gutendex.json"))
        if host == "librivox.org":
            if q.get("title") == "^nothing at all":
                return httpx.Response(404, json={"error": "Audiobooks could not be found"})
            return httpx.Response(200, json=load("librivox_author.json" if "author" in q else "librivox_title.json"))
        return httpx.Response(404)


@pytest.fixture()
def sources(app_module, monkeypatch):
    import meta
    fake = Sources()
    monkeypatch.setattr(meta, "client", httpx.AsyncClient(transport=httpx.MockTransport(fake), follow_redirects=True,
                                                          headers={"User-Agent": meta.USER_AGENT}))
    monkeypatch.setattr(meta, "PACE", {})  # no waiting here: the pace has its own test
    monkeypatch.setattr(meta, "DEFAULT_PACE", 0.0)
    meta._next.clear()
    return app_module, meta, fake


def test_open_library_works_editions_and_authors(sources):
    main, meta, fake = sources
    import openlibrary as ol
    found = run(ol.search_works("the hobbit", "fr"))
    hobbit = found[0]
    assert (hobbit["ref"], hobbit["title"], hobbit["edition_title"], hobbit["year"]) == (
        "OL27482W", "The Hobbit", "Bilbo le Hobbit", 1937)
    assert hobbit["authors"] == [{"ref": "OL26320A", "name": "J.R.R. Tolkien"}]
    assert hobbit["cover"] == "https://covers.openlibrary.org/b/id/14627509-L.jpg"
    assert fake.calls[0][2]["lang"] == "fr" and "editions.title" in fake.calls[0][2]["fields"]
    work = run(ol.work("OL27482W"))
    assert work["authors"] == ["OL26320A"] and work["description"].startswith("The Hobbit is a tale")  # a {value} dict
    assert work["year"] == 1938
    eds = run(ol.editions("OL27482W"))
    assert eds["total"] == 483
    assert eds["langs"]["fr"]["title"] == "Bilbo le Hobbit"  # the audio CD edition does not count
    assert eds["langs"]["de"]["title"] == "Der Hobbit" and eds["langs"]["es"]["title"] == "El hobbit"
    assert "9782267013177" in eds["langs"]["fr"]["isbn13"]
    authors = run(ol.search_authors("tolkien"))
    assert [a["ref"] for a in authors][:1] == ["OL2623360A"]  # Open Library ranks Christopher first
    tolkien = run(ol.author("OL26320A"))
    assert tolkien["name"] == "J.R.R. Tolkien" and tolkien["wikidata"] == "Q892"
    assert tolkien["photo"] == "https://covers.openlibrary.org/a/id/6155606-M.jpg" and tolkien["bio"]
    works = run(ol.author_works("OL26320A"))
    assert works[0] == {"ref": "OL27448W", "title": "The Lord of the Rings",
                        "cover": "https://covers.openlibrary.org/b/id/14625765-L.jpg", "year": 2001}
    newest = run(ol.author_newest("OL26320A", "fr"))
    assert newest[0]["edition_title"] == "Beren et Lúthien" and newest[0]["year"] == 2017
    assert fake.calls[-1][2]["language"] == "fre" and fake.calls[-1][2]["sort"] == "new"
    assert run(ol.work("../etc")) is None and run(ol.author("OL1W")) is None  # refs are checked before any request
    before = len(fake.calls)
    run(ol.search_works("the hobbit", "fr"))
    run(ol.editions("OL27482W"))
    assert len(fake.calls) == before  # cached


def test_google_books_uses_the_settings_key_without_caching_or_logging_it(sources, caplog):
    main, meta, fake = sources
    import googlebooks as gb
    import settings as conf
    conf.put({"lists.google_books_key": "AIza-test-key-123"})  # made up, gitleaks:allow
    vols = run(gb.volumes('intitle:"Le Royaume des Brumes"', lang="fr"))
    assert fake.calls[-1][2]["key"] == "AIza-test-key-123" and fake.calls[-1][2]["langRestrict"] == "fr"
    pre = vols[0]
    assert (pre["published"], pre["isbn13"], pre["isbn10"], pre["pages"]) == ("2027-03-04", "9782000000019",
                                                                            "2000000011", 412)
    assert pre["cover"].startswith("https://books.google.com/")
    assert run(gb.describe("Le Royaume des Brumes", "Claire Vautrin", "fr"))["id"] == "gbVolume0001"  # has a text
    assert 'inauthor:"Vautrin"' in fake.calls[-1][2]["q"]
    newest = run(gb.newest_by_author("Claire Vautrin", "fr"))
    assert [v["published"] for v in newest] == ["2027-03-04", "2025-10-01", "2019"]
    assert fake.calls[-1][2]["orderBy"] == "newest"
    assert run(gb.by_isbn("978-2-00-000001-9"))["id"] == "gbPreOrder01"
    fake.down.add("www.googleapis.com")
    assert run(gb.volumes("isbn:0000000000")) is None
    with main.db() as con:
        keys = [r[0] for r in con.execute("SELECT key FROM release_dates")]
    assert keys and not any("AIza" in k for k in keys)
    assert "AIza" not in caplog.text


def test_wikidata_finds_magazines_only_with_their_card_fields(sources):
    main, meta, fake = sources
    import wikidata as wd
    found = run(wd.search("2600", "en"))
    assert [m["ref"] for m in found] == ["Q219293"]  # the number 2600 is not a periodical
    mag = found[0]
    assert mag == {"ref": "Q219293", "title": "2600: The Hacker Quarterly", "aliases": ["2600", "2600 Magazine"],
                   "issn": ["0749-3851"], "publisher": "Eric Corley", "cadence_days": 91,
                   "website": "https://www.2600.com", "feed": "https://www.2600.com/rss.xml", "lang": "en",
                   "logo": "https://commons.wikimedia.org/wiki/Special:FilePath/2600_van.jpg?width=300"}
    entity_calls = [c for c in fake.calls if c[2].get("action") == "wbgetentities"]
    assert {"Q11187340", "Q219293"} <= set(entity_calls[0][2]["ids"].split("|"))  # every candidate in one request
    assert entity_calls[-1][2]["ids"] == "Q768414"  # publisher labels in one more request
    assert run(wd.entity("Q219293", "en"))["cadence_days"] == 91
    assert run(wd.entity("Q11187340", "en")) is None and run(wd.entity("drop table", "en")) is None


def test_wikidata_reads_ranks_and_units():
    import wikidata as wd

    def claim(value, rank="normal"):
        return {"rank": rank, "mainsnak": {"snaktype": "value", "datavalue": {"value": value}}}
    week = {"amount": "+2", "unit": "http://www.wikidata.org/entity/Q23387"}
    entity = {"claims": {"P2896": [claim({"amount": "+1", "unit": "http://www.wikidata.org/entity/Q5151"}, "deprecated"),
                                   claim(week)],
                         "P856": [claim("http://old.example"), claim("https://new.example", "preferred")]}}
    assert wd.cadence_days(entity) == 14 and wd.values(entity, "P856") == ["https://new.example"]
    assert wd.cadence_days({"claims": {"P2896": [claim({"amount": "+3", "unit": "1"})]}}) is None


def test_gutendex_and_librivox_free_books(sources):
    main, meta, fake = sources
    import gutendex
    import librivox
    books = run(gutendex.by_ids([1184, 17989]))
    assert [(b["id"], b["langs"], b["authors"][0]) for b in books] == [
        (1184, ["en"], "Alexandre Dumas"), (17989, ["fr"], "Alexandre Dumas")]
    assert books[1]["epub"] == "https://www.gutenberg.org/ebooks/17989.epub3.images"
    found = run(gutendex.search("dumas monte", "fr"))
    assert found[0]["downloads"] >= found[-1]["downloads"] and fake.calls[-1][2]["languages"] == "fr"
    assert gutendex.book({"formats": {"application/epub+zip": "x"}, "copyright": True}) is None
    marked = {"title": "Lucifer : $b roman\r\nmoderne", "formats": {"application/epub+zip": "x"}, "copyright": False}
    assert gutendex.book(marked)["title"] == "Lucifer : roman moderne"
    assert gutendex.title("$b Price: 5 $ only") == "Price: 5 $ only"
    audio = run(librivox.search(title="count of monte"))
    assert audio[0]["title"] == "Count of Monte Cristo" and audio[0]["lang"] == "en" and audio[0]["seconds"] == 178995
    assert audio[0]["zip"].startswith("https://archive.org/") and audio[0]["authors"] == ["Alexandre Dumas"]
    assert fake.calls[-1][2]["title"] == "^count of monte"
    by_author = run(librivox.search(author="Alexandre Dumas"))
    assert fake.calls[-1][2]["author"] == "Dumas" and by_author
    assert all(b["lang"] == "fr" for b in run(librivox.search(author="Alexandre Dumas", lang="fr")))
    assert run(librivox.search(title="nothing at all")) == []  # LibriVox answers 404 when nothing matches


def test_a_source_down_is_remembered_for_an_hour_only(sources):
    main, meta, fake = sources
    import openlibrary as ol
    fake.down.add("openlibrary.org")
    assert run(ol.work("OL27482W")) is None
    calls = len(fake.calls)
    assert run(ol.work("OL27482W")) is None and len(fake.calls) == calls  # not asked again at once
    fake.down.clear()
    with main.db() as con:
        con.execute("UPDATE release_dates SET fetched_at = ?", (time.time() - meta.FAILED_TTL - 1,))
    assert run(ol.work("OL27482W"))["title"] == "The Hobbit"


def test_requests_to_one_host_keep_their_pace(app_module, monkeypatch):
    import meta
    now, waits = [100.0], []

    async def fake_sleep(seconds):
        waits.append(round(seconds, 2))
        now[0] += seconds
    monkeypatch.setattr(meta, "clock", lambda: now[0])
    monkeypatch.setattr(meta, "sleep", fake_sleep)
    meta._next.clear()

    stamps = []

    async def one(host):
        await meta.turn(host)
        stamps.append((host, round(now[0], 2)))

    async def burst():
        await asyncio.gather(*(one("openlibrary.org") for _ in range(3)), one("www.wikidata.org"))
    run(burst())
    assert [t for h, t in stamps if h == "openlibrary.org"] == [100.0, 100.35, 100.7]  # one pace apart
    assert len(waits) == 2  # Wikidata did not wait for Open Library
    run(meta.turn("librivox.org"))
    run(meta.turn("librivox.org"))
    assert waits[-1] == 1.0
