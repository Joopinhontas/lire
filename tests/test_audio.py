"""Audiobooks (M3): the audiobook tile of the book page, Audiobookshelf (libraries, scans, Audible match, accounts
made on single sign-on, listening progress in Continue, the health check of its sign-on), and the free LibriVox
audiobooks. Without Audiobookshelf every audio control stays hidden.

Audiobookshelf is the in-memory FakeAbs (fake_abs.py); the catalogue and indexers are test_books' FakeCatalogue."""
import asyncio
from pathlib import Path

import httpx
import pytest
from conftest import fresh_app
from fastapi.testclient import TestClient
import test_books
from test_books import CSRF, as_user, uid  # noqa: F401

import fake_abs

bk = test_books.bk  # the books fixture: made-up catalogue, books folder, grabs recorded

W = "Claire Vautrin/La Maison des Brumes"
AUDIBLE = [{"title": "La Maison des Brumes", "author": "Claire Vautrin", "narrator": "Léa Fontaine", "asin": "B0TEST1234",
            "duration": 545, "abridged": False, "series": [], "publishedYear": "2025", "language": "french"},
           {"title": "Autre chose", "author": "X", "narrator": "Y", "asin": "B0OTHER000", "duration": 60}]
AUDIO_RELEASE = {"title": "Claire Vautrin - La Maison des Brumes [Livre audio MP3 64k]", "infoHash": "b1" * 20,
                 "seeders": 9, "size": 350 * 2**20, "categories": [{"id": 3030}], "downloadUrl": "http://x/9",
                 "indexerId": 1}


def run(coro):
    return asyncio.run(coro)


def settled(books, coro):
    """Run `coro`, then let the background matches of Audiobookshelf it started finish (same event loop)."""
    async def go():
        out = await coro
        await asyncio.gather(*list(books._tasks))
        return out
    return run(go())


# ---------- Without Audiobookshelf: nothing audio shows ----------

def test_without_audiobookshelf_every_audio_control_is_hidden(bk):
    main, books, cat, root, grabbed = bk
    cat.releases.append(dict(AUDIO_RELEASE))
    admin = as_user(main, "admin")
    page = admin.get("/api/books/OL1W?lang=fr").json()
    assert page["audiobook"] is None and page["ebook"]["state"] == "ready"
    assert admin.get("/api/books/author/OL1A?lang=fr").json()["audiobooks"] is False
    res = admin.post("/api/books/OL1W/get", json={"lang": "fr", "format": "audiobook"}, headers=CSRF)
    assert res.status_code == 409 and not grabbed
    assert admin.get("/api/books/free/audio?lang=fr").json()["shown"] is False
    assert [p["name"] for p in admin.get("/api/profiles").json()["profiles"]] == ["Standard", "Ebook", "Magazine"]
    assert admin.post("/api/books/OL1W/get", json={"lang": "fr", "format": "vinyl"}, headers=CSRF).status_code == 422


# ---------- The audiobook tile ----------

def test_audiobook_tile_get_owned_then_listen_in_audiobookshelf(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    fake = fake_abs.install(monkeypatch, disk={"/books": str(root)})
    fake.audible["La Maison des Brumes"] = AUDIBLE
    monkeypatch.setattr(books, "MATCH_GAP", 0)
    cat.releases.append(dict(AUDIO_RELEASE))
    admin = as_user(main, "admin")
    page = admin.get("/api/books/OL1W?lang=fr").json()
    audio = page["audiobook"]
    assert audio["state"] == "ready" and audio["best"]["title"] == AUDIO_RELEASE["title"]
    assert audio["narrator"] == "Léa Fontaine" and audio["minutes"] == 545  # Audible, through Audiobookshelf
    assert page["ebook"]["best"]["title"].endswith("[EPUB]")  # each tile reads releases as its own medium
    assert [r["title"] for r in audio["releases"]] == [AUDIO_RELEASE["title"]]

    page = admin.post("/api/books/OL1W/get", json={"lang": "fr", "format": "audiobook"}, headers=CSRF).json()
    assert grabbed[-1]["titles"] == [AUDIO_RELEASE["title"]] and grabbed[-1]["folder"] == W
    assert page["audiobook"]["state"] == "wanted" and page["ebook"]["state"] == "ready"  # the ebook is untouched
    row = books.row_of("OL1W", "fr", "audiobook")
    assert row["monitored"] and row["folder"] == W and books.row_of("OL1W", "fr") is None

    work = root / W
    work.mkdir(parents=True)
    (work / "La Maison des Brumes.m4b").write_bytes(b"\x00\x00\x00\x20ftypM4B ")
    page = admin.get("/api/books/OL1W?lang=fr").json()
    assert page["audiobook"]["state"] == "owned" and page["audiobook"]["listen"] is None  # not scanned yet
    assert page["ebook"]["state"] == "ready"  # an audiobook is not the ebook

    settled(books, books.audio_imported(main.shelf("audiobook", "fr"), W))
    item = next(iter(fake.items.values()))
    assert item["relPath"] == W and fake.matched == [(item["id"], {
        "provider": "audible.fr", "title": "La Maison des Brumes", "author": "Claire Vautrin",
        "overrideDefaults": False, "asin": "B0TEST1234"})]
    page = admin.get("/api/books/OL1W?lang=fr").json()
    assert page["audiobook"]["listen"] == f"https://listen.example/item/{item['id']}"
    assert page["audiobook"]["files"] == 1 and page["audiobook"]["formats"] == ["M4B"]
    for n in (1, 2, 3):  # a book in tracks: the tile counts them ("3 tracks, MP3, M4B" on the page)
        (work / f"CD1/{n:02d}.mp3").parent.mkdir(exist_ok=True)
        (work / f"CD1/{n:02d}.mp3").write_bytes(b"ID3" + b"x" * 64)
    audio = admin.get("/api/books/OL1W?lang=fr").json()["audiobook"]
    assert audio["files"] == 4 and audio["formats"] == ["M4B", "MP3"]


def test_an_epub_only_folder_is_not_an_audiobookshelf_item(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    fake = fake_abs.install(monkeypatch, disk={"/books": str(root)})
    (root / W).mkdir(parents=True)
    (root / W / "La Maison des Brumes.epub").write_bytes(b"PK\x03\x04")
    run(books.audio_imported(main.shelf("audiobook", "fr"), W))
    assert fake.items == {}  # audiobooksOnly: the library skips ebook-only folders


def test_a_member_asks_for_the_audiobook_and_the_approval_wants_it(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    fake_abs.install(monkeypatch, disk={"/books": str(root)})
    cat.releases.append(dict(AUDIO_RELEASE))
    member, admin = as_user(main, "ami"), as_user(main, "admin")
    page = member.post("/api/books/OL1W/get", json={"lang": "fr", "format": "audiobook"}, headers=CSRF).json()
    assert page["audiobook"]["state"] == "requested" and page["ebook"]["state"] == "ready" and not grabbed
    pending = admin.get("/api/admin/requests").json()["pending"]
    assert [(r["kind"], r["ref"]) for r in pending] == [("audiobook", "OL1W")]
    assert admin.post(f"/api/admin/requests/{pending[0]['id']}/approve", headers=CSRF).status_code == 200
    assert grabbed and grabbed[0]["titles"] == [AUDIO_RELEASE["title"]] and grabbed[0]["user"] == uid(main, "ami")
    assert books.row_of("OL1W", "fr", "audiobook")["monitored"]


def test_following_an_author_with_audiobooks_wants_both_formats(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    fake_abs.install(monkeypatch, disk={"/books": str(root)})
    admin = as_user(main, "admin")
    assert admin.get("/api/books/author/OL1A?lang=fr").json()["audiobooks"] is True
    res = admin.post("/api/books/author/OL1A/follow", json={"lang": "fr", "audiobook": True}, headers=CSRF).json()
    assert res["follow"]["audiobook"] is True
    cat.works["OL4W"] = {"title": "Le Phare", "author": "OL1A", "year": 2026, "editions": {"fr": "Le Phare"}}
    with main.db() as con:
        con.execute("UPDATE author_follows SET last_check = 0")
    run(books.authors_pass())
    ebook, audio = books.row_of("OL4W", "fr"), books.row_of("OL4W", "fr", "audiobook")
    assert ebook["monitored"] and audio["monitored"] and ebook["folder"] == audio["folder"] == "Claire Vautrin/Le Phare"


def test_the_scan_of_the_books_folder_makes_an_audiobook_row_for_audio_files(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    fake_abs.install(monkeypatch, disk={"/books": str(root)})
    (root / W / "CD1").mkdir(parents=True)
    (root / W / "CD1" / "01.mp3").write_bytes(b"ID3 x")
    (root / W / "La Maison des Brumes.epub").write_bytes(b"PK\x03\x04")
    run(books.scan_library())
    audio, ebook = books.row_of("OL1W", "fr", "audiobook"), books.row_of("OL1W", "fr")
    assert audio and ebook and audio["folder"] == ebook["folder"] == W and not audio["monitored"]


# ---------- Accounts and listening ----------

@pytest.fixture()
def sso(tmp_path, monkeypatch):
    books_dir = tmp_path / "books"
    books_dir.mkdir()
    main = fresh_app(monkeypatch, tmp_path / "state", OIDC_ISSUER="https://id.example", OIDC_CLIENT_ID="lire",
                     OIDC_CLIENT_SECRET="s", PUBLIC_URL="https://lire.example", LIBRARY_BOOKS_DIR=str(books_dir))
    main._oidc_meta.update(authorization_endpoint="https://id.example/authorize",
                           token_endpoint="https://id.example/token", userinfo_endpoint="https://id.example/userinfo")
    fake = fake_abs.install(monkeypatch, disk={"/books": str(books_dir)})

    class Answer:
        def __init__(self, data):
            self._data, self.status_code = data, 200

        def json(self):
            return self._data

        def raise_for_status(self):
            return None

    async def fake_post(url, **kw):
        return Answer({"access_token": "at"})

    async def no_komga(*a, **k):
        return None

    monkeypatch.setattr(main.svc.http, "post", fake_post)
    monkeypatch.setattr(main, "komga_twin", no_komga)

    def sign_in(sub, username, email, verified=True):
        async def fake_get(url, **kw):
            return Answer({"sub": sub, "preferred_username": username, "email": email, "email_verified": verified})
        monkeypatch.setattr(main.svc.http, "get", fake_get)
        c = TestClient(main.app, base_url="https://lire.example", follow_redirects=False)
        start = c.get("/api/auth/oidc/start")
        state = dict(p.split("=", 1) for p in start.headers["location"].split("?", 1)[1].split("&"))["state"]
        c.get("/api/auth/oidc/callback", params={"code": "x", "state": state})
        return c, c.get("/api/session").json()["user"]
    return main, fake, sign_in


def abs_id(main, username):
    with main.db() as con:
        return con.execute("SELECT abs_id FROM users WHERE username = ?", (username,)).fetchone()[0]


def test_single_sign_on_makes_a_listener_twin_only_for_a_verified_email(sso):
    main, fake, sign_in = sso
    sign_in("sub-lucas", "Lucas", "Lucas@Example.org")
    made = abs_id(main, "Lucas")
    twin = fake.users[made]
    assert twin["email"] == "lucas@example.org" and twin["type"] == "user"
    assert twin["permissions"]["delete"] is False and twin["permissions"]["accessAllLibraries"] is False
    lib = next(iter(fake.libraries.values()))
    assert twin["librariesAccessible"] == [lib["id"]]  # the library is made for it, on the books folder

    sign_in("sub-mia", "Mia", "mia@example.org", verified=False)
    assert abs_id(main, "Mia") is None and not [u for u in fake.users.values() if u["username"] == "Mia"]

    theirs = fake.add_user("nora-own", "nora@example.org")  # Nora already listens there: her account is used
    sign_in("sub-nora", "Nora", "nora@example.org")
    assert abs_id(main, "Nora") is None and len([u for u in fake.users.values() if u["email"] == "nora@example.org"]) == 1

    admin = as_user(main, "admin")
    for name in ("Lucas", "Nora"):
        with main.db() as con:
            user_id = con.execute("SELECT id FROM users WHERE username = ?", (name,)).fetchone()[0]
        assert admin.delete(f"/api/admin/users/{user_id}", headers=CSRF).status_code == 200
    assert made not in fake.users and theirs in fake.users  # only the account Lire made goes with the person


def test_continue_mixes_reading_and_listening_most_recent_first(sso, monkeypatch):
    main, fake, sign_in = sso
    c, _ = sign_in("sub-lucas", "Lucas", "lucas@example.org")
    twin = abs_id(main, "Lucas")
    work = Path(fake.disk["/books"]) / W
    work.mkdir(parents=True)
    (work / "La Maison des Brumes.m4b").write_bytes(b"x")
    lib = next(iter(fake.libraries.values()))
    fake.scan(lib["id"])
    item = next(iter(fake.items.values()))
    fake.listen(twin, item["id"], current=1800, duration=7200, at_ms=1_767_000_000_000)  # between the two reads

    async def deck(user):
        return [{"id": 1, "name": "Berserk", "kind": "manga", "at": "2026-01-01T10:00:00Z", "progress": {}},
                {"id": 2, "name": "Asterix", "kind": "comics", "at": "2025-06-01T10:00:00", "progress": {}}]
    monkeypatch.setattr(main, "reading_deck", deck)
    cards = c.get("/api/continue").json()["series"]
    assert [x["name"] for x in cards] == ["Berserk", "La Maison des Brumes", "Asterix"]
    heard = cards[1]
    assert heard["listen"] and heard["seconds_left"] == 5400 and heard["ratio"] == 0.25
    assert heard["url"] == f"https://listen.example/item/{item['id']}"
    assert heard["cover"] == f"/api/books/listen/cover?id={item['id']}"
    assert c.get(heard["cover"]).headers["content-type"] == "image/webp"
    fake.down = True  # Audiobookshelf down: the reading cards still show
    from importlib import import_module
    import_module("abs")._cache.clear()
    assert [x["name"] for x in c.get("/api/continue").json()["series"]] == ["Berserk", "Asterix"]


def test_health_warns_when_audiobookshelf_does_not_match_accounts_by_email(sso, monkeypatch):
    main, fake, _ = sso
    import system

    async def others(name):
        return {"state": "ok"}
    real = system.probe

    async def probe(name):
        return await real(name) if name == "audiobookshelf" else await others(name)
    monkeypatch.setattr(system, "probe", probe)
    fake.match_existing_by = "username"
    codes = [i["code"] for i in run(system.health(fresh=True))["items"]]
    assert "abs_match" in codes
    fake.match_existing_by = "email"
    assert "abs_match" not in [i["code"] for i in run(system.health(fresh=True))["items"]]
    fake.down = True
    items = run(system.health(fresh=True))["items"]
    assert {"level": "error", "code": "service_down", "params": {"service": "audiobookshelf", "err": "HTTPStatusError"}} \
        in items or any(i["code"] == "service_down" and i["params"]["service"] == "audiobookshelf" for i in items)


def test_settings_test_button_reaches_audiobookshelf(sso):
    main, fake, _ = sso
    admin = as_user(main, "admin")
    res = admin.post("/api/admin/settings/test/audiobookshelf", json={"url": fake_abs.BASE, "secret": fake_abs.KEY},
                     headers=CSRF).json()
    assert res["ok"] and "2.38.0" in str(res)
    res = admin.post("/api/admin/settings/test/audiobookshelf", json={"url": fake_abs.BASE, "secret": "wrong"},
                     headers=CSRF).json()
    assert not res["ok"]


# ---------- Free audiobooks (LibriVox) ----------

TOUR = {"id": 486, "title": "Tour du monde en quatre-vingts jours", "ia": "tour_du_monde_en_80_jours_librivox",
        "cover": "https://archive.org/services/img/tour_du_monde_en_80_jours_librivox", "authors": ["Jules Verne"],
        "lang": "fr", "zip": "https://archive.org/compress/x", "rss": None, "page": None, "seconds": 29121, "year": 1872,
        "sections": 2, "readers": ["Faris"],
        "tracks": [{"n": 1, "title": "01 - Dans lequel Phileas Fogg", "url": "https://www.archive.org/download/t/1.mp3",
                    "seconds": 723},
                   {"n": 2, "title": "02 - Où Passepartout", "url": "https://www.archive.org/download/t/2.mp3",
                    "seconds": 584}]}


def test_a_free_audiobook_is_downloaded_track_by_track_then_scanned(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    fake = fake_abs.install(monkeypatch, disk={"/books": str(root)})
    monkeypatch.setattr(books, "MATCH_GAP", 0)
    import direct
    fetched = []

    async def download(url, dest, *, exts=(".epub",), max_bytes=0, **kw):
        assert exts == (".mp3",) and max_bytes == direct.MAX_AUDIO_BYTES  # the checked path of direct.py
        assert dest.parent.name.startswith(".lire-librivox-")  # never visible before the end
        fetched.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"ID3 track")
        return dest

    async def by_id(lid):
        return dict(TOUR) if lid == 486 else None
    monkeypatch.setattr(direct, "download", download)
    monkeypatch.setattr(books.librivox, "by_id", by_id)
    user = main.get_user_by_id(uid(main, "admin"))
    sh = main.shelf("audiobook", "fr")
    folder = books.free_audio_folder(TOUR)
    books._audio_jobs[486] = {"state": "downloading"}
    assert settled(books, books.download_free_audio(TOUR, sh, folder, user)) is True
    work = root / folder
    assert folder == "Jules Verne/Tour du monde en quatre-vingts jours"
    assert sorted(p.name for p in work.iterdir()) == ["01 - Dans lequel Phileas Fogg.mp3", "02 - Où Passepartout.mp3"]
    assert len(fetched) == 2 and books._audio_jobs[486]["state"] == "done"
    assert [it["relPath"] for it in fake.items.values()] == [folder]
    admin = as_user(main, "admin")
    assert admin.post("/api/books/free/audio/486/get", json={"lang": "fr"}, headers=CSRF).status_code == 409  # owned
    assert admin.post("/api/books/free/audio/999/get", json={"lang": "fr"}, headers=CSRF).status_code == 404


def test_a_failed_free_audiobook_leaves_nothing_behind(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    fake_abs.install(monkeypatch, disk={"/books": str(root)})
    import direct

    async def download(url, dest, **kw):
        if url.endswith("2.mp3"):
            raise direct.Refused("too_big")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"ID3 track")
        return dest
    monkeypatch.setattr(direct, "download", download)
    user = main.get_user_by_id(uid(main, "admin"))
    folder = books.free_audio_folder(TOUR)
    books._audio_jobs[486] = {"state": "downloading"}
    assert run(books.download_free_audio(TOUR, main.shelf("audiobook", "fr"), folder, user)) is False
    assert not (root / folder).exists() and not (root / "Jules Verne").exists()
    assert books._audio_jobs[486] == {"state": "failed", "error": "too_big", "done": 1}


def test_the_free_audiobooks_row_reads_librivox_by_popular_authors(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    fake_abs.install(monkeypatch, disk={"/books": str(root)})

    async def popular(lang):
        return [{"id": 1, "title": "Les Misérables", "authors": ["Victor Hugo"]},
                {"id": 2, "title": "Le Tour du monde", "authors": ["Jules Verne"]}]

    async def search(title="", author="", lang=None, limit=20):
        return [dict(TOUR)] if author == "Jules Verne" else []
    monkeypatch.setattr(books.gutendex, "popular", popular)
    monkeypatch.setattr(books.librivox, "search", search)
    run(books.fetch_free_audio("fr"))
    row = as_user(main, "admin").get("/api/books/free/audio?lang=fr").json()
    assert row["shown"] and not row["loading"]
    assert row["books"] == [{"id": 486, "title": TOUR["title"], "authors": ["Jules Verne"],
                             "cover": "/api/books/cover/ia?id=tour_du_monde_en_80_jours_librivox", "minutes": 485,
                             "owned": False, "state": None}]


def test_librivox_tracks_come_from_the_extended_record(monkeypatch, app_module):
    import librivox
    import meta

    async def get_json(url, params=None, **kw):
        assert params["extended"] == 1 and params["id"] == 486
        return {"books": [{"id": "486", "title": "Tour du monde", "language": "French", "num_sections": "2",
                           "url_zip_file": "https://archive.org/compress/tour_librivox/formats=64KBPS MP3&file=/x.zip",
                           "authors": [{"first_name": "Jules", "last_name": "Verne"}], "totaltimesecs": 1307,
                           "sections": [
                               {"section_number": "1", "title": "01 - Un", "playtime": "723",
                                "listen_url": "https://www.archive.org/download/tour_librivox/tour_01_64kb.mp3",
                                "readers": [{"display_name": "Faris"}]},
                               {"section_number": "2", "title": "02 - Deux", "playtime": "584",
                                "listen_url": "http://insecure.example/2.mp3", "readers": []}]}]}
    monkeypatch.setattr(meta, "get_json", get_json)
    found = run(librivox.by_id(486))
    assert found["ia"] == "tour_librivox" and found["cover"] == "https://archive.org/services/img/tour_librivox"
    assert [t["url"] for t in found["tracks"]] == ["https://www.archive.org/download/tour_librivox/tour_01_64kb.mp3"]
    assert found["readers"] == ["Faris"] and found["lang"] == "fr"


def test_an_audiobookshelf_error_never_leaks_its_key(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    fake = fake_abs.install(monkeypatch, disk={"/books": str(root)})
    fake.down = True
    import importlib
    client = importlib.import_module("abs").client
    with pytest.raises(httpx.HTTPError) as caught:
        run(client.items("x"))
    assert fake_abs.KEY not in str(caught.value) and fake_abs.BASE not in str(caught.value)
