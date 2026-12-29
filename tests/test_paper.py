"""Volumes owned on paper (paper.py): personal marks, what they change to downloads, the series page and the collection."""
import asyncio
import time

import pytest
from test_follow import raw
from test_monitor import CSRF, TODAY, add_series, as_user, lire, states  # noqa: F401  lire is a fixture

REF, TITLE = 990001, "Harbor of Glass"


@pytest.fixture()
def paper(lire, monkeypatch):  # noqa: F811
    """(main, monitor, paper module, grabbed) with a reader that owns nothing and one day that never moves."""
    main, monitor, _, rc, _, grabbed = lire
    import paper as module

    async def nothing_owned(entry, lang="fr"):
        return set(), set(), {}, {}

    async def no_links(entry, lang, kseries, user):
        return main.readers.index(), {}, None

    monkeypatch.setattr(main, "ownership", nothing_owned)
    monkeypatch.setattr(main, "reader_links", no_links)
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    return main, monitor, module, grabbed


def release(n, title=TITLE):
    return raw(f"{title} - Tome {n:02d} [CBZ]", h=f"{n:040x}")


def owns(main, monkeypatch, *numbers, downloading=()):
    async def ownership(entry, lang="fr"):
        return set(numbers), set(downloading), {}, {}
    monkeypatch.setattr(main, "ownership", ownership)


def opened(main, numbers, volumes=None, status="RELEASING", ref=REF, title=TITLE):
    """The entry of a series page already open, with one release per number."""
    releases = [main.analyse(release(n, title), [main.alias_tokens(title)], lang=None) for n in numbers]
    entry = {"card": {"id": ref, "title": title, "volumes": volumes, "status": status, "description": "",
                      "cover": "https://img.test/c.jpg"},
             "kind": "manga", "releases": releases, "by_key": {main.release_key(r.raw): r for r in releases}, "fr": [],
             "folder": title, "names": [title], "tag": f"lire-{ref}", "anilist_id": ref, "queries": {"harbor"},
             "at": time.time()}
    main.cache[ref] = entry
    return entry


def mark(client, numbers, digital=False, **extra):
    res = client.put(f"/api/paper/manga/{REF}", json={"numbers": numbers, "digital": digital, "lang": "fr",
                                                      "query": "harbor", **extra}, headers=CSRF)
    assert res.status_code == 200, res.text
    return res.json()


def page(main, user):
    return asyncio.run(main.series_view(main.cache[REF], "", "fr", {"id": user, "role": "member"}))


def ids(main):
    with main.db() as con:
        return dict(con.execute("SELECT username, id FROM users").fetchall())


def give(main, numbers, digital=False, user=1, ref=REF):
    """Marks written straight in the tables, for the tests that need no page."""
    key = (user, "manga", str(ref), "fr")
    with main.db() as con:
        con.execute("DELETE FROM paper_volumes WHERE user_id = ? AND kind = ? AND ref = ? AND lang = ?", key)
        con.execute("INSERT OR REPLACE INTO paper_series (user_id, kind, ref, lang, title, digital) VALUES (?,?,?,?,?,?)",
                    (*key, TITLE, int(digital)))
        con.executemany("INSERT INTO paper_volumes (user_id, kind, ref, lang, number) VALUES (?,?,?,?,?)",
                        [(*key, n) for n in numbers])


def followed(monitor, volumes, **extra):
    return add_series(monitor, ref=str(REF), title=TITLE, volumes=volumes, **extra)


# ---------- The series page ----------

def test_the_plan_leaves_paper_volumes_out_until_asked_otherwise(paper):
    main, *_ = paper
    opened(main, [1, 2, 3, 4])
    admin = as_user(main, "admin")
    view = mark(admin, [1, 2])
    assert [p["volumes"] for p in view["plan"]["picks"]] == [[3], [4]]
    assert [(s["n"], s["state"]) for s in view["shelf"]] == [(1, "paper"), (2, "paper"), (3, "planned"), (4, "planned")]
    assert view["paper"] == {"numbers": [1, 2], "digital": False}
    view = mark(admin, [1, 2], digital=True)
    assert [p["volumes"] for p in view["plan"]["picks"]] == [[1], [2], [3], [4]] and view["paper"]["digital"]
    assert view["shelf"][0] == {"n": 1, "state": "planned", "paper": True}
    view = mark(admin, [2])
    assert [p["volumes"] for p in view["plan"]["picks"]] == [[1], [3], [4]]


def test_marks_are_personal(paper):
    main, *_ = paper
    opened(main, [1, 2, 3])
    mark(as_user(main, "admin"), [1, 2, 3])
    other = page(main, ids(main)["ami"])
    assert len(other["plan"]["picks"]) == 3 and other["paper"] == {"numbers": [], "digital": False}
    assert {s["state"] for s in other["shelf"]} == {"planned"} and other["counts"]["paper"] == 0
    assert as_user(main, "ami").get("/api/paper").json() == {"series": []}


def test_counts_stay_honest_and_a_file_wins(paper, monkeypatch):
    main, *_ = paper
    opened(main, [4], volumes=8, status="FINISHED")
    owns(main, monkeypatch, 1, 2)
    view = mark(as_user(main, "admin"), [2, 3, 5])
    assert {s["n"]: (s["state"], s.get("paper", False)) for s in view["shelf"]} == {
        1: ("owned", False), 2: ("owned", True), 3: ("paper", True), 4: ("planned", False), 5: ("paper", True),
        6: ("missing", False), 7: ("missing", False), 8: ("missing", False)}
    c = view["counts"]
    assert (c["owned"], c["paper"], c["missing"], c["have"], c["horizon"]) == (2, 3, 3, 4, 8)


def test_a_volume_kept_on_paper_is_never_missing_even_when_a_file_is_wanted(paper):
    main, *_ = paper
    opened(main, [1], volumes=3, status="FINISHED")
    view = mark(as_user(main, "admin"), [2], digital=True)
    assert [s["state"] for s in view["shelf"]] == ["planned", "paper", "missing"]
    assert view["counts"]["missing"] == 1 and view["counts"]["have"] == 0  # its file is still to be found


def test_volumes_nobody_shares_can_be_marked(paper):
    main, *_ = paper
    opened(main, [])
    view = mark(as_user(main, "admin"), [1, 2, 3])
    assert view["counts"]["horizon"] == 3 and [s["state"] for s in view["shelf"]] == ["paper"] * 3


def test_saving_checks_what_it_is_given(paper):
    main, *_ = paper
    admin = as_user(main, "admin")
    body = {"numbers": [1], "lang": "fr"}
    assert admin.put(f"/api/paper/manga/{REF}", json=body, headers=CSRF).status_code == 409  # page not open any more
    opened(main, [1])
    assert admin.put(f"/api/paper/manga/{REF}", json=body).status_code == 403
    assert admin.put("/api/paper/book/OL1W", json=body, headers=CSRF).status_code == 404
    assert mark(admin, [0, -4, 1, 1, 401])["paper"]["numbers"] == [1]
    mark(admin, [], digital=True)  # the choice goes with the last volume
    with main.db() as con:
        assert [con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("paper_series", "paper_volumes")] == [0, 0]


# ---------- What Lire looks for by itself ----------

def test_states_follow_the_person_who_follows(paper):
    main, monitor, *_ = paper
    s = followed(monitor, [{"n": 1, "file": "/manga/x/T01.cbz", "fmt": "cbz"}, {"n": 2}, {"n": 3}, {"n": 4, "monitored": False},
                           {"n": 5, "date": "2026-07-01"}])
    give(main, [1, 2, 4, 5], user=ids(main)["ami"])
    assert states(monitor, s["id"]) == {1: "downloaded", 2: "missing", 3: "missing", 4: "unmonitored", 5: "unreleased"}
    give(main, [1, 2, 4, 5])
    assert states(monitor, s["id"], {4}) == {1: "downloaded", 2: "paper", 3: "missing", 4: "downloading", 5: "paper"}
    assert monitor.wanted_gaps(s["id"], today=TODAY) == {"missing": [3], "cutoff": [], "unreleased": []}
    give(main, [1, 2, 4, 5], digital=True)
    assert states(monitor, s["id"])[2] == "missing"
    with main.db() as con:  # nothing was rewritten on the volumes themselves
        assert con.execute("SELECT number FROM series_volumes WHERE monitored = 0").fetchall() == [(4,)]


def test_saving_makes_a_volume_wanted_again_at_once(paper):
    main, monitor, *_ = paper
    opened(main, [1, 2])
    s = followed(monitor, [{"n": 1}, {"n": 2}], searched_at=time.time())

    def due():
        """True once when the series was made due, then as if it had just been searched."""
        was = monitor.one_series(s["id"])["searched_at"] == 0
        with main.db() as con:
            con.execute("UPDATE series_monitor SET searched_at = ?", (time.time(),))
        return was

    admin, ami = as_user(main, "admin"), as_user(main, "ami")
    mark(admin, [1, 2])
    assert not due()  # nothing new to look for
    mark(admin, [1])
    assert due()
    mark(admin, [1], digital=True)
    assert due()
    mark(ami, [1])
    mark(ami, [])
    assert not due()  # somebody else's shelf


def test_automatic_search_skips_them_and_a_volume_picked_by_hand_is_taken(paper):
    main, monitor, _, grabbed = paper
    s = followed(monitor, [{"n": 1}])
    entry = opened(main, [1, 2, 3])
    give(main, [1, 3])
    asyncio.run(monitor.search_series(s, entry=entry))
    assert [t for g in grabbed for t in g["titles"]] == [f"{TITLE} - Tome 02 [CBZ]"]
    grabbed.clear()
    asyncio.run(monitor.search_series(monitor.one_series(s["id"]), {3}, {"id": 1, "role": "admin"}, entry))
    assert [t for g in grabbed for t in g["titles"]] == [f"{TITLE} - Tome 03 [CBZ]"]


def test_a_better_file_is_not_looked_for_either(paper):
    main, monitor, _, grabbed = paper
    with main.db() as con:
        con.execute("UPDATE quality_profiles SET upgrades = 1, cutoff = 'cbz'")
    s = followed(monitor, [{"n": n, "file": f"/manga/x/T0{n}.pdf", "fmt": "pdf"} for n in (1, 2)])
    entry = opened(main, [1, 2])
    give(main, [1])
    assert monitor.wanted_gaps(s["id"], today=TODAY)["cutoff"] == [2]
    admin = as_user(main, "admin")
    assert [i["number"] for i in admin.get("/api/servarr/wanted?kind=cutoff").json()["items"]] == [2]
    detail = admin.get(f"/api/servarr/series/{s['id']}").json()
    assert detail["counts"]["cutoff"] == 1 and [v["cutoff_unmet"] for v in detail["volumes"]] == [False, True]
    asyncio.run(monitor.search_series(s, entry=entry))
    assert [t for g in grabbed for t in g["titles"]] == [f"{TITLE} - Tome 02 [CBZ]"]


def test_the_feed_skips_them_even_when_lire_never_saw_the_volume(paper, monkeypatch):
    main, monitor, _, grabbed = paper
    followed(monitor, [{"n": 1, "file": "/manga/x/T01.cbz", "fmt": "cbz"}, {"n": 2}])
    give(main, [2, 3])

    async def latest(term, categories=None, indexer=None):
        return [release(n) for n in (2, 3, 4)]

    monkeypatch.setattr(main.svc, "prowlarr_search", latest)
    monitor._rss["at"] = 0
    asyncio.run(monitor.rss_pass())
    assert [t for g in grabbed for t in g["titles"]] == [f"{TITLE} - Tome 04 [CBZ]"]


def test_a_finished_series_whose_gaps_are_on_paper_is_not_searched(paper):
    main, monitor, *_ = paper
    s = followed(monitor, [{"n": 1, "file": "/manga/x/T01.cbz", "fmt": "cbz"}, {"n": 2}], status="FINISHED")
    assert [x["id"] for x in monitor.due_for_search()] == [s["id"]]
    give(main, [2])
    assert monitor.due_for_search() == []


def test_wanted_calendar_and_counts_say_so(paper):
    main, monitor, *_ = paper
    s = followed(monitor, [{"n": 1}, {"n": 2}, {"n": 3, "date": "2026-06-20"}, {"n": 4, "date": "2026-06-25"}])
    give(main, [1, 3])
    admin = as_user(main, "admin")
    assert [i["number"] for i in admin.get("/api/servarr/wanted").json()["items"]] == [2]
    detail = admin.get(f"/api/servarr/series/{s['id']}").json()
    c = detail["counts"]
    assert (c["paper"], c["missing"], c["unreleased"], c["total"]) == (2, 1, 1, 4) and detail["next"]["number"] == 4
    days = admin.get("/api/calendar?start=2026-06-01&end=2026-06-30").json()
    assert [(e["number"], e["state"]) for e in days["events"]] == [(3, "paper"), (4, "unreleased")]


def test_an_anilist_request_leaves_them_out(paper, monkeypatch):
    main, *_ = paper
    import anilist
    import features
    entry = opened(main, [1, 2, 3])
    ami = ids(main)["ami"]
    give(main, [2], user=ami)
    asked = []

    async def load(aid, query, refresh):
        return entry

    def hold(e, keys, user, lang):
        asked.append([sorted(e["by_key"][k].volumes) for k in keys])
        return {"request": 7}

    monkeypatch.setattr(main, "load_series", load)
    monkeypatch.setattr(features, "hold", hold)
    assert asyncio.run(anilist.request_series({"id": ami, "role": "member"}, REF, "fr")) == 7
    assert asked == [[[1], [3]]]


# ---------- The library ----------

def test_the_library_page_shows_the_marks_of_the_person_looking(paper, monkeypatch):
    main, monitor, *_ = paper
    import art
    followed(monitor, [{"n": 1, "file": "/manga/x/T01.cbz", "fmt": "cbz"}, {"n": 2}, {"n": 3}], folder=TITLE)
    ami = ids(main)["ami"]
    give(main, [2])
    give(main, [1, 3, 5], user=ami)
    monkeypatch.setattr(art.readers, "folder_of", lambda rd, sh, series: TITLE)

    def gaps(user):
        around = asyncio.run(art.shelf_around(None, {"name": TITLE}, {"kind": "manga", "lang": "fr"}, {"anilist_id": REF}, user))
        return [(g["n"], g["state"]) for g in around["gaps"]]

    assert gaps({"id": 1}) == [(2, "paper"), (3, "missing")]
    assert gaps({"id": ami}) == [(2, "unmonitored"), (3, "paper"), (5, "paper")]  # 2: not looked for, and not theirs


def test_the_next_volume_to_read_does_not_count_paper_as_missing(paper, monkeypatch):
    main, *_ = paper
    import features
    give(main, [2])
    done = {"current": {"done": True, "number": 1}, "last": 1, "owned": {1}, "next": None, "volumes": []}
    series = ({"id": 5, "name": TITLE}, {"kind": "manga", "lang": "fr"}, 1, done)

    async def overview(user, *args, **kw):
        return {"series": [], "touched": [series]}

    async def details(s):
        return {"title": TITLE, "volumes": 3, "status": "FINISHED", "anilist_id": REF}

    monkeypatch.setattr(features, "linked", lambda user, kind="": True)
    monkeypatch.setattr(features, "overview", overview)
    monkeypatch.setattr(main, "series_details", details)
    assert as_user(main, "admin").get("/api/resume").json()["series"][0]["missing"] == [3]
    assert as_user(main, "ami").get("/api/resume").json()["series"][0]["missing"] == [2, 3]


# ---------- My paper collection ----------

def test_the_collection_lists_what_is_left_to_buy(paper):
    main, monitor, *_ = paper
    opened(main, [1, 2, 3, 4, 5, 6])
    followed(monitor, [{"n": 7, "date": "2026-07-01"}, {"n": 6, "file": "/manga/x/T06.cbz", "fmt": "cbz"}])
    admin = as_user(main, "admin")
    assert admin.get("/api/paper").json() == {"series": []}
    mark(admin, [1, 2, 4])
    [s] = admin.get("/api/paper").json()["series"]
    assert (s["title"], s["owned"], s["total"], s["missing"]) == (TITLE, 3, 6, [3, 5, 6])  # a file is not a book to hold
    assert s["cover"] == "https://img.test/c.jpg" and s["link"] == f"#/serie/{REF}?q=harbor&rlang=fr"
    mark(admin, [1, 2, 3, 4, 5, 6])
    [s] = admin.get("/api/paper").json()["series"]
    assert (s["owned"], s["total"], s["missing"]) == (6, 6, [])  # 7 is not out yet: nothing to buy


def test_a_proven_length_of_the_edition_decides(paper):
    main, monitor, *_ = paper
    opened(main, [1, 2], volumes=9, status="FINISHED")  # nine in the original edition, four translated
    followed(monitor, [{"n": 1}, {"n": 2}], total=4)
    admin = as_user(main, "admin")
    mark(admin, [1])
    assert admin.get("/api/paper").json()["series"][0]["missing"] == [2, 3, 4]


def test_the_known_total_follows_the_page(paper):
    main, *_ = paper
    opened(main, [1, 2, 3])
    admin = as_user(main, "admin")
    mark(admin, [1])

    def total(numbers, partial=False):
        entry = opened(main, numbers)
        entry["partial"] = partial
        asyncio.run(main.live.view(None, entry, "", "fr", {"id": 1, "role": "admin"}))
        return admin.get("/api/paper").json()["series"][0]["total"]

    assert total([1, 2, 3, 4]) == 4
    assert total([1], partial=True) == 4  # an indexer did not answer: what is known stays
    assert total([1, 2]) == 2


def test_marks_go_with_the_account(paper):
    main, *_ = paper
    ami = ids(main)["ami"]
    give(main, [1], user=ami)
    give(main, [2])
    assert as_user(main, "admin").delete(f"/api/admin/users/{ami}", headers=CSRF).status_code == 200
    with main.db() as con:
        assert con.execute("SELECT DISTINCT user_id FROM paper_volumes").fetchall() == [(1,)]
        assert con.execute("SELECT user_id FROM paper_series").fetchall() == [(1,)]
