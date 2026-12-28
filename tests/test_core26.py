"""The shared core of books, audiobooks and magazines (2.6.0): kinds registered but disabled, their settings,
shelves, profiles and reader libraries, while manga and comics behave as in 2.5."""
import asyncio
import dataclasses

import httpx
import pytest
from test_follow import raw
from test_komga import komga_only  # noqa: F401  (fixture)
from test_monitor import as_user


def run(coro):
    return asyncio.run(coro)


def enable(main, monkeypatch, *names):
    """Turn kinds on for one test, the way their milestone will (kinds.py flag, category map)."""
    live = main.kinds
    for name in names:
        monkeypatch.setitem(live.KINDS, name, dataclasses.replace(live.KINDS[name], enabled=True))
    monkeypatch.setattr(main, "CATEGORY_KIND", main.category_kinds())


def fake_kavita(main, monkeypatch, libraries):
    """Kavita's library and account endpoints, recording each call."""
    calls = []

    async def request(method, path, api_key=None, **kw):
        calls.append((method, path, kw.get("json")))
        if path == "/Library/libraries":
            return httpx.Response(200, json=libraries)
        if path == "/Library/create":
            libraries.append({"id": 10 + len(libraries), "name": kw["json"]["name"]})
            return httpx.Response(200)
        if path == "/Users":
            return httpx.Response(200, json=[{"id": 5, "username": "ami", "roles": ["Login"], "libraries": [{"id": 1}]},
                                             {"id": 1, "username": "admin", "roles": ["Admin"]}])
        return httpx.Response(200)

    monkeypatch.setattr(main.svc.kavita, "request", request)
    main.svc.kavita.libraries.clear()
    return calls


def created(calls):
    return [body for method, path, body in calls if path == "/Library/create"]


# ---------- Registry and shelves ----------

def test_disabled_kinds_have_no_shelf_category_or_health_check(app_module, monkeypatch, tmp_path):
    main = app_module
    import system
    assert {sh["kind"] for sh in main.shelves()} == {"manga", "comics", "book", "magazine"}  # all on since M4
    assert set(main.CATEGORY_KIND.values()) == {"manga", "comics", "book", "audiobook", "magazine"}
    assert main.torrent_shelf({"category": "music", "save_path": "/data/music/X"})["kind"] == "manga"
    for kind in ("manga", "comics"):
        monkeypatch.setitem(main.KINDS[kind], "local", tmp_path / kind)
        (tmp_path / kind).mkdir()
    monkeypatch.setitem(main.KINDS["book"], "local", tmp_path / "missing-books")

    async def no_services(fresh=False):
        return {}
    monkeypatch.setattr(system, "services", no_services)
    monkeypatch.setattr(system, "disks", lambda: [])
    main.LOOPS.clear()
    assert run(system.health())["items"] == []
    enable(main, monkeypatch, "book", "audiobook")  # an optional folder, even once enabled: never an error
    assert {sh["kind"] for sh in main.shelves()} == {"manga", "comics", "book", "magazine"}  # audiobooks: book shelves
    assert run(system.health())["items"] == []
    assert main.CATEGORY_KIND["books"] == "book" and main.CATEGORY_KIND["audiobooks"] == "audiobook"


def test_book_downloads_keep_their_author_and_title_folders(app_module, monkeypatch):
    main = app_module
    enable(main, monkeypatch, "book", "magazine")
    t = {"category": "books", "save_path": "/data/books/Ursula K. Le Guin/The Dispossessed/extra",
         "name": "The Dispossessed (2002) EPUB"}
    assert main.series_folder(t) == "Ursula K. Le Guin/The Dispossessed"
    assert main.series_folder({"category": "magazines", "save_path": "/data/magazines/Packet Review/2026"}) \
        == "Packet Review"
    assert main.series_folder({"category": "manga", "save_path": "/data/manga/Berserk/T01"}) == "Berserk"


def test_settings_drive_the_new_kinds_and_audiobooks_follow_the_book_folders(app_module):
    main = app_module
    import parse
    conf = main.conf
    assert main.KINDS["book"]["save"] == "/data/books" and main.KINDS["magazine"]["kavita"] == "/magazines"
    try:
        conf.put({"media.book_save_root": "/data/livres", "media.book_library": "Livres",
                  "media.magazine_komga_root": "/mags", "indexers.audiobook_categories": "3030,3040",
                  "download.magazine_category": "mags"})
        assert main.KINDS["audiobook"]["save"] == main.KINDS["book"]["save"] == "/data/livres"
        assert main.KINDS["audiobook"]["library"] == "Livres" and main.KINDS["audiobook"]["komga_library"] == "Livres"
        assert main.KINDS["magazine"]["komga"] == "/mags" and main.KINDS["magazine"]["category"] == "mags"
        assert parse.AUDIOBOOK_CATEGORIES == {3030, 3040} and main.kinds.KINDS["audiobook"].categories == {3030, 3040}
        assert main.CATEGORY_KIND["mags"] == "magazine"  # enabled since M4: its category is Lire's
        assert main.CATEGORY_KIND["books"] == "book"  # books: on since M2
    finally:
        conf.put({"indexers.audiobook_categories": None})
    assert parse.AUDIOBOOK_CATEGORIES == {3030}


# ---------- Reader libraries ----------

def test_book_and_magazine_libraries_are_made_from_scratch_once_their_folder_is_mounted(app_module, monkeypatch,
                                                                                       tmp_path):
    main = app_module
    calls = fake_kavita(main, monkeypatch, [{"id": 1, "name": "Mangas"}])
    monkeypatch.setitem(main.KINDS["book"], "local", tmp_path / "books")
    monkeypatch.setitem(main.KINDS["magazine"], "local", tmp_path / "magazines")
    assert not run(main.ensure_library(main.shelf("book")))  # not mounted: nothing made
    assert not created(calls)
    (tmp_path / "books").mkdir()
    lib = run(main.ensure_library(main.shelf("book")))
    body = created(calls)[0]
    assert lib == 11 and body["name"] == "Books" and body["folders"] == ["/books"]
    assert body["type"] == 2 and body["fileGroupTypes"] == [2, 3] and not body["allowScrobbling"]
    granted = [b for _, path, b in calls if path == "/Account/update"]
    assert len(granted) == 1 and granted[0]["libraries"] == [1, 11]  # readers can open it, the admin already can
    run(main.ensure_library(main.shelf("book", "en")))
    assert created(calls)[1]["name"] == "Books EN" and created(calls)[1]["folders"] == ["/books-lang/en"]
    assert (tmp_path / "books-lang" / "en").is_dir()
    assert not run(main.ensure_library(main.shelf("magazine")))  # magazines folder still missing
    (tmp_path / "magazines").mkdir()
    run(main.ensure_library(main.shelf("magazine")))
    assert created(calls)[-1]["type"] == 1 and created(calls)[-1]["fileGroupTypes"] == [1, 2, 3]
    before = len(calls)
    assert run(main.ensure_library(main.shelf("audiobook"))) is None and len(calls) == before  # no reader library


def test_kavita_092_gets_the_metadata_provider_it_requires(app_module, monkeypatch, tmp_path):
    main = app_module
    calls = fake_kavita(main, monkeypatch, [{"id": 1, "name": "Mangas"}])
    for kind in ("book", "magazine"):
        monkeypatch.setitem(main.KINDS[kind], "local", tmp_path / kind)
        (tmp_path / kind).mkdir()
        run(main.ensure_library(main.shelf(kind)))
    assert [b["metadataProvider"] for b in created(calls)] == [2, 4]  # Hardcover, ComicBookRoundup


def test_a_refused_library_says_why_instead_of_blaming_the_folder(app_module, monkeypatch, tmp_path):
    main = app_module
    monkeypatch.setitem(main.KINDS["book"], "local", tmp_path / "books")
    (tmp_path / "books").mkdir()

    async def request(method, path, api_key=None, **kw):
        if path == "/Library/list":
            return httpx.Response(200, json=[{"name": "books", "fullPath": "/books"}])
        if path == "/Library/create":
            r = httpx.Response(400, json={"title": "One or more validation errors occurred.",
                                          "errors": {"MetadataProvider": ["The field MetadataProvider is invalid."]}},
                               request=httpx.Request(method, "http://x" + path))
            r.raise_for_status()
        return httpx.Response(200, json=[])
    monkeypatch.setattr(main.svc.kavita, "request", request)
    main.svc.kavita.libraries.clear()
    entry = {"kind": "book", "by_key": {}}
    with pytest.raises(main.HTTPException) as caught:
        run(main.grab_entry(entry, [], 1))
    assert caught.value.status_code == 409
    assert "The field MetadataProvider is invalid." in caught.value.detail and "/books" not in caught.value.detail


@pytest.mark.parametrize(("answer", "text"), [
    ({"text": "Library name already exists."}, "Library name already exists."),
    ({"json": {"violations": [{"fieldName": "root", "message": "must not be blank"}]}}, "must not be blank"),
    ({"json": {"status": 500, "message": "invalid-metadata-provider"}}, "invalid-metadata-provider"),
    ({"text": "<html>Bad gateway</html>"}, "HTTP 400"),
    ({"text": ""}, "HTTP 400"),
])
def test_refusal_reads_what_each_reader_answers(app_module, answer, text):
    r = httpx.Response(400, request=httpx.Request("POST", "http://x"), **answer)
    assert app_module.svc.refusal(httpx.HTTPStatusError("x", request=r.request, response=r)) == text


def test_the_manga_libraries_of_other_languages_copy_the_default_one(app_module, monkeypatch, tmp_path):
    main = app_module
    calls = fake_kavita(main, monkeypatch, [{"id": 1, "name": "Mangas", "type": 0, "libraryFileTypes": [1, 4]}])
    for kind in ("manga", "comics"):
        monkeypatch.setitem(main.KINDS[kind], "local", tmp_path / kind)
        (tmp_path / kind).mkdir()
    run(main.ensure_library(main.shelf("comics")))  # none yet: made from scratch, as a comic library
    assert created(calls)[0]["type"] == 1 and created(calls)[0]["folders"] == ["/comics"]
    run(main.ensure_library(main.shelf("manga", "en")))
    body = created(calls)[1]
    assert body["name"] == "Mangas EN" and body["type"] == 0 and body["fileGroupTypes"] == [1, 4]


def test_magazine_library_is_made_in_komga_too(komga_only, monkeypatch, tmp_path):  # noqa: F811
    main, fake = komga_only
    monkeypatch.setitem(main.KINDS["magazine"], "local", tmp_path / "magazines")
    (tmp_path / "magazines").mkdir()
    lib = run(main.ensure_library(main.shelf("magazine")))
    made = next(x for x in fake.libraries if x["id"] == lib)
    assert made["name"] == "Magazines" and made["root"] == "/magazines"


# ---------- Profiles, formats, parsing ----------

def test_kind_profiles_stay_hidden_until_their_kind_is_on(app_module, monkeypatch):
    main = app_module
    import profiles
    assert [p["name"] for p in profiles.listed()] == ["Standard", "Ebook", "Magazine"]  # books M2, magazines M4
    assert profiles.shown_formats() == ("cbz", "cbr", "cb7", "pdf", "epub", "azw3", "mobi")
    listing = as_user(main, "admin").get("/api/profiles").json()
    assert [p["name"] for p in listing["profiles"]] == ["Standard", "Ebook", "Magazine"] and listing["formats"] == list(
        profiles.shown_formats())
    assert profiles.profile(None)["name"] == "Standard"
    assert profiles.profile(None, "book")["name"] == "Ebook" and profiles.profile(999, "magazine")["name"] == "Magazine"
    assert profiles.profile(None, "manga")["name"] == "Standard"
    audio = profiles.profile(None, "audiobook")
    assert audio["formats"] == ["m4b", "mp3"] and audio["cutoff"] == "m4b" and audio["min_mb"] == 20
    enable(main, monkeypatch, "book", "audiobook")
    assert [p["name"] for p in profiles.listed()] == ["Standard", "Ebook", "Magazine"]  # audiobooks: once ABS is set
    import importlib
    client = importlib.import_module("abs")
    monkeypatch.setattr(client, "ABS_URL", "http://abs.test")
    monkeypatch.setattr(client, "ABS_KEY", "k")
    assert [p["name"] for p in profiles.listed()] == ["Standard", "Ebook", "Audiobook", "Magazine"]
    assert profiles.shown_formats() == ("cbz", "cbr", "cb7", "pdf", "epub", "azw3", "mobi", "m4b", "mp3", "flac",
                                        "opus")


@pytest.mark.parametrize("title", ["Berserk T01 [MP3]", "Berserk T01 cbz m4b", "Berserk T01 flac opus"])
def test_audio_words_never_change_a_manga_release(app_module, title):
    main = app_module
    r = main.analyse(raw(title), [main.alias_tokens("Berserk")], lang=None)
    assert not ({"m4b", "mp3", "flac", "opus"} & r.formats)
    assert 1 in r.volumes


def test_a_kind_without_its_loader_has_no_page_and_magazines_discover_their_free_picks(app_module, monkeypatch):
    main = app_module
    from fastapi import HTTPException
    assert set(run(main.discover("magazine"))) == {"free"}  # the free magazines (test_magazines has the rest)
    live = main.kinds
    monkeypatch.setitem(live.KINDS, "magazine", dataclasses.replace(live.KINDS["magazine"], loader=""))
    with pytest.raises(HTTPException) as err:
        run(main.load_entry("magazine", "Q219293", "", False))  # a kind still being built
    assert err.value.status_code == 404
