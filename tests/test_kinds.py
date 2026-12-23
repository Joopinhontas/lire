"""The kinds registry (app/kinds.py and static/kinds.js): what differs between manga and comics, in one place."""
import asyncio
import dataclasses
import re
from pathlib import Path

import pytest
from fastapi import HTTPException

import kinds
import parse

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


def test_five_kinds_exist_all_are_enabled_and_manga_is_the_default():
    assert kinds.NAMES == ("manga", "comics", "book", "audiobook", "magazine")
    assert tuple(kinds.enabled()) == ("manga", "comics", "book", "audiobook", "magazine")
    assert tuple(kinds.homes()) == ("manga", "comics", "book", "magazine")  # audiobooks live in the books folders
    assert kinds.DEFAULT == "manga"
    assert kinds.get("nope").name == "manga" and kinds.get(None).name == "manga"
    assert kinds.get("magazine").name == "magazine"
    assert kinds.pick("comics") == "comics" and kinds.pick("book") == "book"  # an unknown kind falls back to manga
    assert kinds.pick("magazine") == "magazine" and kinds.pick("audiobook") == "audiobook"
    assert kinds.pick("mangas") == "manga"
    assert kinds.by_source(kinds.ANILIST) == ("manga",) and kinds.by_source(kinds.QUERY) == ("comics",)
    for name in ("comics", "manga", "book", "audiobook", "magazine"):
        assert re.fullmatch(kinds.PATTERN, name)
    for name in ("mangas", "books", "magazines"):
        assert not re.fullmatch(kinds.PATTERN, name), name


def test_the_new_kinds_carry_their_shelves_profiles_and_libraries():
    book, audio, mag = (kinds.KINDS[n] for n in ("book", "audiobook", "magazine"))
    assert (book.source, audio.source, mag.source) == (kinds.OPENLIBRARY, kinds.OPENLIBRARY, kinds.WIKIDATA)
    assert (book.category, audio.category, mag.category) == ("books", "audiobooks", "magazines")
    assert (book.library, audio.library, mag.library) == (kinds.BOOK, kinds.NO_LIBRARY, kinds.COMIC)
    assert (book.profile, audio.profile, mag.profile) == ("Ebook", "Audiobook", "Magazine")
    assert audio.home == "book" and book.home == "book" and mag.home == "magazine"
    assert (book.depth, audio.depth, mag.depth) == (2, 2, 1)
    assert not any(k.required for k in (book, audio, mag)) and kinds.KINDS["manga"].required
    assert "m4b" in audio.formats and "epub" in book.formats and "pdf" in mag.formats
    assert kinds.KINDS["manga"].formats == kinds.MANGA_FORMATS == kinds.KINDS["comics"].formats


def test_folder_names_of_books_are_author_then_title():
    assert kinds.clean_name('Dune: Messiah / "2"?') == "Dune - Messiah 2"
    assert kinds.folder_name("book", "Le Hobbit", ["J.R.R. Tolkien", "Other"]) == "J.R.R. Tolkien/Le Hobbit"
    assert kinds.folder_name("audiobook", "Le Hobbit", []) == "Unknown/Le Hobbit"
    assert kinds.folder_name("magazine", "Kernel: Pratique", ["X"]) == "Kernel - Pratique"
    assert kinds.folder_name("comics", "Asterix", ["Goscinny"]) == "Asterix"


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
    assert kinds.KINDS["book"].categories is parse.BOOK_CATEGORIES and kinds.KINDS["book"].search is parse.BOOK_SEARCH
    assert kinds.KINDS["audiobook"].categories is parse.AUDIOBOOK_CATEGORIES
    assert kinds.KINDS["magazine"].search is parse.MAGAZINE_SEARCH
    assert parse.BOOK_CATEGORIES == {7000, 7020} and parse.BOOK_SEARCH == {7000}
    assert parse.AUDIOBOOK_CATEGORIES == {3030} and parse.MAGAZINE_CATEGORIES == {7010}
    assert kinds.KINDS["comics"].albums and not kinds.KINDS["manga"].albums
    assert {n: k.max_volume for n, k in kinds.KINDS.items()} == {
        "manga": 400, "comics": 400, "book": 1, "audiobook": 1, "magazine": 99_999_999}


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
    live = main.kinds  # the registry of this app instance
    monkeypatch.setitem(live.KINDS, "magazine", dataclasses.replace(live.KINDS["magazine"], loader=""))
    with pytest.raises(HTTPException) as err:  # a kind without its loader yet (a kind still being built)
        asyncio.run(main.load_entry("magazine", "Q219293", "", False, title="MISC"))
    assert err.value.status_code == 404


def test_the_interface_registry_mirrors_the_server_one():
    """static/kinds.js names the same kinds, sources, tag prefixes and enabled flags as kinds.py, in order."""
    src = (STATIC / "kinds.js").read_text(encoding="utf-8")
    found = re.findall(r'name: "(\w+)", source: "(\w+)", type: "\w*", route: "\w+", api: "\w+", tag: "([\w-]+)"', src)
    assert found == [(k.name, k.source, k.tag) for k in kinds.KINDS.values()]
    blocks = re.split(r'\n  (?=\w+: \{)', src.split("export const KINDS = {", 1)[1].split("\n};", 1)[0])
    flags = {re.search(r'name: "(\w+)"', b).group(1): "enabled: false" not in b for b in blocks if 'name: "' in b}
    assert flags == {k.name: k.enabled for k in kinds.KINDS.values()}
    assert f'export const DEFAULT = "{kinds.DEFAULT}";' in src
    assert '"/static/kinds.js?v=' in (STATIC / "sw.js").read_text(encoding="utf-8")


def test_every_i18n_key_named_by_the_interface_registry_exists():
    src = (STATIC / "kinds.js").read_text(encoding="utf-8")
    keys = set(re.findall(r'(?:label|shelf|title|hint|placeholder|field|\w+Key): "([\w.]+)"', src))
    assert {"home.books", "feat.tidy.magazine", "home.bookHint", "home.magTitle"} <= keys
    libs = re.findall(r"lib: \{([^}]*)\}", src)  # the library page words of a kind: books and magazines have theirs
    assert len(libs) == 2
    keys |= {k for block in libs for k in re.findall(r'"([\w.]+)"', block)}
    assert {"bk.nWorks", "mag.n.magazine", "mag.lib.issueMonth"} <= keys
    strings = "".join((STATIC / f).read_text(encoding="utf-8") for f in ("i18n.js", "ops-i18n.js", "manual-import-i18n.js",
                                                                            "books-i18n.js", "magazines-i18n.js"))
    for key in sorted(keys):
        assert strings.count(f'"{key}":') == 2, key  # French and English
    for k in kinds.KINDS.values():
        for key in (f"mi.kind.{k.name}", f"ops.kind.{k.name}", f"ops.tag.{k.tag}x"):
            assert strings.count(f'"{key}":') == 2, key


def test_audiobooks_are_offered_only_once_audiobookshelf_is_set_up(monkeypatch):
    import importlib
    client = importlib.import_module("abs")
    monkeypatch.setattr(client, "ABS_URL", "")
    assert "audiobook" in kinds.enabled() and "audiobook" not in kinds.shown()
    monkeypatch.setattr(client, "ABS_URL", "http://abs.test")
    monkeypatch.setattr(client, "ABS_KEY", "k")
    assert kinds.shown() == ("manga", "comics", "book", "audiobook", "magazine")
