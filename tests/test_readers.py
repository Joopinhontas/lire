"""The readers when something is wrong with them: a key they refuse, an account without rights, a library on another
folder or under another name, a refusal that is not a failure, an account to remove, series gone from disk."""
import asyncio
import json

import fake_abs
import httpx
import pytest
from conftest import fresh_app
from fake_kavita import install as install_kavita
from fake_komga import ADMIN_KEY, BASE, install
from test_komga import CSRF, admin, member


def run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def km(tmp_path, monkeypatch):
    """Komga alone, one manga of three volumes."""
    main = fresh_app(monkeypatch, tmp_path, KAVITA_URL="", KAVITA_API_KEY="", KOMGA_URL=BASE, KOMGA_API_KEY=ADMIN_KEY)
    fake = install(main, monkeypatch)
    story(fake, "S1", "Iron Fox")
    return main, fake


@pytest.fixture()
def kv(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path)
    fake = install_kavita(main)
    fake.add_library("Mangas", "/manga")
    return main, fake


def story(fake, sid, name, lib="LIBM", volumes=3):
    fake.add_series(sid, lib, name, [(f"{sid}b{n}", f"{name} v{n:02d}.cbz", 100) for n in range(1, volumes + 1)])


def reader(main, name="ami"):
    """A member with a twin in Komga: (client, user id, key)."""
    import komga
    key = run(komga.komga.create_user(name, "the-pass"))
    c, uid = member(main, name, komga_key=key)
    return c, uid, key


def codes(main, monkeypatch):
    """{code: params} of System > Health, on what the readers say only."""
    import system
    monkeypatch.setattr(system, "disks", lambda: [])
    main.LOOPS.clear()
    return {i["code"]: i["params"] for i in run(system.health(fresh=True))["items"]
            if i["params"].get("service") in ("kavita", "komga", "audiobookshelf")}


# ---------- Continue ----------

def test_continue_holds_the_series_of_lires_libraries_whatever_stands_elsewhere(km):
    main, fake = km
    fake.libraries.append(fake.library_dto("LIBX", "Elsewhere", "/elsewhere"))
    c, _, key = reader(main)
    uid = fake.keys[key]
    for n in range(14):  # more books in progress outside Lire than Continue has places, all more recent
        story(fake, f"X{n}", f"Other {n}", "LIBX")
        fake.set_progress(uid, f"X{n}b1", page=5, date=f"2026-05-{n + 1:02d}T10:00:00Z")
    fake.set_progress(uid, "S1b1", page=40, date="2026-04-01T10:00:00Z")
    story(fake, "S2", "Half Moon")
    fake.set_progress(uid, "S2b1", completed=True, date="2026-04-02T10:00:00Z")  # its next volume is "on deck"
    items = c.get("/api/continue").json()["series"]
    assert [i["name"] for i in items] == ["Half Moon", "Iron Fox"]  # most recently read first, started or up next
    import books
    heard = [{"name": "Heard since", "at": "2026-04-03T10:00:00Z"}, {"name": "Heard before", "at": "2026-03-01T10:00:00Z"}]
    deck = run(main.reading_deck({"reader_key": key, "reader": "komga", "role": "member"}))
    assert [i["name"] for i in books.mix_deck(deck, heard)] == ["Heard since", "Half Moon", "Iron Fox", "Heard before"]


def test_a_series_deleted_from_disk_leaves_continue(km):
    main, fake = km
    c, _, key = reader(main)
    fake.set_progress(fake.keys[key], "S1b1", page=40)
    assert len(c.get("/api/continue").json()["series"]) == 1
    fake.series["S1"]["deleted"] = True
    for n in (1, 2, 3):
        fake.books[f"S1b{n}"]["deleted"] = True
    assert c.get("/api/continue").json()["series"] == []


def test_kavita_continue_asks_each_library(kv):
    main, fake = kv
    c, _ = member(main, kavita_key="key-ami")
    fake.add_library("Elsewhere", "/elsewhere")
    fake.add_user("ami", "ami@lire.invalid")
    fake.keys["key-ami"] = 2
    book = {"id": 7, "minNumber": 1, "maxNumber": 1, "chapters": [{"id": 70, "pages": 10, "pagesRead": 4, "minNumber": 1}]}
    fake.deck = [{"id": 100 + n, "libraryId": 2, "name": f"Other {n}", "latestReadDate": "2026-05-01"} for n in range(14)]
    fake.deck.append({"id": 1, "libraryId": 1, "name": "Iron Fox", "folderPath": "/manga/Iron Fox", "pages": 10,
                      "pagesRead": 4, "latestReadDate": "2026-04-01", "volumes": [book]})
    fake.series[1] = fake.deck[-1]
    assert [i["name"] for i in c.get("/api/continue").json()["series"]] == ["Iron Fox"]


# ---------- A key the reader refuses ----------

def test_a_refused_key_is_forgotten_and_linked_again_at_the_next_sign_in(km, monkeypatch):
    main, fake = km
    c, uid, key = reader(main)
    with main.db() as con:
        con.execute("UPDATE users SET pw_hash = ? WHERE id = ?", (main.hash_password("the-pass"), uid))
    assert c.get("/api/library/S1/volumes").status_code == 200
    del fake.keys[key]  # revoked in Komga
    r = c.get("/api/library/S1/volumes")
    assert r.status_code == 409 and r.json()["error"] == "komga_refused" and "Komga" in r.json()["detail"]
    assert main.get_user_by_id(uid)["komga_key"] is None
    assert codes(main, monkeypatch)["member_unlinked"] == {"service": "komga", "names": "ami"}
    assert c.post("/api/login", json={"username": "ami", "password": "the-pass"}, headers=CSRF).status_code == 200
    again = main.get_user_by_id(uid)["komga_key"]
    assert again and fake.keys[again] == next(u for u, x in fake.users.items() if x["email"] == "ami@lire.invalid")
    assert "member_unlinked" not in codes(main, monkeypatch)


def test_signing_in_replaces_a_key_refused_since(km):
    main, fake = km
    c, uid, key = reader(main)
    run(main.link_readers(uid, "ami", "the-pass"))
    assert main.get_user_by_id(uid)["komga_key"] == key  # it works: kept
    del fake.keys[key]
    run(main.link_readers(uid, "ami", "the-pass"))
    assert main.get_user_by_id(uid)["komga_key"] not in (None, key)


def test_a_reader_that_refuses_everyone_costs_nobody_their_key(km):
    main, fake = km
    c, uid, key = reader(main)
    fake.keys.clear()  # Lire's own key too
    assert c.get("/api/library/S1/volumes").status_code == 409
    assert main.get_user_by_id(uid)["komga_key"] == key


@pytest.mark.parametrize("named", [True, False])  # Kavita 0.8.9 gives the key in its list only
def test_a_kavita_sign_in_links_the_key(kv, named):
    main, fake = kv
    fake.api_key = named
    fake.users[fake.add_user("ami", "ami@lire.invalid")]["password"] = "the-pass"
    _, uid = member(main)
    run(main.link_readers(uid, "ami", "the-pass"))
    assert main.get_user_by_id(uid)["kavita_key"] == "key-2"


def test_kavita_covers_show_whatever_way_it_takes_the_key(kv):
    main, fake = kv
    kavita = main.svc.kavita
    assert run(kavita.cover(1)) == (b"png", "image/png")
    assert all("apiKey" not in q for _, path, q, _ in fake.calls if path.startswith("/image/"))  # not in a URL for nothing
    fake.api_key = False
    assert run(kavita.cover(1)) == run(kavita.volume_cover(2)) == (b"png", "image/png")
    assert [path for _, path, _, _ in fake.calls if path.startswith("/image/")].count("/image/volume-cover") == 1


def test_a_kavita_failure_is_not_a_refused_key(kv):
    main, fake = kv
    c, uid = member(main, kavita_key="key-2")
    fake.down = True
    r = c.get("/api/library/1/volumes")
    assert r.status_code == 502 and r.json()["error"] == "kavita_down"
    assert main.get_user_by_id(uid)["kavita_key"] == "key-2"


# ---------- A refusal is not a failure ----------

def test_a_volume_not_analysed_yet_says_so(km):
    main, fake = km
    c, _, _ = reader(main)
    fake.books["S1b1"]["media"].update(status="UNKNOWN", pagesCount=0)
    r = c.post("/api/library/S1/open", json={"volumeId": "S1b1", "page": 1}, headers=CSRF)
    assert r.status_code == 409 and "Komga" in r.json()["detail"] and "error" not in r.json()
    assert c.post("/api/library/S1/open", json={"volumeId": "S1b2", "page": 1}, headers=CSRF).status_code == 200


def test_a_series_that_is_gone_is_not_a_reader_that_is_down(km):
    main, fake = km
    c, _, _ = reader(main)
    r = c.get("/api/library/GONE/details")
    assert r.status_code == 404 and r.json()["error"] == "komga_refused"

    def broken(request):
        return httpx.Response(500)
    import komga
    komga.komga.client = httpx.AsyncClient(base_url=f"{BASE}/api", transport=httpx.MockTransport(broken))
    r = c.get("/api/library/S1/details")
    assert r.status_code == 502 and r.json()["error"] == "komga_down"


# ---------- Removing a member ----------

@pytest.mark.parametrize("param", ["userId", "username"])  # Kavita 0.9.2, and before
def test_a_removed_member_loses_the_kavita_account_lire_made(kv, param):
    main, fake = kv
    fake.delete_param = param
    fake.add_user("Ami", "ami@lire.invalid")
    _, uid = member(main, kavita_key="key-2")
    assert admin(main).delete(f"/api/admin/users/{uid}", headers=CSRF).json() == {"ok": True}
    assert [u["username"] for u in fake.users.values()] == ["admin"]


def test_an_account_that_was_there_before_stays_and_the_admin_is_told(kv):
    main, fake = kv
    fake.add_user("ami", "ami@example.org")
    _, uid = member(main, kavita_key="key-2")
    out = admin(main).delete(f"/api/admin/users/{uid}", headers=CSRF).json()
    assert len(fake.users) == 2 and "Kavita" in out["note"] and "ami" in out["note"]
    _, uid = member(main, "lou")
    fake.down = True  # nobody can tell: said too
    assert "Kavita" in admin(main).delete(f"/api/admin/users/{uid}", headers=CSRF).json()["note"]


# ---------- Libraries ----------

def test_lire_makes_the_manga_and_comics_libraries_too(kv, monkeypatch, tmp_path):
    main, fake = kv
    fake.libraries.clear()
    for kind in ("manga", "comics"):
        monkeypatch.setitem(main.KINDS[kind], "local", tmp_path / kind)
    assert not run(main.ensure_library(main.shelf("manga"))) and not fake.created  # folder not mounted
    for kind in ("manga", "comics"):
        (tmp_path / kind).mkdir()
        assert run(main.ensure_library(main.shelf(kind)))
    assert [(b["name"], b["type"], b["folders"], b["metadataProvider"]) for b in fake.created] == [
        ("Mangas", 0, ["/manga"], 3), ("Comics & BD", 1, ["/comics"], 4)]


def test_a_library_of_another_name_on_the_same_folder_is_never_doubled(km, monkeypatch, tmp_path):
    main, fake = km
    fake.libraries[0]["name"] = "My manga"
    monkeypatch.setitem(main.KINDS["manga"], "local", tmp_path / "manga")
    (tmp_path / "manga").mkdir()
    entry = {"kind": "manga", "by_key": {}}
    for lang in ("fr", "en"):  # the other languages would copy the library that is missing
        with pytest.raises(main.HTTPException) as caught:
            run(main.grab_entry(entry, [], 1, lang))
        assert caught.value.status_code == 409 and "My manga" in caught.value.detail
    assert [lib["name"] for lib in fake.libraries] == ["My manga", "Comics & BD"]
    assert codes(main, monkeypatch)["library_unnamed"] == {
        "service": "komga", "library": "Mangas", "path": "/manga", "found": "My manga (/manga)"}


def test_no_library_and_nothing_to_show_is_no_problem(km, monkeypatch, tmp_path):
    main, fake = km
    fake.libraries.clear()
    monkeypatch.setitem(main.KINDS["manga"], "local", tmp_path / "manga")
    monkeypatch.setitem(main.KINDS["comics"], "local", tmp_path / "comics")
    (tmp_path / "manga").mkdir()
    assert not codes(main, monkeypatch)  # made with the first download
    (tmp_path / "manga/Iron Fox").mkdir()
    assert codes(main, monkeypatch)["library_unnamed"]["library"] == "Mangas"


def test_a_library_on_another_path_is_said_and_still_scanned(km, monkeypatch):
    main, fake = km
    import komga
    assert not codes(main, monkeypatch)
    run(komga.komga.scan_folder("/manga/Iron Fox"))
    assert fake.scans == ["LIBM"]
    fake.libraries[0]["root"] = "/data/manga"
    komga.komga.libraries.clear()
    assert codes(main, monkeypatch)["library_root"] == {
        "service": "komga", "library": "Mangas", "path": "/manga", "found": "/data/manga"}
    run(komga.komga.scan_folder("/manga/Iron Fox"))
    assert fake.scans == ["LIBM", "LIBM"]
    main._shelved.clear()
    assert run(main.shelved_folders("manga")) is None  # "cannot tell", never "not there yet"
    import tidy
    with pytest.raises(httpx.HTTPError):  # nor is there "no progress to keep": the folder is not tidied
        run(tidy.snapshot(main.shelf("manga"), "Iron Fox"))
    fake.libraries[0]["root"] = "/"  # a library on a folder above holds it
    assert not codes(main, monkeypatch)


def test_kavita_scans_the_library_when_its_path_is_another(kv):
    main, fake = kv
    run(main.svc.kavita.scan_folder("/manga/Iron Fox"))
    fake.libraries[0]["folders"] = ["/data/manga"]
    main.svc.kavita.libraries.clear()
    run(main.svc.kavita.scan_folder("/manga/Iron Fox"))
    assert fake.scans == ["/manga/Iron Fox", 1]


def test_a_library_deleted_and_made_again_is_found_again(kv, monkeypatch):
    main, fake = kv
    kavita = main.svc.kavita
    assert run(kavita.library("Mangas")) == 1
    fake.libraries.clear()
    fake.add_library("Mangas", "/manga", lid=9)
    monkeypatch.setattr(main.svc, "LIBRARY_TTL", -1)
    assert run(kavita.library("Mangas")) == 9
    fake.libraries.clear()
    assert not run(kavita.library("Mangas"))


def test_a_folder_kavita_cannot_see_gets_no_library(kv, monkeypatch, tmp_path):
    main, fake = kv
    monkeypatch.setitem(main.KINDS["book"], "local", tmp_path / "books")
    (tmp_path / "books").mkdir()
    refused = []
    assert not run(main.ensure_library(main.shelf("book", "en"), refused)) and not fake.created
    assert refused == []  # nothing said by Kavita: the "mount it" message is the one shown
    fake.folders.add("/books-lang/en")
    assert run(main.ensure_library(main.shelf("book", "en"))) and fake.created[0]["folders"] == ["/books-lang/en"]


def test_magazine_issues_are_not_named_after_their_pdf(kv, monkeypatch, tmp_path):
    main, fake = kv
    for kind in ("magazine", "book"):
        monkeypatch.setitem(main.KINDS[kind], "local", tmp_path / kind)
        (tmp_path / kind).mkdir()
        run(main.ensure_library(main.shelf(kind)))
    assert [b["enableMetadata"] for b in fake.created] == [False, True]  # an EPUB says its author and its series


def test_owned_volumes_are_never_guessed_when_the_kavita_search_fails(kv):
    main, fake = kv
    kavita = main.svc.kavita
    volume = {"id": 7, "minNumber": 1, "maxNumber": 2, "chapters": [{"id": 70, "pages": 10, "minNumber": 1}]}
    fake.series[1] = {"id": 1, "libraryId": 1, "name": "Iron Fox", "volumes": [volume]}
    assert run(kavita.owned_volumes(["Iron Fox", ""], "Mangas")) == ({1, 2}, {1: "Iron Fox"})
    assert run(kavita.owned_volumes(["Half Moon"], "Mangas")) == (set(), {})  # nothing found is an answer
    fake.search_down = True
    with pytest.raises(httpx.HTTPError):  # no answer is not "nothing owned": it would all be fetched again
        run(kavita.owned_volumes(["Iron Fox"], "Mangas"))


def test_owned_volumes_are_never_guessed_when_komga_fails(km):
    main, fake = km
    import komga
    assert run(komga.komga.owned_volumes(["Iron Fox"], "Mangas"))[0] == {1, 2, 3}
    assert run(komga.komga.owned_volumes(["Half Moon"], "Mangas")) == (set(), {})

    def broken(request):
        return httpx.Response(500) if request.url.path.endswith("/list") else fake.handler(request)
    komga.komga.client = httpx.AsyncClient(base_url=f"{BASE}/api", transport=httpx.MockTransport(broken))
    with pytest.raises(httpx.HTTPError):
        run(komga.komga.owned_volumes(["Iron Fox"], "Mangas"))


def test_import_reads_a_library_past_a_thousand_series(km, monkeypatch):
    main, fake = km
    import monitor
    fake.series.clear()
    fake.books.clear()
    for n in range(1100):
        story(fake, f"C{n}", f"Tale {n}", "LIBC", volumes=1)
    run(monitor.import_library())
    assert len(monitor.series_rows()) == 1100
    del fake.series["C0"]
    run(monitor.import_library())
    assert len(monitor.series_rows()) == 1099


# ---------- Rights ----------

def test_a_reader_account_without_rights_is_said_in_health_and_in_settings(km, monkeypatch):
    main, fake = km
    fake.users["UADMIN"]["roles"] = ["PAGE_STREAMING"]
    assert codes(main, monkeypatch) == {"not_admin": {"service": "komga"}}
    test = admin(main).post("/api/admin/settings/test/komga", headers=CSRF,
                            json={"url": BASE, "secret": ADMIN_KEY}).json()
    assert not test["ok"] and test["detail"] == "not_admin"
    fake.users["UADMIN"]["roles"] = ["ADMIN"]
    ask = {"url": BASE, "secret": ADMIN_KEY}
    assert admin(main).post("/api/admin/settings/test/komga", headers=CSRF, json=ask).json()["ok"]
    fake.libraries[0]["root"] = "/data/manga"
    test = admin(main).post("/api/admin/settings/test/komga", headers=CSRF, json=ask).json()
    assert not test["ok"] and test["detail"] == "library_root" and test["params"]["found"] == "/data/manga"


def test_a_kavita_key_without_rights_is_said(kv, monkeypatch):
    main, fake = kv
    assert run(main.svc.kavita.probe()) == {"state": "ok", "admin": True, "libraries": {"Mangas": ["/manga"]}}
    fake.users[1]["roles"] = ["Login"]
    assert codes(main, monkeypatch) == {"not_admin": {"service": "kavita"}}


# ---------- Audiobookshelf ----------

def test_an_audiobookshelf_library_lire_did_not_make_keeps_its_settings(app_module, monkeypatch, tmp_path):
    main = app_module
    import abs as audiobookshelf
    work = tmp_path / "books/Jane Doe/Quiet River"
    work.mkdir(parents=True)
    (work / "Quiet River.epub").write_bytes(b"PK\x03\x04")
    fake = fake_abs.install(monkeypatch, disk={"/books": str(tmp_path / "books")})
    fake.libraries["mine"] = {"id": "mine", "name": "Audiobooks", "folders": [{"fullPath": "/books"}],
                              "mediaType": "book", "settings": {"audiobooksOnly": False}}
    sh = main.shelf("audiobook")
    lib = run(audiobookshelf.scan_shelf(sh))
    assert lib == "mine" and fake.libraries["mine"]["settings"] == {"audiobooksOnly": False}
    assert len(fake.items) == 1 and run(audiobookshelf.item_of(sh, "Jane Doe/Quiet River")) is None  # an ebook only
    probe = run(audiobookshelf.client.probe())
    assert probe["admin"] and audiobookshelf.library_problems(probe["libraries"]) == []
    for elsewhere in ("/audio", "/books/Jane Doe", "/"):  # its items are named from its own folder
        fake.libraries["mine"]["folders"] = [{"fullPath": elsewhere}]
        found = audiobookshelf.library_problems(run(audiobookshelf.client.probe())["libraries"])
        assert [code for code, _ in found] == ["library_root"]
    uid = fake.add_user("reader", None)
    fake.key_of = uid
    assert run(audiobookshelf.client.probe())["admin"] is False


def test_the_words_of_every_new_problem_exist_in_every_language(app_module):
    from pathlib import Path
    root = Path(app_module.__file__).parent
    for name in ("de", "es", "it", "pt"):
        words = json.loads((root / f"locales/{name}.json").read_text())
        page = (root / f"static/lang-{name}.js").read_text()
        for code in ("not_admin", "library_unnamed", "library_root", "member_unlinked"):
            assert f"ops.health.{code}" in page and f"ops.health.{code}.fix" in page, (name, code)
            assert code in json.dumps(words), (name, code)
