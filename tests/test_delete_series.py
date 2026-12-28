"""Deleting a series from the disk: only its own files go. Its folder must be known as its own, in the reader's whole
listing and on the disk, and every check comes before anything is removed, the torrents included."""
import httpx
import pytest
from conftest import fresh_app
from fastapi.testclient import TestClient


def kavita(sid, name, folder=None):
    return {"id": sid, "name": name, "libraryId": 1, "folderPath": f"/manga/{folder or name}"}


@pytest.fixture()
def shelf(tmp_path, monkeypatch):
    root = tmp_path / "manga"
    root.mkdir()
    main = fresh_app(monkeypatch, tmp_path / "state", LIBRARY_MANGA_DIR=root)
    state = {"series": [], "torrents": [], "deleted": [], "files": {}, "down": False}

    async def library(name):
        return 1

    async def recent(limit=24, library_id=None, api_key=None):
        if state["down"]:
            raise httpx.ReadTimeout("slow")
        return state["series"][:limit]

    async def series(sid, api_key=None):
        return state.get("target") or next(s for s in state["series"] if str(s["id"]) == str(sid))

    async def volumes(sid, api_key=None):
        return [{"chapters": [{"files": [{"filePath": f"/manga/{f}"} for f in state["files"].get(int(sid), [])]}]}]

    async def torrents(**params):
        return state["torrents"]

    async def delete(hashes, *args, **kwargs):
        state["deleted"] += hashes

    async def scan(name):
        return None

    rd = main.readers.index()
    for name, fake in (("library", library), ("recent_series", recent), ("series", series), ("volumes", volumes),
                       ("scan_library", scan)):
        monkeypatch.setattr(rd, name, fake)
    monkeypatch.setattr(main.svc.qbit, "torrents", torrents)
    monkeypatch.setattr(main.svc.qbit, "delete", delete)
    client = TestClient(main.app, headers={"X-Lire": "1", "X-Lire-Lang": "en"}, raise_server_exceptions=False)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(1, 1))

    def put(*files):
        for f in files:
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            (root / f).write_text(f"text of {f}")
        state["torrents"] = [{"hash": "h1", "name": "x", "category": "manga", "size": 10, "progress": 1,
                              "save_path": f"{main.KINDS['manga']['save']}/Hana Saga"}]
    return client, state, root, put


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_text() for p in sorted(root.rglob("*")) if p.is_file()}


def refused(client, state, root, code=409, sid=1):
    """The answer of a deletion that must change nothing: no file, no torrent."""
    before = tree(root)
    r = client.delete(f"/api/admin/library/{sid}?kind=manga")
    assert r.status_code == code, r.text
    assert tree(root) == before and state["deleted"] == []
    return r.json()["detail"]


def test_a_series_alone_in_its_folder_goes_with_its_torrents(shelf):
    client, state, root, put = shelf
    put("Hana Saga/Hana Saga T01.cbz", "Hana Saga/Hana.Saga.T02.FRENCH/x T02.cbz", "Hana Saga/T03.cbz",
        "Hana Saga/Hana Saga - Artbook.cbz", "Hana Saga/cover.jpg", "Hana Saga Z/Hana Saga Z T01.cbz", "Kumo/Kumo T01.cbz")
    state["series"] = [kavita(1, "Hana Saga"), kavita(2, "Hana Saga Z"), kavita(3, "Kumo")]
    state["files"][1] = ["Hana Saga/Hana.Saga.T02.FRENCH/x T02.cbz"]  # a name that says nothing: the reader knows it
    r = client.delete("/api/admin/library/1?kind=manga")
    assert r.status_code == 200, r.text
    assert state["deleted"] == ["h1"] and not (root / "Hana Saga").exists()
    assert set(tree(root)) == {"Hana Saga Z/Hana Saga Z T01.cbz", "Kumo/Kumo T01.cbz"}


@pytest.mark.parametrize("place", [3, 600, 2500])
def test_the_neighbour_is_seen_wherever_it_is_in_a_big_library(shelf, place):
    client, state, root, put = shelf
    put("Hana Saga/Hana Saga T01.cbz", "Hana Saga/Kumo no Hana T01.cbz")
    state["series"] = [kavita(1, "Hana Saga"), *[kavita(n, f"Other {n}") for n in range(2, 2600)]]
    state["series"].insert(place, kavita(9999, "Kumo no Hana", "Hana Saga"))
    assert "Kumo no Hana" in refused(client, state, root)


def test_a_listing_that_fails_or_misses_the_series_refuses(shelf):
    client, state, root, put = shelf
    put("Hana Saga/Hana Saga T01.cbz")
    state["target"], state["series"] = kavita(1, "Hana Saga"), []  # not the whole listing: nothing is sure
    refused(client, state, root, 400)
    state["down"] = True
    before = tree(root)
    assert client.delete("/api/admin/library/1?kind=manga").status_code in (502, 503)
    assert tree(root) == before and state["deleted"] == []


def test_files_no_reader_lists_yet_are_seen_on_the_disk(shelf):
    client, state, root, put = shelf
    put("Hana Saga/Hana Saga T01.cbz", "Hana Saga/Kumo no Hana T01.cbz")  # just imported: only the disk knows it
    state["series"] = [kavita(1, "Hana Saga")]
    assert "Kumo no Hana T01" in refused(client, state, root)
    state["files"][1] = ["Hana Saga/Hana Saga T01.cbz", "Hana Saga/Kumo no Hana T01.cbz"]  # its own, says the reader
    assert client.delete("/api/admin/library/1?kind=manga").status_code == 200
    assert tree(root) == {}


def test_a_link_is_never_followed(shelf, tmp_path):
    client, state, root, put = shelf
    put()
    (tmp_path / "kept").mkdir()
    (tmp_path / "kept" / "Hana Saga T01.cbz").write_text("mine")
    (root / "Hana Saga").symlink_to(tmp_path / "kept")
    state["series"] = [kavita(1, "Hana Saga")]
    refused(client, state, root)
    (root / "Hana Saga").unlink()
    (root / "Hana Saga").mkdir()
    (root / "Hana Saga" / "Hana Saga T02.cbz").symlink_to(tmp_path / "kept" / "Hana Saga T01.cbz")
    assert client.delete("/api/admin/library/1?kind=manga").status_code == 200  # the link goes, not what it leads to
    assert (tmp_path / "kept" / "Hana Saga T01.cbz").read_text() == "mine"


def test_a_one_shot_is_one_file_of_a_folder_it_shares(shelf):
    client, state, root, put = shelf
    put("_oneshots/Petit Kumo.cbz", "_oneshots/Grand Kumo.cbz")
    state["torrents"] = []
    state["series"] = [kavita(1, "Petit Kumo", "_oneshots/Petit Kumo.cbz"), kavita(2, "Grand Kumo", "_oneshots/Grand Kumo.cbz")]
    r = client.delete("/api/admin/library/1?kind=manga")
    assert r.status_code < 500, r.text
    assert "_oneshots/Grand Kumo.cbz" in tree(root)
    if r.status_code == 200:
        assert set(tree(root)) == {"_oneshots/Grand Kumo.cbz"}
    state["series"].pop(0)
    client.delete("/api/admin/library/2?kind=manga")
    assert (root / "_oneshots").is_dir()  # the shared folder is not the series'


def test_a_disk_that_refuses_is_told_without_a_crash(shelf, monkeypatch):
    import shutil
    client, state, root, put = shelf
    put("Hana Saga/Hana Saga T01.cbz")
    state["series"] = [kavita(1, "Hana Saga")]

    def denied(path, *a, **k):
        raise PermissionError(13, "denied", str(path))
    monkeypatch.setattr(shutil, "rmtree", denied)
    r = client.delete("/api/admin/library/1?kind=manga")
    assert r.status_code == 409 and tree(root)
