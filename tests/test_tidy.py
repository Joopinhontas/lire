import asyncio

import pytest
from conftest import fresh_app
from fastapi.testclient import TestClient
from tidy import plan_folder  # noqa: E402

CSRF = {"X-Lire": "1"}
PACK = "One Piece T01-T03 [Pack]"


def moves(plan):
    return {m["from"]: m["to"] for m in plan["moves"]}


# ---------- The plan ----------

def test_a_multi_volume_pack_moves_up_under_clean_names():
    files = [f"{PACK}/One.Piece.T0{n}.FRENCH.CBZ-x.cbz" for n in (1, 2, 3)] + [f"{PACK}/info.nfo"]
    plan = plan_folder("One Piece", files)
    assert moves(plan) == {f"{PACK}/One.Piece.T0{n}.FRENCH.CBZ-x.cbz": f"One Piece T0{n}.cbz" for n in (1, 2, 3)}
    assert plan["dirs"] == []  # the .nfo stays, so does its folder


def test_a_single_volume_keeps_its_extension_and_its_emptied_folder_goes():
    plan = plan_folder("One Piece", ["One Piece - Tome 107 (2024)/One Piece - Tome 107 (2024).cbr"])
    assert moves(plan) == {"One Piece - Tome 107 (2024)/One Piece - Tome 107 (2024).cbr": "One Piece T107.cbr"}
    assert plan["dirs"] == ["One Piece - Tome 107 (2024)"]


def test_chapters_ranges_and_unknown_files_are_left_alone():
    files = ["Ch/One Piece - Chapitre 1050.cbz", "One Piece T01-T10.cbz", "Bonus/cover.jpg", "Other/Random.cbz"]
    plan = plan_folder("One Piece", files)
    assert plan["moves"] == []
    assert plan["unmapped"] == ["Ch/One Piece - Chapitre 1050.cbz", "One Piece T01-T10.cbz", "Other/Random.cbz"]


def test_two_releases_of_one_volume_are_both_kept():
    files = ["A/One Piece T01 (A).cbz", "B/One Piece T01 (B).cbz"]
    plan = plan_folder("One Piece", files)
    assert moves(plan) == {"A/One Piece T01 (A).cbz": "One Piece T01.cbz", "B/One Piece T01 (B).cbz": "One Piece T01+2.cbz"}
    assert [m["duplicate"] for m in plan["moves"]] == [False, True]
    assert plan["duplicates"] == {1: files}


def test_names_kavita_reads_right():
    # a series ending in a digit gets 'Tome': with 'T01' Kavita reads the 8 as a chapter
    assert moves(plan_folder("Kaiju No. 8", ["x/Kaiju No.8 T01 (x).cbz"])) == {"x/Kaiju No.8 T01 (x).cbz": "Kaiju No. 8 Tome 01.cbz"}
    # never read the number of the series name as a volume
    assert plan_folder("Kaiju No. 8", ["Kaiju No. 8 - Le Guide.cbz"])["moves"][0]["to"] == "Kaiju No. 8 SP01.cbz"
    # a collection prefix before the series and a volume title after the number are dropped
    plan = plan_folder("Punisher", ["P/100% Marvel - Punisher - 01 - Un monde sans pitié.cbr",
                                    "P/100% Marvel - Punisher - 09 - La Conjuration des Imbéciles.cbz"])
    assert moves(plan) == {"P/100% Marvel - Punisher - 01 - Un monde sans pitié.cbr": "Punisher T01.cbr",
                           "P/100% Marvel - Punisher - 09 - La Conjuration des Imbéciles.cbz": "Punisher T09.cbz"}
    # specials keep their number; a second one takes the next
    plan = plan_folder("One-Punch Man", ["One-Punch Man SP01.cbz", "x/One-Punch Man - Artbook.cbz", "x/One.Punch.Man.T26.cbz"])
    assert moves(plan) == {"x/One-Punch Man - Artbook.cbz": "One-Punch Man SP02.cbz", "x/One.Punch.Man.T26.cbz": "One-Punch Man T26.cbz"}
    # three digits once the series passes 99, for every volume
    plan = plan_folder("One Piece", ["One Piece T09.cbz", "x/One Piece Tome 100.cbz"])
    assert moves(plan) == {"One Piece T09.cbz": "One Piece T009.cbz", "x/One Piece Tome 100.cbz": "One Piece T100.cbz"}


def test_planning_after_the_plan_changes_nothing():
    files = ["A/One Piece T01 (A).cbz", "B/One Piece T01 (B).cbz", "C/One.Piece.T02.cbz", "D/OP Guide.cbz",
             "One Piece - Guide officiel.cbz"]
    plan = plan_folder("One Piece", files)
    after = [moves(plan).get(f, f) for f in files]
    again = plan_folder("One Piece", after)
    assert again["moves"] == [] and again["clean"] == len(files) - len(plan["unmapped"])


# ---------- Applying it, through a fake qBittorrent ----------

@pytest.fixture()
def lib(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path / "state", LIBRARY_MANGA_DIR=tmp_path / "manga",
                     LIBRARY_COMICS_DIR=tmp_path / "comics")
    import tidy  # noqa: PLC0415
    root = tmp_path / "manga" / "One Piece"
    for rel in (f"{PACK}/One.Piece.T01.cbz", f"{PACK}/One.Piece.T02.cbz", f"{PACK}/info.nfo",
                "Loose/One Piece Tome 3.cbz", "Old/One Piece T04.cbz", "One Piece T04.cbz"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(rel)
    qb = {"renamed": [], "files": {"h1": [f"{PACK}/One.Piece.T01.cbz", f"{PACK}/One.Piece.T02.cbz", f"{PACK}/info.nfo"]}}

    async def torrents(**params):
        return [{"hash": "h1", "save_path": "/data/manga/One Piece", "progress": 1, "state": "queuedUP",
                 "category": "manga"}]

    async def files(h):
        return [{"name": n} for n in qb["files"][h]]

    async def rename_file(h, old, new):  # what qBittorrent does: the file moves, the torrent follows it
        qb["renamed"].append((h, old, new))
        (root / old).rename(root / new)
        qb["files"][h] = [new if n == old else n for n in qb["files"][h]]

    async def none(*a, **k):
        return None

    monkeypatch.setattr(main.svc.qbit, "torrents", torrents)
    monkeypatch.setattr(main.svc.qbit, "files", files)
    monkeypatch.setattr(main.svc.qbit, "rename_file", rename_file)
    monkeypatch.setattr(main.svc.kavita, "library", none)
    monkeypatch.setattr(main.svc.kavita, "scan_folder", none)
    return main, tidy, root, qb


def test_apply_moves_torrent_files_through_qbittorrent_and_never_overwrites(lib, monkeypatch):
    main, tidy, root, qb = lib
    import monitor
    soon = []
    monkeypatch.setattr(monitor, "refresh_soon", lambda *a: soon.append(a))
    plans, held = asyncio.run(tidy.library_plan())
    report = asyncio.run(tidy.run(plans, held))
    assert soon == [("manga", "fr", "One Piece")]  # its volumes are read again once Kavita has rescanned
    assert sorted(qb["renamed"]) == [("h1", f"{PACK}/One.Piece.T01.cbz", "One Piece T01.cbz"),
                                     ("h1", f"{PACK}/One.Piece.T02.cbz", "One Piece T02.cbz")]
    names = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert names == [f"{PACK}/info.nfo", "One Piece T01.cbz", "One Piece T02.cbz", "One Piece T03.cbz",
                     "One Piece T04+2.cbz", "One Piece T04.cbz"]
    assert (root / "One Piece T04.cbz").read_text() == "One Piece T04.cbz"  # the file already there kept its name
    assert not (root / "Loose").exists() and not (root / "Old").exists() and (root / PACK).is_dir()
    assert report["moved"] == 4 and report["skipped"] == 0
    plans, _ = asyncio.run(tidy.library_plan())
    assert plans[0]["moves"] == []  # idempotent


def test_a_target_taken_meanwhile_is_skipped_and_paths_never_leave_the_torrent(lib):
    main, tidy, root, qb = lib
    plans, held = asyncio.run(tidy.library_plan())
    (root / "One Piece T03.cbz").write_text("arrived meanwhile")
    report = asyncio.run(tidy.run(plans, held))
    assert {"from": "Loose/One Piece Tome 3.cbz", "to": "One Piece T03.cbz", "reason": "exists"} in report["folders"][0]["skipped"]
    assert (root / "One Piece T03.cbz").read_text() == "arrived meanwhile"
    with pytest.raises(ValueError):
        asyncio.run(main.svc.Qbit().rename_file("h1", "a.cbz", "../a.cbz"))


def test_a_folder_still_downloading_is_left_for_later(lib):
    main, tidy, root, qb = lib

    async def torrents(**params):
        return [{"hash": "h1", "save_path": "/data/manga/One Piece", "progress": 0.5, "state": "downloading",
                 "category": "manga"}]

    main.svc.qbit.torrents = torrents
    plans, held = asyncio.run(tidy.library_plan())
    assert plans[0]["busy"]
    asyncio.run(tidy.run(plans, held))
    assert qb["renamed"] == [] and (root / "Loose" / "One Piece Tome 3.cbz").exists()


# ---------- Reading progress survives a merge of series ----------

def test_progress_is_saved_then_put_back_on_the_merged_series(lib, monkeypatch):
    main, tidy, root, qb = lib
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at, kavita_key) VALUES ('ami','x','member',0,'k-ami')")
    kav = {"series": [{"id": 1, "name": "One Piece", "folderPath": "/manga/One Piece", "libraryId": 5},
                      {"id": 2, "name": "One.Piece.T02", "folderPath": "/manga/One Piece", "libraryId": 5}],
           "volumes": {(1, "k-ami"): [{"id": 10, "minNumber": 1, "chapters": [{"id": 100, "minNumber": -100000, "pagesRead": 40}]}],
                       (2, "k-ami"): [{"id": 20, "minNumber": 2, "chapters": [{"id": 200, "minNumber": -100000, "pagesRead": 12}]}]},
           "saved": []}

    async def library(name=None):
        return 5

    async def recent_series(limit=24, library_id=None, api_key=None):
        return kav["series"]

    async def volumes(sid, key=None):
        return kav["volumes"].get((sid, key), [])

    async def save_progress(key, sid, lib_id, vid, cid, page):
        kav["saved"].append((key, sid, lib_id, vid, cid, page))

    monkeypatch.setattr(main.svc.kavita, "library", library)
    monkeypatch.setattr(main.svc.kavita, "recent_series", recent_series)
    monkeypatch.setattr(main.svc.kavita, "volumes", volumes)
    monkeypatch.setattr(main.svc.kavita, "save_progress", save_progress)
    plans, held = asyncio.run(tidy.library_plan())
    asyncio.run(tidy.run(plans, held))
    asyncio.run(tidy.restore_pass())  # Kavita has not rescanned yet: volume 2 is still in the old series
    assert kav["saved"] == []
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM tidy_restore").fetchone()[0] == 1
    # Kavita rescanned: one series, volume 2 is a new chapter without progress
    kav["series"] = kav["series"][:1]
    kav["volumes"][(1, "k-ami")].append({"id": 11, "minNumber": 2, "chapters": [{"id": 101, "minNumber": -100000}]})
    asyncio.run(tidy.restore_pass())
    assert kav["saved"] == [("k-ami", 1, 5, 11, 101, 12)]
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM tidy_restore").fetchone()[0] == 0


def test_progress_on_a_special_follows_its_file_through_the_rename(lib, monkeypatch):
    main, tidy, root, qb = lib
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at, kavita_key) VALUES ('ami','x','member',0,'k-ami')")
    special = {"id": 30, "minNumber": 100000, "chapters": [
        {"id": 300, "minNumber": 100000, "pagesRead": 9, "files": [{"filePath": "/manga/One Piece/Old/Guide.Book.cbz"}]},
        {"id": 301, "minNumber": 100000, "pagesRead": 0, "files": [{"filePath": "/manga/One Piece/Old/Other.cbz"}]}]}
    kav = {"volumes": [special], "saved": []}

    async def library(name=None):
        return 5

    async def recent_series(limit=24, library_id=None, api_key=None):
        return [{"id": 1, "name": "One Piece", "folderPath": "/manga/One Piece", "libraryId": 5}]

    async def volumes(sid, key=None):
        return kav["volumes"] if key == "k-ami" else []

    async def save_progress(key, sid, lib_id, vid, cid, page):
        kav["saved"].append((vid, cid, page))

    for name, fn in (("library", library), ("recent_series", recent_series), ("volumes", volumes),
                     ("save_progress", save_progress)):
        monkeypatch.setattr(main.svc.kavita, name, fn)
    sh = main.shelf("manga", "fr")
    moves = [{"from": "Old/Guide.Book.cbz", "to": "One Piece HS01.cbz"}]
    assert asyncio.run(tidy.snapshot(sh, "One Piece", moves)) == 1
    # Kavita rescanned: the specials are new chapters, in another order, under their new file names
    kav["volumes"] = [{"id": 31, "minNumber": 100000, "chapters": [
        {"id": 310, "minNumber": 100000, "files": [{"filePath": "/manga/One Piece/Other.cbz"}]},
        {"id": 311, "minNumber": 100000, "files": [{"filePath": "/manga/One Piece/One Piece HS01.cbz"}]}]}]
    asyncio.run(tidy.restore_pass())
    assert kav["saved"] == [(31, 311, 9)]
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM tidy_restore").fetchone()[0] == 0
    # a book Kavita filed as a loose chapter ('Punisher - 01 - Title') reads as volume 1 once renamed
    kav["volumes"], kav["saved"] = [{"id": 40, "minNumber": -100000, "chapters": [
        {"id": 400, "minNumber": -100000, "pagesRead": 93, "files": [{"filePath": "/manga/One Piece/Old/OP - 01 - Title.cbr"}]}]}], []
    assert asyncio.run(tidy.snapshot(sh, "One Piece", [{"from": "Old/OP - 01 - Title.cbr", "to": "One Piece T01.cbr"}])) == 1
    kav["volumes"] = [{"id": 41, "minNumber": 1, "chapters": [
        {"id": 410, "minNumber": 0, "files": [{"filePath": "/manga/One Piece/One Piece T01.cbr"}]}]}]
    asyncio.run(tidy.restore_pass())
    assert kav["saved"] == [(41, 410, 93)]


def test_setting_a_file_aside_never_deletes_or_overwrites(lib):
    main, tidy, root, qb = lib
    loose, held = root / "One Piece T04.cbz", root / PACK / "One.Piece.T01.cbz"
    assert asyncio.run(tidy.set_aside(loose)) and (root / "One Piece T04.cbz.replaced").read_text() == "One Piece T04.cbz"
    assert asyncio.run(tidy.set_aside(held))  # a file a torrent holds moves through qBittorrent: it keeps seeding
    assert qb["renamed"] == [("h1", f"{PACK}/One.Piece.T01.cbz", f"{PACK}/One.Piece.T01.cbz.replaced")]
    loose.write_text("again")
    assert asyncio.run(tidy.set_aside(loose)).name == "One Piece T04.cbz.2.replaced"  # beside the older one, never over it
    assert (root / "One Piece T04.cbz.2.replaced").read_text() == "again" and not loose.exists()
    assert (root / "One Piece T04.cbz.replaced").read_text() == "One Piece T04.cbz"


# ---------- Admin API and the import hook ----------

def as_user(main, username):
    with main.db() as con:
        uid, version = con.execute("SELECT id, session_version FROM users WHERE username = ?", (username,)).fetchone()
    client = TestClient(main.app)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(uid, version))
    return client


def test_dry_run_moves_nothing_and_is_admin_only(lib):
    main, tidy, root, qb = lib
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami','x','member',0)")
    assert as_user(main, "ami").get("/api/admin/tidy").status_code == 403
    admin = as_user(main, "admin")
    data = admin.get("/api/admin/tidy").json()
    assert data["auto"] is False and data["totals"]["moves"] == 4 and data["totals"]["duplicates"] == 1
    plan = data["plans"][0]
    assert plan["folder"] == "One Piece" and {m["to"] for m in plan["moves"] if m["torrent"]} == {"One Piece T01.cbz", "One Piece T02.cbz"}
    assert qb["renamed"] == [] and (root / "Loose" / "One Piece Tome 3.cbz").exists()
    assert admin.put("/api/admin/settings", json={"values": {"media.rename": True}}, headers=CSRF).status_code == 200
    assert admin.get("/api/admin/tidy").json()["auto"] is True  # one switch: Settings > Media management


def test_import_tidies_before_kavita_scans_when_automatic(lib, monkeypatch):
    main, tidy, root, qb = lib
    calls = []

    async def torrents(**params):
        return [{"hash": "h1", "name": PACK, "save_path": "/data/manga/One Piece", "progress": 1, "state": "queuedUP",
                 "category": "manga", "tags": "lire,lire-21,lire-lang-fr"}]

    async def scan_folder(folder):
        calls.append(("scan", folder, sorted(p.name for p in root.iterdir() if p.is_file())))

    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(main.svc.qbit, "torrents", torrents)
    monkeypatch.setattr(main.svc.qbit, "add_tags", nothing)
    monkeypatch.setattr(main.svc.kavita, "scan_folder", scan_folder)
    monkeypatch.setattr(main.svc.kavita, "scan_library", nothing)
    import importer
    import settings
    monkeypatch.setattr(importer, "ensure_covers", nothing)
    settings.put({"media.rename": True})
    importer.scan["tick"] = 1
    asyncio.run(importer.scanner_pass())
    assert calls[-1] == ("scan", "/manga/One Piece", ["One Piece T01.cbz", "One Piece T02.cbz", "One Piece T03.cbz",
                                                      "One Piece T04+2.cbz", "One Piece T04.cbz"])
