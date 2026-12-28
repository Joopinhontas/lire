"""A list kept in another tool: read whatever its columns are called, grouped by work, named by the catalogues, then
followed after the volumes already owned. Nothing is followed before the reader says so."""
import asyncio
import gzip
import json

import httpx
import pytest
from conftest import fresh_app
from fastapi.testclient import TestClient

CSRF = {"X-Lire": "1"}
MAL = b"""<?xml version="1.0"?><myanimelist><manga><manga_mangadb_id>11</manga_mangadb_id><manga_title><![CDATA[Hana Saga]]>
</manga_title><manga_volumes>0</manga_volumes><my_read_volumes>7</my_read_volumes><my_status>Reading</my_status></manga>
<manga><manga_mangadb_id>12</manga_mangadb_id><manga_title><![CDATA[Kumo]]></manga_title><manga_volumes>9</manga_volumes>
<my_read_volumes>0</my_read_volumes><my_status>Completed</my_status></manga><manga><manga_mangadb_id>13</manga_mangadb_id>
<manga_title><![CDATA[Later]]></manga_title><manga_volumes>3</manga_volumes><my_read_volumes>0</my_read_volumes>
<my_status>Plan to Read</my_status></manga></myanimelist>"""


@pytest.fixture()
def li(app_module):
    import list_import
    return list_import


def brief(li, data, **kw):
    return [(i["title"], i["want"], i["have"], i["status"]) for i in li.grouped(li.parse_list(data), **kw)]


def test_reading_list_export(li):
    want = [("Hana Saga", "manga", 7, "have"), ("Kumo", "manga", 9, "have"), ("Later", "manga", 0, "wish")]
    assert brief(li, MAL) == want
    assert brief(li, gzip.compress(MAL)) == want
    assert [i["mal"] for i in li.grouped(li.parse_list(MAL))] == [11, 12, 13]


def test_tables_whatever_the_columns(li):
    goodreads = (b'Book Id,Title,Author,ISBN,ISBN13,Exclusive Shelf,Owned Copies\n'
                 b'1,"Le Grand Livre (Saga, #1)",Jean Fictif,"=""2000000000""","=""9782000000000""",read,0\n'
                 b'2,"Hana Saga, Vol. 1: Debut (Hana Saga, #1)",X,"=""""","=""""",read,0\n'
                 b'3,"Hana Saga, Vol. 2 (Hana Saga, #2)",X,"=""""","=""""",read,0\n'
                 b'4,"Un Autre",Jane Fake,"=""""","=""""",to-read,0\n')
    items = li.grouped(li.parse_list(goodreads))
    assert [(i["title"], i["have"], i["status"]) for i in items] == [
        ("Le Grand Livre", 0, "have"), ("Hana Saga", 2, "have"), ("Un Autre", 0, "wish")]
    assert items[0]["isbn"] == "9782000000000" and [b["title"] for b in items[1]["books"]][0].startswith("Hana Saga, Vol. 1")
    french = "Titre;Auteur;Tome;Statut;Type\nÉté;A;3;Lu;Manga\nÉté;A;4;Lu;Manga\nÉté;A;5;À lire;Manga\nUne BD;B;1;Lu;BD\n"
    want = [("Été", "manga", 4, "have"), ("Une BD", "comics", 1, "have")]
    assert brief(li, french.encode("cp1252")) == want == brief(li, french.encode("utf-16")) == brief(li, french.encode())
    assert brief(li, b"Serie\tVolumes\nHana Saga\t1-5, 8\nKumo\t12\n") == [("Hana Saga", None, 8, "have"), ("Kumo", None, 12, "have")]
    assert brief(li, json.dumps({"series": [{"name": "Hana Saga", "volumes": [1, 2]}, "Kumo"]}).encode()) == [
        ("Hana Saga", None, 2, "have"), ("Kumo", None, 0, "have")]


def test_plain_titles(li):
    text = "- Hana Saga T01\n- Hana Saga T02\n1. Le Grand Livre; Jean Fictif\n\n2001 un titre\n".encode()
    assert brief(li, text) == [("Hana Saga", None, 2, "have"), ("Le Grand Livre", None, 0, "have"), ("2001 un titre", None, 0, "have")]
    assert brief(li, b"Hana Saga", kind="manga", wish=True) == [("Hana Saga", "manga", 0, "wish")]


def test_what_is_not_a_list(li):
    for data, why in ((b"", "li_empty"), (b"\x00\x01\x02", "li_unreadable"), (b"<a><b></a>", "li_unreadable"),
                      (b'<!DOCTYPE a [<!ENTITY b "c">]><myanimelist/>', "li_unreadable"), (b"{oops", "li_unreadable"),
                      (b"\x1f\x8bnope", "li_unreadable")):
        with pytest.raises(li.Unreadable, match=why):
            li.parse_list(data)


def card(i, title, volumes=None, **kw):
    return {"id": i, "title": title, "romaji": title, "english": None, "synonyms": [], "cover": None, "authors": ["X"],
            "year": 2000, "volumes": volumes, "status": "RELEASING", **kw}


@pytest.fixture()
def world(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path / "state", LIBRARY_BOOKS_DIR=tmp_path / "books")
    (tmp_path / "books").mkdir()
    import books
    import list_import as li
    shelf = [card(1, "Hana Saga"), card(2, "Kumo", 9), card(3, "Kumo no Hana Gaiden")]
    seen = {"searches": [], "fail": 0}

    async def search_series(q):
        seen["searches"].append(q)
        if seen["fail"]:
            seen["fail"] -= 1
            raise httpx.ConnectError("down")
        return [c for c in shelf if c["title"].lower().startswith(q.lower()[:4])]

    async def french(c):
        return (["La Fleur"] if c["id"] == 1 else []), None

    async def find_work(title, author, lang, isbn=""):
        if "Livre" not in title:
            return None
        return {"ref": "OL1W", "title": title, "edition_title": None, "edition_langs": [], "cover": None, "year": 1999,
                "authors": [{"ref": "OL1A", "name": author or "Jean Fictif"}]}

    async def card_for(ref, lang="fr"):
        return {"id": ref, "title": "Le Grand Livre", "editions": {}, "authors": ["Jean Fictif"], "cover": None, "published": {}}

    async def no_sleep(s):
        return None

    async def nobody(user):
        return set()
    monkeypatch.setattr(main.svc, "search_series", search_series)
    monkeypatch.setattr(main.svc, "french_titles", french)
    monkeypatch.setattr(books, "find_work", find_work)
    monkeypatch.setattr(books, "card_for", card_for)
    monkeypatch.setattr(li.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(main.anilist, "library_names", nobody)
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami','x','member',0)")
    return main, li, seen


def as_role(main, role):
    with main.db() as con:
        uid, version = con.execute("SELECT id, session_version FROM users WHERE role = ?", (role,)).fetchone()
    client = TestClient(main.app)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(uid, version))
    return client


def bring(c, data, **params):
    return c.post("/api/list-import", params=params, content=data, headers=CSRF)


def test_a_list_becomes_followed_series_after_what_is_owned(world):
    main, li, seen = world
    c = as_role(main, "admin")
    assert c.get("/api/list-import").json() == {"list": False}
    seen["fail"] = 2  # AniList stumbles, then answers
    r = bring(c, "Hana Saga T01\nHana Saga T04\nKumo\nUn Livre; Jean Fictif\nRien du tout".encode()).json()
    assert (r["total"], r["named"], r["running"]) == (4, 0, True)
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM series_monitor").fetchone()[0] == 0
    asyncio.run(li.lists_pass())
    done = c.get("/api/list-import").json()
    got = {i["title"]: i for i in done["items"]}
    assert not done["running"] and [i["found"] for i in done["items"]] == ["sure", "sure", "sure", "none"]
    assert (got["Hana Saga"]["upto"], got["Hana Saga"]["state"]) == (4, "missing")
    assert (got["Kumo"]["kind"], got["Kumo"]["upto"]) == ("manga", 9)  # owned, no number given: the whole series
    assert got["Un Livre"]["kind"] == "book"
    assert c.get(f"/api/list-import?since={done['rev']}").json()["items"] == []
    picks = [{"id": got["Hana Saga"]["id"], "upto": 4}, {"id": got["Un Livre"]["id"]}]
    assert c.post("/api/list-import/apply", json={"list_id": done["id"], "items": picks}, headers=CSRF).json() == {"queued": 2}
    li._jobs.clear()  # Lire restarts: the list is still there, and so is what was asked
    asyncio.run(li.lists_pass())
    with main.db() as con:
        rows = con.execute("SELECT id, kind, ref, monitored FROM series_monitor ORDER BY kind").fetchall()
        assert [r[1:] for r in rows] == [("book", "OL1W", 1), ("manga", "1", 1)]
        vols = con.execute("SELECT number, monitored FROM series_volumes WHERE series_id = ? ORDER BY number", (rows[1][0],))
        assert vols.fetchall() == [(1, 0), (2, 0), (3, 0), (4, 0)]  # owned elsewhere: never downloaded again
    after = {i["title"]: i for i in c.get("/api/list-import").json()["items"]}
    assert after["Hana Saga"]["done"] == after["Un Livre"]["done"] == "followed"
    assert after["Hana Saga"]["state"] == "followed"
    assert c.delete("/api/list-import", headers=CSRF).json() == {"list": False}
    assert c.post("/api/list-import/apply", json={"list_id": 1, "items": picks}, headers=CSRF).status_code == 409


def test_a_likeness_is_not_a_match_and_novels_are_not_manga(world):
    main, li, seen = world
    c = as_role(main, "admin")
    bring(c, "La Fleur\nKumo no Hana\nLe Livre des Vents, tome 1\nLe Livre des Vents, tome 2".encode(), kind="")
    asyncio.run(li.lists_pass())
    got = c.get("/api/list-import").json()["items"]
    assert [(i["kind"], i["found"]) for i in got][-2:] == [("book", "sure"), ("book", "sure")]  # one line per novel
    assert len(got) == 4
    bring(c, "Hana no Kaze\nKumo no Hana".encode(), kind="manga")
    asyncio.run(li.lists_pass())
    assert "sure" not in [i["found"] for i in c.get("/api/list-import").json()["items"]]


def test_a_member_asks_and_a_catalogue_that_is_down_says_so(world, monkeypatch):
    main, li, seen = world
    c = as_role(main, "member")
    asked = []

    async def request_series(user, aid, lang, upto=0):
        asked.append((user["username"], aid, upto))
        return 1
    monkeypatch.setattr(main.anilist, "request_series", request_series)
    bring(c, "Hana Saga\nUn Livre; Jean Fictif".encode(), wish=True)
    asyncio.run(li.lists_pass())
    data = c.get("/api/list-import").json()
    assert data["approval"]
    too_many = [{"id": n} for n in range(1, 30)]
    assert c.post("/api/list-import/apply", json={"list_id": data["id"], "items": too_many}, headers=CSRF).status_code == 400
    c.post("/api/list-import/apply", json={"list_id": data["id"], "items": [{"id": i["id"], "upto": 4} for i in data["items"]]}, headers=CSRF)
    asyncio.run(li.lists_pass())
    assert asked == [("ami", 1, 4)]
    assert [i["done"] for i in c.get("/api/list-import").json()["items"]] == ["requested", "requested"]
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM series_monitor").fetchone()[0] == 0
    seen["fail"] = 99
    bring(c, b"Hana Saga", kind="manga")
    asyncio.run(li.lists_pass())
    assert c.get("/api/list-import").json()["items"][0]["found"] == "down"


def test_a_bare_title_goes_to_the_kind_people_mean(world, monkeypatch):
    main, li, seen = world
    import books
    c = as_role(main, "admin")
    mangas = [card(11, "Vagabond", popularity=90000), card(12, "Dune", popularity=40)]

    async def search_series(q):
        return [m for m in mangas if m["title"] == q]

    async def find_work(title, author, lang, isbn=""):
        name = {"Vagabond": "Vagabond (Une autre saga #2)", "Dune": "Dune", "Le Loup": "Le Loup des steppes"}.get(title)
        return name and {"ref": "OL1W", "title": name, "edition_title": None, "edition_langs": [], "cover": None,
                         "year": 1999, "authors": [{"ref": "OL1A", "name": "Jean Fictif"}]}
    monkeypatch.setattr(main.svc, "search_series", search_series)
    monkeypatch.setattr(books, "find_work", find_work)
    bring(c, "Vagabond\nDune\nLe Loup\nRien du tout".encode())
    asyncio.run(li.lists_pass())
    assert [(i["kind"], i["found"]) for i in c.get("/api/list-import").json()["items"]] == [
        ("manga", "sure"), ("book", "sure"), ("book", "maybe"), (None, "none")]


def test_the_page_keeps_following_while_the_last_line_is_being_done(world, monkeypatch):
    main, li, seen = world
    c = as_role(main, "admin")
    bring(c, b"Hana Saga T01-T03")
    asyncio.run(li.lists_pass())
    data = c.get("/api/list-import").json()
    c.post("/api/list-import/apply", json={"list_id": data["id"], "items": [{"id": 1, "upto": 3}]}, headers=CSRF)
    during = []

    async def act(*a):
        during.append(c.get("/api/list-import").json())
        return "followed"
    monkeypatch.setattr(li, "act", act)
    asyncio.run(li.lists_pass())
    assert during[0]["running"] and during[0]["items"][0]["todo"]
    after = c.get("/api/list-import").json()
    assert not after["running"] and after["items"][0]["done"] == "followed" and not after["items"][0]["todo"]


def test_a_typed_range_is_owned_up_to_its_end(li):
    cases = {"T01-T12": 12, "T01 à T12": 12, "T01-12": 12, "Tomes 1 à 5": 5, "T01\u2013T12": 12, "Vol. 1-3 [Kana]": 3,
             "T1, T2, T5": 5, "v1 v2 v3": 3, "T04": 4, "Tome 2 - 48 heures": 2, "Tome 2 : 48 heures": 2, "Tome 3, 1998": 3,
             "Tome 7 (2019)": 7}
    for typed, last in cases.items():
        assert brief(li, f"Hana Saga {typed}".encode()) == [("Hana Saga", None, last, "have")], typed
    one = li.grouped(li.parse_list(b"Hana Saga T01-T12"), wish=True)[0]
    assert one["have"] == 0  # a wish owns nothing


def test_the_volumes_owned_win_over_the_length_of_the_series(li):
    table = b'Series,Volumes,Volumes owned\nHana Saga,12,"1, 2, 5"\nKumo,3,0\nBrume,9,4\n'
    assert brief(li, table) == [("Hana Saga", None, 5, "have"), ("Kumo", None, 0, "wish"), ("Brume", None, 4, "have")]
    assert brief(li, b"Serie,Volumes\nHana Saga,12\n") == [("Hana Saga", None, 12, "have")]
    assert brief(li, b"Serie,Volumes,Volumes read\nHana Saga,12,5\n") == [("Hana Saga", None, 5, "have")]


def test_the_separator_line_of_excel_is_not_a_title(li):
    for first in ("sep=;\r\n", '"sep=;"\n', "\ufeffsep=;\n"):
        assert brief(li, (first + "Titre;Auteur\nSel;Jules Fictif\n").encode()) == [("Sel", None, 0, "have")], first
    assert brief(li, b"September\nSep\n")[0][0] == "September"


def test_titles_in_another_alphabet_stay_apart(li):
    text = "Title\nハナ 1\nクモ 1\nПламя 1\nハナ 1\n".encode()
    assert [i[0] for i in brief(li, text, kind="book")] == ["ハナ 1", "クモ 1", "Пламя 1"]
    assert not li.same_name("ハナ 1", ["クモ 1"]) and li.same_name("ハナ", ["Hana", "ハナ"])
    assert brief(li, "Été T01\nEte T02\n".encode()) == [("Été", None, 2, "have")]


def test_one_odd_line_never_blocks_the_others(world):
    main, li, seen = world
    c = as_role(main, "admin")
    bring(c, "Hana Saga Tome 512\nKumo Tome 3\n".encode() + b"x" * 5000 + b"\n", kind="manga")
    asyncio.run(li.lists_pass())
    data = c.get("/api/list-import").json()
    assert [(i["found"], i["upto"]) for i in data["items"]] == [("sure", 512), ("sure", 3), ("none", 0)]
    items = [{"id": 1, "upto": 512}, {"id": 2, "upto": 3}, {"id": 99, "upto": -4.5}]
    assert c.post("/api/list-import/apply", json={"list_id": data["id"], "items": items}, headers=CSRF).json() == {"queued": 2}
    asyncio.run(li.lists_pass())
    assert [i["done"] for i in c.get("/api/list-import").json()["items"]] == ["followed", "followed", None]
    items = [{"id": 1, "upto": 10 ** 9}]
    assert c.post("/api/list-import/apply", json={"list_id": data["id"], "items": items}, headers=CSRF).status_code == 200


def test_the_answer_says_how_many_lines_were_left_out(world, monkeypatch):
    main, li, seen = world
    monkeypatch.setattr(li, "ITEMS_MAX", 3)
    c = as_role(main, "admin")
    r = bring(c, b"Aa T01\nBb\nCc\nDd\nEe\nAa T02\n").json()
    assert (r["total"], r["left"]) == (3, 2)  # 'Aa T02' belongs to a line already there
    li._jobs.clear()
    assert c.get("/api/list-import").json()["left"] == 2
    assert bring(c, b"Aa\n").json()["left"] == 0


def test_a_title_full_of_blanks_is_read_at_once():
    import time
    import list_import
    start = time.perf_counter()
    list_import.MORE.match(" " * 5000 + "x")
    assert time.perf_counter() - start < 0.5
    assert [m.group(3) for m in map(list_import.MORE.match, (" - T12", " à 12", ", T03", " v2", "-12", "  &  4"))] == \
        ["12", "12", "03", "2", "12", "4"]
