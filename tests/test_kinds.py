"""The kinds registry (app/kinds.py and static/kinds.js): what differs between manga and comics, in one place."""
import asyncio
import dataclasses
import re
from pathlib import Path

import kinds
import parse

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


def test_only_manga_and_comics_exist_and_manga_is_the_default():
    assert kinds.NAMES == ("manga", "comics")
    assert kinds.DEFAULT == "manga"
    assert kinds.get("nope").name == "manga" and kinds.get(None).name == "manga"
    assert kinds.pick("comics") == "comics" and kinds.pick("book") == "manga"
    assert kinds.by_source(kinds.ANILIST) == ("manga",) and kinds.by_source(kinds.QUERY) == ("comics",)
    assert re.fullmatch(kinds.PATTERN, "comics") and not re.fullmatch(kinds.PATTERN, "mangas")


def test_series_tags_round_trip_and_leave_the_other_tags_alone():
    assert kinds.tag("manga", 30002) == "lire-30002"
    assert kinds.tag("comics", "asterix") == "lire-c-asterix"
    assert kinds.parse_tag("lire-30002") == ("manga", "30002")
    assert kinds.parse_tag("lire-c-asterix") == ("comics", "asterix")
    assert kinds.parse_tag("lire-c-42") == ("comics", "42")  # a numeric comics slug stays a comics tag
    for other in ("lire", "lire-lang-fr", "lire-scanned", "lire-stalled", "lire-picked", "lire-k12", "manga"):
        assert kinds.parse_tag(other) is None, other


def test_series_tag_picks_what_the_2_5_rule_picked(app_module):
    def old(tags):  # main.series_tag as of 2.5.0
        return next((x for x in sorted(tags) if (x.startswith("lire-") and x[5:].isdigit()) or x.startswith("lire-c-")),
                    None)
    for tags in ({"lire", "lire-30002", "lire-lang-fr"}, {"lire", "lire-c-tintin", "lire-lang-en", "lire-scanned"},
                 {"lire", "lire-stalled"}, set(), {"lire-c-", "lire-1"}, {"lire-12a", "lire-lang-ja"}):
        assert app_module.series_tag(tags) == old(tags), tags


def test_cache_keys_names_and_pages():
    manga, comics = kinds.KINDS["manga"], kinds.KINDS["comics"]
    assert manga.cache_key("30002") == 30002 and manga.cache_key(30002) == 30002
    assert manga.cache_key("k12") is None  # a library series AniList did not match: never cached
    assert comics.cache_key("asterix") == "c:asterix"
    assert manga.named("30002") and not manga.named("k12") and comics.named("k12")
    assert manga.page("30002") == "#/serie/30002" and comics.page("asterix") == "#/bd"
    assert manga.search_words("", "Berserk") == "" and comics.search_words("", "Asterix") == "Asterix"
    assert comics.search_words("tintin", "Tintin") == "tintin" and comics.search_words(None, None) == ""


def test_kinds_hold_the_settings_category_sets_themselves():
    """Settings edit parse's category sets in place: the registry must see the edit."""
    assert kinds.KINDS["manga"].categories is parse.MANGA_CATEGORIES
    assert kinds.KINDS["comics"].categories is parse.COMICS_CATEGORIES
    assert kinds.KINDS["comics"].albums and not kinds.KINDS["manga"].albums
    assert {k.max_volume for k in kinds.KINDS.values()} == {400}


def test_entry_ref_and_query():
    manga = {"kind": "manga", "anilist_id": 30002, "card": {"id": 30002, "title": "Berserk"},
             "queries": {"berserk", "beruseruku"}}
    comics = {"kind": "comics", "anilist_id": None, "card": {"id": "asterix", "title": "Asterix"},
              "queries": {"asterix"}}
    assert (kinds.entry_ref(manga), kinds.entry_query(manga)) == ("30002", "berserk")
    assert (kinds.entry_ref(comics), kinds.entry_query(comics)) == ("asterix", "Asterix")
    assert kinds.entry_query({**manga, "queries": set()}) == ""


def test_add_volumes_keeps_to_the_volume_cap_of_the_kind(app_module, monkeypatch):
    import monitor
    with app_module.db() as con:
        sid = con.execute("INSERT INTO series_monitor (kind, ref, lang, added_at) "
                          "VALUES ('comics', 'x', 'fr', 0)").lastrowid
    monitor.add_volumes(sid, {0, 1, 400, 401}, True)
    assert [v["number"] for v in monitor.volume_rows(sid)] == [1, 400]
    live = monitor.kinds  # the registry of this fresh app (the one imported above belongs to an older import)
    monkeypatch.setitem(live.KINDS, "comics", dataclasses.replace(live.KINDS["comics"], max_volume=999999))
    monitor.add_volumes(sid, {401, 202603}, True)
    assert [v["number"] for v in monitor.volume_rows(sid)] == [1, 400, 401, 202603]


def test_load_entry_goes_through_the_loader_of_the_kind(app_module, monkeypatch):
    main, calls = app_module, []

    async def fake_series(anilist_id, query, refresh):
        calls.append(("series", anilist_id, query, refresh))

    async def fake_comics(slug, query, refresh):
        calls.append(("comics", slug, query, refresh))

    monkeypatch.setattr(main, "load_series", fake_series)
    monkeypatch.setattr(main, "load_comics", fake_comics)
    asyncio.run(main.load_entry("manga", "30002", "", True, title="Berserk"))
    asyncio.run(main.load_entry("comics", "asterix", "", False, title="Asterix le Gaulois"))
    asyncio.run(main.load_entry("comics", "asterix", "asterix gaulois", False, title="Asterix"))
    assert calls == [("series", 30002, "", True), ("comics", "asterix", "Asterix le Gaulois", False),
                     ("comics", "asterix", "asterix gaulois", False)]


def test_the_interface_registry_mirrors_the_server_one():
    """static/kinds.js names the same kinds, sources and tag prefixes as kinds.py, in the same order."""
    src = (STATIC / "kinds.js").read_text(encoding="utf-8")
    found = re.findall(r'name: "(\w+)", source: "(\w+)", type: "\w*", route: "\w+", api: "\w+", tag: "([\w-]+)"', src)
    assert found == [(k.name, k.source, k.tag) for k in kinds.KINDS.values()]
    assert f'export const DEFAULT = "{kinds.DEFAULT}";' in src
    assert '"/static/kinds.js?v=' in (STATIC / "sw.js").read_text(encoding="utf-8")
