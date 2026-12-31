"""Komga as a reader: the client against a fake Komga (tests/fake_komga.py), then the app with Komga alone and with
Kavita and Komga side by side (the reader switch, accounts, single sign-on, the tidy snapshot)."""
import asyncio

import pytest
from conftest import fresh_app
from fake_komga import ADMIN_KEY, BASE, install
from fastapi.testclient import TestClient

CSRF = {"X-Lire": "1"}


def run(coro):
    return asyncio.run(coro)


def berserk(fake, sid="S1"):
    fake.add_series(sid, "LIBM", "Berserk", [("B0", "Berserk SP01.cbz", 50), ("B1", "Berserk T01.cbz", 200),
                                             ("B2", "Berserk T02.cbz", 210), ("B3", "Berserk T03-T04.cbz", 400)],
                    genres=["Action", "Dark Fantasy"])


@pytest.fixture()
def komga_only(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path, KAVITA_URL="", KAVITA_API_KEY="", KOMGA_URL=BASE, KOMGA_API_KEY=ADMIN_KEY)
    fake = install(main, monkeypatch)
    berserk(fake)
    return main, fake


@pytest.fixture()
def both(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path, KOMGA_URL=BASE, KOMGA_API_KEY=ADMIN_KEY)
    fake = install(main, monkeypatch)
    berserk(fake)
    return main, fake


def member(main, username="ami", **cols):
    names = ", ".join(["username", "pw_hash", "role", "created_at", *cols])
    marks = ", ".join("?" * (4 + len(cols)))
    with main.db() as con:
        con.execute(f"INSERT INTO users ({names}) VALUES ({marks})", (username, "x", "member", 0, *cols.values()))
        uid, version = con.execute("SELECT id, session_version FROM users WHERE username = ?", (username,)).fetchone()
    client = TestClient(main.app)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(uid, version))
    return client, uid


def admin(main):
    with main.db() as con:
        uid, version = con.execute("SELECT id, session_version FROM users WHERE role = 'admin'").fetchone()
    client = TestClient(main.app)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(uid, version))
    return client


# ---------- Books read as volumes ----------

def test_books_become_volumes_numbered_by_file_name(komga_only):
    import komga
    vols = {v["minNumber"]: v for v in run(komga.komga.volumes("S1"))}
    assert sorted(vols) == [1, 2, 3, 100000]  # SP01 is a special, never "volume 1" (Komga sorts it first)
    assert vols[3]["maxNumber"] == 4 and vols[3]["pages"] == 400  # a T03-T04 file counts for both, like Kavita
    assert vols[100000]["chapters"][0]["isSpecial"]
    assert vols[1]["chapters"][0]["files"][0]["filePath"] == "/manga/Berserk/Berserk T01.cbz"
    import services
    assert services.owned_numbers(list(vols.values())) == {1, 2, 3, 4}


def test_a_hors_serie_is_a_special_in_komga_too(komga_only):
    import komga
    books = [{"id": n, "url": f"/manga/Hana Saga/Hana Saga {n}.cbz"} for n in ("T01", "HS", "Hors-s\u00e9rie", "Hors-S\u00e9rie 2")]
    assert {v["minNumber"]: len(v["chapters"]) for v in komga.volumes_of(books, "Hana Saga")} == {1: 1, komga.SPECIAL: 3}


def test_loose_books_keep_their_album_number(komga_only):
    import komga
    import services
    _, fake = komga_only
    fake.add_series("C1", "LIBC", "Blacksad", [("C10", "Blacksad - 01 - Quelque part.cbz", 60),
                                               ("C11", "Blacksad - 02 - Arctic Nation.cbz", 60)])
    vols = run(komga.komga.volumes("C1"))
    assert [v["minNumber"] for v in vols] == [-100000]
    assert services.owned_numbers(vols, albums=True) == {1, 2}


def test_progress_is_the_page_on_screen_and_a_finished_book_counts_whole(komga_only):
    import komga
    _, fake = komga_only
    fake.set_progress("UADMIN", "B1", completed=True, date="2026-02-01T10:00:00Z")
    fake.set_progress("UADMIN", "B2", page=30, date="2026-02-03T10:00:00Z")
    s = run(komga.komga.series("S1"))
    assert s["pages"] == 860 and s["pagesRead"] == 229 and s["reader"] == "komga"  # page 30 on screen: 29 read
    state = run(komga.komga.reading_state(s, "LIBM"))
    assert state.pop("of")["id"] == "B2"  # the volume itself: its cover is the one shown
    assert state == {"volume": 2, "page": 29, "pages": 210, "path": "/book/B2/read"}


def test_nothing_read_opens_the_first_volume_and_epub_uses_its_reader(komga_only):
    import komga
    _, fake = komga_only
    fake.add_series("E1", "LIBM", "Roman", [("E10", "Roman T01.epub", 10)])
    assert run(komga.komga.reading_state({"id": "S1"}, "LIBM"))["path"] == "/book/B1/read"
    assert run(komga.komga.reading_state({"id": "E1"}, "LIBM"))["path"] == "/book/E10/read-epub"


def test_save_progress_marks_the_end_as_read(komga_only):
    import komga
    _, fake = komga_only
    run(komga.komga.save_progress(ADMIN_KEY, "S1", "LIBM", "B1", "B1", 0))
    assert fake.progress[("UADMIN", "B1")]["page"] == 1  # nothing read yet: Komga's first page is 1
    run(komga.komga.save_progress(ADMIN_KEY, "S1", "LIBM", "B1", "B1", 120))
    assert fake.progress[("UADMIN", "B1")]["page"] == 121
    assert run(komga.komga.volumes("S1"))[1]["pagesRead"] == 120  # read back as it was written
    run(komga.komga.save_progress(ADMIN_KEY, "S1", "LIBM", "B1", "B1", 200))
    assert fake.progress[("UADMIN", "B1")]["completed"] is True
    run(komga.komga.mark_unread("S1", ADMIN_KEY))
    assert not fake.progress


def test_recent_series_asks_one_library_without_deleted_items(komga_only):
    import komga
    _, fake = komga_only
    found = run(komga.komga.recent_series(limit=10, library_id="LIBM"))
    assert [s["name"] for s in found] == ["Berserk"] and found[0]["folderPath"] == "/manga/Berserk"
    listing = [c for c in fake.calls if c[1] == "/v1/series/list"][-1][2]["condition"]["allOf"]
    assert {"libraryId": {"operator": "is", "value": "LIBM"}} in listing
    assert {"deleted": {"operator": "isFalse"}} in listing


def test_a_series_without_any_readable_book_has_no_cover_but_a_pending_one_has(komga_only):
    import komga
    _, fake = komga_only
    fake.add_series("X1", "LIBM", "Broken", [("X10", "Broken T01.cbz", 0, "ERROR")])
    fake.add_series("P1", "LIBM", "Pending", [("P10", "Pending T01.cbz", 0, "UNKNOWN")])
    by_name = {s["name"]: s for s in run(komga.komga.recent_series(limit=10, library_id="LIBM"))}
    assert by_name["Broken"]["coverImage"] == "" and by_name["Pending"]["coverImage"]


def test_owned_volumes_match_series_by_name(komga_only):
    import komga
    owned, found = run(komga.komga.owned_volumes(["berserk"], "Mangas"))
    assert owned == {1, 2, 3, 4} and found == {"S1": "Berserk"}
    assert run(komga.komga.owned_volumes(["vagabond"], "Mangas")) == (set(), {})


def test_libraries_scans_and_language_shelves(komga_only):
    import komga
    _, fake = komga_only
    run(komga.komga.scan_folder("/manga/Berserk"))
    run(komga.komga.scan_folder("/elsewhere/Berserk"))
    assert fake.scans == ["LIBM"]
    lib = run(komga.komga.create_library("Mangas EN", "Mangas", "/manga-lang/en"))
    made = next(x for x in fake.libraries if x["id"] == lib)
    assert made["root"] == "/manga-lang/en" and made["scanCbx"] and made["seriesCover"] == "FIRST"
    assert run(komga.komga.skip_loose_images("Mangas")) is False  # Komga never reads loose images


def test_cover_is_uploaded_from_the_artwork_url(komga_only, monkeypatch):
    import komga
    import services
    import httpx
    _, fake = komga_only

    async def fetch(url, **kw):
        return httpx.Response(200, content=b"anilist-jpeg", headers={"content-type": "image/jpeg"},
                              request=httpx.Request("GET", url))

    monkeypatch.setattr(services.http, "get", fetch)
    run(komga.komga.set_cover_url("S1", "https://s4.anilist.co/x.jpg"))
    assert b"anilist-jpeg" in fake.thumbs["S1"]


def test_twin_accounts_their_keys_password_and_removal(komga_only):
    import komga
    _, fake = komga_only
    key = run(komga.komga.create_user("ami", "pass-1"))
    user = next(u for u in fake.users.values() if u["email"] == "ami@lire.invalid")
    assert user["roles"] == ["FILE_DOWNLOAD", "PAGE_STREAMING"] and user["shared"] == {"all": True, "libraryIds": []}
    assert fake.keys[key] == user["id"]  # minted by the account itself, with its password
    assert run(komga.komga.key_owner(key)) == "ami@lire.invalid"
    run(komga.komga.set_password("ami", "pass-2"))
    assert run(komga.komga.login_key("ami", "pass-2"))
    run(komga.komga.delete_user("ami"))
    assert all(u["email"] != "ami@lire.invalid" for u in fake.users.values())
    run(komga.komga.delete_user("admin", "admin@example.org"))  # Komga's admin is never removed
    assert "UADMIN" in fake.users


# ---------- The app with Komga alone ----------

def test_komga_alone_drives_the_library(komga_only):
    main, fake = komga_only
    c, uid = member(main, komga_key=None)
    run(main.link_readers(uid, "ami", "pw"))  # an account from before Komga: its twin is made on sign-in
    with main.db() as con:
        key = con.execute("SELECT komga_key FROM users WHERE id = ?", (uid,)).fetchone()[0]
    assert key and fake.users[fake.keys[key]]["email"] == "ami@lire.invalid"
    run(main.link_readers(uid, "ami", "pw"))  # linked: a second sign-in makes nothing more
    assert sum(u["email"] == "ami@lire.invalid" for u in fake.users.values()) == 1
    fake.set_progress(fake.keys[key], "B2", page=20)
    lib = c.get("/api/library").json()
    assert lib["reader"] == {"name": "komga", "label": "Komga"} and lib["has_kavita"]
    s = lib["series"][0]
    assert s["id"] == "S1" and s["cover"].endswith("&r=komga") and s["url"] == f"{BASE}/series/S1"
    assert s["progress"]["read_url"] == f"{BASE}/book/B2/read" and s["progress"]["volume"] == 2
    cover = c.get(s["cover"])
    assert cover.status_code == 200 and cover.headers["content-type"] == "image/webp"
    assert list((main.COVER_DIR).glob("komga-S1-*.webp"))  # apart from Kavita's: ids of both can collide
    session = c.get("/api/session").json()
    assert session["reader"]["name"] == "komga" and session["reader"]["available"] == [{"name": "komga", "label": "Komga"}]


def test_positions_of_the_series_on_screen(komga_only):
    main, fake = komga_only
    c, uid = member(main, komga_key=None)
    run(main.link_readers(uid, "ami", "pw"))
    with main.db() as con:
        key = con.execute("SELECT komga_key FROM users WHERE id = ?", (uid,)).fetchone()[0]
    fake.set_progress(fake.keys[key], "B2", page=20)
    got = c.get("/api/library/positions?ids=S1,NOPE").json()["positions"]
    assert set(got) == {"S1"} and got["S1"]["volume"] == 2 and got["S1"]["read_url"] == f"{BASE}/book/B2/read"


def test_open_at_a_page_and_mark_unread(komga_only):
    main, fake = komga_only
    import komga
    key = run(komga.komga.create_user("ami", "pw"))
    c, _ = member(main, komga_key=key)
    vols = c.get("/api/library/S1/volumes").json()["volumes"]
    second = next(v for v in vols if v["number"] == 2)
    out = c.post("/api/library/S1/open", json={"volumeId": second["volumeId"], "page": 15}, headers=CSRF).json()
    assert out["url"] == f"{BASE}/book/B2/read?page=15"
    assert fake.progress[(fake.keys[key], "B2")]["page"] == 15  # the page the reader opens on
    assert c.delete("/api/library/S1/progress", headers=CSRF).json() == {"ok": True}
    assert not fake.progress
    assert c.get("/api/library/bad.id/volumes").status_code == 404


def test_a_text_epub_opens_where_komga_left_it(komga_only):
    main, fake = komga_only
    import komga
    fake.add_series("E1", "LIBM", "Roman", [("E10", "Roman T01.epub", 10)])
    key = run(komga.komga.create_user("ami", "pw"))
    fake.set_progress(fake.keys[key], "E10", page=4)
    c, _ = member(main, komga_key=key)
    r = c.post("/api/library/E1/open", json={"volumeId": "E10", "page": 1}, headers=CSRF)
    assert r.status_code == 200 and r.json()["url"].startswith(f"{BASE}/book/E10/read-epub")
    assert (fake.keys[key], "E10") not in fake.progress  # "from the start": Komga forgets where it was
    fake.set_progress(fake.keys[key], "E10", page=4)
    c.post("/api/library/E1/open", json={"volumeId": "E10", "page": 5}, headers=CSRF)
    assert fake.progress[(fake.keys[key], "E10")]["page"] == 4  # Komga takes no page number here: its own stays
    fake.books["E10"]["media"]["epubDivinaCompatible"] = True  # made of images: it has pages, like a comic
    run(komga.komga.save_progress(key, "E1", "LIBM", "E10", "E10", 1))
    assert fake.progress[(fake.keys[key], "E10")]["page"] == 2
    fake.books["E10"]["media"]["epubDivinaCompatible"] = False
    run(komga.komga.save_progress(key, "E1", "LIBM", "E10", "E10", 10))
    assert fake.progress[(fake.keys[key], "E10")]["completed"] is True


def test_stats_and_year_in_review_read_komga(komga_only):
    main, fake = komga_only
    import komga
    import time
    key = run(komga.komga.create_user("ami", "pw"))
    c, _ = member(main, komga_key=key)
    year = time.gmtime().tm_year
    fake.set_progress(fake.keys[key], "B1", completed=True, date=f"{year}-02-01T10:00:00Z")
    fake.set_progress(fake.keys[key], "B2", page=10, date=f"{year}-02-02T10:00:00Z")
    stats = c.get("/api/stats").json()
    assert stats["available"] and stats["pages"] == 209 and stats["reading"] == 1
    wrapped = c.get(f"/api/wrapped?year={year}").json()
    assert wrapped["available"] and wrapped["pages"] == 209 and wrapped["volumes"] == 1
    assert [g["name"] for g in wrapped["genres"]] == ["Action", "Dark Fantasy"]
    nobody, _ = member(main, "nobody")
    assert nobody.get("/api/stats").json() == {"available": False, "reason": "no_komga"}


def test_language_library_is_created_in_komga(komga_only, tmp_path, monkeypatch):
    main, fake = komga_only
    monkeypatch.setitem(main.KINDS["manga"], "local", tmp_path / "manga")
    lib = run(main.ensure_library(main.shelf("manga", "en")))
    assert lib and next(x for x in fake.libraries if x["id"] == lib)["name"] == "Mangas EN"


# ---------- Kavita and Komga side by side ----------

def test_each_person_reads_in_the_reader_they_pick(both, monkeypatch):
    main, fake = both
    import komga
    called = []

    async def kavita_library(name="Mangas"):
        called.append(name)
        return 7

    async def kavita_series(limit=24, library_id=None, api_key=None):
        return [{"id": 3, "name": "Berserk", "pages": 10, "pagesRead": 0, "coverImage": "c", "libraryId": 7}]

    monkeypatch.setattr(main.svc.kavita, "library", kavita_library)
    monkeypatch.setattr(main.svc.kavita, "recent_series", kavita_series)
    key = run(komga.komga.create_user("ami", "pw"))
    c, uid = member(main, kavita_key="kavita-key", komga_key=key)
    assert c.get("/api/session").json()["reader"]["name"] == "kavita"  # the default of Settings
    assert c.get("/api/library").json()["series"][0]["id"] == 3
    assert c.put("/api/me/reader", json={"reader": "nope"}, headers=CSRF).status_code == 400
    out = c.put("/api/me/reader", json={"reader": "komga"}, headers=CSRF).json()["reader"]
    assert out["name"] == "komga" and out["choice"] == "komga" and len(out["available"]) == 2
    called.clear()
    assert c.get("/api/library").json()["series"][0]["id"] == "S1" and not called
    assert c.put("/api/me/reader", json={"reader": None}, headers=CSRF).json()["reader"]["name"] == "kavita"
    main.conf.put({"media.default_reader": "komga"})
    assert c.get("/api/session").json()["reader"]["name"] == "komga"


def test_series_page_links_to_the_persons_reader(both, monkeypatch):
    main, fake = both
    from test_follow import entry_from

    async def kavita_owned(aliases, library_name="Mangas", albums=False):
        return {1, 2}, {3: "Berserk"}

    async def kavita_library(name="Mangas"):
        return 7

    async def no_torrents(**kw):
        return []

    monkeypatch.setattr(main.svc.kavita, "owned_volumes", kavita_owned)
    monkeypatch.setattr(main.svc.kavita, "library", kavita_library)
    monkeypatch.setattr(main.svc.qbit, "torrents", no_torrents)
    entry = entry_from(main, ["Berserk - Tome 01 [CBZ]"])
    entry["card"].update(description="", volumes=43)
    reader = main.get_user_by_id(1)
    view = run(main.series_view(entry, "", "fr", reader))
    assert view["kavita"][0]["id"] == 3 and view["reader"]["name"] == "kavita"
    with main.db() as con:
        con.execute("UPDATE users SET reader = 'komga' WHERE id = 1")
    view = run(main.series_view(entry, "", "fr", main.get_user_by_id(1)))
    assert view["kavita"] == [{"id": "S1", "name": "Berserk", "url": f"{BASE}/series/S1"}]
    assert view["counts"]["owned"] == 2  # ownership stays the index reader's (Kavita)


def test_accounts_get_a_twin_in_both_readers(both, monkeypatch):
    main, fake = both
    made = []

    async def kavita_user(username, password):
        made.append(username)
        return "kavita-key"

    async def kavita_delete(username):
        made.remove(username)
        return True

    monkeypatch.setattr(main.svc.kavita, "create_user", kavita_user)
    monkeypatch.setattr(main.svc.kavita, "delete_user", kavita_delete)
    a = admin(main)
    out = a.post("/api/admin/users", json={"username": "lou"}, headers=CSRF).json()
    assert out["kavita_note"] is None and out["readers"] == ["Kavita", "Komga"]
    lou = main.get_user_by_id(2)
    assert lou["kavita_key"] == "kavita-key" and fake.keys[lou["komga_key"]]
    twin = fake.users[fake.keys[lou["komga_key"]]]
    assert twin["email"] == "lou@lire.invalid" and twin["password"] == out["password"]
    reset = a.post("/api/admin/users/2/password", headers=CSRF).json()
    assert twin["password"] == reset["password"]
    assert a.delete("/api/admin/users/2", headers=CSRF).json() == {"ok": True}
    assert made == [] and all(u["email"] != "lou@lire.invalid" for u in fake.users.values())


def test_a_komga_failure_is_a_note_not_a_failed_account(both, monkeypatch):
    main, fake = both

    async def kavita_user(username, password):
        return "kavita-key"

    monkeypatch.setattr(main.svc.kavita, "create_user", kavita_user)
    fake.users["U9"] = {"id": "U9", "email": "lou@lire.invalid", "password": "x", "roles": []}
    out = admin(main).post("/api/admin/users", json={"username": "lou"}, headers=CSRF).json()
    assert out["kavita_note"] == "Le compte Komga n'a pas pu être créé (le nom y existe peut-être déjà)."
    assert main.get_user_by_id(2)["kavita_key"] == "kavita-key"


def test_password_sign_in_links_the_komga_key(both, monkeypatch):
    main, fake = both
    import komga
    run(komga.komga.create_user("ami", "the-pass"))
    _, uid = member(main, kavita_key="kavita-key")

    async def kavita_login(username, password):
        raise AssertionError("Kavita already linked")

    monkeypatch.setattr(main.svc.kavita, "login_key", kavita_login)
    run(main.link_readers(uid, "ami", "the-pass"))
    key = main.get_user_by_id(uid)["komga_key"]
    assert fake.users[fake.keys[key]]["email"] == "ami@lire.invalid"


def test_komga_key_from_the_shared_session_must_be_the_persons(both):
    main, fake = both
    import komga
    mine = run(komga.komga.create_user("ami", "pw"))
    other = run(komga.komga.create_user("zoe", "pw"))
    c, uid = member(main)
    assert c.post("/api/me/komga-key", json={"key": other}, headers=CSRF).status_code == 403
    assert c.post("/api/me/komga-key", json={"key": "k" * 32}, headers=CSRF).status_code == 400
    assert c.post("/api/me/komga-key", json={"key": mine}, headers=CSRF).json() == {"ok": True}
    assert main.get_user_by_id(uid)["komga_key"] == mine


def test_tidy_keeps_progress_in_both_readers(both, monkeypatch):
    main, fake = both
    import komga
    import tidy
    key = run(komga.komga.create_user("ami", "pw"))
    _, uid = member(main, kavita_key="k-ami", komga_key=key)
    fake.set_progress(fake.keys[key], "B2", page=42)

    async def kavita_library(name="Mangas"):
        return 0  # Kavita does not list this folder: only Komga has progress to keep

    monkeypatch.setattr(main.svc.kavita, "library", kavita_library)
    sh = main.shelf("manga")
    assert run(tidy.snapshot(sh, "Berserk")) == 1
    fake.progress.clear()  # the rename made Komga see new books: progress gone
    run(tidy.restore_pass())
    assert fake.progress[(fake.keys[key], "B2")]["page"] == 42
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM tidy_restore").fetchone()[0] == 0


def test_a_novel_in_progress_does_not_hold_back_the_other_series(both, monkeypatch):
    main, fake = both
    import komga
    import tidy
    fake.add_series("E1", "LIBM", "Atelier", [("E10", "Atelier T01.epub", 300)])
    key = run(komga.komga.create_user("ami", "pw"))
    member(main, kavita_key="k-ami", komga_key=key)
    fake.set_progress(fake.keys[key], "E10", page=40)
    fake.set_progress(fake.keys[key], "B2", page=42)

    async def kavita_library(name="Mangas"):
        return 0

    monkeypatch.setattr(main.svc.kavita, "library", kavita_library)
    for folder in ("Atelier", "Berserk"):
        assert run(tidy.snapshot(main.shelf("manga"), folder)) == 1
    fake.progress.clear()
    run(tidy.restore_pass())  # Komga takes no page number for the novel: the series after it still gets its own back
    assert fake.progress[(fake.keys[key], "B2")]["page"] == 42
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM tidy_restore").fetchone()[0] == 0


def test_import_scans_the_folder_in_every_reader(both, monkeypatch):
    main, fake = both
    import importer
    scanned = []

    async def kavita_scan(folder):
        scanned.append(folder)

    async def tags(hashes, tag):
        return None

    monkeypatch.setattr(main.svc.kavita, "scan_folder", kavita_scan)
    monkeypatch.setattr(main.svc.qbit, "add_tags", tags)
    run(importer.import_folder("manga", "fr", "Berserk", []))
    assert scanned == ["/manga/Berserk"] and fake.scans == ["LIBM"]


def test_settings_give_komga_its_own_folders_and_names(both):
    main, _ = both
    import komga
    main.conf.put({"media.manga_komga_root": "/books/manga", "media.manga_komga_library": "Manga"})
    en = main.shelf("manga", "en")
    assert en["komga"] == "/books/manga-lang/en" and en["komga_library"] == "Manga EN"
    assert en["kavita"] == "/manga-lang/en" and en["library"] == "Mangas EN"
    main.conf.put({"media.komga_url": "http://other:25600/komga"})
    assert str(komga.komga.client.base_url).startswith("http://other:25600/komga/api")
    fields = {f["key"]: f for f in admin(main).get("/api/admin/settings").json()["fields"]}
    assert fields["media.komga_key"] == {**fields["media.komga_key"], "set": True, "type": "secret"}
    assert "value" not in fields["media.komga_key"]


# ---------- Single sign-on reaches Komga too ----------

@pytest.fixture()
def sso(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path, KAVITA_URL="", KAVITA_API_KEY="", KOMGA_URL=BASE, KOMGA_API_KEY=ADMIN_KEY,
                     OIDC_ISSUER="https://id.example", OIDC_CLIENT_ID="lire", OIDC_CLIENT_SECRET="s",
                     PUBLIC_URL="https://lire.example")
    fake = install(main, monkeypatch)
    fake.providers = [{"name": "Pocket ID", "registrationId": "pocketid"}]
    main._oidc_meta.update(authorization_endpoint="https://id.example/authorize",
                           token_endpoint="https://id.example/token", userinfo_endpoint="https://id.example/userinfo")
    from test_oidc import FakeResponse

    async def fake_post(url, **kw):
        return FakeResponse({"access_token": "at"})

    async def fake_get(url, **kw):
        return FakeResponse({"sub": "sub-lucas", "preferred_username": "Lucas", "email": "Lucas@Example.org",
                             "email_verified": True})

    async def same_app():
        return "/komga"

    import komga
    monkeypatch.setattr(main.svc.http, "post", fake_post)
    monkeypatch.setattr(main.svc.http, "get", fake_get)
    monkeypatch.setattr(komga.komga, "web_base", same_app)
    return main, fake, TestClient(main.app, base_url="https://lire.example", follow_redirects=False)


def sign_in(c):
    start = c.get("/api/auth/oidc/start")
    state = dict(p.split("=", 1) for p in start.headers["location"].split("?", 1)[1].split("&"))["state"]
    return c.get("/api/auth/oidc/callback", params={"code": "x", "state": state})


def test_one_sign_in_opens_lire_then_komga_then_comes_back(sso):
    main, fake, c = sso
    r = sign_in(c)
    assert r.status_code == 303 and r.headers["location"] == "/komga/oauth2/authorization/pocketid"
    assert c.cookies.get("lire_next") == "%2F%3Fsigned%3D1"  # read by the overlay script on Komga's page
    lucas = main.get_user_by_id(2)
    assert lucas["username"] == "lucas" and lucas["sso_email"] == "lucas@example.org"
    twin = fake.users[fake.keys[lucas["komga_key"]]]  # made under the provider email, so Komga's sign-in finds it
    assert twin["email"] == "lucas@example.org"
    session = c.get("/api/session").json()
    assert session["reader"]["sso"] == "/komga/oauth2/authorization/pocketid" and session["reader"]["same_app"]


def test_an_existing_komga_account_is_left_to_the_session_link(sso):
    main, fake, c = sso
    fake.users["U7"] = {"id": "U7", "email": "lucas@example.org", "password": "theirs", "roles": ["PAGE_STREAMING"]}
    sign_in(c)
    lucas = main.get_user_by_id(2)
    assert lucas["komga_key"] is None and fake.users["U7"]["password"] == "theirs"
    key = run(main.komga.komga.key_with_password("lucas@example.org", "theirs"))
    assert c.post("/api/me/komga-key", json={"key": key}, headers=CSRF).json() == {"ok": True}


def test_without_a_provider_in_komga_sign_in_lands_home(sso):
    main, fake, c = sso
    fake.providers = []
    main.komga.komga._oidc = None
    r = sign_in(c)
    assert r.headers["location"] == "/" and "lire_next" not in c.cookies


# ---------- 2.5.0 review: what an unverified email or the admin sentinel must never reach ----------

@pytest.mark.parametrize("verified", [None, False, "false"])
def test_an_email_the_provider_does_not_vouch_for_makes_no_komga_link(sso, monkeypatch, verified):
    main, fake, c = sso
    from test_oidc import FakeResponse
    claims = {"sub": "sub-lucas", "preferred_username": "Lucas", "email": "victim@example.org"}
    if verified is not None:
        claims["email_verified"] = verified

    async def fake_get(url, **kw):
        return FakeResponse(claims)

    monkeypatch.setattr(main.svc.http, "get", fake_get)
    fake.users["U7"] = {"id": "U7", "email": "victim@example.org", "password": "theirs", "roles": ["PAGE_STREAMING"]}
    sign_in(c)
    lucas = main.get_user_by_id(2)
    assert lucas["sso_email"] is None  # not trusted: no email, so no Komga account found or made under it
    assert fake.users[fake.keys[lucas["komga_key"]]]["email"] == "lucas@lire.invalid"
    victim = run(main.komga.komga.key_with_password("victim@example.org", "theirs"))
    assert c.post("/api/me/komga-key", json={"key": victim}, headers=CSRF).status_code == 403
    assert admin(main).delete("/api/admin/users/2", headers=CSRF).json() == {"ok": True}
    assert "U7" in fake.users  # removing the Lire account never removes an account Lire did not make


def test_the_admin_sentinel_is_never_a_readers_key(sso):
    main, fake, c = sso
    sign_in(c)
    for key in ("lire-admin", main.komga.KOMGA_KEY):
        assert c.post("/api/me/komga-key", json={"key": key}, headers=CSRF).status_code == 400
    with pytest.raises(ValueError):
        run(main.komga.komga.key_owner("lire-admin"))


def test_deleting_a_person_removes_the_komga_account_lire_made_for_them(sso):
    main, fake, c = sso
    sign_in(c)
    assert main.get_user_by_id(2)["komga_twin"] == "lucas@example.org"
    assert admin(main).delete("/api/admin/users/2", headers=CSRF).json() == {"ok": True}
    assert all(u["email"] != "lucas@example.org" for u in fake.users.values())


def test_an_existing_account_found_on_sign_in_is_not_lires_to_remove(sso):
    main, fake, c = sso
    fake.users["U7"] = {"id": "U7", "email": "lucas@example.org", "password": "theirs", "roles": ["PAGE_STREAMING"]}
    sign_in(c)
    assert main.get_user_by_id(2)["komga_twin"] is None
    out = admin(main).delete("/api/admin/users/2", headers=CSRF).json()
    assert "U7" in fake.users and out["ok"] and "Komga" in out["note"]  # and the admin is told


def test_a_missing_template_library_is_a_plain_reader_error(komga_only):
    import httpx
    import komga
    with pytest.raises(httpx.HTTPError):
        run(komga.komga.create_library("Mangas EN", "No such library", "/data/manga-lang/en"))


# ---------- A reader of their own for the books ----------

def two_shelves(main, fake, monkeypatch):
    """Kavita and Komga both show the manga and the books; Kavita numbers its series, Komga does not."""
    asked = []
    libs = {sh["library"]: i for i, sh in enumerate(main.shelves(), 1)}
    book_libs = {libs[sh["library"]] for sh in main.shelves() if sh["kind"] == "book"}  # one per language
    books = next(sh["library"] for sh in main.shelves() if sh["kind"] == "book" and sh["lang"] == main.DEFAULT_LANG)

    async def library(name="Mangas"):
        return libs.get(name)

    async def recent(limit=24, library_id=None, api_key=None):
        asked.append(library_id)
        if library_id in book_libs - {libs[books]}:
            return []
        if library_id != libs[books]:
            return [{"id": 3, "name": "Berserk", "pages": 10, "pagesRead": 5, "coverImage": "c", "libraryId": library_id}]
        return [{"id": 21, "name": "The Quiet River", "pages": 90, "pagesRead": 30, "coverImage": "c", "libraryId": library_id,
                 "latestReadDate": "2026-12-28T10:00:00"}]

    async def on_deck(key, libraries, limit=12):
        asked.extend(libraries)
        return [s for lib in libraries if lib == libs[books] for s in await recent(library_id=lib)]

    async def volumes(series_id, api_key=None):
        return [{"id": 210, "minNumber": 1, "maxNumber": 1, "name": "1", "pages": 90, "pagesRead": 30, "chapters": [
            {"id": 2100, "pages": 90, "pagesRead": 30, "minNumber": 1, "lastReadingProgressUtc": "2026-12-28T10:00:00"}]}]

    async def series(series_id, api_key=None):
        return (await recent(library_id=libs[books]))[0]

    async def state(s, lib, key):
        return None
    for name, fn in (("library", library), ("recent_series", recent), ("on_deck", on_deck), ("volumes", volumes),
                     ("series", series), ("reading_state", state)):
        monkeypatch.setattr(main.svc.kavita, name, fn)
    return asked, book_libs


def test_books_open_in_their_own_reader(both, monkeypatch):
    import komga
    main, fake = both
    asked, books = two_shelves(main, fake, monkeypatch)
    c, uid = member(main, kavita_key="kavita-key", komga_key=run(komga.komga.create_user("ami", "pw")), reader="komga")
    assert c.get("/api/session").json()["book_reader"] is None  # as long as nobody asks for it, one reader for all
    assert c.get("/api/library?kind=book").json()["reader"]["name"] == "komga" and not asked

    main.conf.put({"media.book_reader": "kavita"})
    session = c.get("/api/session").json()
    assert session["reader"]["name"] == "komga" and session["book_reader"]["name"] == "kavita" and session["book_reader"]["linked"]
    shelf = c.get("/api/library?kind=book").json()
    assert shelf["reader"]["label"] == "Kavita" and [s["id"] for s in shelf["series"]] == [21] and set(asked) == books
    manga = c.get("/api/library?kind=manga").json()
    assert manga["reader"]["label"] == "Komga" and [s["id"] for s in manga["series"]] == ["S1"]

    # a series is asked to the reader that gave its id, whatever the page
    assert c.get("/api/library/21/volumes").json()["volumes"][0]["volumeId"] == 210
    assert len(c.get("/api/library/S1/volumes").json()["volumes"]) == 4
    assert list(c.get("/api/library/positions?ids=21").json()["positions"]) == ["21"]
    assert list(c.get("/api/library/positions?ids=S1").json()["positions"]) == ["S1"]


def test_continue_and_figures_add_up_the_two_readers(both, monkeypatch):
    import komga
    main, fake = both
    main.features._overview.clear()
    asked, books = two_shelves(main, fake, monkeypatch)
    key = run(komga.komga.create_user("ami", "pw"))
    c, uid = member(main, kavita_key="kavita-key", komga_key=key, reader="komga")
    main.conf.put({"media.book_reader": "kavita"})
    assert [s["id"] for s in c.get("/api/continue").json()["series"] if s["kind"] == "book"] == [21]
    assert set(asked) == books  # Kavita is asked for its books only, never for the manga read in Komga
    assert c.get("/api/stats?kind=book").json()["pages"] == 30
    assert c.get("/api/stats?kind=manga").json()["pages"] == 0
    assert c.get("/api/wrapped?year=2026").json()["pages"] == 30


def test_one_silent_reader_leaves_the_other_alone(both, monkeypatch):
    import httpx
    import komga
    main, fake = both
    main.features._overview.clear()
    two_shelves(main, fake, monkeypatch)
    c, uid = member(main, kavita_key="kavita-key", komga_key=run(komga.komga.create_user("ami", "pw")), reader="komga")
    main.conf.put({"media.book_reader": "kavita"})

    async def silent(*a, **k):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(main.svc.kavita, "library", silent)
    assert c.get("/api/library?kind=manga").status_code == 200
    down = c.get("/api/library?kind=book")
    assert down.status_code == 502 and down.json()["error"] == "kavita_down"
    assert c.get("/api/continue").status_code == 200 and c.get("/api/resume").status_code == 200
    assert c.get("/api/stats?kind=manga").json()["available"] is True
    assert c.get("/api/stats?kind=book").json() == {"available": False, "reason": "kavita_down"}
    assert c.get("/api/wrapped?year=2026").json()["reason"] == "kavita_down"  # a year without its books would be wrong


def test_people_without_an_account_there_keep_their_reader(both, monkeypatch):
    import komga
    main, fake = both
    two_shelves(main, fake, monkeypatch)
    c, uid = member(main, komga_key=run(komga.komga.create_user("ami", "pw")), reader="komga")
    main.conf.put({"media.book_reader": "kavita"})
    assert c.get("/api/session").json()["book_reader"] is None
    assert c.get("/api/library?kind=book").json()["reader"]["name"] == "komga"
    main.conf.put({"media.book_reader": "komga"})
    boss = admin(main).get("/api/session").json()  # reads in Kavita, books in Komga
    assert boss["reader"]["name"] == "kavita" and boss["book_reader"]["name"] == "komga"


@pytest.mark.parametrize("albums", [False, True])
@pytest.mark.parametrize("name", ["Hana Saga SP05 - Z", "Hana Saga SP05 - Z+2", "Hana Saga SP06 - Artbooks", "Hana Saga SP05",
                                  "Hana Saga SP08 - Le 8e Hokage"])
def test_a_special_made_of_pages_is_owned_as_no_volume(komga_only, name, albums):
    """See tidy.special_name; Kavita files a name with 'SP05' among the specials."""
    import komga
    import services
    book = {"id": "1", "name": name, "url": f"/x/{name}.cbz", "media": {"pagesCount": 3}, "metadata": {"numberSort": 1}}
    kavita = [{"minNumber": 100000, "maxNumber": 100000, "chapters": [
        {"minNumber": 100000, "isSpecial": True, "files": [{"filePath": f"/x/{name}.cbz"}]}]}]
    assert services.owned_numbers(komga.volumes_of([book], "Hana Saga"), albums) == set()
    assert services.owned_numbers(kavita, albums) == set()
