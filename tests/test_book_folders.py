"""Books live in '<Author>/<Title>', and Kavita names the author's folder first: what is indexed, deleted and put back
must be the folder of the book, never its author's."""
import asyncio
import time

import pytest
from conftest import fresh_app
from fastapi.testclient import TestClient


def kavita_book(sid, author, title, **more):
    return {"id": sid, "name": title, "libraryId": 1, "folderPath": f"/books/{author}",
            "lowestFolderPath": f"/books/{author}/{title}", **more}


@pytest.fixture()
def shelf(tmp_path, monkeypatch):
    books = tmp_path / "books"
    books.mkdir()
    main = fresh_app(monkeypatch, tmp_path / "state", LIBRARY_BOOKS_DIR=books)
    state = {"series": [], "torrents": [], "deleted": []}

    async def library(name):
        return 1

    async def recent(limit=24, library_id=None, api_key=None):
        return state["series"]

    async def series(sid, api_key=None):
        return next(s for s in state["series"] if str(s["id"]) == str(sid))

    async def torrents(**params):
        return state["torrents"]

    async def delete(hashes, *args, **kwargs):
        state["deleted"] += hashes

    async def scan(name):
        return None

    rd = main.readers.index()
    for name, fake in (("library", library), ("recent_series", recent), ("series", series), ("scan_library", scan)):
        monkeypatch.setattr(rd, name, fake)
    monkeypatch.setattr(main.svc.qbit, "torrents", torrents)
    monkeypatch.setattr(main.svc.qbit, "delete", delete)
    client = TestClient(main.app, headers={"X-Lire": "1", "X-Lire-Lang": "en"})
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(1, 1))
    root = main.KINDS["book"]["save"]

    def torrent(folder, category="books", **more):
        t = {"hash": folder, "name": folder, "category": category, "save_path": f"{root}/{folder}", "tags": "lire, lire-b-X",
             "progress": 1, "state": "stalledUP", "size": 10, "dlspeed": 0, "added_on": 1, "completion_on": time.time() - 60}
        state["torrents"].append({**t, **more})
    return main, client, state, books, torrent


def status(main):
    main._shelved.clear()
    return {g["folder"]: g["status"] for g in asyncio.run(main.downloads())["groups"]}


def test_a_book_is_there_once_its_own_folder_is_indexed(shelf):
    main, _, state, _, torrent = shelf
    torrent("Freida McFadden/La femme de ménage")
    torrent("Freida McFadden/Les secrets")
    torrent("Robin Hobb/L'Assassin royal/02 - L'Assassin du roi")
    state["series"] = [kavita_book(1, "Freida McFadden", "La femme de ménage"), kavita_book(2, "Robin Hobb", "L'Assassin royal")]
    assert status(main) == {"Freida McFadden/La femme de ménage": "done",
                            "Freida McFadden/Les secrets": "importing",  # her other book does not stand for it
                            "Robin Hobb/L'Assassin royal/02 - L'Assassin du roi": "done"}


def test_waiting_for_the_reader_ends(shelf):
    main, _, state, _, torrent = shelf
    torrent("A/Just finished")
    torrent("A/Finished this morning", completion_on=time.time() - main.monitor.ARRIVING - 1)
    torrent("A/No date", completion_on=0)
    torrent("A/Heard", category=main.KINDS["audiobook"]["category"])  # never listed by Kavita or Komga
    assert status(main) == {"A/Just finished": "importing", "A/Finished this morning": "done", "A/No date": "importing",
                            "A/Heard": "done"}


def test_an_older_kavita_or_komga_only_gives_the_folder(shelf):
    main, *_ = shelf
    rd, sh = main.readers.index(), main.shelf("book")
    assert main.readers.folder_of(rd, sh, {"folderPath": "/books/A/B"}) == "A/B"
    assert main.readers.folder_of(rd, sh, {"folderPath": "/books/A/B", "lowestFolderPath": None}) == "A/B"
    manga = main.shelf("manga")  # a manga keeps the folder of the series, however deep its files are
    assert main.readers.folder_of(rd, manga, {"folderPath": "/manga/Akira", "lowestFolderPath": "/manga/Akira/T01"}) == "Akira"


def put(books, *files):
    for f in files:
        (books / f).parent.mkdir(parents=True, exist_ok=True)
        (books / f).write_bytes(b"x")


def test_deleting_a_book_leaves_the_rest_of_its_author(shelf):
    main, client, state, books, torrent = shelf
    put(books, "A/One/One.epub", "A/Two/Two.epub", "A/Heard/Heard.m4b")
    state["series"] = [kavita_book(1, "A", "One"), kavita_book(2, "A", "Two")]
    torrent("A/One")
    torrent("A/Heard")
    r = client.delete("/api/admin/library/1?kind=book")
    assert r.status_code == 200, r.text
    assert state["deleted"] == ["A/One"]
    assert sorted(p.name for p in (books / "A").iterdir()) == ["Heard", "Two"]


def test_the_last_book_takes_the_folder_of_its_author(shelf):
    _, client, state, books, _ = shelf
    put(books, "A/One/One.epub", "B/Other/Other.epub")
    state["series"] = [kavita_book(1, "A", "One")]
    assert client.delete("/api/admin/library/1?kind=book").status_code == 200
    assert [p.name for p in books.iterdir()] == ["B"]


def test_a_book_known_by_its_author_only_is_not_deleted_blindly(shelf):
    _, client, state, books, _ = shelf
    put(books, "A/One/One.epub", "A/Heard/Heard.m4b", "B/One.epub")
    state["series"] = [{**kavita_book(1, "A", "One"), "lowestFolderPath": "/books/A"},
                       {**kavita_book(2, "B", "One"), "lowestFolderPath": "/books/B"}]
    r = client.delete("/api/admin/library/1?kind=book")
    assert r.status_code == 409 and "Heard" in r.text
    assert (books / "A/One/One.epub").exists() and (books / "A/Heard/Heard.m4b").exists()
    assert client.delete("/api/admin/library/2?kind=book").status_code == 200  # filed flat: nothing else in there
    assert not (books / "B").exists()


def test_progress_of_a_book_survives_its_renaming(shelf, monkeypatch):
    main, _, state, _, _ = shelf
    import tidy
    state["series"] = [kavita_book(1, "A", "One"), kavita_book(2, "A", "Two")]
    lib, found = asyncio.run(tidy.folder_series(main.shelf("book"), "A/One"))
    assert lib == 1 and [s["id"] for s in found] == [1]
