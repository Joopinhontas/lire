"""Completed folders: the finished files of a torrent are read from a folder of their own and placed in the library.
Whatever happens, that folder is left exactly as it was."""
import asyncio
import errno
import filecmp
import hashlib
import json
import os
import shutil
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from conftest import fresh_app
from test_library_files import CSRF, S, told, tree

H = "ab" * 20


def run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def box(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path / "state", LIBRARY_MANGA_DIR=tmp_path / "manga",
                     LIBRARY_COMICS_DIR=tmp_path / "comics", LIBRARY_BOOKS_DIR=tmp_path / "books")
    import importer
    import settings
    dc = main.dlclients
    root, done = tmp_path / "manga", tmp_path / "completed" / "manga"
    root.mkdir()
    done.mkdir(parents=True)
    calls, items, files = [], [], {}

    class Fake(dc.Transmission):  # tags kept by Lire
        can = dc.QBittorrent.can

        async def items(self):
            return [dict(i) for i in items]

        async def files(self, remote):
            return [{"index": n, **f} for n, f in enumerate(files[remote])]

        async def rename_file(self, *a):
            calls.append(("rename", *a))

        async def move(self, *a):
            calls.append(("move", *a))

        async def delete(self, ids, files=True):
            calls.append(("delete", ids, files))

    settings.put({"media.rename": True})  # before the client: saving a setting loads the clients again
    client = Fake(dc.Config(1, "Box", "transmission", "http://box", roots={"manga": "/downloads/manga"},
                            completed={"manga": str(done)}))
    main.svc.qbit.configure([client.cfg], {"manga": "/data/manga"}, {"manga": "manga"})
    main.svc.qbit.clients = [client]

    async def none(*a, **k):
        return None
    for name in ("library", "scan_folder", "scan_library"):
        monkeypatch.setattr(main.svc.kavita, name, none)
    monkeypatch.setattr(importer, "ensure_covers", none)
    importer.scan["tick"] = 1

    def finished(*names, h=H, folder=S, sub="", **extra):
        """A torrent the client has finished; nothing of it is here yet."""
        items.append({"remote": h, "hash": h, "name": names[0].split("/")[0], "category": "", "tags": "", "progress": 1,
                      "state": "stalledUP", "size": 10, "save_path": f"/downloads/manga{sub}/{folder}", "completion_on": 1,
                      "content_path": f"/downloads/manga{sub}/{folder}/{names[0].split('/')[0]}"})
        files[h] = [{"name": n, "size": len(f"is {n}".encode()), "priority": 1, **extra} for n in names]
        lang = sub.rsplit("/", 1)[-1] or "fr"
        main.svc.qbit.store.save(1, h, info_hash=h, category="manga", tags=f"lire,lire-4242,lire-lang-{lang}",
                                 save_path=f"/data/manga{sub}/{folder}")

    def sync(*names, folder=S, base=done):
        for n in names:
            (base / folder / n).parent.mkdir(parents=True, exist_ok=True)
            (base / folder / n).write_text(f"is {n}")

    def tags(h=H):
        return main.svc.qbit.store.load(1)[h]["tags"]

    def scan():
        run(importer.scanner_pass())
    box = type("Box", (), dict(main=main, root=root, done=done, calls=calls, items=items, files=files, cfg=client.cfg,
                               finished=staticmethod(finished), sync=staticmethod(sync), tags=staticmethod(tags),
                               scan=staticmethod(scan)))
    return box


def state(box):
    [t] = run(box.main.svc.qbit.torrents())
    import activity
    return activity.queue_state(t, box.main.torrent_tags(t))


def test_a_finished_torrent_waits_for_all_its_files_then_is_imported_from_them(box):
    box.finished("R/Hana.Saga.T01.cbz", "R/Hana.Saga.T02.cbz")
    box.scan()
    assert state(box) == "awaiting" and told(box.main) == [] and not box.main.svc.qbit.problems
    box.sync("R/Hana.Saga.T01.cbz", "R/Hana.Saga.T02.cbz")
    half = box.done / S / "R/Hana.Saga.T02.cbz"
    half.write_text("is")  # still being copied
    box.scan()
    assert state(box) == "awaiting" and tree(box.root) == {}
    box.sync("R/Hana.Saga.T02.cbz")
    before = tree(box.done)
    box.scan()
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz", f"{S}/{S} T02.cbz"}
    assert state(box) == "done" and told(box.main) == ["imported"] and "lire-scanned" in box.tags()
    assert tree(box.done) == before and box.calls == []  # the client was asked for nothing
    assert os.path.samefile(box.root / S / f"{S} T01.cbz", box.done / S / "R/Hana.Saga.T01.cbz")


def test_a_copy_is_made_when_the_disk_cannot_link(box, monkeypatch):
    def link(*a, **k):
        raise OSError(errno.EXDEV, "another disk")
    monkeypatch.setattr(os, "link", link)
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    assert tree(box.root) == {f"{S}/{S} T01.cbz": "is R/Hana.Saga.T01.cbz"}
    assert (box.root / S / f"{S} T01.cbz").stat().st_nlink == 1 and len(tree(box.done)) == 1


def test_a_copy_that_fails_is_said_and_tried_again(box, monkeypatch):
    real = shutil.copy2

    def full(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")

    def link(*a, **k):
        raise OSError(errno.EXDEV, "another disk")
    monkeypatch.setattr(os, "link", link)
    monkeypatch.setattr(shutil, "copy2", full)
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    assert tree(box.root) == {} and state(box) == "error" and told(box.main) == []
    assert [p["code"] for p in box.main.svc.qbit.problems.values()] == ["not_copied"]
    monkeypatch.setattr(shutil, "copy2", real)
    box.scan()
    assert len(tree(box.root)) == 1 and state(box) == "done" and not box.main.svc.qbit.problems


def test_nothing_is_overwritten(box):
    (box.root / S / "R").mkdir(parents=True)
    (box.root / S / "R/notes.txt").write_text("mine")
    box.finished("R/Hana.Saga.T01.cbz", "R/notes.txt")
    box.sync("R/Hana.Saga.T01.cbz", "R/notes.txt")
    box.scan()
    found = tree(box.root / S)
    assert found["R/notes.txt"] == "mine" and found["R/notes (2).txt"] == "is R/notes.txt"


def test_a_volume_deleted_from_the_library_does_not_come_back(box):
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    (box.root / S / f"{S} T01.cbz").unlink()
    box.main.svc.qbit.store.save(1, H, tags="lire,lire-4242,lire-lang-fr,lire-placed")  # an import cut short
    box.scan()
    assert tree(box.root) == {}


def test_an_import_cut_short_after_the_tidy_places_nothing_twice(box, monkeypatch):
    """The reader is down once the files are placed and renamed; or Lire stopped before it tagged the torrent."""
    import importer
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")

    async def down(*a):
        raise RuntimeError("down")
    with monkeypatch.context() as mp:
        mp.setattr(importer.readers.index(), "scan_folder", down)
        with pytest.raises(RuntimeError):
            box.scan()
    assert "lire-placed" in box.tags() and "lire-scanned" not in box.tags()
    box.main.svc.qbit.store.save(1, H, tags="lire,lire-4242,lire-lang-fr")
    box.scan()
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz"} and "lire-scanned" in box.tags()


def test_a_book_a_script_already_copied_is_not_placed_twice(box):
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    (box.root / S).mkdir()
    shutil.copy2(box.done / S / "R/Hana.Saga.T01.cbz", box.root / S / f"{S} T01.cbz")
    box.scan()
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz"} and told(box.main) == ["imported"]


def test_the_tidy_never_asks_the_client_to_rename(box):
    """The client holds the same relative names as the library: a rename asked of it would break its seeding."""
    import tidy
    box.finished("Hana.Saga.T01.cbz")
    box.main.svc.qbit.store.add_tags(1, [H], "lire-placed")
    (box.root / S).mkdir()
    (box.root / S / "Hana.Saga.T01.cbz").write_text("is Hana.Saga.T01.cbz")
    assert run(tidy.torrent_files())[0] == {}
    run(tidy.tidy_folder("manga", "fr", S, scan=False))
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz"} and box.calls == []


def test_a_language_shelf_reads_the_sibling_folder(box):
    box.finished("R/Hana.Saga.T01.cbz", sub="-lang/en")
    box.sync("R/Hana.Saga.T01.cbz", base=box.done.parent / "manga-lang/en")
    [t] = run(box.main.svc.qbit.torrents())
    assert t["source"] == f"{box.done}-lang/en/{S}" and t["save_path"] == f"/data/manga-lang/en/{S}"
    assert t["source_root"] == f"{box.done}-lang"
    import completed
    files = {f["name"] for f in box.files[H]}
    assert set(completed.there(*map(Path, (t["source_root"], t["source"])), box.files[H])) == files


def test_skipped_files_are_not_waited_for(box):
    box.finished("R/Hana.Saga.T01.cbz", "R/Hana.Saga.T01.pdf")
    box.files[H][1]["priority"] = 0
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz"}


def test_the_padding_of_a_hybrid_torrent_is_not_waited_for(box):
    box.finished("R/Hana.Saga.T01.cbz", "R/.pad/4096", "R/Hana.Saga.T02.cbz")
    box.sync("R/Hana.Saga.T01.cbz", "R/Hana.Saga.T02.cbz")
    box.scan()
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz", f"{S}/{S} T02.cbz"} and state(box) == "done"


@pytest.mark.parametrize("name", ["../../secret.cbz", "/etc/secret.cbz", "../Other/secret.cbz"])
def test_a_name_that_leaves_the_folder_is_refused(box, name):
    box.finished("R/Hana.Saga.T01.cbz")
    box.files[H] = [{"name": name, "size": 6, "priority": 1}]
    (box.done / S).mkdir()
    (box.done / "Other").mkdir()
    for place in (box.done.parent, box.done / "Other"):  # the last one is in the folder, but not the series'
        (place / "secret.cbz").write_text("secret")
    box.scan()
    assert [p["code"] for p in box.main.svc.qbit.problems.values()] == ["leads_out"]
    assert tree(box.root) == {} and "lire-scanned" not in box.tags()


def test_a_link_out_of_the_completed_folder_is_not_followed(box, tmp_path):
    (tmp_path / "secret").write_text("is R/Hana.Saga.T01.cbz")
    box.finished("R/Hana.Saga.T01.cbz")
    (box.done / S / "R").mkdir(parents=True)
    (box.done / S / "R/Hana.Saga.T01.cbz").symlink_to(tmp_path / "secret")
    box.scan()
    assert tree(box.root) == {} and state(box) == "error"


def test_a_completed_folder_that_is_not_mounted_is_a_problem(box):
    box.finished("R/Hana.Saga.T01.cbz")
    shutil.rmtree(box.done)
    box.scan()
    assert [p["code"] for p in box.main.svc.qbit.problems.values()] == ["unseen_folder"] and state(box) == "error"


def test_without_a_completed_folder_nothing_changes(box):
    box.cfg.completed = {}
    box.finished("R/Hana.Saga.T01.cbz")
    [t] = run(box.main.svc.qbit.torrents())
    assert t["source"] is None and t["awaiting"] is False


def test_a_torrent_grabbed_again_is_placed_again(box, monkeypatch):
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    (box.root / S / f"{S} T01.cbz").unlink()

    async def add(*a, **k):
        return H
    monkeypatch.setattr(box.main.svc.qbit.clients[0], "add", add)
    run(box.main.svc.qbit.add("magnet", f"magnet:?xt=urn:btih:{H}", f"/data/manga/{S}", "lire,lire-4242", info_hash=H))
    assert box.tags() == "lire,lire-4242,lire-apart"
    box.scan()
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz"}


def test_a_torrent_imported_before_the_folder_was_set_stays_as_it_was(box):
    """Its files are in the library: the client is still asked to rename them, and to delete them with the series."""
    import tidy
    box.finished("R/Hana.Saga.T01.cbz")
    box.main.svc.qbit.store.add_tags(1, [H], "lire-scanned")
    (box.root / S / "R").mkdir(parents=True)
    (box.root / S / "R/Hana.Saga.T01.cbz").write_text("is R/Hana.Saga.T01.cbz")
    [t] = run(box.main.svc.qbit.torrents())
    assert t["source"] is None and len(run(tidy.torrent_files())[0]) == 1
    run(box.main.svc.qbit.delete([H]))
    assert box.calls == [("delete", [H], True)]


@pytest.mark.parametrize("category", ["comics", ""])
def test_a_shelf_nested_in_another_is_not_kept_apart_with_it(box, category):
    box.cfg.roots.update(manga="/downloads", comics="/downloads/comics")
    box.finished("X.cbz")
    box.items[0].update(category=category, save_path="/downloads/comics/X")
    box.main.svc.qbit.store.save(1, H, category=category or None)
    assert run(box.main.svc.qbit.torrents())[0]["source"] is None
    box.items[0]["save_path"] = "/downloads/X"
    assert run(box.main.svc.qbit.torrents())[0]["source"] == f"{box.done}/X"


def test_shelves_in_one_folder_share_the_completed_folder_their_own_first(box):
    box.cfg.roots.update(book="/downloads/books", audiobook="/downloads/books")
    box.cfg.completed["audiobook"] = "/done/audio"
    kept = box.main.svc.qbit.kept_apart
    client = box.main.svc.qbit.clients[0]
    assert kept(client, "/downloads/books/A/B", "book", "") == ("/done/audio/A/B", "/done/audio")
    box.cfg.completed["book"] = "/done/books"
    assert kept(client, "/downloads/books/A/B", "book", "")[1] == "/done/books"
    assert kept(client, "/downloads/books-lang/en/A", "audiobook", "")[0] == "/done/audio-lang/en/A"


def test_a_series_folder_linked_into_the_completed_folder_is_refused(box):
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    (box.root / S).symlink_to(box.done / S)
    before = tree(box.done)
    box.scan()
    assert tree(box.done) == before
    assert [p["code"] for p in box.main.svc.qbit.problems.values()] == ["leads_out"]
    import tidy
    done = run(tidy.tidy_folder("manga", "fr", S, scan=False))  # nor by a tidy asked for by hand
    assert tree(box.done) == before and box.calls == [] and done["moved"] == 0
    assert run(tidy.set_aside(box.root / S / "R/Hana.Saga.T01.cbz")) is None and tree(box.done) == before


def test_awaited_volumes_are_on_their_way_not_owned(box, monkeypatch):
    main = box.main
    from types import SimpleNamespace as Obj

    async def nothing(*a):
        return set(), {}
    monkeypatch.setattr(main, "in_reader", nothing)
    r = Obj(info_hash=H, volumes={1}, reject=None, lang="fr", langs={"fr"}, title="T01", seeders=1, size=1, raw={}, fmt="cbz",
            official=False, unofficial=False, variant="Standard")
    monkeypatch.setattr(main, "in_lang", lambda releases, lang: releases)
    entry = {"kind": "manga", "anilist_id": 4242, "card": {"id": 4242, "title": S}, "releases": [r]}
    box.finished("R/Hana.Saga.T01.cbz")

    def seen():
        owned, downloading, by_hash, _ = run(main.ownership(entry))
        return owned, downloading, main.release_view("k", r, {1}, by_hash)["state"]
    assert seen() == (set(), {1}, "awaiting")
    box.items[0]["progress"] = 0.5
    assert seen() == (set(), {1}, "downloading")
    box.items[0]["progress"] = 1

    # The same torrent added by hand: not in the library, and imported once this release is taken.
    store = main.svc.qbit.store
    store.save(1, H, tags="")
    assert seen() == (set(), set(), "available")
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    assert tree(box.root) == {}

    async def library(*a):
        return 1
    monkeypatch.setattr(main, "ensure_library", library)
    monkeypatch.setattr(main, "folder_for", lambda entry, lang: S)
    entry.update(by_key={"k": r}, tag="lire-4242")
    took = run(main.grab_entry(entry, ["k"], 1))
    assert took["added"] == ["T01"] and not took["skipped"] and box.calls == []
    assert seen() == (set(), {1}, "awaiting")
    box.scan()
    assert seen() == ({1}, set(), "done") and len(tree(box.root)) == 1


def by_hand(box, monkeypatch, *releases, lang="fr", kind="manga"):
    """Torrents added by hand in the completed folder, and the page of their series: {key: release}, grab(keys)."""
    from types import SimpleNamespace as Obj
    main = box.main

    async def library(*a):
        return 1
    monkeypatch.setattr(main, "ensure_library", library)
    monkeypatch.setattr(main, "folder_for", lambda entry, lang: S)
    by_key = {f"k{n}": Obj(info_hash=h, volumes={n}, reject=reject, langs={lang}, title=f"T{n:02}", raw={}, size=10)
              for n, (h, reject) in enumerate(releases, 1)}
    for n, (h, _) in enumerate(releases, 1):
        box.finished(f"R{n}/Hana.Saga.T{n:02}.cbz", h=h, sub="" if lang == "fr" else f"-lang/{lang}")
        main.svc.qbit.store.forget(1, [h])  # Lire knows nothing of it
    entry = {"kind": kind, "anilist_id": 4242, "card": {"id": 4242, "title": S}, "releases": [*by_key.values()],
             "by_key": by_key, "tag": "lire-4242"}
    return lambda *keys, **kw: run(main.grab_entry(entry, list(keys), 1, lang, **kw))


def test_a_torrent_added_by_hand_and_taken_is_on_its_way_and_its_import_is_told(box, monkeypatch):
    import monitor
    grab = by_hand(box, monkeypatch, (H, None))
    assert run(monitor.downloading_map()) == {}
    res = grab("k1")
    assert (res["added"], res["skipped"], res["errors"]) == (["T01"], [], [])
    assert run(monitor.downloading_map()) == {("lire-4242", "fr"): {1}}  # not searched again
    assert grab("k1")["skipped"] == ["T01"]
    with box.main.db() as con:
        assert con.execute("SELECT count(*) FROM history WHERE event = 'grabbed'").fetchone() == (1,)
        assert con.execute("SELECT folder, release, info_hash, user_id FROM grabs").fetchall() == [(S, "T01", H, 1)]
    box.sync("R1/Hana.Saga.T01.cbz")
    box.scan()
    with box.main.db() as con:
        assert con.execute("SELECT user_id FROM notifications WHERE kind = 'imported'").fetchall() == [(1,)]


def test_a_torrent_added_by_hand_and_taken_keeps_its_files_once_the_folder_is_emptied(box, monkeypatch):
    """The setting is cleared before the files were placed, then the torrent removed."""
    by_hand(box, monkeypatch, (H, None))("k1")
    box.cfg.completed = {}
    run(box.main.svc.qbit.torrents())
    run(box.main.svc.qbit.delete([H], files=True))
    assert box.calls == [("delete", [H], False)]


@pytest.mark.parametrize("category", ["manga", "", "cross-seed"])
@pytest.mark.parametrize("saved", ["/downloads/other/Hana Saga", "/downloads/manga", "/downloads/manga/Other"])
def test_a_torrent_added_by_hand_elsewhere_is_not_moved_and_that_is_said(box, monkeypatch, saved, category):
    grab = by_hand(box, monkeypatch, (H, None))
    box.items[0].update(category=category, save_path=saved)
    [t] = run(box.main.svc.qbit.torrents())
    assert box.main.release_state(t) == "available"  # neither owned nor on its way: it can be picked
    res = grab("k1")
    assert (res["added"], res["skipped"], res["moved"]) == ([], [], 0) and box.calls == []
    assert [e["title"] for e in res["errors"]] == ["T01"] and f"/downloads/manga/{S}" in res["errors"][0]["error"]
    box.cfg.completed = {}
    [t] = run(box.main.svc.qbit.torrents())
    assert box.main.release_state(t) == "done"  # as before
    if category == "manga" and saved == "/downloads/other/Hana Saga":  # without the folder: moved into the library, as before
        assert grab("k1")["moved"] == 1 and box.calls == [("move", [H], f"/downloads/manga/{S}")]


@pytest.mark.parametrize("category", ["", "cross-seed"])
def test_a_torrent_added_by_hand_without_the_category_is_not_taken_and_that_is_said(box, monkeypatch, category):
    grab = by_hand(box, monkeypatch, (H, None))
    box.main.svc.qbit.clients[0].native_tags = True  # qBittorrent: it has categories, so the folder is not enough
    box.items[0]["category"] = category
    for _ in range(2):  # a search that comes back is not told it was started
        res = grab("k1")
        assert (res["added"], res["skipped"], res["moved"]) == ([], [], 0) and box.calls == []
        assert [e["title"] for e in res["errors"]] == ["T01"] and "manga" in res["errors"][0]["error"]


def test_only_the_releases_taken_are_imported_a_rejected_one_when_forced(box, monkeypatch):
    second, third = "cd" * 20, "ef" * 20
    grab = by_hand(box, monkeypatch, (H, None), (second, None), (third, "wrong_series"))

    def taken():
        return {t["hash"] for t in run(box.main.svc.qbit.torrents()) if "lire" in box.main.torrent_tags(t)}
    grab("k1", "k3")
    assert taken() == {H}
    grab("k3", override=True)
    assert taken() == {H, third}


async def nothing(*a, **k):
    return None


def test_a_torrent_added_by_hand_in_a_language_folder_is_taken_too(box, monkeypatch):
    """The client has no categories: the folder alone tells the shelf, '-lang' included when it is kept apart."""
    import readers
    ensure = box.main.ensure_library
    grab = by_hand(box, monkeypatch, (H, None), lang="en")
    box.cfg.completed = {}
    assert run(box.main.svc.qbit.torrents())[0]["category"] == ""  # as before
    box.cfg.completed = {"manga": str(box.done)}
    grab("k1")
    box.sync("R1/Hana.Saga.T01.cbz", base=box.done.parent / "manga-lang/en")
    with monkeypatch.context() as mp:  # a mount for each shelf, and none for the other languages
        mp.setattr(os.path, "ismount", lambda p: Path(p) == box.root)
        mp.setattr(readers, "named_otherwise", lambda *a: None)
        for name in ("library", "create_library", "new_library"):
            mp.setattr(type(readers.index()), name, nothing)
        run(ensure(box.main.shelf("manga", "en")))  # what a grab does first
        box.scan()
        assert not (box.root.parent / "manga-lang").exists()
        assert [(p["code"], p["path"]) for p in box.main.svc.qbit.problems.values()] == [
            ("unseen_shelf", str(box.root.parent / "manga-lang"))]
    box.scan()  # one mount for the whole library: made in it
    assert "lire-lang-en" in box.tags() and "lire-scanned" in box.tags()
    assert len(tree(box.root.parent / "manga-lang/en")) == 1


@pytest.mark.parametrize("completed", [("book",), ("audiobook",), ("book", "audiobook")])
@pytest.mark.parametrize("sub", ["", "-lang/en"])
def test_a_book_added_by_hand_in_a_folder_two_shelves_share_is_of_the_shelf_it_is_taken_for(box, completed, sub):
    """Books and audiobooks, by default: the folder says one of them, the release that is taken says which."""
    main, qbit = box.main, box.main.svc.qbit
    qbit.roots.update(book="/data/books", audiobook="/data/books")
    qbit.categories.update(book="books", audiobook="audiobooks")
    box.cfg.roots.update(book="/downloads/books", audiobook="/downloads/books")
    box.cfg.completed = {k: str(box.done.parent / k) for k in completed}
    box.finished("Hana.epub", folder="A/B")
    box.items[0]["save_path"] = f"/downloads/books{sub}/A/B"
    qbit.store.forget(1, [H])
    [t] = run(qbit.torrents())
    assert t["guessed"] and t["source"] and t["save_path"] == f"/data/books{sub}/A/B"
    run(qbit.add_tags([H], "lire,lire-b-OL1W,lire-apart", category="books"))
    box.cfg.completed = {}  # remembered, whatever the setting becomes
    [t] = run(qbit.torrents())
    assert t["category"] == "books" and not t["guessed"] and main.CATEGORY_KIND[t["category"]] == "book"


def test_a_guessed_shelf_does_not_stop_a_release_from_being_taken(box, monkeypatch):
    grab = by_hand(box, monkeypatch, (H, None))
    box.main.svc.qbit.categories["comics"] = "comics"
    box.cfg.roots["comics"] = box.cfg.roots["manga"]  # the folder of both: the last one is guessed
    assert run(box.main.svc.qbit.torrents())[0]["category"] == "comics"
    grab("k1")
    [t] = run(box.main.svc.qbit.torrents())
    assert t["category"] == "manga" and "lire-apart" in box.tags()


@pytest.mark.parametrize("shelves", [("manga", "comics"), ("comics", "manga")])
def test_a_comic_added_by_hand_in_the_folder_it_shares_with_manga_is_taken(box, monkeypatch, shelves):
    qbit = box.main.svc.qbit
    (box.root.parent / "comics").mkdir()
    qbit.roots = {k: f"/data/{k}" for k in shelves}
    qbit.categories["comics"] = "comics"
    box.cfg.roots = dict.fromkeys(shelves, "/downloads/manga")
    box.cfg.completed = dict.fromkeys(shelves, str(box.done))
    res = by_hand(box, monkeypatch, (H, None), kind="comics")("k1")
    assert (res["added"], res["errors"]) == (["T01"], [])
    box.sync("R1/Hana.Saga.T01.cbz")
    box.scan()
    assert len(tree(box.root.parent / "comics")) == 1 and tree(box.root) == {} and box.calls == []


def test_a_torrent_added_by_hand_is_not_said_taken_when_its_client_does_not_answer(box, monkeypatch):
    import httpx
    grab = by_hand(box, monkeypatch, (H, None))

    async def down(*a, **k):
        raise httpx.ConnectError("down")
    with monkeypatch.context() as mp:
        mp.setattr(box.main.svc.qbit, "add_tags", down)
        res = grab("k1")
    assert (res["added"], res["skipped"]) == ([], []) and [e["title"] for e in res["errors"]] == ["T01"]
    with box.main.db() as con:
        assert con.execute("SELECT count(*) FROM grabs").fetchone() == (0,)
    assert grab("k1")["added"] == ["T01"]


def test_a_client_that_saves_at_the_root_still_tells_its_shelf(box):
    box.cfg.completed, box.cfg.roots["manga"] = {}, "/"
    box.finished("Hana.Saga.T01.cbz")
    box.main.svc.qbit.store.forget(1, [H])
    assert run(box.main.svc.qbit.torrents())[0]["category"] == "manga"


def test_images_are_not_packed_through_a_link_into_a_completed_folder(box):
    """A torrent of the library itself, whose series folder a link leads there."""
    import importer
    from PIL import Image
    other = box.done.parent / "manga-lang" / "en" / S
    for n in range(1, 4):
        page = other / f"R/Hana Saga T01/{n:03}.jpg"
        page.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (800, 1200), "white").save(page)
    (box.root / S).symlink_to(other)
    box.finished("R/Hana Saga T01/001.jpg")
    [t] = run(box.main.svc.qbit.torrents())
    before = sorted(other.rglob("*"))
    assert run(importer.pack_torrent({**t, "source": None})) == [] and sorted(other.rglob("*")) == before


def test_a_series_folder_linked_into_another_completed_folder_is_refused(box):
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    other = box.done.parent / "manga-lang" / "en" / S
    other.mkdir(parents=True)
    (box.root / S).symlink_to(other)
    box.scan()
    assert tree(other) == {} and [p["code"] for p in box.main.svc.qbit.problems.values()] == ["leads_out"]


def test_the_folder_is_saved_tested_and_refused_inside_the_library(box, monkeypatch):
    from test_dlclients import as_user
    main = box.main
    client = as_user(main, "admin")[0]
    url = "/api/admin/download-clients"
    body = {"name": "Box", "kind": "transmission", "url": "http://box", "manga_completed": f"{box.done}/"}
    res = client.post(url, json=body, headers=CSRF)
    [mine] = [c for c in res.json()["clients"] if c["name"] == "Box"]
    assert mine["completed"]["manga"] == str(box.done) and mine["completed"]["comics"] == ""
    assert main.svc.qbit.first("transmission").cfg.completed == {"manga": str(box.done)}
    for bad in ("/", "rel", str(box.root), f"{box.root}/in", f"{box.root}-lang/en", str(box.root.parent)):
        assert client.post(url, json={**body, "manga_completed": bad}, headers=CSRF).status_code == 400, bad

    assert client.post(url, json={**body, "manga_root": "/"}, headers=CSRF).status_code == 400
    real, twice = os.stat, box.root.parent / "mnt"  # the library's folder, mounted a second time
    (twice / "in").mkdir(parents=True)
    above = box.root.parent / "above"  # and the folder above it
    mounts = {str(twice): box.root, str(above): box.root.parent}
    monkeypatch.setattr(os, "stat", lambda p, *a, **k: real(mounts.get(str(p), p), *a, **k))
    for bad in (twice, twice / "in", above):
        assert client.post(url, json={**body, "manga_completed": str(bad)}, headers=CSRF).status_code == 400, bad

    async def version(self):
        return "4"
    monkeypatch.setattr(main.dlclients.Transmission, "version", version)
    assert client.post(f"{url}/test", json=body, headers=CSRF).json()["ok"]
    gone = {**body, "comics_completed": "/nowhere"}
    assert client.post(f"{url}/test", json=gone, headers=CSRF).json() == {
        "ok": False, "detail": "completed_unseen", "error": "/nowhere"}
    locked = box.root.parent / "locked"
    locked.mkdir(mode=0)
    if not os.access(locked, os.R_OK):  # root reads everything
        res = client.post(f"{url}/test", json={**body, "comics_completed": str(locked)}, headers=CSRF).json()
        assert (res["ok"], res["detail"]) == (False, "completed_unseen")
    saved = client.post(url, json={**gone, "name": "Gone"}, headers=CSRF).json()["clients"]
    cid = next(c["id"] for c in saved if c["name"] == "Gone")
    assert client.post(f"{url}/test", json={**gone, "id": cid, "comics_completed": ""}, headers=CSRF).json()["ok"]
    row = {"id": cid, "kind": "transmission", "name": "Gone"}  # the button of its row sends no field of the form
    assert client.post(f"{url}/test", json=row, headers=CSRF).json()["detail"] == "completed_unseen"
    usenet = {**body, "name": "Nzb", "kind": "sabnzbd"}
    client.post(url, json=usenet, headers=CSRF)
    assert main.svc.qbit.first("sabnzbd").cfg.completed == {}


@pytest.mark.parametrize("gone", [False, True])
def test_a_deleted_series_leaves_the_completed_folder_alone(box, monkeypatch, gone):
    from fastapi.testclient import TestClient
    main, rd = box.main, box.main.readers.index()
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    box.items.append({**box.items[0], "remote": "cd" * 20, "hash": "cd" * 20, "category": "cross-seed"})
    mine = {"id": 1, "name": S, "libraryId": 1, "folderPath": f"/manga/{S}"}

    def answers(value):
        async def answer(*a, **k):
            return value
        return answer
    for name, value in (("library", 1), ("recent_series", [mine]), ("series", mine), ("volumes", []),
                        ("scan_library", None)):
        monkeypatch.setattr(rd, name, answers(value))
    client = TestClient(main.app, headers=CSRF)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(1, 1))
    import tidy
    tidy.state["running"] = True  # a pack being copied would bring the folder back
    assert client.delete("/api/admin/library/1?kind=manga").status_code == 409 and box.calls == []
    tidy.state["running"] = False
    if gone:  # removed by hand, the reader still lists it
        shutil.rmtree(box.root / S)
    res = client.delete("/api/admin/library/1?kind=manga")
    assert res.status_code == 200, res.text
    assert res.json()["freed"] == 0  # linked, not copied
    assert not (box.root / S).exists() and len(tree(box.done)) == 1
    assert box.calls == [("delete", [H, "cd" * 20], False)]


@pytest.mark.parametrize("category", ["", "cross-seed"])
def test_a_cross_seed_of_the_same_files_is_left_alone(box, monkeypatch, category):
    """Its category says nothing of Lire's shelves, but its files are those of the completed folder."""
    other = "cd" * 20
    box.finished("R/Hana.Saga.T01.cbz")
    box.items.append({**box.items[0], "remote": other, "hash": other, "category": category})
    box.files[other] = box.files[H]
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz"} and box.calls == []
    assert all(t["source"] for t in run(box.main.svc.qbit.torrents()))


def test_a_long_wait_still_counts_as_on_its_way(box, monkeypatch):
    import monitor

    async def none_yet(*a):
        return set()
    monkeypatch.setattr(box.main, "shelved_folders", none_yet)  # the reader has not listed it
    box.finished("R/Hana.Saga.T01.cbz")  # completion_on: long ago
    with box.main.db() as con:
        con.execute("INSERT INTO grabs (anilist_id, series, folder, release, info_hash, volumes, created_at, user_id) "
                    "VALUES (4242, ?, ?, 'R', ?, '1', 1, 1)", (S, S, H))
    box.scan()
    assert run(monitor.downloading_map()) == {("lire-4242", "fr"): {1}}
    [group] = run(box.main.downloads())["groups"]
    assert group["status"] == "awaiting" and [i["state"] for i in group["items"]] == ["awaiting"]
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    assert "lire-scanned" in box.tags() and run(monitor.downloading_map()) == {("lire-4242", "fr"): {1}}  # being indexed
    assert run(box.main.downloads())["groups"][0]["status"] == "importing"
    with box.main.db() as con:
        con.execute("UPDATE history SET at = at - ?", (monitor.ARRIVING,))
    assert run(monitor.downloading_map()) == {} and run(box.main.downloads())["groups"][0]["status"] == "done"


def test_nothing_is_placed_on_a_shelf_that_is_not_mounted(box):
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    box.root.rmdir()
    box.scan()
    assert not box.root.exists() and told(box.main) == [] and "lire-placed" not in box.tags()
    assert list(box.main.svc.qbit.problems.values()) == [{"code": "unseen_shelf", "path": str(box.root)}]
    box.root.mkdir()
    box.scan()
    assert told(box.main) == ["imported"] and not box.main.svc.qbit.problems


def test_a_copy_that_cannot_fit_is_not_begun(box, monkeypatch):
    def link(*a, **k):
        raise OSError(errno.EXDEV, "other disk")
    copies, copy = [], shutil.copy2
    monkeypatch.setattr(os, "link", link)
    monkeypatch.setattr(shutil, "copy2", lambda src, dst: copies.append(src) or copy(src, dst))
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    with monkeypatch.context() as mp:
        mp.setattr(shutil, "disk_usage", lambda path: SimpleNamespace(free=1))
        box.scan()
    assert copies == [] and [p["code"] for p in box.main.svc.qbit.problems.values()] == ["not_copied"]
    box.scan()
    assert len(copies) == 1 and state(box) == "done"


def test_a_language_folder_not_synchronised_yet_is_waited_for(box):
    (box.root.parent / "manga-lang").mkdir()
    box.finished("R/Hana.Saga.T01.cbz", sub="-lang/en")
    box.scan()
    assert state(box) == "awaiting" and not box.main.svc.qbit.problems


@pytest.mark.parametrize("error", [PermissionError(13, "denied"), RuntimeError("Symlink loop")])
def test_a_folder_lire_may_not_read_holds_back_nothing_else(box, monkeypatch, error):
    import completed
    other = "cd" * 20
    box.finished("R/Hana.Saga.T01.cbz")
    box.finished("R/Other.T01.cbz", h=other, folder="Other")
    box.sync("R/Other.T01.cbz", folder="Other")
    real = completed.there

    def there(root, source, files):
        if source.name == S:
            raise error
        return real(root, source, files)
    monkeypatch.setattr(completed, "there", there)
    box.scan()
    assert "lire-scanned" in box.tags(other) and "lire-scanned" not in box.tags()
    assert [p["code"] for p in box.main.svc.qbit.problems.values()] == ["unseen_folder"]


def test_a_torrent_that_downloads_again_is_not_waiting(box):
    box.finished("R/Hana.Saga.T01.cbz")
    box.scan()
    assert state(box) == "awaiting"
    box.items[0].update(progress=0.2, state="downloading")
    assert state(box) == "downloading"
    run(box.main.svc.qbit.delete([H], files=False))
    assert not box.main.svc.qbit.awaiting


def test_removing_a_download_never_deletes_its_files(box):
    from test_dlclients import as_user
    client = as_user(box.main, "admin")[0]
    box.finished("R/Hana.Saga.T01.cbz")
    [row] = client.get("/api/admin/queue?all=true").json()["items"]
    assert row["apart"] and "delete_files" not in row["can"]
    res = client.post(f"/api/admin/queue/{H}/remove", json={"delete_files": True}, headers=CSRF)
    assert res.status_code == 200 and box.calls == [("delete", [H], False)]


def test_the_files_still_downloading_are_not_looked_for_in_the_library(box):
    import owned
    box.finished("R/Hana.Saga.T01.cbz")
    box.items[0].update(progress=0.2, state="downloading")
    assert run(owned.arriving(box.root)) == set()


@pytest.mark.parametrize("tag", ["lire-placed", "lire-apart"])
def test_the_files_stay_protected_once_the_folder_is_emptied(box, tag):
    """The setting is cleared after the import, or before it: the client's files are still not Lire's."""
    import tidy
    other = "cd" * 20
    box.finished("R/Hana.Saga.T01.cbz")
    box.main.svc.qbit.store.add_tags(1, [H], tag)
    box.items.append({**box.items[0], "remote": other, "hash": other, "category": "cross-seed"})
    box.files[other] = box.files[H]
    box.cfg.completed = {}
    (box.root / S / "R").mkdir(parents=True)
    (box.root / S / "R/Hana.Saga.T01.cbz").write_text("is R/Hana.Saga.T01.cbz")
    qbit = box.main.svc.qbit
    assert [(t["source"], t["apart"]) for t in run(qbit.torrents())] == [(None, True)] * 2
    run(tidy.tidy_folder("manga", "fr", S, scan=False))
    placed = tag == "lire-placed"  # else Lire put nothing there: the file is the client's
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz" if placed else f"{S}/R/Hana.Saga.T01.cbz"}
    for refused in (qbit.move([H], f"/data/manga/{S}"), qbit.rename_file(H, "a", "b")):
        with pytest.raises(box.main.dlclients.Unsupported):
            run(refused)
    run(qbit.delete([H, other], files=True))
    assert box.calls == [("delete", [H, other], False)]


@pytest.mark.parametrize("completed", ["audiobook", "manga", None])
def test_two_releases_of_an_audiobook_never_share_a_folder_of_the_client(box, monkeypatch, completed):
    """The library's work folder is empty while the first one is awaited: that says nothing of the client's."""
    dc, sent = box.main.dlclients, []

    async def add(self, kind, payload, save_path, tags, category="", name=None, flatten=False):
        sent.append((save_path, flatten))
        return H
    monkeypatch.setattr(dc.QBittorrent, "add", add)
    box.cfg.roots.update(book="/downloads/books", audiobook="/downloads/audio")
    box.cfg.completed = {completed: "/completed/x"} if completed else {}
    qbit = box.main.svc.qbit
    qbit.clients = [dc.QBittorrent(box.cfg)]
    qbit.roots.update(book="/data/books", audiobook="/data/books")
    qbit.categories["audiobook"] = "audiobooks"
    run(qbit.add("magnet", f"magnet:?xt=urn:btih:{H}", "/data/books/A/B", "lire", category="audiobooks", flatten=True))
    assert sent == [("/downloads/audio/A/B", False) if completed == "audiobook" else ("/downloads/books/A/B", True)]


def test_an_audiobook_is_moved_to_the_folder_it_would_be_saved_in(box):
    qbit = box.main.svc.qbit
    qbit.roots.update(book="/data/books", audiobook="/data/books")
    box.cfg.roots.update(book="/downloads/books", audiobook="/downloads/audio")
    box.finished("R/01.mp3")
    box.items[0]["save_path"] = "/downloads/elsewhere"
    [t] = run(qbit.torrents())

    def named():
        return qbit.placed_at(t, "/data/books/A/B", "audiobook")[0]
    for shelf in ("book", "audiobook"):  # a folder for manga only, then for books too: as before
        run(qbit.move([H], "/data/books/A/B", "audiobook"))
        assert named() == box.calls.pop()[2] == "/downloads/books/A/B"
        box.cfg.completed[shelf] = f"/completed/{shelf}"
    assert named() == "/downloads/audio/A/B"
    run(qbit.move([H], "/data/books/A/B", "audiobook"))
    assert box.calls == [("move", [H], "/downloads/audio/A/B")]


def audiobook(box, *names):
    """A finished audiobook of A/B in a completed folder: (the library's shelf, the completed folder)."""
    main, books, done = box.main, box.root.parent / "books", box.done.parent / "books"
    (books / "A/B").mkdir(parents=True)
    main.svc.qbit.roots["audiobook"], main.svc.qbit.categories["audiobook"] = "/data/books", "audiobooks"
    box.cfg.roots["audiobook"], box.cfg.completed["audiobook"] = "/downloads/books", str(done)
    box.finished(*names, folder="A/B")
    box.items[0]["save_path"] = "/downloads/books/A/B"
    main.svc.qbit.store.save(1, H, category="audiobooks", tags="lire,lire-a-OL1W,lire-lang-fr", save_path="/data/books/A/B")
    box.sync(*names, folder="A/B", base=done)
    return books, done


def renaming(monkeypatch, on):
    import settings
    get = settings.get
    monkeypatch.setattr(settings, "get", lambda key, *a: on if key == "media.rename" else get(key, *a))


@pytest.mark.parametrize("rename", [True, False])
@pytest.mark.parametrize("extra, there, placed", [
    ([], {}, {"01.mp3", "CD2/02.mp3"}),
    ([], {"B.epub": "the ebook"}, {"B.epub", "01.mp3", "CD2/02.mp3"}),
    ([], {"B.m4b": "another release"}, {"B.m4b", "R/01.mp3", "R/CD2/02.mp3"}),
    ([], {"R/01.mp3": "is R/01.mp3"}, {"R/01.mp3", "R/CD2/02.mp3"}),  # the copy of a script
    ([], {"01.mp3": "is R/01.mp3", "02.mp3": "x"}, {"01.mp3", "02.mp3", "R/01.mp3", "R/CD2/02.mp3"}),  # shares a track
    (["R/B.epub"], {}, {"B.epub", "01.mp3", "CD2/02.mp3"})])
def test_an_audiobook_kept_apart_is_lifted_in_the_library_only(box, monkeypatch, rename, extra, there, placed):
    renaming(monkeypatch, rename)
    names = ["R/01.mp3", "R/CD2/02.mp3", *extra]
    books, done = audiobook(box, *names)
    for name, text in there.items():
        (books / "A/B" / name).parent.mkdir(exist_ok=True)
        (books / "A/B" / name).write_text(text)
    box.scan()
    if rename and "R/01.mp3" in there:  # tidy lifts it
        placed = {"01.mp3", "CD2/02.mp3"}
    assert set(tree(books)) == {f"A/B/{n}" for n in placed}
    assert set(tree(done)) == {f"A/B/{n}" for n in names} and box.calls == []


def test_an_audiobook_with_an_ebook_keeps_its_folder_beside_the_ebook_of_the_work(box, monkeypatch):
    renaming(monkeypatch, False)
    books, _ = audiobook(box, "R/01.mp3", "R/B.epub")
    (books / "A/B/B.epub").write_text("the ebook of the work")
    box.scan()
    assert set(tree(books)) == {"A/B/B.epub", "A/B/R/01.mp3", "A/B/R/B.epub"}


@pytest.mark.parametrize("came, inside", [
    ({}, ""), ({"B.epub": "the ebook", "metadata.json": "{}"}, ""),
    ({"01.mp3": "another release"}, "R/"), ({"R2/01.mp3": "another release"}, "R/"),
    ({"01.mp3": "is R/01.mp3", "03.mp3": "another release"}, "R/")])  # that has a track of this one
def test_an_audiobook_cut_short_leaves_nothing_then_comes_whole(box, monkeypatch, came, inside):
    import book_packs
    renaming(monkeypatch, False)
    books, _ = audiobook(box, "R/01.mp3", "R/CD2/02.mp3")
    place, seen = book_packs.place, []

    def short(src, dst, part=None):
        seen.append(src.name)
        if seen == ["01.mp3", "02.mp3"]:
            raise OSError(errno.ENOSPC, "disk full")
        place(src, dst, part)
    monkeypatch.setattr(book_packs, "place", short)
    box.scan()
    assert list((books / "A/B").iterdir()) == []
    for name, text in came.items():
        (books / "A/B" / name).parent.mkdir(exist_ok=True)
        (books / "A/B" / name).write_text(text)
    box.scan()
    assert set(tree(books)) == {f"A/B/{n}" for n in (*came, f"{inside}01.mp3", f"{inside}CD2/02.mp3")}
    assert not list((books / "A/B").glob(".lire-*"))


@pytest.mark.parametrize("copied", ["", "is R/01.mp3"])
def test_an_audiobook_stopped_between_two_of_its_tracks_is_not_split(box, monkeypatch, copied):
    """By a restart or a disk that fails, or a script that copied only some of them."""
    renaming(monkeypatch, False)
    books, _ = audiobook(box, "R/01.mp3", "R/CD2/02.mp3")
    rename = Path.rename

    def fails(self, dst):
        if self.parent.name.startswith(".lire-") and Path(dst).name == "02.mp3":
            raise OSError(errno.EIO, "disk")
        return rename(self, dst)
    if copied:
        (books / "A/B/01.mp3").write_text(copied)
    else:
        with monkeypatch.context() as m:
            m.setattr(Path, "rename", fails)
            box.scan()
        assert set(tree(books)) == {"A/B/01.mp3"} and "lire-placed" not in box.tags()
    box.scan()
    assert set(tree(books)) == {"A/B/01.mp3", "A/B/CD2/02.mp3"} and "lire-placed" in box.tags()


@pytest.mark.parametrize("rename", [True, False])
@pytest.mark.parametrize("stopped", [True, False])
def test_an_audiobook_in_parts_stays_whole_in_its_folder(box, monkeypatch, rename, stopped):
    renaming(monkeypatch, rename)
    names = ["R/Part I/01.mp3", "R/Part II/02.mp3"]
    books, _ = audiobook(box, *names)
    if stopped:
        (books / "A/B/R/Part I").mkdir(parents=True)
        (books / "A/B/R/Part I/01.mp3").write_text("is R/Part I/01.mp3")
    box.scan()
    assert set(tree(books)) == {f"A/B/{n}" for n in names} and "lire-placed" in box.tags()


def test_an_audiobook_that_does_not_fit_is_not_copied_again_and_again(box, monkeypatch):
    renaming(monkeypatch, False)
    books, _ = audiobook(box, "R/01.mp3", "R/02.mp3", "R/03.mp3")
    copies, copy = [], shutil.copy2

    def link(*a, **k):
        raise OSError(errno.EXDEV, "other disk")
    monkeypatch.setattr(os, "link", link)
    monkeypatch.setattr(shutil, "copy2", lambda src, dst: copies.append(src) or copy(src, dst))
    with monkeypatch.context() as m:
        m.setattr(shutil, "disk_usage", lambda path: SimpleNamespace(free=len("is R/01.mp3")))
        box.scan()
    assert len(copies) == 1 and list((books / "A/B").iterdir()) == []
    assert [p["code"] for p in box.main.svc.qbit.problems.values()] == ["not_copied"]
    box.scan()
    assert set(tree(books)) == {"A/B/01.mp3", "A/B/02.mp3", "A/B/03.mp3"}


def test_two_tracks_that_are_one_file_are_both_placed(box, monkeypatch):
    renaming(monkeypatch, False)
    books, done = audiobook(box, "R/01.mp3", "R/02.mp3")
    (done / "A/B/R/02.mp3").unlink()
    (done / "A/B/R/02.mp3").symlink_to("01.mp3")
    box.scan()
    assert set(tree(books)) == {"A/B/01.mp3", "A/B/02.mp3"}


@pytest.mark.parametrize("there", [{}, {"B.m4b": "another release"}])
def test_an_audiobook_placed_but_not_tagged_is_not_placed_twice(box, monkeypatch, there):
    renaming(monkeypatch, False)
    books, _ = audiobook(box, "R/01.mp3", "R/CD2/02.mp3")
    for name, text in there.items():
        (books / "A/B" / name).write_text(text)
    qbit, down = box.main.svc.qbit, [True]
    add_tags = qbit.add_tags

    async def flaky(*a, **k):
        if down:
            down.pop()
            raise httpx.ConnectError("down")
        await add_tags(*a, **k)
    monkeypatch.setattr(qbit, "add_tags", flaky)
    box.scan()
    before = tree(books)
    assert len(before) == 2 + len(there) and "lire-placed" not in box.tags()
    box.scan()
    assert tree(books) == before and "lire-placed" in box.tags()


@pytest.mark.parametrize("names, copied", [(["R/01.mp3", "R/CD2/02.mp3"], ["01.mp3", "CD2/02.mp3"]),
                                           (["R/x.m4b"], ["B.m4b"])])
def test_an_audiobook_a_script_already_copied_is_not_placed_twice(box, monkeypatch, names, copied):
    renaming(monkeypatch, False)
    books, _ = audiobook(box, *names)
    for name, there in zip(names, copied, strict=True):
        (books / "A/B" / there).parent.mkdir(exist_ok=True)
        (books / "A/B" / there).write_text(f"is {name}")
    box.scan()
    assert set(tree(books)) == {f"A/B/{n}" for n in copied} and "lire-placed" in box.tags()


def test_a_lifted_disc_folder_linked_into_the_completed_folder_is_refused(box, monkeypatch):
    renaming(monkeypatch, False)
    books, done = audiobook(box, "R/01.mp3", "R/CD2/02.mp3")
    (done / "Other").mkdir()
    (books / "A/B/CD2").symlink_to(done / "Other")
    before = tree(done)
    box.scan()
    assert tree(done) == before and not (books / "A/B/01.mp3").exists()
    assert [p["code"] for p in box.main.svc.qbit.problems.values()] == ["leads_out"]


@pytest.mark.parametrize("emptied", [True, False])
def test_a_folder_set_by_mistake_never_renames_what_the_client_seeds(box, emptied):
    """The client saves into the library after all: the files there are its own, not copies of Lire."""
    import tidy
    box.finished("R/Hana.Saga.T01.cbz")
    box.main.svc.qbit.store.add_tags(1, [H], "lire-apart")
    box.sync("R/Hana.Saga.T01.cbz", base=box.root)
    box.scan()
    assert state(box) == "awaiting"
    if emptied:
        box.cfg.completed = {}
        box.scan()
        assert state(box) == "done"
    held, _ = run(tidy.torrent_files())
    mv = {"from": "R/Hana.Saga.T01.cbz", "to": f"{S} T01.cbz"}
    assert run(tidy.move(box.root / S, mv, held)) == "refused"
    assert set(tree(box.root)) == {f"{S}/R/Hana.Saga.T01.cbz"} and box.calls == []


def test_a_copy_overwrites_no_file_of_the_torrent_with_its_temporary_name(box, monkeypatch):
    def link(*a, **k):
        raise OSError(errno.EXDEV, "other disk")
    monkeypatch.setattr(os, "link", link)
    names = ["R/a.txt", "R/a.txt.part"]
    box.finished("R/Hana.Saga.T01.cbz", *names[::-1])
    box.sync("R/Hana.Saga.T01.cbz", *names)
    box.scan()
    assert {f"{S}/{n}": f"is {n}" for n in names}.items() <= tree(box.root).items()


@pytest.mark.parametrize("letter", ["x", "é"])
def test_a_very_long_name_already_taken_gets_a_shorter_one(box, letter):
    name = "Hana.Saga.T01." + letter * (236 // len(letter.encode())) + ".cbz"
    (box.root / S).mkdir()
    (box.root / S / name).write_text("another file")
    box.finished(name)
    box.sync(name)
    box.scan()
    assert state(box) == "done" and not box.main.svc.qbit.problems
    assert sorted(tree(box.root).values()) == sorted(["another file", f"is {name}"])


def test_a_very_long_name_is_copied_too(box, monkeypatch):
    def link(*a, **k):
        raise OSError(errno.EXDEV, "other disk")
    monkeypatch.setattr(os, "link", link)
    name = "Hana.Saga.T01." + "x" * 237 + ".cbz"  # 255 bytes: the most a disk takes
    box.finished(name)
    box.sync(name)
    box.scan()
    assert state(box) == "done" and len(tree(box.root)) == 1 and not box.main.svc.qbit.problems


@pytest.mark.parametrize("emptied", [False, True])
def test_a_torrent_its_client_moved_out_of_the_save_folders_is_not_said_imported(box, emptied):
    box.finished("R/Hana.Saga.T01.cbz")
    box.main.svc.qbit.store.add_tags(1, [H], "lire-apart")
    box.sync("R/Hana.Saga.T01.cbz")
    home = {k: box.items[0][k] for k in ("save_path", "content_path")}
    box.items[0].update(save_path="/elsewhere/done", content_path="/elsewhere/done/R")
    before = dict(box.cfg.completed)
    if emptied:
        box.cfg.completed = {}
    box.scan()
    assert told(box.main) == [] and "lire-scanned" not in box.tags()
    [t] = run(box.main.svc.qbit.torrents())
    assert t["problem"] == {"code": "unseen_folder", "path": "/elsewhere/done/R"}
    box.items[0].update(home)  # moved back
    box.cfg.completed = before
    box.scan()
    assert told(box.main) == ["imported"] and set(tree(box.root)) == {f"{S}/{S} T01.cbz"}
    assert not box.main.svc.qbit.problems


def test_a_cross_seed_of_a_file_already_in_the_library_keeps_its_name(box):
    """Imported before the folder was set, then cross-seeded: renamed through one, the other would lose it."""
    import tidy
    other = "cd" * 20
    box.finished("R/Hana.Saga.T01.cbz")
    box.main.svc.qbit.store.add_tags(1, [H], "lire-scanned")
    box.items.append({**box.items[0], "remote": other, "hash": other, "category": "cross-seed"})
    box.files[other] = box.files[H]
    (box.root / S / "R").mkdir(parents=True)
    (box.root / S / "R/Hana.Saga.T01.cbz").write_text("is R/Hana.Saga.T01.cbz")
    run(tidy.tidy_folder("manga", "fr", S, scan=False))
    assert set(tree(box.root)) == {f"{S}/R/Hana.Saga.T01.cbz"} and box.calls == []


def test_a_copy_in_a_recycle_folder_is_not_the_book(box):
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    (box.root / S / "#recycle").mkdir(parents=True)
    shutil.copy2(box.done / S / "R/Hana.Saga.T01.cbz", box.root / S / "#recycle/old.cbz")
    box.scan()
    assert f"{S}/{S} T01.cbz" in tree(box.root)


def test_a_folder_of_the_release_linked_into_the_completed_folder_is_refused(box):
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    (box.done / "Other").mkdir()
    (box.root / S).mkdir()
    (box.root / S / "R").symlink_to(box.done / "Other")
    before = tree(box.done)
    box.scan()
    assert tree(box.done) == before
    assert [p["code"] for p in box.main.svc.qbit.problems.values()] == ["leads_out"]


def test_a_new_grab_in_the_same_series_folder_is_not_kept_apart_once_the_folder_is_emptied(box):
    """The client saves into the library again: it holds the new volume there, an old one is still kept apart."""
    import tidy
    other = "cd" * 20
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    box.cfg.completed = {}
    box.finished("Q/Hana.Saga.T02.cbz", h=other)
    box.items[1].update(progress=0.3, state="downloading")
    (box.root / S / "Q").mkdir()
    (box.root / S / "Q/Hana.Saga.T02.cbz").write_text("half")
    assert [t["apart"] for t in run(box.main.svc.qbit.torrents())] == [True, False]
    run(tidy.tidy_folder("manga", "fr", S, scan=False))
    assert f"{S}/Q/Hana.Saga.T02.cbz" in tree(box.root) and box.calls == []


def test_a_long_copy_tells_it_is_alive_at_each_file(box):
    import completed
    beats = []
    src = box.done / "a.cbz"
    src.write_text("x")
    completed.place_all({"a.cbz": src, "b.txt": src}, box.root / S, lambda: beats.append(1))
    assert len(beats) == 2


def test_a_series_deleted_while_its_files_were_looked_for_does_not_come_back(box, monkeypatch):
    import completed
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    real = completed.there

    def there(*a):
        box.files[H] = []  # the torrent goes with its series
        return real(*a)
    monkeypatch.setattr(completed, "there", there)
    box.scan()
    assert not (box.root / S).exists() and "lire-placed" not in box.tags()


def test_the_room_a_series_frees_counts_neither_links_nor_shared_files(box):
    folder = box.root / S
    folder.mkdir()
    (folder / "copy.cbz").write_text("12345")
    (folder / "linked.cbz").write_text("123")
    os.link(folder / "linked.cbz", box.done / "linked.cbz")
    (folder / "elsewhere.cbz").symlink_to(box.root.parent / "big")
    (box.root.parent / "big").write_text("1234567")
    assert box.main.room(folder) == 5 and box.main.room(folder / "copy.cbz") == 5
    assert box.main.room(folder / "gone") == 0  # a folder removed by hand


def test_a_download_removed_during_its_copy_is_not_announced(box, monkeypatch):
    import completed
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    real = completed.place_all

    def place_all(*a):
        box.files[H] = []
        return real(*a)
    monkeypatch.setattr(completed, "place_all", place_all)
    box.scan()
    assert told(box.main) == [] and "lire-placed" not in box.tags()


def pages(box, *dirs, h=H):
    """Folders of pages, as the files of a finished torrent: one page each, which says its folder."""
    names = [f"R/{d}/1.jpg" for d in dirs]
    box.finished(*names, h=h)
    box.sync(*names)


def made(box):
    return sorted(p.name for p in (box.root / S).glob("*.cbz"))


def follow(box, ref, folder, *names):
    with box.main.db() as con:
        con.execute("INSERT INTO series_monitor (kind, ref, lang, title, folder, names) VALUES ('manga', ?, 'fr', ?, ?, ?)",
                    (ref, names[0], folder, json.dumps(names)))


def test_pages_of_another_followed_series_or_of_an_artbook_never_take_the_number_of_a_volume(box):
    follow(box, "4242", S, S, "Flower Tale")
    follow(box, "77", "Hana Saga Z", "Hana Saga Z")
    pages(box, "Tome 3", "Hana Saga Artbook 3", "Hana Saga Z T04", "Hana Saga Volumen 05", "Flower Tale 06")
    box.scan()
    held = {n: zipfile.ZipFile(box.root / S / n).read("0001.jpg").decode() for n in made(box)}
    assert held == {"Hana Saga T03.cbz": "is R/Tome 3/1.jpg", "Hana Saga SP03 - Artbook.cbz": "is R/Hana Saga Artbook 3/1.jpg",
                    "Hana Saga SP04 - Z.cbz": "is R/Hana Saga Z T04/1.jpg", "Hana Saga T05.cbz": "is R/Hana Saga Volumen 05/1.jpg",
                    "Hana Saga T06.cbz": "is R/Flower Tale 06/1.jpg"}


@pytest.fixture
def unreadable(monkeypatch):
    """Pages Lire cannot read: those of the folders named in the set."""
    folders, real = set(), zipfile.ZipFile.write

    def write(self, path, *a, **k):
        if Path(path).parent.name in folders:
            raise PermissionError(errno.EACCES, "a page Lire cannot read")
        return real(self, path, *a, **k)
    monkeypatch.setattr(zipfile.ZipFile, "write", write)
    return folders


def test_a_start_brings_back_no_volume_made_of_pages(box, unreadable):
    """Nor when another volume of the same download is still to pack."""
    import importer
    unreadable.add("Tome 2")
    pages(box, "Tome 1", "Tome 2", "Tome 3")
    box.scan()
    folder = box.root / S
    assert "lire-scanned" in box.tags() and made(box) == ["Hana Saga T01.cbz", "Hana Saga T03.cbz"]
    (folder / "Hana Saga T01.cbz").unlink()
    (folder / "Hana Saga T03.cbz").rename(folder / "Mon edition.cbz")
    run(importer.start())
    assert made(box) == ["Mon edition.cbz"]
    unreadable.clear()
    run(importer.start())
    assert made(box) == ["Hana Saga T02.cbz", "Mon edition.cbz"]


def test_a_volume_deleted_while_the_reader_is_down_stays_deleted(box, monkeypatch):
    import importer
    pages(box, "Tome 1")

    async def down(*a):
        raise RuntimeError("down")
    with monkeypatch.context() as m:
        m.setattr(importer.readers.index(), "scan_folder", down)
        with pytest.raises(RuntimeError):
            box.scan()
    assert made(box) == ["Hana Saga T01.cbz"] and "lire-scanned" not in box.tags()
    (box.root / S / "Hana Saga T01.cbz").unlink()
    box.scan()
    assert made(box) == [] and "lire-scanned" in box.tags()


@pytest.mark.parametrize("why", ["unseen", "held"])
def test_a_start_packs_the_pages_an_import_did_not_see(box, monkeypatch, why):
    import completed
    import importer
    pages(box, "Tome 1")
    real = importer.local_path
    with monkeypatch.context() as m:
        if why == "unseen":
            m.setattr(importer, "local_path", lambda t, p: None if p == t.get("content_path") else real(t, p))
        else:
            [t] = run(box.main.svc.qbit.torrents())
            assert run(completed.bring(t))
            m.setattr(completed, "holds", lambda folder: True)
        box.scan()
    assert "lire-scanned" in box.tags() and made(box) == []
    run(importer.start())
    assert made(box) == ["Hana Saga T01.cbz"]


def test_the_first_start_after_3_6_0_packs_what_it_left_and_knows_what_it_made(box):
    """3.6.0 kept no list: a CBZ of the very pages of a folder is that folder's, under any name."""
    import importer
    pages(box, "Tome 1", "Tome 2", "Tome 3")
    box.scan()
    (box.root / S / "Hana Saga T02.cbz").rename(box.root / S / "Mon edition.cbz")
    (box.root / S / "Hana Saga T03.cbz").unlink()  # its packing had failed
    with box.main.db() as con:
        con.execute("DELETE FROM packed_pages")
    run(importer.start())
    assert made(box) == ["Hana Saga T01.cbz", "Hana Saga T03.cbz", "Mon edition.cbz"]
    for name in made(box):
        (box.root / S / name).unlink()
    run(importer.start())
    assert made(box) == []


def test_deleting_the_artbook_3_6_0_took_for_a_volume_brings_both_back(box):
    import importer
    pages(box, "Artbook 3", "Tome 3")
    box.scan()
    (box.root / S / "Hana Saga SP03 - Artbook.cbz").replace(box.root / S / "Hana Saga T03.cbz")
    with box.main.db() as con:
        con.execute("DELETE FROM packed_pages")
    run(importer.start())
    assert made(box) == ["Hana Saga T03.cbz"]
    (box.root / S / "Hana Saga T03.cbz").unlink()
    run(importer.start())
    assert made(box) == ["Hana Saga SP03 - Artbook.cbz", "Hana Saga T03.cbz"]


def test_a_release_grabbed_again_is_packed_again(box):
    import importer
    pages(box, "Tome 1")
    box.scan()
    (box.root / S / "Hana Saga T01.cbz").unlink()
    [t] = run(box.main.svc.qbit.torrents())
    entry = {"anilist_id": 4242, "kind": "manga", "card": {"title": S, "id": 4242}}
    box.main.remember_grab(entry, SimpleNamespace(title=S, info_hash=t["hash"].upper(), volumes={1}, raw={}, size=1), None, S, "fr")
    run(importer.start())
    assert made(box) == ["Hana Saga T01.cbz"]


def test_a_start_packs_the_pages_lire_was_stopped_before(box):
    import completed
    import importer
    pages(box, "Tome 1")
    [t] = run(box.main.svc.qbit.torrents())
    assert run(completed.bring(t))  # stopped here: in the library, neither packed nor imported
    assert "lire-placed" in box.tags() and "lire-scanned" not in box.tags() and not list((box.root / S).glob("*.cbz"))
    run(importer.start())
    assert [p.name for p in (box.root / S).glob("*.cbz")] == ["Hana Saga T01.cbz"]


def test_a_start_packs_the_pages_left_loose_by_the_setting(box):
    import importer
    import settings
    clients = box.main.svc.qbit.clients
    settings.put({"media.pack_images": False})
    box.main.svc.qbit.clients = clients  # saving a setting loads them again
    pages(box, "Tome 1")
    box.scan()
    assert "lire-scanned" in box.tags() and made(box) == []
    settings.put({"media.pack_images": True})
    box.main.svc.qbit.clients = clients
    run(importer.start())
    assert made(box) == ["Hana Saga T01.cbz"]


def killed_copy(dst):
    """The file a Lire killed in the middle of a copy leaves."""
    part = dst.with_name(f".lire-{hashlib.sha1(dst.name.encode()).hexdigest()[:16]}.part")
    part.parent.mkdir(parents=True, exist_ok=True)
    part.write_text("half")
    return part


def server_clock(monkeypatch, ahead):
    """The clock of the share, `ahead` seconds after the one that dated the files so far."""
    import completed
    monkeypatch.setattr(completed, "clock", lambda folder: time.time() + ahead)


def test_a_copy_cut_short_by_a_kill_does_not_hold_back_the_series(box, monkeypatch):
    """Its torrent has left the client since: nothing would write that file again."""
    import importer
    part = killed_copy(box.root / S / "R/Hana.Saga.T01.cbz")
    box.finished("R2/Hana.Saga.T02.cbz")
    box.sync("R2/Hana.Saga.T02.cbz")
    box.scan()
    assert (box.root / S / f"{S} T02.cbz").is_file() and part.is_file()  # too young: another Lire may be writing it
    server_clock(monkeypatch, 86401)
    box.scan()
    assert part.is_file()  # looked for once a day
    importer.scan["swept"] -= 86401
    box.scan()
    assert not part.exists()


def test_only_lire_s_own_copies_cut_short_are_removed(box, monkeypatch):
    import completed
    folder = box.root / S
    old = killed_copy(folder / "x.cbz")
    others = [folder / n for n in ("Hana Saga T03.cbz.part", ".Hana Saga T04.cbz.part", "Hana Saga T05.cbz.!qB", ".lire-x.part",
                                   "@eaDir/" + old.name, "#recycle/" + old.name, "T06.part")]
    for path in others:
        path.parent.mkdir(exist_ok=True)
        path.write_text("another program's")
    (folder / "Hana Saga T03.cbz").write_text("Another program's")
    server_clock(monkeypatch, 86401)
    completed.sweep_all(box.main.shelves())
    assert not old.exists() and all(p.is_file() for p in others)


def test_the_leftovers_of_3_6_0_no_longer_hold_back_their_series(box, monkeypatch):
    import completed
    folder = box.root / S
    folder.mkdir()
    for name in ("Hana Saga T01.cbz.part", "Kumo T01.cbz.part"):  # the first as Lire named what it packed
        with zipfile.ZipFile(folder / name, "w") as archive:
            archive.writestr("0001.jpg", "x" * 99)
        os.truncate(folder / name, 60)
    (folder / "Hana Saga T02.cbz.part").touch()
    (folder / "Hana Saga T03.cbz.part").write_bytes(b"the st")  # copied, then imported again
    (folder / "Hana Saga T03.cbz").write_bytes(b"the start of it")
    completed.sweep(folder)
    assert len(list(folder.iterdir())) == 5  # not before a day
    server_clock(monkeypatch, 86401)
    completed.sweep(folder)
    assert {p.name for p in folder.iterdir()} == {"Hana Saga T03.cbz", "Kumo T01.cbz.part"}


def test_the_leftovers_in_a_linked_series_folder_go_too(box, monkeypatch, tmp_path):
    """Not those of a link to the folder of the downloads: nothing there is Lire's."""
    import completed
    for name in ("disk2", "done"):
        (tmp_path / name).mkdir(exist_ok=True)
        (tmp_path / name / "Hana Saga T02.cbz.part").touch()
        (box.root / f"{S} {name}").symlink_to(tmp_path / name)
    monkeypatch.setattr(completed, "holds", lambda p: p.resolve() == tmp_path / "done")
    server_clock(monkeypatch, 86401)
    completed.sweep_all([{"local": box.root}])
    assert not list((tmp_path / "disk2").iterdir()) and list((tmp_path / "done").iterdir())


@pytest.mark.parametrize("ahead", [-7200, -60, 0, 60, 7200])
@pytest.mark.parametrize("lire", ["this one", "another one"])
def test_a_copy_under_way_is_never_removed_whatever_the_clock_of_the_share(box, monkeypatch, ahead, lire):
    """`ahead`: the server's clock dates the files and the probe alike, Lire's own is never compared with them."""
    import completed
    import tidy
    folder = box.root / S
    folder.mkdir()
    src, seen = box.root / "src.cbz", []
    src.write_text("whole")
    real_copy, real_stat = shutil.copy2, Path.lstat

    def stat(path):
        st = real_stat(path)
        return SimpleNamespace(st_ctime=st.st_ctime + ahead, st_mode=st.st_mode) if path.name.startswith(".lire-") else st

    def slow(a, b):
        Path(b).write_text("half")
        if lire == "another one":
            monkeypatch.setattr(completed, "WRITING", set())
        else:
            server_clock(monkeypatch, ahead + 30 * 86400)  # however long it takes
        completed.sweep(folder)
        seen.append(Path(b).is_file())
        return real_copy(a, b)
    monkeypatch.setattr(Path, "lstat", stat)
    server_clock(monkeypatch, ahead)
    monkeypatch.setattr(shutil, "copy2", slow)
    tidy.copy_whole(src, folder / "Hana Saga T01.cbz")
    assert seen == [True] and [p.name for p in folder.iterdir()] == ["Hana Saga T01.cbz"]


def test_the_clock_is_the_one_of_the_folder(tmp_path):
    import completed
    assert abs(completed.clock(tmp_path) - time.time()) < 5 and list(tmp_path.iterdir()) == []


def test_a_volume_another_lire_placed_and_renamed_meanwhile_is_not_placed_twice(box, monkeypatch):
    real = shutil.copy2

    def slow(a, b):
        out = real(a, b)
        if not made(box):
            shutil.copyfile(a, box.root / S / "Hana Saga T01.cbz")
        return out
    monkeypatch.setattr(shutil, "copy2", slow)
    monkeypatch.setattr(os, "link", lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EXDEV, "another disk")))
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    box.scan()
    assert [p.name for p in (box.root / S).rglob("*") if p.is_file()] == ["Hana Saga T01.cbz"] and "lire-placed" in box.tags()


def test_two_lires_never_write_the_same_temporary_file(tmp_path, monkeypatch):
    import pack
    first = pack.unfinished(tmp_path / "x.cbz")
    monkeypatch.setattr(pack, "SESSION", "another process")
    assert pack.unfinished(tmp_path / "x.cbz") != first and pack.own_copy(first.name) and pack.own_copy(f"a/.lire-{'0' * 16}/{first.name}")


@pytest.mark.parametrize("gone,days,left", [
    (True, 7, []), (True, 6, [".lire-", "track"]),  # its torrent has left the client
    (False, 0, ["01.mp3", "02.mp3"])])
def test_an_audiobook_cut_short_by_a_kill_does_not_stay_for_ever(box, monkeypatch, gone, days, left):
    import book_packs
    import importer
    renaming(monkeypatch, False)
    books, _ = audiobook(box, "01.mp3", "02.mp3")
    place, copied = book_packs.place, []

    def killed(src, dst, part=None):
        if src.name == "02.mp3":
            part.write_text("half")
            raise SystemExit
        place(src, dst, part)
    with monkeypatch.context() as m:
        m.setattr(book_packs, "place", killed)
        m.setattr(shutil, "rmtree", lambda *a, **k: None)
        with pytest.raises(SystemExit):
            box.scan()
    near, = (books / "A/B").iterdir()
    assert sorted(p.suffix for p in near.iterdir()) == ["", ".part"]
    server_clock(monkeypatch, 60 + days * 86400)
    if gone:
        box.items.clear()
    monkeypatch.setattr(book_packs, "place", lambda src, dst, part=None: copied.append(src.name) or place(src, dst, part))
    importer.scan["swept"] = 0
    box.scan()
    there = [".lire-" if p.is_dir() else "track" if p.parent == near else p.name for p in sorted((books / "A/B").rglob("*"))]
    assert there == left
    assert copied == ([] if gone else ["02.mp3"])  # the track that was whole is not copied again


def test_the_start_packs_nothing_in_the_completed_folder(box):
    import importer
    from PIL import Image
    pages = [f"R/Hana Saga T01/{n:03}.jpg" for n in range(1, 4)]
    box.finished(*pages)
    for page in pages:
        (box.done / S / page).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (800, 1200), "white").save(box.done / S / page)
    (box.root / S).symlink_to(box.done / S)
    before = sorted(p for p in box.done.rglob("*"))
    run(importer.start())
    assert sorted(p for p in box.done.rglob("*")) == before


# ---------- A disk that fails (a NAS on the network) ----------

def failing(monkeypatch, owner, name, hits, code=errno.EIO, times=1):
    """The first calls of `owner.name` whose arguments `hits` accepts fail, like a share that drops a request."""
    real, left = getattr(owner, name), [times]

    def call(*a, **k):
        if left[0] and hits(*map(str, a)):
            left[0] -= 1
            raise OSError(code, "the share dropped it")
        return real(*a, **k)
    monkeypatch.setattr(owner, name, call)
    return left


def private(monkeypatch, folder, code=errno.EIO):
    """A folder no look can read, whoever asks."""
    real = os.scandir

    def scandir(path="."):
        if str(path) == str(folder):
            raise OSError(code, "never")
        return real(path)
    monkeypatch.setattr(os, "scandir", scandir)


def test_a_folder_lire_may_not_read_holds_nothing_back(box):
    """A private folder, or one another program closed: 3.6.0 did without it."""
    closed = box.root / S / "private"
    closed.mkdir(parents=True)
    closed.chmod(0)
    box.finished("R/Hana.Saga.T01.cbz", "R/Hana.Saga.T02.cbz")
    box.sync("R/Hana.Saga.T01.cbz", "R/Hana.Saga.T02.cbz")
    pages(box, "Tome 3", h="cd" * 20)
    box.scan()
    closed.chmod(0o755)
    assert set(made(box)) == {f"{S} T0{n}.cbz" for n in (1, 2, 3)} and "lire-scanned" in box.tags()
    assert not box.main.svc.qbit.problems


def clock(monkeypatch):
    """What the clock says, moved by hand: minutes since the start."""
    now, real = [0], time.time()
    monkeypatch.setattr(time, "time", lambda: real + 60 * now[0])
    return now


def test_a_folder_the_disk_never_reads_holds_a_download_for_a_day(box, monkeypatch):
    """The volume may be in there; a restart does not begin the day again. The next download does not wait."""
    import importer
    now = clock(monkeypatch)
    (box.root / S / "broken").mkdir(parents=True)
    private(monkeypatch, box.root / S / "broken")
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    for now[0] in range(0, 1440, 60):
        box.scan()
        assert "lire-placed" not in box.tags() and list(box.main.svc.qbit.problems.values()) == [
            {"code": "unread", "path": str(box.root / S / "broken")}]
        if now[0] == 720:
            box.scan()
            importer.UNREAD.clear()
            importer.remember_unread(True)
    for now[0] in (1441, 1442):
        box.scan()
    assert f"{S} T01.cbz" in made(box) and "lire-scanned" in box.tags() and not box.main.svc.qbit.problems
    now[0] += 10 * 1440
    box.finished("R/Hana.Saga.T02.cbz", h="cd" * 20)
    box.sync("R/Hana.Saga.T02.cbz")
    box.scan()
    assert f"{S} T02.cbz" in made(box)


def test_only_failures_that_follow_each_other_are_one_that_lasts(tmp_path, monkeypatch):
    """Not four old ones and a dropped call: the volume the library holds would be placed a second time."""
    import pack
    now, path, error = clock(monkeypatch), str(tmp_path), OSError(errno.EIO, "dropped")
    for look in ("list ", "read "):
        pack.UNREAD.clear()
        for now[0] in (0, 200, 400, 600, 800):
            assert pack.unread(path, error, look).lasts == (48000 if now[0] == 800 else 0)
        now[0] += 7 * 1440
        assert pack.unread(path, error, look).lasts == 0
        pack.was_read(path, look)
        assert not pack.UNREAD
        for now[0] in range(0, 1600, 100):
            pack.unread(path, error, look)
        assert pack.unread(path, error, look).lasts > (now[0] - 1) * 60 and pack.LOST == 86400
        now[0] += 7 * 1440  # a folder given up is looked at each day by the sweep, a book is not
        assert (pack.unread(path, error, look).lasts > pack.LOST) == (look == "list ")
        now[0] = 0  # the clock moved back
        assert pack.unread(path, error, look).lasts == 0
    pack.UNREAD.clear()


READS = {"read": (filecmp, "cmp"), "stat": (os.path, "samefile")}


@pytest.mark.parametrize("minutes", [1, 10, 40, 3000])
@pytest.mark.parametrize("call", READS)
def test_a_volume_whose_book_cannot_be_read_is_never_placed_twice(box, monkeypatch, call, minutes):
    """Its name is still listed. The others are filed and shown; the download waits and says it, for as long as it takes."""
    now = clock(monkeypatch)
    names = ["R/Hana.Saga.T01.cbz", "R/Hana.Saga.T02.FR.cbz"]  # of another size: that tells them apart without a read
    (box.root / S).mkdir()
    (box.root / S / f"{S} T01.cbz").write_text(f"is {names[0]}")
    box.finished(*names)
    box.sync(*names)
    box.finished("O/Hana.Saga.T01.cbz", h="cd" * 20)
    (box.done / S / "O").mkdir()
    (box.done / S / "O/Hana.Saga.T01.cbz").write_text(f"is {names[0]}")
    with monkeypatch.context() as m:
        failing(m, *READS[call], lambda a, b: b.endswith("T01.cbz"), times=10 ** 9)
        for now[0] in range(0, minutes, max(1, minutes // 40)):
            box.scan()
        assert made(box) == [f"{S} T01.cbz", f"{S} T02.cbz"]
        assert "lire-placed" not in box.tags() and "lire-placed" not in box.tags("cd" * 20)
        assert list(box.main.svc.qbit.problems.values()) == [
            {"code": "unread", "path": str(box.root / S / f"{S} T01.cbz")}] * 2
    box.scan()
    assert made(box) == [f"{S} T01.cbz", f"{S} T02.cbz"] and not box.main.svc.qbit.problems
    assert "lire-scanned" in box.tags() and "lire-scanned" in box.tags("cd" * 20)


def test_an_unreadable_volume_does_not_hide_the_others_of_a_book(box, monkeypatch):
    """A book of three volumes is not the one the library holds."""
    now, names = clock(monkeypatch), ["R/Hana.Saga.T01-T03.cbz", "R/Hana.Saga.T09.cbz"]
    (box.root / S / "Old").mkdir(parents=True)
    held_text = f"xx {names[0]}"  # the same size
    (box.root / S / "Old" / f"{S} T02.cbz").write_text(held_text)
    box.finished(*names)
    box.sync(*names)
    failing(monkeypatch, filecmp, "cmp", lambda a, b: b.endswith("T02.cbz"), times=10 ** 9)
    for now[0] in range(20):
        box.scan()
    assert tree(box.root) == {f"{S}/{S} T02.cbz": held_text, f"{S}/{names[0]}": f"is {names[0]}",
                              f"{S}/{S} T09.cbz": f"is {names[1]}"} and "lire-scanned" in box.tags()


@pytest.mark.parametrize("held,arrives,same", [
    ("Hana Saga T01.cbz", "Hana.Saga.T01.FR.cbz", True), ("Hana Saga T01.cbz", "Hana.Saga.T02.FR.cbz", False),
    ("Hana Saga T01.cbz", "Fleur T01.cbz", True), ("Hana Saga SP01 - Artbook.cbz", "Hana.Saga.T01.cbz", False),
    ("Hana Saga SP01 - Artbook.cbz", "Hana Saga Artbook 1.cbz", None), ("Mon edition.cbz", "Hana.Saga.T01.cbz", None),
    ("Mon edition.cbz", "R/Mon edition.cbz", True), ("Hana Saga T01-T03.cbz", "Hana.Saga.T02.cbz", True),
    ("Hana Saga T02.cbz", "Hana.Saga.T01-T03.cbz", False), ("Hana Saga T01-T03.cbz", "Hana.Saga.T03-T04.cbz", False)])
def test_what_two_names_say(box, held, arrives, same):
    import completed
    assert completed.same_volume(held, arrives, (S, "Fleur")) is same


def test_a_book_whose_name_says_nothing_is_waited_for_a_day(box, monkeypatch):
    now = clock(monkeypatch)
    (box.root / S).mkdir()
    (box.root / S / "Mon edition.cbz").write_text("is R/Hana.Saga.T01.cbz")
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    failing(monkeypatch, filecmp, "cmp", lambda a, b: b.endswith("Mon edition.cbz"), times=10 ** 9)
    for now[0] in range(0, 1440, 60):
        box.scan()
        assert "lire-placed" not in box.tags()
    now[0] = 1441
    box.scan()
    assert f"{S} T01.cbz" in made(box)


@pytest.mark.parametrize("special", [False, True])
def test_pages_whose_archive_cannot_be_read_are_not_packed_twice(tmp_path, monkeypatch, special):
    import pack
    from tidy import folder_reader, volumes_held
    for d in ("Artbook 3" if special else "Tome 3", "Tome 4"):
        (tmp_path / "R" / d).mkdir(parents=True)
        (tmp_path / "R" / d / "1.jpg").write_text(d)
    (tmp_path / S).mkdir()

    def go(made):
        pack.pack_images(tmp_path / "R", tmp_path / S, S, lambda n: volumes_held(n, S), folder_reader(S), made=made)
    go([])
    first = sorted(p.name for p in (tmp_path / S).iterdir())
    (tmp_path / S / f"{S} T04.cbz").unlink()
    failing(monkeypatch, zipfile, "ZipFile", lambda p, *a: p.endswith(first[0]), times=10 ** 9)
    made = []
    if special:
        with pytest.raises(pack.Unread):
            go(made)
    else:
        go(made)
    assert made == [f"{S} T04.cbz"] and sorted(p.name for p in (tmp_path / S).iterdir()) == first


def test_a_book_the_share_lists_without_its_kind_is_still_listed(tmp_path, monkeypatch):
    import contextlib

    import pack
    entry = SimpleNamespace(name="Hana Saga T01.cbz", path=str(tmp_path / "Hana Saga T01.cbz"))
    entry.is_dir = entry.is_file = lambda **k: (_ for _ in ()).throw(OSError(errno.EIO, "stat"))
    monkeypatch.setattr(os, "scandir", lambda p: contextlib.nullcontext([entry]))
    assert pack.files_under(tmp_path, sure=True) == ["Hana Saga T01.cbz"]
    entry.name = entry.name[:-4]
    with pytest.raises(pack.Unread):
        pack.files_under(tmp_path, sure=True)


def test_a_book_of_the_library_nobody_can_read_holds_nothing_back(box):
    """Of the very size of the one that arrives."""
    (box.root / S).mkdir()
    book = box.root / S / "Kumo.cbz"
    book.write_text("is R/Hana.Saga.T0x.cbz")
    book.chmod(0)
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    assert f"{S} T01.cbz" in made(box) and "lire-scanned" in box.tags()


def test_a_linked_folder_of_pages_is_packed(tmp_path):
    """Its own pages, as before; nothing below it, so a link that leads up makes no loop."""
    from pack import volume_dirs
    for rel in ("real/Tome 1/1.jpg", "real/deep/Tome 2/1.jpg", "R/Tome 3/1.jpg"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(rel)
    (tmp_path / "R/Tome 1").symlink_to(tmp_path / "real/Tome 1")
    (tmp_path / "R/deep").symlink_to(tmp_path / "real/deep")
    (tmp_path / "R/Tome 3/up").symlink_to(tmp_path / "R")
    assert [v.volumes for v in volume_dirs(tmp_path / "R")] == [(1,), (3,)]


@pytest.mark.parametrize("call", ["list", "stat", "compare"])
def test_one_failed_read_never_places_a_volume_twice(box, monkeypatch, call):
    renaming(monkeypatch, False)
    name = "Hana.Saga.T01.cbz"
    (box.root / S).mkdir()
    (box.root / S / "copied by a script.cbz").write_text(f"is R/{name}")
    box.finished(f"R/{name}", "R/Hana.Saga.T02.cbz")
    box.sync(f"R/{name}", "R/Hana.Saga.T02.cbz")
    with monkeypatch.context() as m:
        left = {"list": lambda: failing(m, os, "scandir", lambda p: p == str(box.root / S), times=3),
                "stat": lambda: failing(m, os.path, "samefile", lambda a, b: True),
                "compare": lambda: failing(m, filecmp, "cmp", lambda a, b: True)}[call]()
        box.scan()
    assert left == [0] and "lire-placed" not in box.tags()
    box.scan()
    assert sorted(tree(box.root).values()) == ["is R/Hana.Saga.T01.cbz", "is R/Hana.Saga.T02.cbz"]
    assert "lire-placed" in box.tags()


@pytest.mark.parametrize("times", [1, 2])
def test_a_folder_that_could_not_be_listed_gets_its_clean_names_later(box, monkeypatch, times):
    """An unreadable folder is not an empty one: the release's name would stay until the next volume."""
    import tidy
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    real, left = tidy.folder_plan, [times]

    def plan(*a, **k):
        with monkeypatch.context() as m:
            once = failing(m, os, "scandir", lambda p: p.endswith(f"/{S}/R"), times=left[0] and 1)
            try:
                return real(*a, **k)
            finally:
                left[0] -= left[0] and 1 - once[0]
    monkeypatch.setattr(tidy, "folder_plan", plan)
    box.scan()
    assert left == [0]
    box.scan()
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz"}


@pytest.mark.parametrize("how", ["fails", "is empty"])
def test_clean_names_come_soon_after_a_folder_can_be_listed_again(box, monkeypatch, how):
    """At the first pass, not at the end of a delay that has grown. An empty answer is no error: the book is known there."""
    now, folder, empty = clock(monkeypatch), box.root / S / "R", box.root.parent / "empty"
    empty.mkdir()
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    with monkeypatch.context() as m:
        if how == "fails":
            private(m, folder)
        else:
            real = os.scandir
            m.setattr(os, "scandir", lambda p=".": real(empty if str(p) == str(folder) else p))
        for now[0] in range(28):
            box.scan()
        assert (folder / "Hana.Saga.T01.cbz").exists() and "lire-scanned" in box.tags()
    now[0] += 1 if how == "fails" else 32  # its next try
    box.scan()
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz"}


PACK = ["R/Hana.Saga.T01.cbz", "R/Hana.Saga.T02.cbz", "R/Hana.Saga.T03/1.jpg", "R/Hana.Saga.T03/2.jpg"]


@pytest.mark.parametrize("where", ["source", "library"])
@pytest.mark.parametrize("restart", [False, True])
def test_an_unreadable_folder_holds_back_no_volume_beside_it(box, monkeypatch, where, restart):
    """The books are filed, named and shown once; the download waits, and ends when its folder can be read."""
    import completed
    scans = []

    async def scan_folder(path):
        scans.append(path)
    monkeypatch.setattr(box.main.svc.kavita, "scan_folder", scan_folder)
    box.finished(*PACK)
    box.sync(*PACK)
    closed = (box.done / S if where == "source" else box.root / S) / "R/Hana.Saga.T03"
    closed.mkdir(parents=True, exist_ok=True)
    closed.chmod(0)
    books = [f"{S} T01.cbz", f"{S} T02.cbz"]
    for _ in range(4):
        box.scan()
        if restart:
            completed.FILED.clear()
        assert made(box) == books and "lire-placed" not in box.tags()
        assert [p["code"] for p in box.main.svc.qbit.problems.values()] == [
            "unseen_folder" if where == "source" else "not_copied"]
    assert len(scans) == (4 if restart else 1) and told(box.main) == []
    closed.chmod(0o755)
    for _ in range(2):
        box.scan()
    assert made(box) == [*books, f"{S} T03.cbz"] and told(box.main) == ["imported"] and not any(map(any, completed.FILED.values()))
    assert "lire-scanned" in box.tags() and not box.main.svc.qbit.problems


def test_a_damaged_book_downloaded_again_with_others_is_told_until_it_is_deleted(box, monkeypatch):
    """What comes with it is filed, named and shown at once; the volume itself, as soon as the damaged one is gone."""
    scans, look, names = [], notices(box, monkeypatch), ["R/Hana.Saga.T03.cbz", "R/Hana.Saga.T04.cbz"]

    async def scan_folder(path):
        scans.append(path)
    monkeypatch.setattr(box.main.svc.kavita, "scan_folder", scan_folder)
    (box.root / S).mkdir()
    damaged = box.root / S / f"{S} T03.cbz"
    damaged.write_text(f"xx {names[0]}")
    box.finished(*names)
    box.sync(*names)
    with monkeypatch.context() as m:
        failing(m, filecmp, "cmp", lambda a, b: b == str(damaged), times=10 ** 9)
        box.scan()
        assert made(box) == [f"{S} T03.cbz", f"{S} T04.cbz"] and len(scans) == 1
        [(event, text)] = look(2)
        assert event == "health_issue" and str(damaged) in text
        for _ in range(8):
            box.scan()
        assert "lire-placed" not in box.tags() and len(scans) == 1 and look(3) == []
        damaged.unlink()
        for _ in range(2):
            box.scan()
    assert made(box) == [f"{S} T03.cbz", f"{S} T04.cbz"] and damaged.read_text() == f"is {names[0]}"
    assert "lire-scanned" in box.tags() and [e for e, _ in look(2)] == ["health_restored"]


@pytest.mark.parametrize("late", ["missing", "short"])
def test_nothing_is_filed_beside_an_unreadable_folder_while_a_file_is_to_come(box, late):
    box.finished(*PACK)
    box.sync(*PACK)
    book, closed = box.done / S / PACK[1], box.done / S / "R/Hana.Saga.T03"
    whole = book.read_bytes()
    book.write_bytes(whole[:3])
    if late == "missing":
        book.unlink()
    closed.chmod(0)
    for _ in range(3):
        box.scan()
    assert tree(box.root) == {}
    book.write_bytes(whole)
    box.scan()
    assert made(box) == [f"{S} T01.cbz", f"{S} T02.cbz"]
    closed.chmod(0o755)


@pytest.mark.parametrize("case", ["set in parts", "upgrade", "unreadable alone"])
def test_what_waits_whole_beside_an_unreadable_file(box, monkeypatch, case):
    no_link(monkeypatch)
    names = {"set in parts": ["R/Hana.Saga.T01.rar", "R/Hana.Saga.T01.r00"], "upgrade": PACK[:2], "unreadable alone": PACK[1:2]}[case]
    box.finished(*names)
    box.sync(*names)
    if case == "upgrade":
        with box.main.db() as con:
            con.execute("INSERT INTO upgrades (series_id, number, info_hash) VALUES (1, 1, ?)", (H,))
    bad = box.done / S / names[-1]
    bad.chmod(0)
    for _ in range(2):
        box.scan()
    bad.chmod(0o644)
    assert not [p for p in tree(box.root) if p.endswith("T01.cbz") and case != "upgrade"]
    assert not any(p.startswith(f"{S}/{S}") for p in tree(box.root)) and "lire-placed" not in box.tags()


def test_a_folder_that_is_never_readable_holds_back_no_other_name(box, monkeypatch):
    import tidy
    real, closed = tidy.folder_plan, box.root / S / "closed"
    closed.mkdir(parents=True)
    box.finished("Hana.Saga.T01.cbz")
    box.sync("Hana.Saga.T01.cbz")

    def plan(*a, **k):
        closed.chmod(0)
        try:
            return real(*a, **k)
        finally:
            closed.chmod(0o755)
    monkeypatch.setattr(tidy, "folder_plan", plan)
    box.scan()
    assert f"{S}/{S} T01.cbz" in tree(box.root)


def test_a_name_the_disk_fails_to_look_up_is_never_written_over(box, monkeypatch):
    renaming(monkeypatch, False)
    taken = box.root / S / "Hana Saga 01.cbz"
    taken.parent.mkdir()
    taken.write_text("the first edition")
    box.finished("Hana Saga 01.cbz")
    box.sync("Hana Saga 01.cbz")
    real_stat, real_link = os.lstat, os.link

    def lstat(path, *a, **k):
        if str(path) == str(taken):
            raise OSError(errno.EIO, "the share dropped it")
        return real_stat(path, *a, **k)

    def link(src, dst, *a, **k):
        if str(dst) == str(taken):
            raise OSError(errno.EIO, "the share dropped it")
        return real_link(src, dst, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(os, "lstat", lstat)
        m.setattr(os, "link", link)
        box.scan()
    box.scan()
    assert sorted(tree(box.root).values()) == ["is Hana Saga 01.cbz", "the first edition"]


@pytest.mark.parametrize("call", ["read a page", "list the pages", "look at the folder"])
def test_pages_are_packed_after_a_read_that_failed_once(box, monkeypatch, call):
    pages(box, "Tome 1")
    with monkeypatch.context() as m:
        left = {"read a page": lambda: failing(m, zipfile.ZipFile, "write", lambda *a: True),
                "list the pages": lambda: failing(m, os, "scandir", lambda p: p.endswith("Tome 1"), errno.EACCES),
                "look at the folder": lambda: failing(m, Path, "is_dir", lambda p: p.endswith("/R"))}[call]()
        box.scan()
    assert left == [0] and made(box) == []
    box.scan()
    assert made(box) == ["Hana Saga T01.cbz"] and told(box.main) == ["imported"] and not box.main.svc.qbit.problems


@pytest.mark.parametrize("restart", [False, True])
def test_a_page_nobody_can_read_holds_back_its_volume_only(box, monkeypatch, unreadable, restart):
    import importer
    names, scans = ["R/Tome 1/1.jpg", "R/Tome 2/1.jpg", "R/Tome 4/1.jpg", "R/Hana.Saga.T03.cbz"], []

    async def scan_folder(path):
        scans.append(path)
    monkeypatch.setattr(box.main.svc.kavita, "scan_folder", scan_folder)
    unreadable.add("Tome 2")
    box.finished(*names)
    box.sync(*names)
    box.scan()
    filed = [f"{S} T0{n}.cbz" for n in (1, 3, 4)]
    whole = {n: (box.root / S / n).stat().st_mtime_ns for n in filed}
    assert made(box) == filed and "lire-scanned" in box.tags() and len(scans) == 1 and told(box.main) == ["imported"]
    if restart:
        box.main.svc.qbit.problems.clear()
        run(importer.start())
    box.scan()
    [t] = run(box.main.svc.qbit.torrents())
    assert t["problem"]["code"] == "not_packed" and len(scans) == 1  # nothing new to show
    assert {n: (box.root / S / n).stat().st_mtime_ns for n in filed} == whole
    unreadable.clear()
    now = time.time
    monkeypatch.setattr(time, "time", lambda: now() + 3600)
    box.scan()
    assert made(box) == sorted([*filed, f"{S} T02.cbz"]) and len(scans) == 2 and told(box.main) == ["imported"]
    assert not box.main.svc.qbit.problems and importer.conf.get_raw(importer.UNPACKED) is None


@pytest.mark.parametrize("restart", [False, True])
def test_a_download_that_brought_nothing_yet_is_announced_with_its_first_volume(box, monkeypatch, unreadable, restart):
    """Until then it is on its way, as one just imported: not searched again."""
    import completed
    import importer
    unreadable |= {"Tome 1", "Tome 2"}
    pages(box, "Tome 1", "Tome 2")
    box.scan()
    assert "lire-scanned" in box.tags() and told(box.main) == [] and H in completed.lately(60)
    unreadable.remove("Tome 1")
    now = clock(monkeypatch)
    now[0] = 60
    if restart:
        run(importer.start())
    box.scan()
    assert made(box) == [f"{S} T01.cbz"] and told(box.main) == ["imported"]
    unreadable.clear()
    now[0] = 600
    box.scan()
    assert len(made(box)) == 2 and told(box.main) == ["imported"] and importer.conf.get_raw(importer.UNPACKED) is None


def test_a_download_deleted_before_its_last_pages_is_forgotten(box, unreadable):
    import importer
    unreadable.add("Tome 1")
    pages(box, "Tome 1")
    box.scan()
    assert importer.conf.get_raw(importer.UNPACKED)
    box.items.clear()
    box.scan()
    assert importer.conf.get_raw(importer.UNPACKED) is None


def test_a_folder_of_pages_that_cannot_be_listed_holds_back_its_volume_only(tmp_path, monkeypatch):
    """What tells a spin-off from the series may be in it: a title Lire does not know waits too."""
    from pack import volume_dirs
    from tidy import folder_reader
    for d in ("Tome 1", "Tome 2/Chapitre 1", "Tome 2/Chapitre 2", "Hana Saga Last Order T03"):
        (tmp_path / "R" / d).mkdir(parents=True)
        for n in range(12):
            (tmp_path / "R" / d / f"{n}.jpg").write_text(d)
    private(monkeypatch, tmp_path / "R/Tome 2/Chapitre 2")
    given = []
    with pytest.raises(OSError):
        for pages in volume_dirs(tmp_path / "R", folder_reader(S)):
            given.append(pages.volumes)
    assert given == [(1,)]


def test_the_disk_may_spell_a_folder_another_way_than_the_client(tmp_path, monkeypatch):
    """A share that ignores case or accents opens it under both names: it was listed."""
    import pack
    (tmp_path / "R/Tome 1").mkdir(parents=True)
    (tmp_path / "R/Tome 1/1.jpg").write_text("x")
    real = os.lstat, os.path.samefile
    monkeypatch.setattr(os, "lstat", lambda p, *a, **k: real[0](str(p).replace("TOME", "Tome"), *a, **k))
    monkeypatch.setattr(os.path, "samefile", lambda a, b: real[1](*(str(p).replace("TOME", "Tome") for p in (a, b))))
    assert len(list(pack.volume_dirs(tmp_path / "R", None, [tmp_path / "R/TOME 1/1.jpg"]))) == 1


def test_a_download_of_one_file_is_not_asked_for_its_pages(box, monkeypatch):
    """rTorrent lists all it has to answer for one."""
    import importer
    box.finished("Hana.Saga.T01.cbz")
    box.sync("Hana.Saga.T01.cbz")
    box.scan()
    [t], asked = run(box.main.svc.qbit.torrents()), []

    async def files(h):
        asked.append(h)
        return []
    monkeypatch.setattr(box.main.svc.qbit, "files", files)
    assert run(importer.pack_torrent(t)) == [] and asked == []


def test_a_long_series_does_not_hold_back_the_rest(box):
    series = "Hana Saga " + "x" * 239
    names = ["R/Tome 1/1.jpg", "R/T02.cbz"]
    box.finished(*names, folder=series)
    box.sync(*names, folder=series)
    box.scan()
    assert "lire-scanned" in box.tags()



def test_pages_are_packed_after_a_folder_that_was_listed_empty_once(box, monkeypatch):
    """No error at all: the client says the pages are there, and they are."""
    import contextlib

    import importer
    pages(box, "Tome 1", "Tome 2")
    real, left = os.scandir, [1]

    def scandir(path="."):
        if left[0] and str(path).endswith("Tome 1"):
            left[0] -= 1
            return contextlib.nullcontext([])
        return real(path)
    monkeypatch.setattr(os, "scandir", scandir)
    box.scan()
    assert left == [0] and made(box) == ["Hana Saga T02.cbz"]
    box.scan()
    assert made(box) == ["Hana Saga T01.cbz", "Hana Saga T02.cbz"]
    (box.root / S / "R/Tome 1/1.jpg").unlink()  # a page that is really gone holds nothing back
    (box.root / S / "Hana Saga T01.cbz").unlink()
    run(importer.start())
    assert made(box) == ["Hana Saga T02.cbz"]


# ---------- System > Health: a finished download that is not filed ----------

def notices(box, monkeypatch):
    """What a connection receives; `pass_()` is one look of the health watch, half an hour after the one before."""
    import connect
    import system
    sent, clock = [], [0.0]
    monkeypatch.setattr(connect, "attempt", lambda kind, cfg, msg: sent.append(msg) or "HTTP 200")

    async def none(fresh=False):
        return {}
    monkeypatch.setattr(system, "services", none)
    monkeypatch.setattr(system, "disks", lambda: [])
    (box.root.parent / "comics").mkdir()
    box.main.LOOPS.clear()
    with box.main.db() as con:
        con.execute("INSERT INTO connections (kind, name, enabled, events, config, created_at) VALUES "
                    "('gotify', 'g', 1, '[\"health_issue\", \"health_restored\"]', "
                    "'{\"server\": \"https://g.example.org\", \"token\": \"t\"}', 0)")
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + clock[0])

    def pass_(n=1):
        for _ in range(n):
            clock[0] += 1800
            run(connect.health_pass())
        connect.wait_idle(5)
        out = [(m["event"], m["text"]) for m in sent]
        sent.clear()
        return out
    return pass_


def restarted(box):
    import connect
    connect._streak.clear()
    connect._gone.clear()
    connect._told_at.clear()
    box.main.svc.qbit.problems.clear()
    box.main.svc.qbit.awaiting.clear()


def no_link(monkeypatch):
    monkeypatch.setattr(os, "link", lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EXDEV, "another disk")))


def full(*a, **k):
    raise OSError(errno.ENOSPC, "No space left on device")


def test_a_copy_that_fails_is_told_once_then_its_end(box, monkeypatch):
    look = notices(box, monkeypatch)
    no_link(monkeypatch)
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    with monkeypatch.context() as m:
        m.setattr(shutil, "copy2", full)
        box.scan()
        assert look() == []
        [(event, text)] = look()
        assert event == "health_issue" and text == (
            "T\u00e9l\u00e9chargement termin\u00e9 mais pas rang\u00e9 : R. Lire n'a pas pu copier les fichiers depuis "
            f"{box.done / S} (droits, place ou erreur du disque ?).")
        assert look(3) == []
        restarted(box)
        box.scan()
        assert look(3) == []
    box.scan()
    assert look(2) == [("health_restored", "R\u00e9solu : T\u00e9l\u00e9chargement termin\u00e9 mais pas rang\u00e9 : R.")]
    assert look(3) == []


@pytest.mark.parametrize("reason", ["unseen_folder", "unseen_shelf", "leads_out", "not_copied", "not_packed", "unread"])
def test_every_problem_of_an_import_is_told_and_cleared(box, monkeypatch, unreadable, reason):
    look, aside = notices(box, monkeypatch), box.done.with_name("aside")
    if reason == "not_packed":
        pages(box, "Tome 1")
        unreadable.add("Tome 1")
    else:
        box.finished("R/Hana.Saga.T01.cbz")
        box.sync("R/Hana.Saga.T01.cbz")
    with monkeypatch.context() as m:
        if reason == "unseen_folder":
            box.done.rename(aside)
        elif reason == "unseen_shelf":
            m.setattr(box.main, "placeable", lambda sh: False)
        elif reason == "leads_out":
            box.files[H][0]["name"] = "../Hana.Saga.T01.cbz"
        elif reason == "unread":
            (box.root / S / "broken").mkdir(parents=True)
            private(m, box.root / S / "broken")
        elif reason == "not_copied":
            no_link(m)
            m.setattr(shutil, "copy2", full)
        box.scan()
        [t] = run(box.main.svc.qbit.torrents())
        assert t["problem"]["code"] == reason
        if reason == "unseen_folder":  # it may still come
            assert look(12) == []
        [(event, text)] = look(2)
        assert event == "health_issue" and " : R. " in text
    if aside.exists():
        aside.rename(box.done)
    if reason == "leads_out":
        box.files[H][0]["name"] = "R/Hana.Saga.T01.cbz"
    unreadable.clear()
    box.scan()
    assert "lire-scanned" in box.tags() and [e for e, _ in look(2)] == ["health_restored"]


def test_a_download_a_script_brings_from_another_machine_is_no_problem(box, monkeypatch):
    """No completed folder: the client is elsewhere, its finished books are copied into the series folder later."""
    look = notices(box, monkeypatch)
    box.cfg.completed = {}
    box.finished("Hana.Saga.T01.cbz")
    box.scan()
    assert state(box) == "error" and look(11) == []  # Activity says it, as before
    box.sync("Hana.Saga.T01.cbz", base=box.root)
    box.scan()
    assert "lire-scanned" in box.tags() and look(3) == []


def test_a_download_outside_the_save_folders_is_told_at_once(box, monkeypatch):
    look = notices(box, monkeypatch)
    box.finished("R/Hana.Saga.T01.cbz")
    box.main.svc.qbit.store.save(1, H, tags="lire,lire-4242,lire-lang-fr,lire-apart")
    box.items[0].update(save_path="/elsewhere/done", content_path="/elsewhere/done/R")
    box.scan()
    assert [e for e, _ in look(2)] == ["health_issue"]


def test_pages_left_out_of_an_import_are_told_until_they_are_packed(box, monkeypatch, unreadable):
    look = notices(box, monkeypatch)
    unreadable.add("Tome 2")
    pages(box, "Tome 1", "Tome 2")
    box.scan()
    [(event, text)] = look(2)
    assert event == "health_issue" and " : R. " in text and "lire-scanned" in box.tags() and look(3) == []
    unreadable.clear()
    box.scan()
    assert [e for e, _ in look(2)] == ["health_restored"] and len(made(box)) == 2



def test_files_that_stop_coming_are_told_after_the_hours_of_the_setting(box, monkeypatch):
    import importer
    look = notices(box, monkeypatch)
    now = time.time

    def later(hours):
        monkeypatch.setattr(time, "time", lambda: now() + hours * 3600)

    def told_as():
        box.scan()
        return [i["params"]["reason"] for i in run(importer.unfiled())]
    box.finished("R/Hana.Saga.T01.cbz", "R/Hana.Saga.T02.cbz")
    assert told_as() == []
    box.sync("R/Hana.Saga.T01.cbz")
    later(5)
    assert told_as() == []
    partial = box.done / S / "R/.Hana.Saga.T02.cbz.x1"  # what rsync writes before the name
    for hours in (10, 15, 20, 25):  # slow, but it comes
        partial.write_text("i" * hours)
        later(hours)
        assert told_as() == []
    restarted(box)
    later(30.9)
    assert told_as() == []
    later(31.1)
    assert told_as() == ["not_arrived"] and state(box) == "awaiting"
    [(event, text)] = look(2)
    assert event == "health_issue" and text.endswith(f"{box.done / S} et rien n'y est arriv\u00e9 depuis 6 h.")
    box.sync("R/Hana.Saga.T02.cbz")
    box.scan()
    assert [e for e, _ in look(2)] == ["health_restored"]


def test_a_half_hour_is_written_as_each_language_does(box):
    import connect
    item = {"code": "not_filed", "params": {"name": "R", "path": "/c", "reason": "not_arrived", "hours": "0.5"}}
    assert "0,5 h" in connect.health_text("fr", item) and "0.5 h" in connect.health_text("en", item)


def test_a_torrent_removed_or_not_of_lire_is_nobodys_news(box, monkeypatch):
    look = notices(box, monkeypatch)
    monkeypatch.setattr(box.main, "placeable", lambda sh: False)
    box.finished("R/Hana.Saga.T01.cbz")
    box.finished("Mine/x.cbz", h="cd" * 20)
    box.main.svc.qbit.store.save(1, "cd" * 20, info_hash="cd" * 20, category="manga", tags="", save_path=f"/data/manga/{S}")
    box.scan()
    [(event, text)] = look(2)
    assert event == "health_issue" and " : R. " in text
    box.items.clear()
    assert [e for e, _ in look(2)] == ["health_restored"]


def test_fifty_downloads_are_one_message_and_a_later_one_is_not_hidden(box, monkeypatch):
    look = notices(box, monkeypatch)
    monkeypatch.setattr(box.main, "placeable", lambda sh: False)
    for n in range(50):
        box.finished(f"R{n:02}/Hana.Saga.T{n + 1:02}.cbz", h=f"{n:040x}")
    box.scan()
    [(event, text)] = look(2)
    assert event == "health_issue" and " : R00, R01, R02, R03, R04 (+45). " in text
    box.finished("Late/Hana.Saga.T60.cbz", h="ef" * 20)
    box.scan()
    [(event, text)] = look(3)
    assert event == "health_issue" and " : Late. " in text
    box.items.clear()
    assert [e for e, _ in look(4)] == ["health_restored"]


def test_a_client_that_does_not_answer_solves_nothing(box, monkeypatch):
    look = notices(box, monkeypatch)
    monkeypatch.setattr(box.main, "placeable", lambda sh: False)
    box.finished("R/Hana.Saga.T01.cbz")
    box.scan()
    assert len(look(2)) == 1
    restarted(box)
    box.main.LOOPS["scanner"] = {}  # no pass since the start
    qbit, seen = box.main.svc.qbit, dict(box.main.svc.qbit.seen)
    import system
    monkeypatch.setattr(box.main, "loop_problems", dict)
    assert run(system.health())["unsure"] == ["not_filed"] and look(3) == []
    box.main.LOOPS.clear()

    async def down():
        raise httpx.ConnectError("down")
    with monkeypatch.context() as m:
        m.setattr(qbit.clients[0], "items", down)
        qbit.seen.clear()
        assert look(3) == []
    qbit.seen.update(seen)
    box.scan()
    assert look(3) == []


def test_a_healthy_library_says_nothing(box, monkeypatch):
    look = notices(box, monkeypatch)
    box.finished("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    assert "lire-scanned" in box.tags() and look(3) == []


# ---------- A client, or a proxy in front of it, that lists a change late ----------

@pytest.fixture()
def lagging(box, monkeypatch):
    """The same client keeping its own tags, whose list is `lag` seconds old. `box.now` is the clock."""
    qbit, client = box.main.svc.qbit, box.main.svc.qbit.clients[0]
    real, box.now, box.lag, shown = time.time, 0.0, 0, {}
    monkeypatch.setattr(time, "time", lambda: real() + box.now)

    async def items():
        return [{**i, "tags": next(tags for at, tags in reversed(shown[i["remote"]]) if at <= box.now - box.lag)}
                for i in box.items]

    async def add_tags(ids, tags):
        for i in ids:
            shown[i].append((box.now, f"{shown[i][-1][1]}, {tags}"))
    client.native_tags = True
    monkeypatch.setattr(client, "items", items)
    monkeypatch.setattr(client, "add_tags", add_tags)

    def finished(*names, h=H):
        box.finished(*names, h=h)
        qbit.store.forget(1, [h])
        box.items[-1]["category"] = "manga"
        shown[h] = [(-1e9, "lire, lire-4242, lire-lang-fr")]
    client.cfg.categories["manga"] = "manga"

    def passes(n=8, every=5):
        for _ in range(n):
            box.scan()
            box.now += every
    box.late, box.passes, box.shown = finished, passes, shown
    return box


def process_gone(box):
    """What a process keeps in memory is gone; the database stays."""
    qbit = box.main.svc.qbit
    for known in (qbit.seen, qbit.where, qbit.problems, qbit.apart, qbit.awaiting):
        known.clear()


@pytest.mark.parametrize("lag", [0, 1, 3, 30])
def test_a_client_that_lists_its_tags_late_does_not_keep_the_release_name(lagging, lag):
    box = lagging
    box.lag = lag
    box.late("Hana.Saga.T01.FRENCH-TEAM/Hana.Saga.T01.FRENCH-TEAM.cbz")
    box.sync("Hana.Saga.T01.FRENCH-TEAM/Hana.Saga.T01.FRENCH-TEAM.cbz")
    box.scan()
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz"}  # before the readers see it, without another download
    box.passes()
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz"} and told(box.main) == ["imported"]


@pytest.mark.parametrize("lag", [0, 1, 3, 30])
def test_a_client_that_lists_its_tags_late_and_a_pack(lagging, lag):
    box = lagging
    box.lag = lag
    names = [f"Hana.Saga.T01-T03/Hana.Saga.T0{n}.cbz" for n in (1, 2, 3)]
    box.late(*names)
    box.sync(*names)
    box.passes()
    assert set(tree(box.root)) == {f"{S}/{S} T0{n}.cbz" for n in (1, 2, 3)} and told(box.main) == ["imported"]


@pytest.mark.parametrize("lag", [0, 1, 3, 30])
def test_a_client_that_lists_its_tags_late_and_loose_pages(lagging, lag):
    box = lagging
    box.lag = lag
    names = [f"Hana Saga T01/{n:03}.jpg" for n in range(3)]
    box.late(*names)
    box.sync(*names)
    box.passes()
    assert [f for f in tree(box.root) if f.endswith(".cbz")] == [f"{S}/{S} T01.cbz"] and told(box.main) == ["imported"]


@pytest.mark.parametrize("lag", [0, 1, 3, 30])
def test_a_restart_before_the_rename_with_a_client_that_lists_its_tags_late(lagging, monkeypatch, lag):
    import importer
    box = lagging
    box.lag = lag
    box.late("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")

    class Stopped(BaseException):
        pass

    async def stop(*a, **k):
        raise Stopped
    with monkeypatch.context() as patch:
        patch.setattr(importer, "import_folder", stop)
        with pytest.raises(Stopped):
            box.scan()
    process_gone(box)
    box.now += 0.2
    box.passes()
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz"} and told(box.main) == ["imported"]


def test_a_volume_deleted_while_the_client_lists_its_tag_late_does_not_come_back(lagging):
    box = lagging
    box.lag = 30
    box.late("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    (box.root / S / f"{S} T01.cbz").unlink()
    process_gone(box)
    box.passes()
    assert tree(box.root) == {} and told(box.main) == ["imported"]


def test_what_lire_wrote_is_not_believed_for_ever(lagging):
    """The tag taken off by hand in the client counts, once a late list can no longer explain it."""
    box = lagging
    box.late("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    box.scan()
    box.shown[H].append((box.now, "lire, lire-4242, lire-lang-fr"))
    [t] = run(box.main.svc.qbit.torrents())
    assert "lire-placed" in t["tags"]
    box.now += 700
    [t] = run(box.main.svc.qbit.torrents())
    assert "lire-placed" not in t["tags"]


@pytest.mark.parametrize("restart", [False, True])
def test_a_rename_refused_for_a_passing_reason_is_tried_again(lagging, monkeypatch, restart):
    import importer
    import tidy
    box, real = lagging, tidy.rename_on_disk

    def fails(*a):
        raise OSError(errno.EIO, "Input/output error")
    box.late("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    monkeypatch.setattr(tidy, "rename_on_disk", fails)
    box.scan()
    assert set(tree(box.root)) == {f"{S}/R/Hana.Saga.T01.cbz"} and told(box.main) == ["imported"]
    if restart:
        process_gone(box)
    monkeypatch.setattr(tidy, "rename_on_disk", real)
    box.passes(2)
    assert set(tree(box.root)) == {f"{S}/{S} T01.cbz"} and told(box.main).count("imported") == 1
    assert importer.conf.get_raw(importer.UNTIDY) is None


def test_a_rename_that_never_works_is_given_up(lagging, monkeypatch):
    import importer
    import tidy
    box, tried = lagging, []

    def fails(*a):
        tried.append(a)
        raise OSError(errno.EIO, "Input/output error")
    box.late("R/Hana.Saga.T01.cbz")
    box.sync("R/Hana.Saga.T01.cbz")
    monkeypatch.setattr(tidy, "rename_on_disk", fails)
    box.passes(90, every=3600)
    assert len(tried) == importer.TIDY_TRIES + 1 and importer.conf.get_raw(importer.UNTIDY) is None
