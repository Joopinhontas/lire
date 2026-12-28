"""What Lire owns, read from a disk another program fills: books under any folder name (owned.py), folders behind links,
folders nobody may read (disk.py), and shelves that are not there (monitor.lost_now), through the disk or the reader."""
import json
import logging
import os
import shutil
import unicodedata

import fake_komga
import httpx
import pytest
import test_books
import test_komga
from test_books import CSRF, as_user, run, uid

bk = test_books.bk
komga_only = test_komga.komga_only
MISTS = "Claire Vautrin/La Maison des Brumes"
SEEN, EMPTIED = "monitor.shelves_seen", "monitor.shelves_emptied"


def put(root, *paths, data=b"PK a book"):
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)


def follow(main, books, ref="OL1W", lang="fr", kind="book"):
    entry = run(books.load_book(ref))
    if kind == "audiobook":
        entry = {**entry, "kind": kind}
    books.ensure_row(entry, lang, monitored=True, user_id=uid(main, "admin"))
    return books.row_of(ref, lang, kind)


def row(main, kind, ref, folder, files=(), lang="fr", kavita_id=None):
    with main.db() as con:
        sid = con.execute("INSERT INTO series_monitor (kind, ref, lang, title, query, names, folder, monitored, added_at, "
                          "kavita_id) VALUES (?,?,?,?,?,?,?,1,0,?)",
                          (kind, ref, lang, folder, folder, json.dumps([folder]), folder, kavita_id)).lastrowid
        con.executemany("INSERT INTO series_volumes (series_id, number, monitored, has_file, file, fmt) VALUES "
                        "(?,?,1,1,?,'CBZ')", [(sid, n + 1, f) for n, f in enumerate(files)])
    return sid


def owned_of(main, sid):
    with main.db() as con:
        return [n for (n,) in con.execute("SELECT number FROM series_volumes WHERE series_id = ? AND has_file = 1 "
                                          "ORDER BY number", (sid,))]


def health(main):
    items = as_user(main, "admin").get("/api/admin/system/health").json()["items"]
    return {i["code"]: i["params"] for i in items if i["code"] in ("shelf_lost", "reader_empty", "library_missing")
            and not i["params"]["path"].startswith("/library/")}  # the kinds a test does not set up


# ---------- A shelf that is not there ----------

@pytest.mark.parametrize("how", ["absent", "empty", "unreadable", "leftovers"])
def test_a_lost_shelf_keeps_what_was_owned_and_searches_nothing(bk, how, caplog):
    main, books, cat, root, grabbed = bk
    import monitor
    put(root, f"{MISTS}/La Maison des Brumes.epub")
    s = follow(main, books)
    run(books.refresh(s))
    assert books.volume_of(s)["has_file"]
    away = root.with_name("away")
    root.rename(away)
    if how != "absent":
        root.mkdir(mode=0o000 if how == "unreadable" else 0o755)
    if how == "leftovers":
        put(root, "@eaDir/x.epub", "readme.txt")
    other = follow(main, books, "OL2W", "fr")
    with caplog.at_level(logging.WARNING, "lire"):
        for _ in range(3):
            run(books.refresh(books.row_of("OL1W", "fr")))
            run(monitor.refresh_series(books.row_of("OL1W", "fr")))
    v = books.volume_of(s)
    assert v["has_file"] and v["file"].endswith("La Maison des Brumes.epub") and v["fmt"] == "epub"
    assert sum("nothing is searched" in r.message for r in caplog.records) == 1  # said once
    run(monitor.search_pass(None, 0))
    admin = as_user(main, "admin")
    assert admin.post(f"/api/servarr/series/{other['id']}/search", json={}, headers=CSRF).status_code == 409
    assert not grabbed
    lost = health(main)["shelf_lost"]
    assert lost == {"kind": "book", "lang": "fr", "path": str(root), "files": 1, "reader": "", "accept": True}

    if root.exists():
        root.chmod(0o755)
        for p in sorted(root.rglob("*"), reverse=True):
            p.rmdir() if p.is_dir() else p.unlink()
        root.rmdir()
    away.rename(root)
    assert not health(main) and not run(monitor.lost_shelves())  # mounted again: nothing to do by hand


def test_a_deleted_book_is_missing_while_others_remain(bk):
    main, books, cat, root, grabbed = bk
    put(root, f"{MISTS}/a.epub", "Claire Vautrin/Salt/Salt.epub")
    one, two = follow(main, books), follow(main, books, "OL2W")
    for s in (one, two):
        run(books.refresh(s))
    (root / MISTS / "a.epub").unlink()
    run(books.refresh(books.row_of("OL1W", "fr")))
    assert not books.volume_of(one)["has_file"] and books.volume_of(two)["has_file"] and not health(main)


def test_deleting_the_last_book_is_confirmed_by_an_admin(bk):
    main, books, cat, root, grabbed = bk
    import monitor
    put(root, f"{MISTS}/a.epub")
    s = follow(main, books)
    run(books.refresh(s))
    (root / MISTS / "a.epub").unlink()
    run(books.refresh(books.row_of("OL1W", "fr")))
    assert books.volume_of(s)["has_file"]
    member, admin = as_user(main, "ami"), as_user(main, "admin")
    url = "/api/admin/system/shelves/book/fr/empty"
    assert member.post(url, headers=CSRF).status_code == 403
    assert admin.post("/api/admin/system/shelves/book/en/empty", headers=CSRF).status_code == 409
    assert admin.post(url, headers=CSRF).status_code == 200
    assert not books.volume_of(s)["has_file"] and not health(main)
    run(monitor.search_pass(None, 0))
    assert [g["titles"] for g in grabbed] == [["Claire Vautrin - La Maison des Brumes (2025) [EPUB]"]]
    assert admin.post(url, headers=CSRF).status_code == 409  # nothing left to confirm


def test_a_new_empty_library_works_as_usual(bk):
    main, books, cat, root, grabbed = bk
    import monitor
    follow(main, books)
    run(monitor.search_pass(None, 0))
    assert len(grabbed) == 1 and "shelf_lost" not in health(main)


def test_audiobooks_and_magazines_of_a_lost_shelf_are_kept_too(bk, tmp_path, monkeypatch):
    main, books, cat, root, grabbed = bk
    import magazines  # noqa: F401  brings the magazine hooks
    import monitor
    mags = tmp_path / "magazines"
    monkeypatch.setitem(main.KINDS["magazine"], "local", mags)
    audio = row(main, "audiobook", "OL1W", MISTS, [str(root / MISTS / "01.mp3")])
    issue = row(main, "magazine", "byte-notes", "Byte Notes", [str(mags / "Byte Notes/x.pdf")])
    for s in monitor.series_rows():
        run(monitor.refresh_series(s))
    assert owned_of(main, audio) == [1] and owned_of(main, issue) == [1]
    assert set(run(monitor.lost_shelves())) == {("book", "fr"), ("magazine", "fr")}


def test_one_kind_or_one_folder_failing_stops_nothing_else(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    import monitor

    async def broken():
        raise PermissionError(13, "Permission denied")

    async def none(*a, **k):
        return None
    monkeypatch.setattr(monitor, "IMPORTERS", [broken])
    monkeypatch.setattr(main.svc.kavita, "library", none)
    put(root, f"{MISTS}/a.epub")
    (root / "lost+found").mkdir(mode=0o000)
    (root / "Private").mkdir(mode=0o000)
    s = follow(main, books)
    monitor._import["due"] = 0
    run(monitor.refresh_pass())
    for name in ("lost+found", "Private"):
        (root / name).chmod(0o755)
    assert books.volume_of(s)["has_file"]


def test_a_folder_that_refuses_or_a_dead_link_does_not_lose_its_book(bk, tmp_path):
    main, books, cat, root, grabbed = bk
    put(root, "Nora Quill/Glass/Glass.epub", f"{MISTS}/a.epub")
    put(tmp_path / "disk2", "Salt/Salt.epub")
    (root / "Claire Vautrin/Salt").symlink_to(tmp_path / "disk2/Salt")
    closed, linked = follow(main, books), follow(main, books, "OL2W")
    for s in (closed, linked):
        run(books.refresh(s))
        assert books.volume_of(s)["has_file"]
    (root / MISTS).chmod(0o000)
    (tmp_path / "disk2").rename(tmp_path / "unmounted")
    for ref in ("OL1W", "OL2W"):
        run(books.refresh(books.row_of(ref, "fr")))
    (root / MISTS).chmod(0o755)
    assert books.volume_of(closed)["has_file"] and books.volume_of(linked)["has_file"]


# ---------- The same, seen through the reader ----------

@pytest.fixture()
def reader(komga_only, monkeypatch, tmp_path):
    """Komga lists two manga; `disk` puts their files where Lire sees them."""
    main, fake = komga_only
    import monitor
    import releases_calendar as rc
    fake.add_series("S2", "LIBM", "Hana Saga", [("H1", "Hana Saga T01.cbz", 90)])

    async def nothing(*a, **k):
        return {}
    monkeypatch.setattr(rc, "google_books", nothing)
    root = tmp_path / "manga"
    monkeypatch.setitem(main.KINDS["manga"], "local", root)

    def on_disk():
        put(root, *(b["url"].removeprefix("/manga/") for b in fake.books.values()))
    ids = [row(main, "manga", f"k{sid}", name, kavita_id=sid) for sid, name in (("S1", "Berserk"), ("S2", "Hana Saga"))]

    def refresh():
        for s in monitor.series_rows():
            run(monitor.refresh_series(s))
        return [owned_of(main, sid) for sid in ids]
    return main, fake, monitor, root, on_disk, refresh


def hide(fake, *series, back=False):
    for x in (*fake.series.values(), *fake.books.values()):
        if (x.get("seriesId") or x["id"]) in (series or fake.series):
            x["deleted"] = not back


ALL = [[1, 2, 3, 4], [1]]


@pytest.mark.parametrize("sees_files", [True, False])
def test_a_reader_that_lists_nothing_any_more_does_not_empty_the_shelf(reader, sees_files):
    main, fake, monitor, root, on_disk, refresh = reader
    if sees_files:
        on_disk()
    assert refresh() == ALL
    hide(fake)
    assert refresh() == ALL
    item = health(main)["reader_empty"]
    assert item["reader"] == "Komga" and item["files"] == 5 and item["accept"] is not sees_files
    run(monitor.import_library())
    assert len(monitor.series_rows()) == 2 and refresh() == ALL  # nor does the library import forget the series
    assert not monitor.due_for_search(None, run(monitor.lost_shelves()))
    s = monitor.series_rows()[0]
    with pytest.raises(main.HTTPException):
        run(monitor.search_series(s))
    entry = {"kind": "manga", "anilist_id": s["ref"], "card": {"id": s["ref"]}, "names": ["Berserk"], "releases": []}

    async def no_torrents(**kw):
        return []
    main.svc.qbit.torrents = no_torrents
    assert run(main.ownership(entry, "fr"))[0] == {1, 2, 3, 4}  # the series page does not offer them again

    hide(fake, back=True)
    monitor._import["due"] = float("inf")
    run(monitor.refresh_pass())
    assert "reader_empty" not in health(main) and refresh() == ALL


def test_the_storage_of_lire_and_of_the_reader_gone_together(reader):
    main, fake, monitor, root, on_disk, refresh = reader
    on_disk()
    assert refresh() == ALL and health(main) == {}
    root.rename(root.with_name("away"))
    hide(fake)
    assert refresh() == ALL and "shelf_lost" in health(main) and "library_missing" not in health(main)
    root.with_name("away").rename(root)
    hide(fake, back=True)
    monitor._import["due"] = float("inf")
    run(monitor.refresh_pass())
    assert refresh() == ALL and health(main) == {}


def test_a_series_the_reader_dropped_is_judged_on_the_disk(reader):
    main, fake, monitor, root, on_disk, refresh = reader
    on_disk()
    assert refresh() == ALL
    hide(fake, "S1")
    assert refresh() == ALL  # its files are still there
    (root / "Berserk/Berserk T02.cbz").unlink()
    assert refresh() == [[1, 3, 4], [1]] and health(main) == {}  # this one really is gone
    hide(fake, "S1", back=True)
    fake.books["B1"]["url"] = "/manga/Berserk/Berserk T07.cbz"  # numbered another way by the reader: not kept twice
    (root / "Berserk/Berserk T01.cbz").rename(root / "Berserk/Berserk T07.cbz")
    fake.books.pop("B2")
    assert refresh()[0] == [3, 4, 7]


def test_without_the_folder_one_series_dropped_by_the_reader_is_gone(reader):
    main, fake, monitor, root, on_disk, refresh = reader
    assert refresh() == ALL
    hide(fake, "S1")
    assert refresh() == [[], [1]] and "reader_empty" not in health(main)


def test_a_shelf_really_emptied_in_the_reader_is_confirmed_once(reader):
    main, fake, monitor, root, on_disk, refresh = reader
    assert refresh() == ALL
    hide(fake)
    refresh()
    assert as_user(main, "admin").post("/api/admin/system/shelves/manga/fr/empty", headers=CSRF).status_code == 200
    assert refresh() == [[], []] and "reader_empty" not in health(main)


def test_people_who_do_not_mount_their_manga_are_not_blocked(reader):
    main, fake, monitor, root, on_disk, refresh = reader
    assert refresh() == ALL and run(monitor.lost_shelves()) == {}


def test_next_to_nothing_listed_is_a_lost_shelf_and_a_big_cleanup_is_not(reader):
    main, fake, monitor, root, on_disk, refresh = reader
    import settings
    for n in range(38):
        row(main, "manga", f"x{n}", f"Serie {n}", [f"/manga/Serie {n}/T01.cbz"], kavita_id=f"X{n}")
    refresh_ids = main.shelf("manga")
    for listed, lost in ((3, True), (4, False), (0, True), (38, False)):
        monitor.note_listing(refresh_ids, listed)
        assert settings.get_raw(EMPTIED, []) == (["manga:fr"] if lost else []), listed


# ---------- Books under another name ----------

W = "La Maison des Brumes"
OWNED = [
    f"Claire Vautrin/{W} (2025)/x.epub", f"Claire Vautrin/{W} (12)/{W} - Claire Vautrin.epub", f"Claire Vautrin/{W}.epub",
    f"Claire Vautrin - {W}.epub", f"{W} - Claire Vautrin.epub", f"Vautrin, Claire/{W}/x.epub",
    "claire vautrin/la maison des brumes/x.epub", f"Claire Vautrin/{W} [EPUB]/x.epub", f"C. Vautrin/{W}/x.epub",
    f"Claire Vautrin/Les Veilleurs/{W}/x.epub", f"Claire Vautrin/2025 - {W}/x.epub", f"Claire Vautrin/{W} (Roman)/x.epub",
    f"Claire Vautrin/Claire Vautrin - {W} (2025)/Claire.Vautrin.{W.replace(' ', '.')}.FRENCH.EPUB-GRP/x.epub",
    "Claire Vautrin/La.Maison.des.Brumes.2025.epub",
    unicodedata.normalize("NFD", f"Claire Vautrin/{W} (Édition 2025)/x.epub"), "Claire Vautrin/Maison des Brumes/x.epub",
]
NOT_OWNED = [
    f"Claire Vautrin/{W} 2/x.epub", f"Claire Vautrin/{W}, tome 3.epub", f"Claire Vautrin/Le Retour de {W}/x.epub",
    f"Paul Ravel/{W}/x.epub", f"{W}.epub", f"Paul Ravel - {W}.epub", f"Claire Vautrin/{W} (extrait)/x.epub",
    f"Claire Vautrin/{W} - Guide de lecture/x.epub", f"Claire Vautrin/{W} (English)/x.epub", f"Claire Vautrin/{W} (2025)/x.txt",
    f"Claire Vautrin/{W} et autres romans/x.epub", f"Claire Vautrin/{W} (2025)/.x.epub", f"Claire Vautrin/{W} (2025)/x.mp3",
    "Claire Vautrin/Brumes/x.epub", f"Claire Vautrin/{W} (2025)/Salt.epub",
]


def start_over(main, books, root, grabbed, path):
    """A wanted book again, and a shelf that holds this one path."""
    import owned
    shutil.rmtree(root)
    put(root, path)
    owned._shelves.clear()
    grabbed.clear()
    with main.db() as con:
        con.execute("DELETE FROM series_volumes")
        con.execute("DELETE FROM series_monitor")
    return follow(main, books)


def test_a_wanted_book_filed_under_another_name_is_owned(bk):
    main, books, cat, root, grabbed = bk
    import monitor
    for path in OWNED:
        s = start_over(main, books, root, grabbed, path)
        before = sorted(root.rglob("*"))
        run(monitor.search_pass(None, 0))  # filed since the last refresh: seen before anything is grabbed
        v = books.volume_of(s)
        assert v["has_file"] and v["file"] == str(root / path) and not grabbed, path
        run(books.refresh(books.row_of("OL1W", "fr")))
        assert books.volume_of(s)["has_file"] and sorted(root.rglob("*")) == before, path
        page = as_user(main, "admin").get("/api/books/OL1W?lang=fr").json()
        assert page["ebook"]["state"] == "owned", path


def test_what_is_not_surely_the_book_leaves_it_wanted(bk):
    main, books, cat, root, grabbed = bk
    import monitor
    for path in NOT_OWNED:
        s = start_over(main, books, root, grabbed, path)
        run(books.refresh(s))
        assert not books.volume_of(s)["has_file"], path
        run(monitor.search_pass(None, 0))
        assert len(grabbed) == 1, path


def test_short_and_english_titles_are_not_found_inside_others(bk):
    main, books, cat, root, grabbed = bk
    s = follow(main, books, "OL20W", "en")
    shelf = main.shelf("book", "en")["local"]
    put(shelf, "Nora Quill/New Glass/x.epub", "Nora Quill/The Book of Glass/x.epub", "Nora Quill/Glass 2/x.epub",
        "Nora Quill/Glass Quill/x.epub", "Nora Quill/Glass (Complete)/x.epub", "Ana Bell/Glass/x.epub",
        "Nora Quill/Salt and Glass.epub")
    run(books.refresh(s))
    assert not books.volume_of(s)["has_file"]
    put(shelf, "Quill, Nora/Glass - A Novel (2022)/Glass.epub")
    import owned
    owned._shelves.clear()
    run(books.refresh(books.row_of("OL20W", "en")))
    assert "A Novel" in books.volume_of(s)["file"]


def test_the_scan_gives_files_to_wanted_books_and_two_books_never_share_one(bk):
    main, books, cat, root, grabbed = bk
    cat.works["OL5W"] = {**cat.works["OL1W"]}  # the same book twice in the catalogue: nobody knows whose file it is
    put(root, "Claire Vautrin/Salt (2024)/Salt.epub", f"Claire Vautrin/{W} (2025)/x.epub")
    salt = follow(main, books, "OL2W")
    twins = [follow(main, books, "OL1W"), follow(main, books, "OL5W")]
    run(books.scan_library())
    assert books.volume_of(salt)["has_file"] and books.row_of("OL2W", "fr")["folder"] == "Claire Vautrin/Salt (2024)"
    files = [books.volume_of(t)["file"] for t in twins]
    assert files.count(None) >= 1


def test_a_file_still_being_downloaded_is_not_owned_yet(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    import tidy
    s = follow(main, books)
    path = f"Claire Vautrin/{W} (2025)/x.epub"
    put(root, path)
    state = {"progress": 0.4}

    async def torrents(**kw):
        return [{"hash": "a" * 40, "save_path": "/dl/books", "state": "downloading", "category": "", "tags": "", **state}]

    async def files(h):
        return [{"name": path}]
    monkeypatch.setattr(main.svc.qbit, "torrents", torrents)
    monkeypatch.setattr(main.svc.qbit, "files", files)
    monkeypatch.setattr(tidy, "to_local", lambda p: root)
    run(books.refresh(s))
    assert not books.volume_of(s)["has_file"]
    state["progress"] = 1
    run(books.refresh(books.row_of("OL1W", "fr")))
    assert books.volume_of(s)["has_file"]


@pytest.mark.parametrize("failed", [True, False])
def test_a_download_brought_by_another_program_is_seen_before_the_next_search(bk, failed):
    main, books, cat, root, grabbed = bk
    import monitor
    follow(main, books)
    with main.db() as con:
        cols = {r[1] for r in con.execute("PRAGMA table_info(grabs)")}
        values = {"info_hash": "a1" * 20, "folder": MISTS, "title": "x", "created_at": 1, "volumes": "1", "lang": "fr"}
        values = {k: v for k, v in values.items() if k in cols}
        con.execute(f"INSERT INTO grabs ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", (*values.values(),))
        if failed:  # what it left in the folder was set aside: not the book
            con.execute("INSERT INTO failed (info_hash, created_at) VALUES (?, 2)", ("a1" * 20,))
    put(root, f"{MISTS}/x.epub")
    run(monitor.search_series(books.row_of("OL1W", "fr")))
    assert bool(grabbed) is failed


# ---------- Another book in the book's own folder ----------

SERIES = "Claire Vautrin/Les Veilleurs"
# (files in the own folder, the one that is the book or None): 'Les Veilleurs' is the first of a series the catalogue
# does not know about, so its own folder is the one another program uses for the series.
OWN_FOLDER = [
    (["02 - La Maison des Brumes.epub"], None), (["Tome 2.epub"], None), (["T02.epub"], None), (["#2.epub"], None),
    (["Les Veilleurs - Tome 2.epub"], None), (["Les.Veilleurs.T02.La.Maison.des.Brumes.epub"], None),
    (["Claire Vautrin - Les Veilleurs - 02 - La Maison des Brumes.epub"], None), (["02 - La Maison des Brumes/x.epub"], None),
    (["Tome 2.epub", "03. Le Dernier Port.epub"], None), (["Les Veilleurs #2 - La Maison des Brumes.epub"], None),
    (["Vol. 2 - 4.epub"], None), (["Les Veilleurs 02 - La Maison des Brumes.epub"], None),
    (["Tome 2.epub", "Tome 1.epub"], "Tome 1.epub"), (["02 - La Maison des Brumes.epub", "Les Veilleurs.mobi"], "Les Veilleurs.mobi"),
    (["02 - La Maison des Brumes.epub", "01 - L'Eveil.epub"], "01 - L'Eveil.epub"),
    (["Tome 2.epub", "abc.epub"], "abc.epub"),
    *(([name], name) for name in (
        "Les Veilleurs.epub", "x.epub", "Veilleurs.epub", "La Maison des Brumes.epub", "Tome 1.epub", "T01-T03.epub",
        "Tome 1 a 3.epub", "02 - Les Veilleurs.epub", "La Garde 3 - Les Veilleurs.epub", "Les Veilleurs - La Garde, tome 3.epub",
        "1984.epub", "2019 - La Garde.epub", "Les Veilleurs (2019).epub", "Les Veilleurs v2.epub", "Les Veilleurs (2).epub",
        "Catch 22.epub", "Les Veilleurs/x.epub", "CD2/x.epub")),
]


@pytest.mark.parametrize("folder", [SERIES, SERIES.lower()])
def test_another_volume_in_the_own_folder_is_not_the_book(bk, folder):
    main, books, cat, root, grabbed = bk
    import owned
    cat.works["OL7W"] = {"title": "Les Veilleurs", "author": "OL1A", "year": 2019, "editions": {"fr": "Les Veilleurs"}}
    follow(main, books, "OL7W")
    wrong = []
    for files, book in OWN_FOLDER:
        shutil.rmtree(root)
        put(root, *(f"{folder}/{f}" for f in files))
        owned._shelves.clear()
        with main.db() as con:  # owned until now: the rule corrects what an older version believed
            con.execute("UPDATE series_monitor SET folder = ?", (SERIES,))
            con.execute("UPDATE series_volumes SET has_file = 1, file = ?", (str(root / folder / files[0]),))
        run(books.refresh(books.row_of("OL7W", "fr")))
        v = books.volume_of(books.row_of("OL7W", "fr"))
        if v["file"] != (book and str(root / folder / book)) or v["has_file"] != bool(book):
            wrong.append((files, v["file"]))
        page = as_user(main, "admin").get("/api/books/OL7W?lang=fr").json()
        if (page["ebook"]["state"] == "owned") != bool(book):
            wrong.append((files, page["ebook"]["state"]))
    assert not wrong


def test_a_book_believed_owned_through_another_volume_is_wanted_again(bk):
    main, books, cat, root, grabbed = bk
    import monitor
    cat.works["OL1W"]["series"] = {"key": "/s/1", "name": "Les Veilleurs", "position": "3"}
    s = follow(main, books)
    folder = books.row_of("OL1W", "fr")["folder"]
    put(root, f"{folder}/Tome 2.epub")
    with main.db() as con:
        con.execute("UPDATE series_volumes SET has_file = 1, file = ?", (str(root / folder / "Tome 2.epub"),))
    run(books.refresh(books.row_of("OL1W", "fr")))
    assert not books.volume_of(s)["has_file"]
    run(monitor.search_pass(None, 0))
    assert len(grabbed) == 1
    put(root, f"{folder}/Tome 3.epub")
    run(books.refresh(books.row_of("OL1W", "fr")))
    assert books.volume_of(s)["file"].endswith("Tome 3.epub")


def test_the_own_folder_is_read_against_the_number_and_the_title_of_the_book(bk):
    import owned
    main, books, cat, root, grabbed = bk

    def another(name, title, position=None, kind="book", folder="A/B"):
        card = {"title": title, "authors": ["Claire Vautrin"], "position": position, "series": {"name": "Les Veilleurs"}}
        return owned.says_another(name, owned.wanted({"lang": "fr", "title": None, "folder": folder}, card), kind)
    assert not another("Tome 2.epub", "La Maison des Brumes", 2) and another("Tome 1.epub", "La Maison des Brumes", 2)
    assert not another("03 - Maison Brumes.epub", "La Maison des Brumes")  # cut, but it says the book
    assert not another("Tome 3.epub", "La Garde", "2.5")  # nobody knows what number that one has
    assert not another("Tome 2.epub", "Les Veilleurs, tome 2") and another("Tome 3.epub", "Les Veilleurs, tome 2")
    assert not another("Tome 3.epub", "La Garde", folder="A/B/03 - La Garde")
    for title in ("1984", "Catch 22", "13", "300 jours", "Fahrenheit 451"):
        assert not another(f"{title}.epub", title) and not another(f"{title} - Claire Vautrin.epub", title), title
    assert not another("22 - Catch.epub", "Catch 22") and another("Catch 22 - Tome 2.epub", "Catch 22")
    for track in ("13 - Les Veilleurs.mp3", "13 - Chapitre.mp3", "T02.mp3", "#2.mp3", "Les Veilleurs 02 - x.mp3", "CD2/02 - x.mp3", "Part 2/01.mp3"):
        assert not another(track, "Les Veilleurs", kind="audiobook"), track
    for track in ("Tome 2.m4b", "Tome 2/01.mp3", "02 - La Maison des Brumes/01.mp3"):
        assert another(track, "Les Veilleurs", kind="audiobook"), track


@pytest.mark.parametrize("files,found", [
    (["01 - Un.mp3", "02 - Deux.mp3", "13 - Treize.mp3"], True), (["CD2/01.mp3", "CD2/02.mp3"], True),
    (["13 - Les Veilleurs.mp3"], True), (["01 - Partie/a.mp3", "02 - Partie/b.mp3"], True),
    (["Tome 2/01.mp3", "Tome 2/02.mp3"], False), (["Les Veilleurs, tome 2.m4b"], False)])
def test_tracks_and_discs_of_an_audiobook_are_not_volumes(bk, files, found):
    main, books, cat, root, grabbed = bk
    cat.works["OL7W"] = {"title": "Les Veilleurs", "author": "OL1A", "year": 2019, "editions": {"fr": "Les Veilleurs"}}
    put(root, *(f"{SERIES}/{f}" for f in files))
    s = follow(main, books, "OL7W", kind="audiobook")
    assert bool(books.volume_of(s)["has_file"]) is found
    run(books.refresh(s))
    assert bool(books.volume_of(s)["has_file"]) is found


def test_a_download_that_landed_beside_another_volume(bk):
    main, books, cat, root, grabbed = bk
    import monitor
    cat.works["OL7W"] = {"title": "Les Veilleurs", "author": "OL1A", "year": 2019, "editions": {"fr": "Les Veilleurs"}}
    follow(main, books, "OL7W")
    with main.db() as con:
        con.execute("INSERT INTO grabs (info_hash, folder, title, created_at, volumes, lang) VALUES (?,?,'x',1,'1','fr')"
                    if {"title", "volumes"} <= {r[1] for r in con.execute("PRAGMA table_info(grabs)")} else
                    "INSERT INTO grabs (info_hash, folder) VALUES (?,?)", ("a1" * 20, SERIES))
    put(root, f"{SERIES}/Tome 2.epub")
    assert not run(books.landed_file(books.row_of("OL7W", "fr")))
    put(root, f"{SERIES}/Les Veilleurs.epub")
    run(monitor.search_series(books.row_of("OL7W", "fr")))
    assert books.volume_of(books.row_of("OL7W", "fr"))["file"].endswith("Les Veilleurs.epub")


# ---------- Series folders, links ----------

def test_work_folders_of_every_layout(bk):
    main, books, cat, root, grabbed = bk
    put(root, "A One/Saga/First/x.epub", "A One/Saga/Second/x.epub",  # no numbers: two titles, two books
        "A One/Sola/Release.EPUB-GRP/x.epub",  # one folder: a release of the book
        "B Two/Run/01 - Up/x.epub", "B Two/Run/02 - Down/x.epub",
        "C Three/Long Book/CD1/a.mp3", "C Three/Long Book/CD2/b.mp3", "C Three/Parts/Part One/a.mp3",
        "C Three/Parts/Part Two/b.mp3", "D Four/Pack/Pack.epub", "D Four/Pack/Extra/y.epub", "D Four/Pack/More/z.epub")
    assert books.work_folders(root, ()) == [
        "A One/Saga/First", "A One/Saga/Second", "A One/Sola", "B Two/Run/01 - Up", "B Two/Run/02 - Down",
        "C Three/Long Book", "C Three/Parts", "D Four/Pack"]
    assert books.work_folders(root, {"A One/Saga"})[0] == "A One/Saga"  # a book Lire already knows is not a series


def test_links_are_followed_once_and_loops_end(bk, tmp_path):
    main, books, cat, root, grabbed = bk
    import disk
    put(root, "Nora Quill/Glass/Glass.epub")
    put(tmp_path / "other", "Vautrin/Salt/Salt.epub")
    (root / "Claire Vautrin").symlink_to(tmp_path / "other/Vautrin")
    (root / "Nora Quill/loop").symlink_to(root / "Nora Quill")
    (root / "up").symlink_to(tmp_path)
    (root / "twice").symlink_to(root / "Claire Vautrin")
    (root / "dead").symlink_to(tmp_path / "nowhere")
    (tmp_path / "other/Vautrin/back").symlink_to(root)
    assert sorted(disk.walk(root)) == ["Claire Vautrin/Salt/Salt.epub", "Nora Quill/Glass/Glass.epub"]
    assert "Claire Vautrin/Salt" in books.work_folders(root)
    s = follow(main, books, "OL2W")
    run(books.refresh(s))
    assert books.volume_of(s)["file"] == str(root / "Claire Vautrin/Salt/Salt.epub")


def test_files_behind_a_link_are_never_renamed_by_the_pack_sharing(bk, tmp_path):
    main, books, cat, root, grabbed = bk
    put(tmp_path / "other", "a.epub")
    put(root, f"{MISTS}/{W}.epub")
    (root / MISTS / "linked").symlink_to(tmp_path / "other")
    assert len(books.book_files(root / MISTS)) == 2 and len(books.book_files(root / MISTS, links=False)) == 1


@pytest.mark.parametrize("folder,ref", [("Nora Quill/Glass", "OL20W"), ("Nora Quill/Glass (12)", "OL20W"),
                                        ("Nora Quill/Glass (2022)", "OL20W"), ("Nora Quill/Glass 2", None)])
def test_a_folder_named_with_another_number_is_another_book(bk, folder, ref):
    assert run(bk[1].match_folder(folder, "en")) == ref


def test_a_full_page_of_series_is_never_a_lost_shelf(reader, monkeypatch):
    main, fake, monitor, root, on_disk, refresh = reader
    monkeypatch.setattr(monitor, "LISTED", 1000)
    import settings
    with main.db() as con:
        ids = [con.execute("INSERT INTO series_monitor (kind, ref, lang, title, added_at) VALUES ('manga', ?, 'fr', 'x', 0)",
                           (f"m{n}",)).lastrowid for n in range(10050)]
        con.executemany("INSERT INTO series_volumes (series_id, number, monitored, has_file) VALUES (?,1,1,1)",
                        [(i,) for i in ids])
    for listed, lost in ((999, True), (1000, False)):
        monitor.note_listing(main.shelf("manga"), listed)
        assert settings.get_raw(EMPTIED, []) == (["manga:fr"] if lost else []), listed


def test_the_reader_answering_an_error_keeps_what_was_known(reader, monkeypatch):
    main, fake, monitor, root, on_disk, refresh = reader
    assert refresh() == ALL

    def down(request):
        raise httpx.ConnectError("down", request=request)
    import komga
    monkeypatch.setattr(komga.komga, "client",
                        httpx.AsyncClient(base_url=f"{fake_komga.BASE}/api", transport=httpx.MockTransport(down)))
    monitor._import["due"] = 0
    with main.db() as con:
        con.execute("UPDATE series_monitor SET refreshed_at = 0")
    run(monitor.refresh_pass())
    assert [owned_of(main, s["id"]) for s in monitor.series_rows()] == ALL and os.path.exists(main.STATE_DIR)
