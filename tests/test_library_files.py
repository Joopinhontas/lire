"""What the import and the tidy do to real files on a real disk. Whatever happens (a full disk, a folder that cannot be
written, a client that refuses, a stop in the middle), the contents that were there before are all there afterwards."""
import asyncio
import errno
import json
import os
import shutil
import threading
import zipfile
from collections import namedtuple
from pathlib import Path

import httpx
import pytest
from conftest import fresh_app

S = "Hana Saga"
CSRF = {"X-Lire": "1"}


def run(coro):
    return asyncio.run(coro)


def tree(root):
    """{path: text} of every file; a CBZ made by Lire is the text of its pages."""
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            if zipfile.is_zipfile(p):
                with zipfile.ZipFile(p) as z:
                    out[p.relative_to(root).as_posix()] = "+".join(z.read(n).decode() for n in z.namelist())
            else:
                out[p.relative_to(root).as_posix()] = p.read_text()
    return out


def contents(root):
    return sorted(tree(root).values())


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path / "state", LIBRARY_MANGA_DIR=tmp_path / "manga",
                     LIBRARY_COMICS_DIR=tmp_path / "comics")
    import importer
    import settings
    import tidy
    root = tmp_path / "manga"
    root.mkdir()
    qb = {"t": {}, "renamed": []}  # t: hash -> {folder, files, tags}

    async def torrents(**p):
        return [{"hash": h, "name": t["files"][0].split("/")[0], "save_path": f"/data/manga/{t['folder']}",
                 "content_path": f"/data/manga/{t['folder']}/{t['files'][0].split('/')[0]}", "progress": 1,
                 "state": "uploading", "category": "manga", "tags": t["tags"], "completion_on": 1}
                for h, t in qb["t"].items()]

    async def files(h):
        t = qb["t"][h]  # the sizes are the client's own: what happens to the files here does not change them
        return [{"index": i, "name": n, "size": t.get("sizes", {}).get(n, 0)} for i, n in enumerate(t["files"])]

    async def rename_file(h, old, new):
        t = qb["t"][h]
        base = root / t["folder"]
        (base / new).parent.mkdir(parents=True, exist_ok=True)
        (base / old).rename(base / new)
        qb["renamed"].append((h, old, new))
        t["files"] = [new if n == old else n for n in t["files"]]

    async def add_tags(hashes, tag):
        for h in hashes:
            qb["t"][h]["tags"] += "," + tag

    async def none(*a, **k):
        return None
    for name, fake in (("torrents", torrents), ("files", files), ("rename_file", rename_file), ("add_tags", add_tags)):
        monkeypatch.setattr(main.svc.qbit, name, fake)
    for name in ("library", "scan_folder", "scan_library"):
        monkeypatch.setattr(main.svc.kavita, name, none)
    monkeypatch.setattr(importer, "ensure_covers", none)
    importer.scan["tick"] = 1
    settings.put({"media.rename": True})

    def put(*names):
        for name in names:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(f"was {name}")

    def land(*names, h="h1", folder=S):
        qb["t"][h] = {"folder": folder, "files": list(names), "tags": "lire,lire-4242,lire-lang-fr"}
        put(*[f"{folder}/{n}" for n in names])
        qb["t"][h]["sizes"] = {n: (root / folder / n).stat().st_size for n in names}
    return main, importer, tidy, root, qb, put, land


def tidy_all(tidy):
    async def job():
        plans, held = await tidy.library_plan()
        return await tidy.run(plans, held)
    return run(job())


def told(main):
    with main.db() as con:
        return [r[0] for r in con.execute("SELECT event FROM history WHERE event != 'renamed' ORDER BY id")]


# ---------- Tidy ----------

def test_tidy_keeps_every_content_and_is_done_once(lib):
    _, _, tidy, root, _, put, land = lib
    land("Pack.x/Hana.Saga.T01.cbz", "Pack.x/Hana Saga - Artbook 1.cbz", "Pack.x/info.nfo")
    put(f"{S}/{S} T01.cbz", f"{S}/{S} Tome 3.cbz", f"{S}/x/Hana.Saga.T03.cbr", f"{S}/Hana Saga Z T04.cbz",
        f"{S}/Chapitre 012/012.cbz", f"{S}/._Hana.Saga.T05.cbz", ".stversions/Hana.Saga.T06.cbz", "#recycle/Kumo.T01.cbz")
    before = contents(root)
    tidy_all(tidy)
    names = set(tree(root))
    assert contents(root) == before
    assert {f"{S}/{S} T01.cbz", f"{S}/{S} T01+2.cbz", f"{S}/{S} T03.cbz", f"{S}/{S} T03.cbr"} <= names
    assert {f"{S}/Pack.x/Hana Saga - Artbook 1.cbz", f"{S}/Hana Saga Z T04.cbz", f"{S}/Chapitre 012/012.cbz",
            f"{S}/._Hana.Saga.T05.cbz", ".stversions/Hana.Saga.T06.cbz", "#recycle/Kumo.T01.cbz"} <= names
    assert tidy_all(tidy)["moved"] == 0


def test_a_folder_that_cannot_be_written_holds_back_only_itself(lib):
    _, _, tidy, root, _, put, _ = lib
    put("Aka/x/Aka.T01.cbz", "Hana/Hana.T01.cbz", "Zora/Zora.T01.cbz")
    before = contents(root)
    os.chmod(root / "Aka", 0o555)
    try:
        report = tidy_all(tidy)
    finally:
        os.chmod(root / "Aka", 0o755)
    assert set(tree(root)) == {"Aka/x/Aka.T01.cbz", "Hana/Hana T01.cbz", "Zora/Zora T01.cbz"}
    assert contents(root) == before
    assert report["moved"] == 2 and report["folders"][0]["skipped"][0]["reason"] == "error"


def test_relative_links_still_lead_to_their_file(lib, tmp_path):
    _, _, tidy, root, _, put, _ = lib
    (tmp_path / "kept").mkdir()
    (tmp_path / "kept" / "one.cbz").write_text("one")
    put(f"{S}/x/keep.txt")
    (root / S / "x" / "Hana.Saga.T01.cbz").symlink_to("../../../kept/one.cbz")
    (root / S / "x" / "Hana.Saga.T02.cbz").symlink_to(tmp_path / "kept" / "one.cbz")
    (root / S / "x" / "Hana.Saga.T03.cbz").symlink_to("../../../kept/gone.cbz")  # dead already: left as it is
    tidy_all(tidy)
    assert (root / S / f"{S} T01.cbz").read_text() == (root / S / f"{S} T02.cbz").read_text() == "one"
    assert os.readlink(root / S / f"{S} T01.cbz") == "../../kept/one.cbz"
    assert os.readlink(root / S / "x" / "Hana.Saga.T03.cbz") == "../../../kept/gone.cbz"


def test_a_relative_link_a_client_holds_stays_in_its_folder(lib, tmp_path):
    _, _, tidy, root, qb, _, land = lib
    land("Rel/Hana.Saga.T01.cbz")
    link = root / S / "Rel" / "Hana.Saga.T01.cbz"
    link.rename(tmp_path / "one.cbz")
    link.symlink_to("../../../one.cbz")
    tidy_all(tidy)
    assert link.read_text() and not qb["renamed"]


def test_a_file_two_downloads_hold_keeps_its_name(lib):
    _, _, tidy, root, qb, _, land = lib
    land("Rel/Hana.Saga.T01.cbz", "Rel/Hana.Saga.T02.cbz")
    land("Rel/Hana.Saga.T01.cbz", h="h2")
    tidy_all(tidy)
    assert set(tree(root / S)) == {"Rel/Hana.Saga.T01.cbz", f"{S} T02.cbz"}
    for t in qb["t"].values():  # each download still finds all its files
        assert all((root / S / n).is_file() for n in t["files"])


@pytest.mark.parametrize("trouble", ["full", "short", "taken"])
def test_a_copy_to_another_disk_that_fails_changes_nothing(lib, monkeypatch, trouble):
    _, _, tidy, root, _, put, _ = lib
    put(f"{S}/x/Hana.Saga.T01.cbz")
    whole, real_rename, real_copy = tree(root), Path.rename, shutil.copy2
    dst = root / S / f"{S} T01.cbz"

    def rename(self, target):
        if self.name.endswith(".part"):
            return real_rename(self, target)
        raise OSError(errno.EXDEV, "other disk")

    def copy(src, to):
        real_copy(src, to)
        if trouble == "full":
            raise OSError(errno.ENOSPC, "No space left on device")
        if trouble == "short":
            to.write_text("wa")
        if trouble == "taken":
            dst.write_text("came meanwhile")
    monkeypatch.setattr(Path, "rename", rename)
    monkeypatch.setattr(shutil, "copy2", copy)
    tidy_all(tidy)
    after = tree(root)
    if trouble == "taken":
        assert after.pop(f"{S}/{S} T01.cbz") == "came meanwhile"
    assert after == whole
    if trouble != "taken":  # the trouble is over: the same tidy does it
        monkeypatch.setattr(shutil, "copy2", real_copy)
        tidy_all(tidy)
        assert list(tree(root)) == [f"{S}/{S} T01.cbz"] and contents(root) == sorted(whole.values())


# ---------- The app never waits for the disk, and one run at a time ----------

def ask(main, job):
    async def go():
        with main.db() as con:
            who = con.execute("SELECT id, session_version FROM users WHERE username = 'admin'").fetchone()
        transport = httpx.ASGITransport(main.app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://t", headers=CSRF,
                                     cookies={main.COOKIE_PLAIN: main.make_session(*who)}) as c:
            return await job(c)
    return run(go())


def test_tidy_pressed_twice_runs_once(lib, monkeypatch):
    main, _, tidy, root, _, put, _ = lib
    put(*[f"{S}/x/Hana.Saga.T{n:02d}.cbz" for n in range(1, 6)])
    before, listed = contents(root), main.svc.qbit.torrents

    async def slow(**p):  # the client takes its time: both presses are there meanwhile
        await asyncio.sleep(0.05)
        return await listed(**p)
    monkeypatch.setattr(main.svc.qbit, "torrents", slow)

    async def job(c):
        answers = await asyncio.gather(*[c.post("/api/admin/tidy", json={}) for _ in range(2)])
        for _ in range(500):
            if not tidy.state["running"]:
                break
            await asyncio.sleep(0.02)
        return answers
    answers = ask(main, job)
    assert sorted(r.status_code for r in answers) == [200, 409]
    assert next(r for r in answers if r.status_code == 409).json()["detail"]
    assert contents(root) == before and tidy.state["last"]["moved"] == 5 and tidy.state["last"]["skipped"] == 0


def test_a_tidy_that_cannot_be_planned_says_so_and_can_be_tried_again(lib, monkeypatch):
    main, _, tidy, *_ = lib

    async def down(**k):
        raise RuntimeError("no list")
    monkeypatch.setattr(main.svc.qbit, "torrents", down)
    assert ask(main, lambda c: c.post("/api/admin/tidy", json={})).status_code >= 400
    assert tidy.state["running"] is False


@pytest.mark.parametrize("page", ["/api/admin/tidy", "/api/admin/manual-import"])
def test_a_slow_disk_does_not_freeze_the_app(lib, monkeypatch, page):
    main, _, tidy, _, _, put, _ = lib
    import manual_import
    put(f"{S}/Pages.cbz")
    seen, real = [], tidy.files_under

    def look(folder, *sure):
        seen.append(threading.current_thread() is threading.main_thread())
        return real(folder, *sure)
    monkeypatch.setattr(tidy, "files_under", look)
    monkeypatch.setattr(manual_import, "files_under", look)
    assert ask(main, lambda c: c.get(page)).status_code == 200
    assert seen and not any(seen)


# ---------- Import ----------

def test_pages_with_a_date_before_1980_are_packed(lib):
    _, importer, _, root, qb, _, land = lib
    land("Hana Saga T01/001.jpg", "Hana Saga T01/002.jpg")
    for p in root.rglob("*.jpg"):
        os.utime(p, (0, 0))
    run(importer.scanner_pass())
    assert f"{S}/{S} T01.cbz" in tree(root) and "lire-scanned" in qb["t"]["h1"]["tags"]


def test_a_full_disk_is_tried_again_and_told_only_once_done(lib, monkeypatch):
    main, importer, _, root, qb, _, land = lib
    land(*[f"R/Hana Saga T0{v}/00{p}.jpg" for v in (1, 2) for p in (1, 2)])
    whole, real, calls = tree(root), zipfile.ZipFile.write, []

    def write(self, *a, **k):
        calls.append(a)
        if len(calls) >= 4:  # the first volume went well
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(self, *a, **k)
    monkeypatch.setattr(zipfile.ZipFile, "write", write)
    run(importer.scanner_pass())
    after = tree(root)
    assert not [n for n in after if n.endswith(".part")] and {k: after[k] for k in whole} == whole
    assert "lire-scanned" not in qb["t"]["h1"]["tags"] and told(main) == []
    monkeypatch.setattr(zipfile.ZipFile, "write", real)
    run(importer.scanner_pass())
    after = tree(root)
    assert {f"{S}/{S} T01.cbz", f"{S}/{S} T02.cbz"} <= set(after) and {k: after[k] for k in whole} == whole
    assert "lire-scanned" in qb["t"]["h1"]["tags"] and told(main) == ["imported"]


def test_no_room_for_a_volume_is_seen_before_it_is_written(lib, monkeypatch):
    _, importer, _, root, qb, _, land = lib
    land("Hana Saga T01/001.jpg")
    whole = tree(root)
    monkeypatch.setattr(shutil, "disk_usage", lambda p: namedtuple("usage", "total used free")(10, 9, 1))
    run(importer.scanner_pass())
    assert tree(root) == whole and "lire-scanned" not in qb["t"]["h1"]["tags"]


def test_one_import_that_fails_does_not_hold_back_the_others(lib, monkeypatch):
    main, importer, _, _, qb, _, land = lib
    land("R/Aka.T01.cbz", folder="Aka")
    land("R/Kumo.T01.cbz", h="h2", folder="Kumo")

    async def scan_folder(path):
        if path.endswith("/Aka"):
            raise httpx.ConnectError("down")
    monkeypatch.setattr(main.svc.kavita, "scan_folder", scan_folder)
    with pytest.raises(httpx.ConnectError):  # the supervisor still hears about it
        run(importer.scanner_pass())
    assert "lire-scanned" not in qb["t"]["h1"]["tags"] and "lire-scanned" in qb["t"]["h2"]["tags"]


def test_an_import_caught_by_a_tidy_run_is_finished_in_the_next_pass(lib, monkeypatch):
    main, importer, tidy, root, qb, _, land = lib
    land("Rel/Hana.Saga.T01.cbz")
    real = tidy.tidy_folder

    async def pressed(*a, **k):  # the button is pressed while this folder is imported
        out = await real(*a, **k)
        tidy.state["running"] = True
        return out
    monkeypatch.setattr(tidy, "tidy_folder", pressed)
    run(importer.scanner_pass())
    assert "lire-scanned" not in qb["t"]["h1"]["tags"] and told(main) == []
    monkeypatch.setattr(tidy, "tidy_folder", real)
    tidy.state["running"] = False
    run(importer.scanner_pass())
    assert "lire-scanned" in qb["t"]["h1"]["tags"] and told(main) == ["imported"]
    assert set(tree(root / S)) == {f"{S} T01.cbz"}


# ---------- Upgrades ----------

def upgrade(main, *numbers, old, holds=(1,)):
    with main.db() as con:
        sid = con.execute("INSERT INTO series_monitor (kind, ref, lang, title, query, names, folder, added_at) VALUES "
                          "('manga', '4242', 'fr', ?, 'q', ?, ?, 0)", (S, json.dumps([S]), S)).lastrowid
        for n in holds:
            con.execute("INSERT INTO series_volumes (series_id, number, monitored, has_file, file) VALUES (?,?,1,1,?)",
                        (sid, n, f"/manga/{S}/{old}"))
        for n in numbers:
            con.execute("INSERT INTO upgrades (series_id, number, old_file, old_fmt, info_hash, release, created_at) "
                        "VALUES (?,?,?,'cbr','h1','R',0)", (sid, n, f"/manga/{S}/{old}"))


def test_a_file_of_three_volumes_stays_until_each_has_its_better_file(lib):
    main, importer, _, root, _, put, land = lib
    put(f"{S}/{S} T01-T03.cbr")
    land("Rel/Hana.Saga.T01.cbz")
    upgrade(main, 1, old=f"{S} T01-T03.cbr", holds=(1, 2, 3))
    before = contents(root)
    run(importer.scanner_pass())
    assert set(tree(root / S)) == {f"{S} T01-T03.cbr", f"{S} T01.cbz"} and contents(root) == before


def test_a_file_of_three_volumes_goes_aside_once_all_are_there(lib):
    main, importer, _, root, _, put, land = lib
    put(f"{S}/{S} T01-T03.cbr")
    land(*[f"Rel/Hana.Saga.T0{n}.cbz" for n in (1, 2, 3)])
    upgrade(main, 1, 2, 3, old=f"{S} T01-T03.cbr", holds=(1, 2, 3))
    before = contents(root)
    run(importer.scanner_pass())
    assert set(tree(root / S)) == {f"{S} T01-T03.cbr.replaced", *[f"{S} T0{n}.cbz" for n in (1, 2, 3)]}
    with main.db() as con:
        assert [r[0] for r in con.execute("SELECT status FROM upgrades")] == ["done"] * 3
    assert contents(root) == before


def test_an_upgrade_is_told_only_when_the_better_file_is_there(lib):
    main, importer, _, root, _, put, land = lib
    put(f"{S}/{S} T01.cbr")
    land("Rel/Hana Saga - Artbook 1.cbz")  # the client brought something else
    upgrade(main, 1, old=f"{S} T01.cbr")
    run(importer.scanner_pass())
    assert f"{S} T01.cbr" in tree(root / S) and told(main) == ["imported"]


def test_an_old_file_the_tidy_renamed_is_found_again(lib):
    main, importer, _, root, _, put, land = lib
    put(f"{S}/Hana.Saga.T01.cbr")
    land("Rel/Hana.Saga.T01.FRENCH.cbz")
    upgrade(main, 1, old="Hana.Saga.T01.cbr")
    before = contents(root)
    run(importer.scanner_pass())
    assert set(tree(root / S)) == {f"{S} T01.cbz", f"{S} T01.cbr.replaced"} and contents(root) == before
    assert told(main) == ["imported", "upgraded"]


def test_a_finished_download_whose_files_were_moved_away_is_not_told_arrived(lib):
    main, importer, _, root, qb, _, land = lib
    land("R/Hana Saga T01.cbz")
    away = root.parent / "elsewhere.cbz"
    (root / S / "R/Hana Saga T01.cbz").rename(away)
    (root / S / "R").rmdir()
    run(importer.scanner_pass())
    assert "lire-scanned" not in qb["t"]["h1"]["tags"] and told(main) == []
    assert [p["code"] for p in main.svc.qbit.problems.values()] == ["unseen_folder"]
    (root / S / "R").mkdir()
    away.rename(root / S / "R/Hana Saga T01.cbz")
    run(importer.scanner_pass())
    assert "lire-scanned" in qb["t"]["h1"]["tags"] and told(main) == ["imported"] and not main.svc.qbit.problems


def filed(root, name, to):
    """What the client's machine holds, filed by a script: the book in its series folder, no release folder here."""
    (root / S / name).rename(root / S / to)
    shutil.rmtree((root / S / name).parent)


@pytest.mark.parametrize("name", [
    "T01.cbz",  # copied under its own name
    f"{S} T01.cbz",  # already renamed by a pass that a reader being down cut short, or by the script itself
])
def test_a_book_a_script_filed_into_its_series_folder_is_told_arrived(lib, name):
    main, importer, _, root, qb, _, land = lib
    land("R/T01.cbz", "R/team.nfo")
    filed(root, "R/T01.cbz", name)
    run(importer.scanner_pass())
    assert "lire-scanned" in qb["t"]["h1"]["tags"] and told(main) == ["imported"] and not main.svc.qbit.problems


def test_a_book_filed_later_is_told_once_it_is_whole(lib):
    main, importer, _, root, qb, _, land = lib
    land("R/T01.cbz")
    whole = (root / S / "R/T01.cbz").read_text()
    shutil.rmtree(root / S / "R")
    copy = root / S / "T01.cbz"
    for text in (None, whole[:-3]):  # not there yet, then half copied
        if text:
            copy.write_text(text)
        run(importer.scanner_pass())
        assert told(main) == [] and [p["code"] for p in main.svc.qbit.problems.values()] == ["unseen_folder"]
    copy.write_text(whole)
    run(importer.scanner_pass())
    assert told(main) == ["imported"] and not main.svc.qbit.problems


@pytest.mark.parametrize("name, text", [
    ("T01.cbz", "the edition this download replaces"),  # same name, another file
    ("team.nfo", None),  # every release of a team carries the same one
    (".T01.cbz", None),  # a copy still under way
])
def test_what_is_not_the_book_does_not_make_it_arrived(lib, name, text):
    main, importer, _, root, _, _, land = lib
    land("R/T01.cbz", "R/team.nfo")
    source = root / S / "R" / name.removeprefix(".")
    text = text or source.read_text()
    shutil.rmtree(root / S / "R")
    (root / S / name).write_text(text)
    run(importer.scanner_pass())
    assert told(main) == [] and [p["code"] for p in main.svc.qbit.problems.values()] == ["unseen_folder"]


def test_files_lifted_out_of_their_release_folder_are_still_there(lib):
    main, importer, _, root, qb, put, _ = lib
    put(f"{S}/{S} T01.cbz")
    qb["t"]["h1"] = {"folder": S, "files": [f"{S} T01.cbz"], "tags": "lire,lire-4242,lire-lang-fr"}
    listed = main.svc.qbit.torrents

    async def torrents(**p):  # some clients still give the folder the release came in
        return [{**t, "content_path": f"/data/manga/{S}/R"} for t in await listed()]
    main.svc.qbit.torrents = torrents
    run(importer.scanner_pass())
    assert told(main) == ["imported"]


def test_a_link_leading_out_does_not_close_the_manual_import(lib, tmp_path):
    main, _, _, root, _, put, _ = lib
    put(f"{S}/Other Thing 5 extra.cbz", f"{S}/{S} - Artbook 2.cbz")
    (tmp_path / "out").mkdir()
    (tmp_path / "out/Hana Saga - Artbook 3.cbz").write_text("outside")
    (root / "Away").symlink_to(tmp_path / "out")
    r = ask(main, lambda c: c.get("/api/admin/manual-import"))
    paths = [i["path"] for i in r.json()["items"]]
    assert r.status_code == 200 and f"{S}/{S} - Artbook 2.cbz" in paths and not [p for p in paths if p.startswith("Away")]
