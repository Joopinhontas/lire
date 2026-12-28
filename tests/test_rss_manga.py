"""The latest uploads and the picks of an automatic search, read like a full search does. Made-up names only."""
import asyncio
import json

from test_follow import raw
from test_monitor import add_series, lire  # noqa: F401

CARD = {"id": 77, "title": "Haven", "english": None, "romaji": "Haven : un monde sans fin", "synonyms": [], "authors": ["Naoko Urasaka"]}


def rss(lire, titles, series="Iron Petals", names=None, card=None, variant=None, kind="manga", lang="fr", wanted=(1,), owned=()):  # noqa: F811
    main, monitor, profiles, *_ = lire
    s = add_series(monitor, ref="77" if kind == "manga" else "iron-petals", title=series, kind=kind, lang=lang,
                   names=json.dumps(names or [series]), card=json.dumps(card) if card else None, variant=variant)
    raws = [raw(t, 5, 60 * 2**20) for t in titles]
    top = max([*wanted, *owned])
    return [r.title for r, _ in monitor.rss_matches(s, raws, set(wanted), top, profiles.DEFAULT_PROFILE, [])]


def test_rss_is_as_careful_as_a_search_with_a_short_title(lire):  # noqa: F811
    names = ["Haven : un monde sans fin", "Haven "]
    assert rss(lire, ["Haven T01 - La Chute des anges [CBZ] FR"], "Haven : un monde sans fin", names, CARD) == []


def test_rss_still_takes_the_short_title_alone_and_the_author(lire):  # noqa: F811
    names, good = ["Haven : un monde sans fin", "Haven "], "Naoko Urasaka - Haven T01 [CBZ] FR"
    assert rss(lire, [good], "Haven : un monde sans fin", names, CARD) == [good]


def test_rss_takes_an_album_with_its_title(lire):  # noqa: F811
    good = "Iron Petals T01 - La Chute des anges [CBR] FR"
    assert rss(lire, [good], kind="comics") == [good]


def test_rss_of_a_title_holding_an_edition_word(lire):  # noqa: F811
    good = "Perfect Garden T01 [CBZ] FR"
    assert rss(lire, [good], "Perfect Garden") == [good]


def test_a_lock_on_a_word_of_the_title_is_the_regular_edition(lire):  # noqa: F811
    good = "Perfect Garden T01 [CBZ] FR"
    assert rss(lire, [good], "Perfect Garden", variant="Perfect") == [good]
    _, monitor, *_ = lire
    locked = {"variant": "Luxe", "title": "Perfect Garden", "names": ["Perfect Garden"]}
    assert monitor.edition_of(locked, []) == "Luxe"  # another edition stays locked


def test_rss_leaves_a_single_issue(lire):  # noqa: F811
    good = "Iron Petals v02 (2019) (Digital)"
    assert rss(lire, ["Iron Petals 002 (2019) (Digital)", good], kind="comics", lang="en", wanted=(2,)) == [good]


def test_search_takes_the_next_volume_past_an_old_pack(lire):  # noqa: F811
    main, monitor, *_, grabbed = lire
    s = add_series(monitor, title="Iron Petals", volumes=[{"n": n, "file": f"/m/{n}.cbz", "fmt": "cbz"} for n in range(1, 30)])
    good = "Iron Petals T30 [CBZ] FR"
    releases = [main.analyse(raw(t, 5, 60 * 2**20), [["iron", "petals"]], lang=None) for t in ("Iron Petals T01 \u00e0 T05 [CBZ] FR", good)]
    asyncio.run(monitor.search_series(s, entry=monitor.mini_entry(s, releases)))
    assert [g["titles"] for g in grabbed] == [[good]]


def test_search_does_not_invent_volumes_from_an_album_title(lire):  # noqa: F811
    main, monitor, *_ = lire
    s = add_series(monitor, title="Iron Petals", kind="comics", ref="iron-petals", volumes=[{"n": 1, "file": "/m/1.cbr", "fmt": "cbr"}])
    release = main.analyse(raw("Iron Petals - Tome 2 - 48 heures [CBR] FR", 5, 60 * 2**20), [["iron", "petals"]], lang=None)
    asyncio.run(monitor.search_series(s, entry=monitor.mini_entry(s, [release])))
    assert {v["number"] for v in monitor.volume_rows(s["id"])} == {1, 2}


def test_the_id_of_a_comic_stays_what_it_was(lire):  # noqa: F811
    import services
    assert services.slug("L\u2019\u00c9cho du C\u0153ur") == "lecho-du-cur"  # stored by the versions before
