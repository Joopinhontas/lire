"""Series next to a series: its universe and what its readers recommend (AniList), with what Lire has of each."""
import asyncio
import time

import httpx
import pytest
from test_features import as_user, lire  # noqa: F401  (fixture)

BASE = 41000


def node(n, title, kind="MANGA", fmt="MANGA", adult=False, year=2010, names=()):
    return {"id": BASE + n, "type": kind, "format": fmt, "status": "FINISHED", "volumes": 5, "isAdult": adult,
            "title": {"romaji": title, "english": None}, "synonyms": list(names), "startDate": {"year": year},
            "coverImage": {"extraLarge": f"https://s4.anilist.co/cover/large/{n}.jpg", "large": None, "color": None}}


def edge(link, *args, **kw):
    return {"relationType": link, "node": node(*args, **kw)}


def advice(rating, *args, **kw):
    return {"rating": rating, "mediaRecommendation": node(*args, **kw)}


@pytest.fixture()
def al(lire, monkeypatch):  # noqa: F811
    main, features = lire
    import related
    related._links.clear()
    related._pause = 0
    page = {"relations": [], "recommendations": []}
    calls = []

    async def fake_anilist(query, variables):
        calls.append(variables["id"])
        await asyncio.sleep(0)
        if isinstance(page.get("error"), Exception):
            raise page["error"]
        return {"Media": {"id": variables["id"], "relations": {"edges": page["relations"]},
                          "recommendations": {"nodes": page["recommendations"]}}}

    async def names(user):
        return {"moon harbor"}

    monkeypatch.setattr(main.svc, "anilist", fake_anilist)
    monkeypatch.setattr(main.anilist, "library_names", names)
    return main, related, page, calls


def ask(main, n=0, user="admin"):
    client, _ = as_user(main, user)
    return client.get(f"/api/series/{BASE + n}/related")


def refused(code):
    request = httpx.Request("POST", "https://graphql.anilist.co")
    return httpx.HTTPStatusError(str(code), request=request, response=httpx.Response(code, request=request))


def test_the_universe_holds_manga_only_in_reading_order(al):
    main, _, page, _ = al
    page["relations"] = [
        edge("ALTERNATIVE", 1, "Iron Petals: First Draft", fmt="ONE_SHOT"), edge("SPIN_OFF", 2, "Iron Petals Party"),
        edge("SEQUEL", 3, "Iron Petals Next", year=2020), edge("SEQUEL", 4, "Iron Petals Again", year=2015),
        edge("PREQUEL", 5, "Iron Petals Zero"), edge("SIDE_STORY", 6, "Iron Petals: Letters"), edge("PARENT", 7, "Iron Garden"),
        edge("ADAPTATION", 8, "Iron Petals", kind="ANIME", fmt="TV"), edge("SEQUEL", 9, "Iron Petals Prose", fmt="NOVEL"),
        edge("SPIN_OFF", 10, "Iron Petals After Dark", adult=True), edge("CHARACTER", 11, "Crossover Weekly"),
        edge("OTHER", 12, "Iron Petals Guide"), edge("SPIN_OFF", 5, "Iron Petals Zero"), edge("SEQUEL", 0, "Iron Petals")]
    got = ask(main).json()["universe"]
    assert [(e["relation"], e["title"]) for e in got] == [
        ("PREQUEL", "Iron Petals Zero"), ("PARENT", "Iron Garden"), ("SEQUEL", "Iron Petals Again"),
        ("SEQUEL", "Iron Petals Next"), ("SIDE_STORY", "Iron Petals: Letters"), ("SPIN_OFF", "Iron Petals Party"),
        ("ALTERNATIVE", "Iron Petals: First Draft")]
    assert got[0]["id"] == BASE + 5 and got[0]["year"] == 2010 and got[0]["cover"].endswith("/5.jpg")


def test_a_long_universe_leaves_out_single_chapters_first(al):
    main, related, page, _ = al
    page["relations"] = [edge("SIDE_STORY", n, f"Single {n}", fmt="ONE_SHOT", year=2000 + n) for n in range(1, 6)] + [
        edge("SPIN_OFF", n, f"Series {n}", year=2000 + n) for n in range(10, 10 + related.UNIVERSE_MAX - 2)]
    got = [e["title"] for e in ask(main).json()["universe"]]
    assert len(got) == related.UNIVERSE_MAX and got[:3] == ["Single 1", "Single 2", "Series 10"]


def test_titles_lose_their_stray_line_breaks(al):
    main, _, page, _ = al
    page["relations"] = [edge("ALTERNATIVE", 1, "Iron Petals Volume 0\r\n")]
    assert ask(main).json()["universe"][0]["title"] == "Iron Petals Volume 0"


def test_recommendations_are_liked_ones_not_shown_twice(al):
    main, _, page, _ = al
    page["relations"] = [edge("SEQUEL", 1, "Iron Petals Next")]
    page["recommendations"] = [advice(40, 2, "Salt Lantern"), advice(30, 1, "Iron Petals Next"), advice(20, 2, "Salt Lantern"),
                               advice(9, 3, "Quiet Novel", fmt="NOVEL"), advice(8, 4, "Late Hours", adult=True),
                               advice(0, 5, "Nobody Voted"), advice(-3, 6, "Disliked"),
                               {"rating": 5, "mediaRecommendation": None}, advice(4, 7, "Moon Harbor")]
    got = ask(main).json()
    assert [e["title"] for e in got["similar"]] == ["Salt Lantern", "Moon Harbor"]
    assert "relation" not in got["similar"][0]


def test_each_entry_says_what_lire_has_of_it(al):
    main, _, page, _ = al
    import monitor
    page["relations"] = [edge("SEQUEL", 1, "Iron Petals Next"), edge("SPIN_OFF", 2, "Iron Petals Party")]
    page["recommendations"] = [advice(5, 3, "Moon Harbor"), advice(4, 4, "Salt Lantern"),
                               advice(3, 5, "Tsuki no Minato", names=["Moon Harbor", "月の港"]), advice(2, 6, "Asked For")]
    _, uid = as_user(main, "admin")
    with main.db() as con:
        con.execute("INSERT INTO grabs (anilist_id, series, folder, created_at) VALUES (?, 'x', 'x', 0)", (BASE + 1,))
        con.execute("INSERT INTO requests (kind, ref, status, user_id, title, lang, keys, created_at) "
                    "VALUES ('manga', ?, 'pending', ?, 'Asked For', 'fr', '[]', 0)", (str(BASE + 6), uid))
    monitor.monitor_series("manga", str(BASE + 2), "fr", title="Iron Petals Party")
    got = ask(main).json()
    assert {e["title"]: e["state"] for e in got["universe"] + got["similar"]} == {
        "Iron Petals Next": "library", "Iron Petals Party": "followed", "Moon Harbor": "library",
        "Salt Lantern": "missing", "Tsuki no Minato": "library", "Asked For": "requested"}


def test_a_title_without_latin_letters_is_not_every_other_one(al, monkeypatch):
    main, _, page, _ = al

    async def names(user):
        return {"", "moon harbor"}  # a library series whose name folds to nothing
    monkeypatch.setattr(main.anilist, "library_names", names)
    page["recommendations"] = [advice(5, 1, "月の港")]
    assert ask(main).json()["similar"][0]["state"] == "missing"


def test_anilist_is_asked_once_a_week_and_states_stay_fresh(al):
    main, related, page, calls = al
    page["relations"] = [edge("SEQUEL", 1, "Iron Petals Next")]
    assert ask(main).json()["universe"][0]["state"] == "missing"
    with main.db() as con:
        con.execute("INSERT INTO grabs (anilist_id, series, folder, created_at) VALUES (?, 'x', 'x', 0)", (BASE + 1,))
    assert ask(main).json()["universe"][0]["state"] == "library" and calls == [BASE]
    at, links = related._links[BASE]
    related._links[BASE] = (at - related.KEPT - 1, links)
    ask(main)
    assert calls == [BASE, BASE]


def test_two_pages_opened_together_ask_anilist_once(al):
    _, related, page, calls = al
    page["relations"] = [edge("SEQUEL", 1, "Iron Petals Next")]

    async def both():
        return await asyncio.gather(related.links(BASE), related.links(BASE), related.links(BASE + 1))
    first, second, _ = asyncio.run(both())
    assert first == second and calls == [BASE, BASE + 1]


def test_what_is_kept_stays_small(al):
    main, related, _, _ = al
    for n in range(related.KEEP + 5):
        related.keep(n, {"universe": [], "similar": []})
    assert len(related._links) == related.KEEP and 0 not in related._links and related.KEEP + 4 in related._links


def test_a_series_anilist_does_not_know_has_no_links(al):
    main, _, page, calls = al
    page["error"] = refused(404)
    res = ask(main)
    assert res.status_code == 200 and res.json() == {"universe": [], "similar": []}
    ask(main)
    assert calls == [BASE]  # remembered, not asked at each visit


def test_anilist_down_is_said_and_old_links_are_better_than_none(al):
    main, related, page, calls = al
    page["error"] = refused(429)
    res = ask(main)
    assert res.status_code == 502 and res.json()["error"] == "anilist_down" and BASE not in related._links
    ask(main)
    assert calls == [BASE]  # "too many requests": not asked again at once, whoever asks
    related._pause = 0
    del page["error"]
    page["relations"] = [edge("SEQUEL", 1, "Iron Petals Next")]
    ask(main)
    related._links[BASE] = (time.time() - related.KEPT - 1, related._links[BASE][1])
    page["error"] = httpx.ConnectError("down")
    assert ask(main).json()["universe"][0]["title"] == "Iron Petals Next"


def test_links_do_not_use_up_the_series_pages_a_reader_may_open(al):
    main, *_ = al
    def limits(path):
        return {i for i, (pattern, *_) in enumerate(main.RATE_LIMITS) if pattern.match(path)}
    page, links = limits(f"/api/series/{BASE}"), limits(f"/api/series/{BASE}/related")
    assert len(page) == len(links) == 1 and page != links and limits(f"/api/series/{BASE}/grab") == page
