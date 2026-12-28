"""Files sent from the browser: received in pieces, named by what they contain, filed by the manual import's rules.
Nothing is overwritten, nothing leaves a depot, and a reader never sees a file that still waits."""
import io
import zipfile

import pytest
from conftest import fresh_app
from fastapi.testclient import TestClient

CSRF = {"X-Lire": "1"}
OPF = """<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/">
<metadata><dc:title>{title}</dc:title><dc:creator>{author}</dc:creator><dc:language>{lang}</dc:language></metadata></package>"""
BOX = '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="c.opf"/></rootfiles></container>'


def zipped(**members):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in (members or {"p1.jpg": "x"}).items():
            z.writestr(name.replace("__", "."), data)
    return out.getvalue()


def comic(info=""):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("001.jpg", "page")
        if info:
            z.writestr("ComicInfo.xml", f"<ComicInfo>{info}</ComicInfo>")
    return out.getvalue()


def epub(title, author, lang="fr"):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", BOX)
        z.writestr("c.opf", OPF.format(title=title, author=author, lang=lang))
    return out.getvalue()


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path / "state", LIBRARY_MANGA_DIR=tmp_path / "manga",
                     LIBRARY_COMICS_DIR=tmp_path / "comics", LIBRARY_BOOKS_DIR=tmp_path / "books")
    for d in ("manga", "comics", "books"):
        (tmp_path / d).mkdir()

    async def none(*a, **k):
        return None

    async def nothing(*a, **k):
        return []
    monkeypatch.setattr(main.svc.qbit, "torrents", nothing)
    for name in ("library", "scan_folder", "scan_library", "new_library", "create_library"):
        monkeypatch.setattr(main.svc.kavita, name, none)
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami','x','member',0)")
    return main, tmp_path


def as_user(main, username):
    with main.db() as con:
        uid, version = con.execute("SELECT id, session_version FROM users WHERE username = ?", (username,)).fetchone()
    client = TestClient(main.app)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(uid, version))
    return client


def admin(main):
    with main.db() as con:
        return as_user(main, con.execute("SELECT username FROM users WHERE role = 'admin'").fetchone()[0])


def send(c, path, data, root="manga:fr", step=None):
    r = c.post("/api/admin/upload", json={"root": root, "path": path, "size": len(data)}, headers=CSRF)
    if r.status_code != 200 or r.json()["done"]:
        return r
    uid, at = r.json()["id"], r.json()["offset"]
    while True:
        r = c.put(f"/api/admin/upload/{uid}?offset={at}", content=data[at:at + (step or len(data))], headers=CSRF)
        if r.status_code != 200 or r.json()["done"]:
            return r
        at = r.json()["offset"]


def plans(c):
    return {i["name"]: i for i in c.get("/api/admin/upload").json()["items"]}


def file_all(c):
    ready = [i for i in plans(c).values() if not i["plan"]["blocked"] and "owned" not in i["plan"]["warnings"]]
    body = {"items": [{"root": i["root"], "path": i["path"], "target": i["guess"]["target"], "volume": i["guess"]["volume"],
                       "special": i["guess"]["special"]} for i in ready], "remember": False}
    return c.post("/api/admin/manual-import", json=body, headers=CSRF)


def test_a_whole_folder_is_filed_without_a_question(lib):
    main, root = lib
    c = admin(main)
    for path in ("Mangas/Hana Saga (2003) [Digital]/01.cbz", "Mangas/Hana Saga (2003) [Digital]/02.cbz",
                 "Mangas/Kumo no Hana T03.cbz", "Area 51 T01.cbz", "7 Seeds T10.cbz"):
        assert send(c, path, comic(), step=40).json()["done"], path
    seen = plans(c)
    assert seen["01.cbz"]["plan"]["to"] == "Hana Saga/Hana Saga T01.cbz"
    assert not list(root.rglob("*.cbz"))  # nothing a reader could list yet
    r = file_all(c).json()
    assert (r["moved"], r["skipped"]) == (5, [])
    assert sorted(p.relative_to(root / "manga").as_posix() for p in (root / "manga").rglob("*") if p.is_file()) == [
        "7 Seeds/7 Seeds T10.cbz", "Area 51/Area 51 Tome 01.cbz", "Hana Saga/Hana Saga T01.cbz",
        "Hana Saga/Hana Saga T02.cbz", "Kumo no Hana/Kumo no Hana T03.cbz"]
    assert not (root / "manga" / ".lire-depot").exists()


def test_the_record_inside_the_file_wins_over_its_name(lib):
    main, root = lib
    c = admin(main)
    send(c, "scan_0001.cbz", comic("<Series>Hana Saga</Series><Volume>4</Volume>"))
    send(c, "x.cbz", comic("<Series>Une BD</Series><Volume>2016</Volume><Number>2</Number>"), root="comics:fr")
    send(c, "book.epub", epub("Le Grand Livre", "Fictif, Jean"), root="book:fr")
    send(c, "other.epub", epub("The Big Book", "Jane Fake", "en"), root="book:fr")
    seen = plans(c)
    assert seen["scan_0001.cbz"]["plan"]["to"] == "Hana Saga/Hana Saga T04.cbz"
    assert seen["x.cbz"]["plan"]["to"] == "Une BD/Une BD T02.cbz"  # 2016 is a year
    assert seen["book.epub"]["plan"]["to"] == "Jean Fictif/Le Grand Livre/Le Grand Livre.epub"
    assert seen["other.epub"]["plan"]["target_root"] == "book:en"
    assert file_all(c).json()["moved"] == 4
    assert (root / "books/Jean Fictif/Le Grand Livre/Le Grand Livre.epub").is_file()
    assert (root / "books-lang/en/Jane Fake/The Big Book/The Big Book.epub").is_file()


def test_what_is_already_there_waits_and_can_be_removed(lib):
    main, root = lib
    c = admin(main)
    (root / "manga/Hana Saga").mkdir()
    old = root / "manga/Hana Saga/Hana Saga T01.cbz"
    old.write_bytes(b"mine")
    send(c, "hana saga/hana saga 01.cbz", comic())
    send(c, "Jane Fake/The Big Book (12)/a.epub", epub("The Big Book", "Jane Fake"), root="book:fr")
    send(c, "Jane Fake/The Big Book (12)/a.mobi", b"\0" * 60 + b"BOOKMOBI" + b"x", root="book:fr")
    seen = plans(c)
    assert seen["hana saga 01.cbz"]["plan"]["folder"] == "Hana Saga"  # the folder's own spelling
    assert "owned" in seen["hana saga 01.cbz"]["plan"]["warnings"]
    assert "owned" not in seen["a.epub"]["plan"]["warnings"] and "owned" in seen["a.mobi"]["plan"]["warnings"]
    assert file_all(c).json()["moved"] == 1
    left = [{"root": i["root"], "path": i["path"]} for i in plans(c).values()]
    assert len(left) == 2
    assert c.post("/api/admin/upload/discard", json={"items": left}, headers=CSRF).json() == {"removed": 2}
    assert old.read_bytes() == b"mine"
    for bad in ("Hana Saga/Hana Saga T01.cbz", ".lire-depot/../Hana Saga/Hana Saga T01.cbz"):
        assert c.post("/api/admin/upload/discard", json={"items": [{"root": "manga:fr", "path": bad}]},
                      headers=CSRF).status_code == 400
    assert old.is_file()


def test_a_cut_upload_goes_on_where_it_stopped(lib):
    main, root = lib
    c, data = admin(main), comic()
    ask = {"root": "manga:fr", "path": "Hana Saga T01.cbz", "size": len(data)}
    uid = c.post("/api/admin/upload", json=ask, headers=CSRF).json()["id"]
    assert c.put(f"/api/admin/upload/{uid}?offset=0", content=data[:50], headers=CSRF).json() == {"offset": 50, "done": False}
    r = c.put(f"/api/admin/upload/{uid}?offset=0", content=data[:50], headers=CSRF)  # its answer was lost
    assert (r.status_code, r.json()["offset"]) == (409, 50)
    main.uploads._uploads.clear()  # Lire restarted
    assert c.put(f"/api/admin/upload/{uid}?offset=50", content=data[50:], headers=CSRF).status_code == 404
    assert c.post("/api/admin/upload", json=ask, headers=CSRF).json() == {"id": uid, "offset": 50, "done": False}
    r = c.put(f"/api/admin/upload/{uid}?offset=50", content=data[50:] + b"more", headers=CSRF)
    assert r.status_code == 413
    assert c.put(f"/api/admin/upload/{uid}?offset=50", content=data[50:], headers=CSRF).json()["done"]
    assert c.post("/api/admin/upload", json=ask, headers=CSRF).json()["done"]  # dropped twice: sent once
    [kept] = (root / "manga/.lire-depot").rglob("*.depot")
    assert kept.read_bytes() == data


def test_what_is_refused(lib, monkeypatch):
    main, root = lib
    c = admin(main)
    assert send(c, "notes.txt", b"x").status_code == 415
    assert send(c, "T01.cbz", b"<html>").status_code == 422
    assert send(c, "tout.zip", zipped(a__cbz="x", b__cbz="y")).status_code == 422
    assert not [p for p in (root / "manga").rglob("*") if p.is_file()]  # nothing refused stays on the disk
    send(c, "../../evil/..\\..\\x/Hana T01.cbz", comic())
    assert not (root / "evil").exists() and all((root / "manga/.lire-depot") in p.parents for p in root.rglob("*.depot"))
    assert send(c, "a.cbz", comic(), root="manga:xx").status_code == 400
    monkeypatch.setattr(main.uploads.shutil, "disk_usage", lambda p: type("U", (), {"free": 10})())
    assert send(c, "b.cbz", comic()).status_code == 507
    ami = as_user(main, "ami")
    assert send(ami, "a.cbz", comic()).status_code == 403
    assert ami.get("/api/admin/upload").status_code == 403


def test_a_hostile_record_is_ignored(lib):
    main, _ = lib
    c = admin(main)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("1.jpg", "x")
        z.writestr("ComicInfo.xml", '<!DOCTYPE a [<!ENTITY b "boom">]><ComicInfo><Series>&b;</Series></ComicInfo>')
    send(c, "Hana Saga T01.cbz", out.getvalue())
    assert plans(c)["Hana Saga T01.cbz"]["plan"]["folder"] == "Hana Saga"


def test_series_of_a_heap_of_files():
    """What people really drop: tidy series folders, but also one folder where everything lies together."""
    import uploads as up
    files = ["Ma BD/A lire/Naruto T01.cbz", "Ma BD/A lire/Bleach T03.cbz", "Ma BD/One Piece/OP T01.cbz",
             "Ma BD/One Piece/OP T02.cbz", "Ma BD/Divers/scan final v2.cbz", "One Piece/FR/T04.cbz",
             "One Piece/Tome 5/page.cbz", "Mangas/T06.cbz", "En vrac/Dandadan T01.cbz", "Berserk/Manga/T01.cbz"]
    mixed, names = up.heaps(files), {"dandadan": "Dandadan"}
    assert mixed == {"Ma BD/A lire"}
    assert [up.series_of(f, {}, names, mixed) for f in files] == [
        "Naruto", "Bleach", "One Piece", "One Piece", "scan final", "One Piece", "One Piece", "", "Dandadan", "Berserk"]


@pytest.mark.parametrize("record", ["<ComicInfo><Series>Hana</Series", '<?xml version="1.0" encoding="x-nope"?><ComicInfo/>', "\x00"])
def test_a_record_that_cannot_be_read_does_not_break_the_page(lib, record):
    main, _ = lib
    c = admin(main)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("1.jpg", "x")
        z.writestr("ComicInfo.xml", record)
    assert send(c, "Hana Saga T05.cbz", out.getvalue()).json()["done"]
    assert c.get("/api/admin/manual-import").status_code == 200
    assert plans(c)["Hana Saga T05.cbz"]["plan"]["volume"] == 5


@pytest.mark.parametrize("byte,value", [(8, 1), (10, 99)])  # locked with a password, packed in an unknown way
def test_a_record_locked_or_packed_oddly_is_no_record(lib, byte, value):
    import uploads
    data = bytearray(comic("<Series>Hana</Series>"))
    data[data.rfind(b"PK\x01\x02") + byte] = value
    with zipfile.ZipFile(io.BytesIO(bytes(data))) as z:
        assert uploads.xml_of(z, "ComicInfo.xml") is None


def test_files_that_end_at_once_never_take_the_same_name(lib):
    import threading
    import uploads
    _, tmp = lib
    depot = tmp / "manga" / uploads.DEPOT
    (depot / uploads.PARTIAL).mkdir(parents=True)
    texts = [comic(f"<Series>Hana {n}</Series>") for n in range(12)]
    for n, data in enumerate(texts):
        part = depot / uploads.PARTIAL / f"{n}.part"
        part.write_bytes(data)
        uploads._uploads[f"u{n}"] = {"part": part, "final": depot / "Hana Saga T01.cbz", "size": len(data)}
    jobs = [threading.Thread(target=uploads.finish, args=(f"u{n}",)) for n in range(12)]
    for job in jobs:
        job.start()
    for job in jobs:
        job.join()
    assert sorted(p.read_bytes() for p in depot.iterdir() if p.is_file()) == sorted(texts)
