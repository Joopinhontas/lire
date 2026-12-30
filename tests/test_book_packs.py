"""Packs of books (book_packs.py): a release that holds several books of a series, whatever its name says. Each file
goes to its own book, the pack keeps seeding, the other books are not searched again, and the tidy of the work's folder
never renames another book after it. Titles and authors are made up."""
import asyncio
import os
from pathlib import PurePosixPath

import pytest
import test_books
from conftest import fresh_app
from test_books import uid

bk = test_books.bk  # the books fixture: made-up catalogue, books folder, grabs recorded

SERIES = {"key": "OL7L", "name": "The Lantern Road"}
AUTHOR = "Maeve Calloway"
HOME = f"{AUTHOR}/The Lantern Road"
FIRST = f"{HOME}/01 - The Lantern Road"
PACK = "The Lantern Road (Complete) - Maeve Calloway"


@pytest.fixture(scope="module")
def packs(tmp_path_factory):
    """book_packs of one app, for the cases that only read names: a fresh app for each would stay in memory."""
    with pytest.MonkeyPatch.context() as patch:
        fresh_app(patch, tmp_path_factory.mktemp("state"))
        import book_packs
        return book_packs


def run(coro):
    return asyncio.run(coro)


def works():
    import parse_book as pb
    titles = {"OL71W": ("The Lantern Road", "1"), "OL72W": ("A Crown of Reeds", "2"), "OL73W": ("The Salt Gate", "3"),
              "OL74W": ("Reeds", "4")}
    return {ref: pb.Work(titles=[(t, None)], authors=[AUTHOR], position=p) for ref, (t, p) in titles.items()}


@pytest.mark.parametrize(("name", "ref"), [
    ("A Crown of Reeds - Maeve Calloway", "OL72W"), ("02 - A Crown of Reeds", "OL72W"),
    ("Maeve Calloway - The Lantern Road 02 - A Crown of Reeds", "OL72W"), ("The Lantern Road 3 - The Salt Gate", "OL73W"),
    ("A Crown of Reeds (The Lantern Road #2)", "OL72W"), ("The_Lantern_Road_-_A_Crown_of_Reeds_-_Maeve_Calloway", "OL72W"),
    ("The.Lantern.Road.-.The.Salt.Gate", "OL73W"), ("Reeds - Maeve Calloway", "OL74W"),
    ("01 - The Lantern Road", "OL71W"), ("The Lantern Road - Maeve Calloway", "OL71W"),
    ("The Lantern Road 3", None), ("The Lantern Road 5 - The Last Mile", None), ("The Lantern Road - Omnibus", None),
    ("The Lantern Road Companion", None), ("Summary of The Salt Gate", None), ("Another Book", None)])
def test_a_file_name_says_which_book_of_the_series_it_is(app_module, name, ref):
    import book_packs
    assert book_packs.named(name, works(), SERIES["name"]) == ref


def test_only_sure_files_of_a_real_pack_are_given(app_module):
    import book_packs
    files = [f"{PACK}/{n}" for n in ("The Lantern Road.epub", "A Crown of Reeds.epub", "A Crown of Reeds.mobi",
                                     "The Salt Gate.epub", "The Salt Gate (illustrated).epub", "Notes.epub", "cover.jpg")]
    assert book_packs.given(files, works(), "OL71W", SERIES["name"]) == {
        "OL72W": [f"{PACK}/A Crown of Reeds.epub", f"{PACK}/A Crown of Reeds.mobi"]}  # two files for The Salt Gate: neither
    assert book_packs.given(["x/A Crown of Reeds.epub", "x/A Crown of Reeds.pdf"], works(), "OL71W", SERIES["name"]) == {}


# ---------- The tidy of a work folder that holds a pack ----------

def tidy_plan(files, held=None, folder=FIRST):
    import book_tidy
    p = book_tidy.plan_book(folder, files, held or {}, ["epub"])
    return [(m["from"], m["to"]) for m in p["moves"]], p["unmapped"]


def test_a_pack_with_one_folder_per_book_keeps_its_names(app_module):
    files = [f"{PACK}/{n}/{n}.epub" for n in ("A Crown of Reeds", "The Lantern Road", "The Salt Gate")]
    main_file = (files[1], "01 - The Lantern Road.epub")
    assert tidy_plan(files) == ([main_file], [files[0], files[2]])
    assert tidy_plan(files, dict.fromkeys(files, "h1")) == ([main_file], [files[0], files[2]])
    loose = [f.split("/", 1)[1] for f in files]  # no folder around the books: the download says they came together
    moved, left = tidy_plan(loose, dict.fromkeys(loose, "h1"))
    assert moved == [(loose[1], "01 - The Lantern Road.epub")] and left == [loose[0], loose[2]]


def test_a_second_tidy_leaves_the_rest_of_the_pack_alone(app_module):
    done = ["01 - The Lantern Road.epub", f"{PACK}/A Crown of Reeds.epub"]
    assert tidy_plan(done) == ([], [done[1]])
    assert tidy_plan(done, dict.fromkeys(done, "h1")) == ([], [done[1]])


def test_the_number_and_the_extra_words_tell_the_books_of_a_pack_apart(app_module):
    files = [f"{PACK}/The Lantern Road {n}.epub" for n in (1, 2, 3)]
    assert tidy_plan(files) == ([(files[0], "01 - The Lantern Road.epub")], files[1:])
    files = [f"{PACK}/The Lantern Road {n}.epub" for n in ("1 - The Lantern Road", "2 - A Crown of Reeds")]
    assert tidy_plan(files)[1] == [files[1]]


def test_two_releases_of_one_work_are_still_doubles(app_module):
    moved, left = tidy_plan(["A/Lantern.Road.epub", "B/The Lantern Road.epub"])
    assert sorted(to for _, to in moved) == ["01 - The Lantern Road+2.epub", "01 - The Lantern Road.epub"] and not left
    moved, left = tidy_plan(["A/The Lantern Road.epub", "A/The Lantern Road (retail).epub"])  # two copies in one release
    assert len(moved) == 1 and len(left) == 1


# ---------- From the file list to the shelves ----------

@pytest.fixture()
def pack(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    import importer
    import settings
    cat.authors["OL7A"] = AUTHOR
    for n, title in enumerate(("The Lantern Road", "A Crown of Reeds", "The Salt Gate"), 1):
        cat.works[f"OL7{n}W"] = {"title": title, "author": "OL7A", "year": 2020 + n, "editions": {"en": title},
                                 "series": {**SERIES, "position": str(n)}}
    root = main.shelf("book", "en")["local"]
    work = root / FIRST
    names = ["A Crown of Reeds/A Crown of Reeds.epub", "A Crown of Reeds/A Crown of Reeds.mobi",
             "The Lantern Road/The Lantern Road.epub", "The Salt Gate/The Salt Gate.epub", "Bonus/Letters.epub"]
    qb = {"files": [f"{PACK}/{n}" for n in names], "tags": "lire,lire-b-OL71W,lire-lang-en", "progress": 0.2, "scans": []}

    def land():
        for name in qb["files"]:
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_bytes(b"PK\x03\x04 " + name.encode())
        qb["progress"] = 1

    async def torrents(**params):
        save = f"{main.shelf('book', 'en')['save']}/{FIRST}"
        return [{"hash": "h7", "name": PACK, "save_path": save, "content_path": f"{save}/{PACK}", "size": 9,
                 "progress": qb["progress"], "state": "uploading" if qb["progress"] == 1 else "downloading",
                 "category": "books", "tags": qb["tags"], "completion_on": 1}]

    async def files(h):
        return [{"index": i, "name": n} for i, n in enumerate(qb["files"])]

    async def rename_file(h, old, new):
        (work / old).rename(work / new)
        qb["files"] = [new if n == old else n for n in qb["files"]]

    async def add_tags(hashes, tags):
        qb["tags"] += "," + tags

    async def scan_folder(folder):
        qb["scans"].append(folder)

    async def nothing(*a, **k):
        return None

    for name, fn in (("torrents", torrents), ("files", files), ("rename_file", rename_file), ("add_tags", add_tags),
                     ("skip_files", nothing)):
        monkeypatch.setattr(main.svc.qbit, name, fn)
    for name, fn in (("scan_folder", scan_folder), ("scan_library", nothing), ("library", nothing)):
        monkeypatch.setattr(main.svc.kavita, name, fn)
    monkeypatch.setattr(importer, "ensure_covers", nothing)
    for ref in ("OL71W", "OL72W"):  # the first two are wanted, nobody asked for the third
        books.ensure_row(run(books.load_book(ref)), "en", monitored=True, user_id=uid(main, "ami"))
    with main.db() as con:
        con.execute("INSERT INTO grabs (anilist_id, series, folder, release, info_hash, volumes, created_at, user_id) "
                    "VALUES (NULL, 'The Lantern Road', ?, ?, 'h7', '1', 0, ?)", (FIRST, PACK, uid(main, "ami")))
    importer.scan["tick"] = 1
    return main, books, root, qb, land, settings


def test_the_other_books_of_a_pack_are_on_their_way_as_soon_as_its_files_are_known(pack):
    main, books, root, qb, land, settings = pack
    assert run(books.downloading_refs("en")) == {"OL71W"}
    run(main.skip_twin_documents(run(main.svc.qbit.torrents())))
    assert set(qb["tags"].split(",")) >= {"lire-picked", "lire-with-OL72W", "lire-with-OL73W"}
    assert run(books.downloading_refs("en")) == {"OL71W", "OL72W", "OL73W"}
    assert main.series_tag(main.torrent_tags({"tags": qb["tags"]})) == "lire-b-OL71W"


@pytest.mark.parametrize("rename", [True, False])
def test_each_file_of_a_pack_goes_to_its_own_book(pack, rename):
    main, books, root, qb, land, settings = pack
    import importer
    import monitor
    settings.put({"media.rename": rename})
    land()
    run(importer.scanner_pass())
    second, third = f"{HOME}/02 - A Crown of Reeds", f"{HOME}/03 - The Salt Gate"
    names = sorted(p.relative_to(root / HOME).as_posix() for p in (root / HOME).rglob("*") if p.is_file())
    kept = "01 - The Lantern Road.epub" if rename else f"{PACK}/The Lantern Road/The Lantern Road.epub"
    assert names == sorted([f"01 - The Lantern Road/{x}" for x in (
        kept, f"{PACK}/A Crown of Reeds/A Crown of Reeds.epub.extra", f"{PACK}/A Crown of Reeds/A Crown of Reeds.mobi.extra",
        f"{PACK}/The Salt Gate/The Salt Gate.epub.extra", f"{PACK}/Bonus/Letters.epub")]
        + ["02 - A Crown of Reeds/02 - A Crown of Reeds.epub", "03 - The Salt Gate/03 - The Salt Gate.epub"])
    assert (root / second / "02 - A Crown of Reeds.epub").read_bytes().endswith(b"A Crown of Reeds.epub")
    for ref, monitored in (("OL71W", True), ("OL72W", True), ("OL73W", False)):
        s = books.row_of(ref, "en")
        if ref == "OL71W":  # its own book is read again a few minutes after the import, as before
            run(books.refresh(s))
        assert monitor.volume_rows(s["id"])[0]["has_file"] == 1 and bool(s["monitored"]) is monitored, ref
    assert books.disk_file("en", FIRST).stem.endswith("The Lantern Road")
    shelf = main.shelf("book", "en")
    assert qb["scans"] == [f"{shelf['kavita']}/{f}" for f in (FIRST, second, third)]
    with main.db() as con:
        told = {r[0] for r in con.execute("SELECT link FROM notifications WHERE kind = 'imported'")}
    assert told == {"#/livre/OL71W", "#/livre/OL72W"}  # who wanted the second book hears of it


def test_a_book_already_there_keeps_its_file(pack):
    main, books, root, qb, land, settings = pack
    import importer
    mine = root / HOME / "02 - A Crown of Reeds" / "mine.epub"
    mine.parent.mkdir(parents=True)
    mine.write_bytes(b"PK mine")
    land()
    run(importer.scanner_pass())
    assert [p.name for p in mine.parent.iterdir()] == ["mine.epub"] and mine.read_bytes() == b"PK mine"
    assert (root / FIRST / PACK / "A Crown of Reeds" / "A Crown of Reeds.epub").is_file()


def test_a_book_folder_linked_into_a_completed_folder_is_given_nothing(pack, tmp_path, monkeypatch):
    main, books, root, qb, land, settings = pack
    import completed
    import importer
    done = tmp_path / "completed"
    done.mkdir()
    real = completed.holds
    monkeypatch.setattr(completed, "holds", lambda folder: real(folder) or os.path.realpath(folder) == str(done))
    (root / HOME).mkdir(parents=True)
    (root / HOME / "02 - A Crown of Reeds").symlink_to(done)
    land()
    run(importer.scanner_pass())
    assert not list(done.iterdir()) and (root / FIRST / PACK / "A Crown of Reeds" / "A Crown of Reeds.epub").is_file()
    assert (root / HOME / "03 - The Salt Gate" / "03 - The Salt Gate.epub").is_file()  # the others are still given


def test_a_catalogue_that_is_down_never_stops_the_import(pack, monkeypatch):
    main, books, root, qb, land, settings = pack
    import importer

    async def down(*a, **k):
        raise OSError("down")
    monkeypatch.setattr(books.ol, "series_works", down)
    land()
    run(importer.scanner_pass())
    assert "lire-scanned" in qb["tags"] and (root / FIRST / PACK / "The Salt Gate" / "The Salt Gate.epub").is_file()


def test_a_disk_that_cannot_link_gets_a_copy_and_never_overwrites(app_module, tmp_path, monkeypatch):
    import book_packs
    src, dst = tmp_path / "a.epub", tmp_path / "x" / "b.epub"
    src.write_bytes(b"one")

    def refused(*a, **k):
        raise PermissionError
    monkeypatch.setattr(os, "link", refused)
    book_packs.place(src, dst)
    assert dst.read_bytes() == b"one" and [p.name for p in dst.parent.iterdir()] == ["b.epub"]
    src.write_bytes(b"two")
    with pytest.raises(FileExistsError):
        book_packs.place(src, dst)
    assert dst.read_bytes() == b"one" and [p.name for p in dst.parent.iterdir()] == ["b.epub"]


# ---------- A pack the import could not share out ----------

@pytest.mark.parametrize(("name", "ok"), [
    ("A Crown of Reeds.epub", True), ("02 - A Crown of Reeds - Maeve Calloway (2021) [retail].epub", True),
    ("The Lantern Road 2 - A Crown of Reeds [ENG].epub", True), ("A Crown of Reeds (The Lantern Road #2).epub", True),
    ("The Lantern Road 3 - A Crown of Reeds.epub", False),  # another number
    ("A Crown of Reeds - Part 1.epub", False), ("A Crown of Reeds + 2 stories.epub", False),
    ("A Crown of Reeds - The Return.epub", False),  # a longer title the catalogue does not know
    ("A Crown of Reeds 1-3.epub", False), ("A Crown of Reeds Omnibus.epub", False),
    ("A Crown of Reeds [GERMAN].epub", False), ("A Crown of Reeds (Swedish).epub", False),
    ("Pack FRENCH/A Crown of Reeds.epub", False)])
def test_a_file_left_in_another_folder_must_say_the_book_and_nothing_else(packs, name, ok):
    assert packs.sure(name, works()["OL72W"], SERIES["name"], "en") is ok


@pytest.mark.parametrize(("author", "name", "ok"), [
    ("Maeve J. Calloway", "A Crown of Reeds - Maeve J. Calloway", True),
    ("Maeve J. Calloway", "Calloway, Maeve J. - A Crown of Reeds", True),
    ("M.J.J. Calloway", "M. J. J. Calloway - A Crown of Reeds", True),
    ("V. E. Calloway", "A Crown of Reeds - V.E. Calloway", True),
    ("V. E. Calloway", "A Crown of Reeds V - V.E. Calloway", False),  # the first V is a number
    ("Maeve J. Calloway", "A Crown of Reeds J", False)])
def test_the_initials_of_an_author_are_part_of_the_name(packs, author, name, ok):
    import parse_book as pb
    work = pb.Work(titles=[("A Crown of Reeds", None)], authors=[author], position="2")
    assert packs.sure(f"{name}.epub", work, SERIES["name"], "en") is ok
    first = pb.Work(titles=[("The Lantern Road", None)], authors=[author], position="1")  # what share asks too
    name = name.replace("A Crown of Reeds", "The Lantern Road")
    assert (packs.named(name, {"OL71W": first}, SERIES["name"]) == "OL71W") is ok


@pytest.mark.parametrize(("series", "title", "name", "ok"), [
    ("The Lantern Road", "The Lantern Road: Lost Letters", "The Lantern Road - Maeve Calloway", False),
    ("The Lantern Road Saga", "The Lantern Road: Lost Letters", "The Lantern Road - Maeve Calloway", False),
    ("The Lantern Road", "The Lantern Road: Lost Letters", "The Lantern Road - Lost Letters", True),
    ("The Lantern Road", "The Lantern Road: A Novel", "The Lantern Road - Maeve Calloway", True),
    ("The Lantern Road", "The Lantern Road", "The Lantern Road - Maeve Calloway", True),
    ("The Lantern Road", "Lost Letters: The Return", "Lost Letters - Maeve Calloway", True)])
def test_the_name_of_the_series_is_not_a_book_with_a_longer_title(packs, series, title, name, ok):
    import parse_book as pb
    work = pb.Work(titles=[(title, None)], authors=[AUTHOR])
    assert (packs.named(name, {"OL79W": work}, series) == "OL79W") is ok
    assert bool(packs.given([f"{name}.epub", "Notes.epub"], {"OL79W": work}, None, series, "en")) is ok


def given(packs, *files, among=None, series=SERIES["name"]):
    return packs.given(files, among or works(), "OL71W", series, "en")


@pytest.mark.parametrize("folder", ["Samples", "sample", "Excerpts", "Extract", "Extraits", "Previews", "Summary",
                                    "Study Guides", "Reading Guide", "Samples and Extracts", "Samples (EPUB)",
                                    "The Lantern Road Samples", "Samples/A Crown of Reeds"])
def test_a_folder_of_samples_holds_no_whole_book(packs, folder):
    names = ("The Lantern Road", f"{folder}/A Crown of Reeds", "A Crown of Reeds")
    first, sample, whole = (f"{PACK}/{n}.epub" for n in names)
    assert given(packs, first, sample) == {}
    assert given(packs, first, sample, whole) == {"OL72W": [whole]}
    assert given(packs, "01 - The Lantern Road.epub", f"{folder}/A Crown of Reeds.epub") == {}


@pytest.mark.parametrize("folder", [
    "The Lantern Road (Complete + Reading Guide)", "The Lantern Road (Complete + Bonus Preview)",
    "The Lantern Road Complete and Reading Guide", "The Lantern Road (Complete) (Reading Guide)",
    "The Lantern Road & Study Guide", "The Lantern Road and Summary",
    "The Lantern Road (Reading Guide Edition)", "The Salt Gate (with bonus excerpt)"])
def test_a_folder_that_also_names_a_sample_or_a_guide_holds_the_books(packs, folder):
    files = [f"{folder}/{n}.epub" for n in ("The Lantern Road", "A Crown of Reeds", "The Salt Gate")]
    both = {"OL72W": [files[1]], "OL73W": [files[2]]}
    assert given(packs, *files) == both
    assert given(packs, "01 - The Lantern Road.epub", *files[1:]) == both  # the first book tidied, or an older file
    assert given(packs, *(f"{PACK}/{f}" for f in files)) == {k: [f"{PACK}/{f}" for f in v] for k, v in both.items()}


def test_a_series_with_guide_or_preview_in_its_title(packs):
    import parse_book as pb
    for series in ("The Reed Guide", "The Last Preview"):
        among = {f"OL7{n}W": pb.Work(titles=[(t, None)], authors=[AUTHOR], position=str(n))
                 for n, t in enumerate((series, "Harbour of Glass"), 1)}
        for folder, there in ((series, True), (f"{series} (Complete)", True), (f"{series} Samples", False),
                              (f"{series}/Extracts", False)):
            files = [f"{folder}/{series}.epub", f"{folder}/Harbour of Glass.epub"]
            assert (given(packs, *files, among=among, series=series) == {"OL72W": [files[1]]}) is there, folder


def test_another_edition_in_the_pack_does_not_hide_the_plain_file(packs):
    def left(*names):
        found = given(packs, *(f"{PACK}/{n}.epub" for n in names))
        return [PurePosixPath(r).stem for r in found.get("OL72W", [])]
    plain, shop = "A Crown of Reeds - Maeve Calloway", "A Crown of Reeds - Corner Shop Exclusive Edition - Maeve Calloway"
    assert left(plain, shop, "Notes") == [plain]
    assert left(shop, "Notes") == [shop]  # the only one: given as before
    assert left(plain, "A Crown of Reeds (illustrated)", "Notes") == []  # two sure files: neither
    assert left(shop, "A Crown of Reeds - Other Shop Edition", "Notes") == []  # none is sure
    assert left(plain) == []


@pytest.mark.parametrize("folder", ["The Lantern Road and Reeds Samples", "Samples 1", "Maeve Calloway Samples"])
def test_a_sample_is_never_preferred_to_another_edition(packs, folder):
    shop, plain = "A Crown of Reeds - Corner Shop Edition.epub", "A Crown of Reeds.epub"
    for pack in ("", f"{PACK}/", "The Lantern Road (Complete + Reading Guide)/"):
        first, sample = f"{pack}The Lantern Road.epub", f"{pack}{folder}/{plain}"
        assert given(packs, first, f"{pack}{shop}", sample) == {}, pack
        assert given(packs, first, f"{pack}{shop}", f"{pack}Whole/{plain}", sample) == {"OL72W": [f"{pack}Whole/{plain}"]}
        assert given(packs, first, f"{pack}{shop}", f"{pack}{plain}") == {"OL72W": [f"{pack}{plain}"]}


@pytest.mark.parametrize("rename", [True, False])
def test_the_import_leaves_samples_and_other_editions_in_place(pack, rename):
    main, books, root, qb, land, settings = pack
    import book_packs
    import importer
    settings.put({"media.rename": rename})
    left = ["A Crown of Reeds - Corner Shop Exclusive Edition.epub", "Samples/The Salt Gate.epub"]
    qb["files"] = [f"{PACK}/{n}" for n in ("The Lantern Road.epub", "A Crown of Reeds.epub", *left)]
    run(main.skip_twin_documents(run(main.svc.qbit.torrents())))
    assert "lire-with-OL72W" in qb["tags"] and "lire-with-OL73W" not in qb["tags"]
    land()
    for _ in range(2):  # a second pass changes nothing
        run(importer.scanner_pass())
        run(book_packs.share(main.shelf("book", "en"), FIRST))
        names = sorted(p.relative_to(root / HOME).as_posix() for p in (root / HOME).rglob("*") if p.is_file())
        own = "01 - The Lantern Road.epub" if rename else f"{PACK}/The Lantern Road.epub"
        assert names == sorted([f"01 - The Lantern Road/{own}", f"01 - The Lantern Road/{PACK}/A Crown of Reeds.epub.extra",
                                *(f"01 - The Lantern Road/{PACK}/{n}" for n in left),
                                "02 - A Crown of Reeds/02 - A Crown of Reeds.epub"])
    second = root / HOME / "02 - A Crown of Reeds" / "02 - A Crown of Reeds.epub"
    assert second.read_bytes().endswith(b"/A Crown of Reeds.epub")


def state(books, ref="OL72W"):
    import monitor
    return monitor.volume_rows(books.row_of(ref, "en")["id"])[0]


def test_a_pack_copied_in_after_the_import_is_not_downloaded_again(pack, monkeypatch):
    main, books, root, qb, land, settings = pack
    import importer
    import monitor
    qb["progress"] = 1  # done for the client, the library is still empty
    run(importer.scanner_pass())
    run(books.refresh(books.row_of("OL72W", "en")))
    assert not state(books)["has_file"]
    land()
    before = sorted(root.rglob("*"))
    run(books.refresh(books.row_of("OL72W", "en")))
    v = state(books)
    assert v["has_file"] == 1 and v["fmt"] == "epub" and v["file"].endswith("/A Crown of Reeds/A Crown of Reeds.epub")
    assert sorted(root.rglob("*")) == before  # nothing written
    page = test_books.as_user(main, "admin").get("/api/books/OL72W?lang=en").json()["ebook"]
    assert page["state"] == "owned" and page["file"] == "A Crown of Reeds.epub"

    async def down(*a, **k):
        return None
    monkeypatch.setattr(books.ol, "series_works", down)
    run(books.refresh(books.row_of("OL72W", "en")))
    assert state(books)["has_file"] == 1  # a catalogue that is down does not make it wanted again
    (root / FIRST / PACK / "A Crown of Reeds" / "A Crown of Reeds.epub").unlink()
    run(books.refresh(books.row_of("OL72W", "en")))
    assert not state(books)["has_file"] and monitor.volume_state(state(books), True, set(), "2026-06-15") == "missing"


def test_a_search_looks_in_the_packs_first(pack):
    main, books, root, qb, land, settings = pack
    import monitor
    land()
    assert not state(books)["has_file"]
    assert run(monitor.search_series(books.row_of("OL72W", "en")))["missing"] == []
    assert state(books)["has_file"] == 1


def test_a_search_does_not_take_a_part_of_a_download_for_the_book(pack):
    main, books, root, qb, land, settings = pack
    import monitor
    part = root / HOME / "02 - A Crown of Reeds" / "stalled" / "A Crown of Reeds.epub"
    part.parent.mkdir(parents=True)
    part.write_bytes(b"PK")  # what a stalled download left in the book's own folder: a replacement is still searched
    run(monitor.search_series(books.row_of("OL72W", "en")))
    assert not state(books)["has_file"]


def test_new_uploads_do_not_bring_a_book_a_pack_already_brought(pack, monkeypatch):
    main, books, root, qb, land, settings = pack
    import monitor
    upload = {"title": f"{AUTHOR} - A Crown of Reeds [EPUB]", "infoHash": "e1" * 20, "seeders": 9, "size": 2**21,
              "categories": [{"id": 7020}], "downloadUrl": "http://x/e", "indexerId": 1}
    grabbed = []

    async def latest(*a, **k):
        return [upload]

    async def grab(s, entry, picks, user=None):
        grabbed.append(s["ref"])
        return {r.title for r, _ in picks}, None
    monkeypatch.setattr(main.svc, "prowlarr_search", latest)
    monkeypatch.setattr(monitor, "grab", grab)
    land()
    qb["tags"] = "lire"  # the download is over for good
    run(monitor.rss_pass())
    assert grabbed == [] and state(books)["has_file"] == 1


@pytest.mark.parametrize("why", ["downloading", "client down", "format", "alone", "twice"])
def test_in_doubt_the_book_stays_wanted(pack, monkeypatch, why):
    main, books, root, qb, land, settings = pack
    land()
    here = root / FIRST / PACK
    if why == "downloading":
        qb["progress"] = 0.5
    elif why == "client down":
        async def down(**params):
            raise main.httpx.ConnectError("down")
        monkeypatch.setattr(main.svc.qbit, "torrents", down)
    elif why == "format":  # mobi is not in the book's profile
        (here / "A Crown of Reeds" / "A Crown of Reeds.epub").unlink()
    elif why == "alone":  # one book in the folder: no pack
        for other in ("The Lantern Road", "The Salt Gate", "Bonus"):
            next((here / other).glob("*.epub")).unlink()
    else:
        (here / "Bonus" / "Letters.epub").rename(here / "Bonus" / "A Crown of Reeds (illustrated).epub")
    run(books.refresh(books.row_of("OL72W", "en")))
    assert not state(books)["has_file"]


def test_a_file_under_a_folder_that_mentions_a_sample_is_not_the_book(pack, monkeypatch):
    main, books, root, qb, land, settings = pack
    import book_packs
    import parse_book as pb
    qb["tags"] = "lire"
    series, titles = "Salt and Reeds", ("Salt and Reeds", "The Glass Preview", "Harbour of Glass")
    among = {f"OL7{n}W": pb.Work(titles=[(t, None)], authors=["Maeve J. Calloway"], position=str(n))
             for n, t in enumerate(titles, 1)}

    async def series_of(card, lang):
        return among, series
    monkeypatch.setattr(book_packs, "series_of", series_of)
    s, card = books.row_of("OL72W", "en"), {"series": SERIES}
    for folder, there in (
            ("Salt and Reeds (Complete)", True), ("The Glass Preview", True), ("Salt and Reeds 2 - The Glass Preview", True),
            ("Salt and Reeds Samples", False), ("Salt and Reeds Study Guide", False), ("Salt & Reeds Extracts", False),
            ("Salt and Reeds - Maeve J. Calloway Samples", False), ("The Glass Preview (with bonus excerpt)", False),
            ("Salt and Reeds (Complete + Reading Guide)", False), ("Samples 1", False), ("Preview", False),
            ("The Glass Preview/Preview", False)):
        files = [root / FIRST / folder / f"{t}.epub" for t in titles]
        for f in files:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"PK")
        assert run(book_packs.elsewhere(s, card)) == (files[1] if there else None), folder
        for f in files:
            f.unlink()


def test_its_own_file_comes_first(pack):
    main, books, root, qb, land, settings = pack
    land()
    run(books.refresh(books.row_of("OL72W", "en")))
    mine = root / HOME / "02 - A Crown of Reeds" / "mine.epub"
    mine.parent.mkdir(parents=True)
    mine.write_bytes(b"PK mine")
    run(books.refresh(books.row_of("OL72W", "en")))
    assert state(books)["file"] == str(mine)


# ---------- Files that are links, disks that cannot link ----------

def texts(root):
    return {p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_a_pack_of_relative_links_gives_links_that_lead_somewhere(pack):
    main, _, root, _, land, settings = pack
    import importer
    land()
    kept = root.parent / "kept"
    kept.mkdir()
    for n, path in enumerate(p for p in list(root.rglob("*")) if p.is_file()):
        real = kept / f"{n}{path.suffix}"
        path.rename(real)
        path.symlink_to(os.path.relpath(real, path.parent))
    before = texts(root)
    settings.put({"media.rename": True})
    run(importer.scanner_pass())
    assert not [p for p in root.rglob("*") if p.is_symlink() and not p.exists()] and texts(root) == before
    assert (root / HOME / "02 - A Crown of Reeds" / "02 - A Crown of Reeds.epub").exists()


def test_a_disk_that_cannot_link_and_fills_up_leaves_no_half_book(pack, monkeypatch):
    import errno
    import shutil
    main, _, root, _, land, _ = pack
    import importer
    land()
    before, real = texts(root), shutil.copy2

    def no_link(src, dst):
        raise OSError(errno.EPERM, "no hard link here")

    def full(src, dst):
        real(src, dst)
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(os, "link", no_link)
    monkeypatch.setattr(shutil, "copy2", full)
    run(importer.scanner_pass())
    assert not list(root.rglob("*.part")) and texts(root) == before
    assert not (root / HOME / "02 - A Crown of Reeds" / "02 - A Crown of Reeds.epub").exists()


def test_a_better_format_of_a_book_sets_the_old_one_aside(bk, monkeypatch):
    main, books, _, root, _ = bk
    import importer
    import monitor
    import settings
    folder = "Claire Vautrin/La Maison des Brumes"
    settings.put({"media.rename": True})
    books.ensure_row(run(books.load_book("OL1W")), "fr", monitored=True, user_id=uid(main, "ami"))
    row = books.row_of("OL1W", "fr")
    for name in ("La Maison des Brumes.pdf", "R/Maison.Brumes.epub"):
        (root / folder / name).parent.mkdir(parents=True, exist_ok=True)
        (root / folder / name).write_bytes(b"PK " + name.encode())
    before = texts(root)
    with main.db() as con:
        con.execute("INSERT INTO upgrades (series_id, number, old_file, old_fmt, info_hash, release, created_at) "
                    "VALUES (?, 1, ?, 'pdf', 'h9', 'R', 0)", (row["id"], str(root / folder / "La Maison des Brumes.pdf")))

    async def none(*a, **k):
        return None
    for name in ("library", "scan_folder", "scan_library"):
        monkeypatch.setattr(main.svc.kavita, name, none)
    monkeypatch.setattr(main.svc.qbit, "add_tags", none)
    save = f"{main.shelf('book', 'fr')['save']}/{folder}"
    assert run(importer.import_folder("book", "fr", folder, [{
        "hash": "h9", "name": "R", "category": "books", "tags": "lire,lire-b-OL1W,lire-lang-fr", "save_path": save,
        "content_path": f"{save}/R", "progress": 1, "state": "uploading"}]))
    names = {p.name for p in (root / folder).rglob("*") if p.is_file()}
    assert names == {"La Maison des Brumes.epub", "La Maison des Brumes.pdf.replaced"} and texts(root) == before
    assert monitor.one_series(row["id"])
