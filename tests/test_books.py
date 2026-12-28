"""Books (M2): the book page and its Get button, member requests, author follows, the scan of books on disk, the
tidy of a book folder, the import that keeps one format, the free books download rules, and an old database.

Open Library, Google Books and the indexers are replaced by a small made-up catalogue (FakeCatalogue)."""
import asyncio
import json
import shutil
import sqlite3
import time
from pathlib import Path

import httpx
import pytest
from conftest import fresh_app
from fastapi.testclient import TestClient

CSRF = {"X-Lire": "1"}
TODAY = "2026-06-15"


def run(coro):
    return asyncio.run(coro)


def as_user(main, username):
    with main.db() as con:
        uid, version = con.execute("SELECT id, session_version FROM users WHERE username = ?", (username,)).fetchone()
    client = TestClient(main.app)
    client.cookies.set(main.COOKIE_PLAIN, main.make_session(uid, version))
    return client


class FakeCatalogue:
    """Works and authors as openlibrary.py and googlebooks.py hand them over."""

    def __init__(self):
        self.authors = {"OL1A": "Claire Vautrin", "OL9A": "Nora Quill"}
        self.works = {
            "OL1W": {"title": "The House of Mists", "author": "OL1A", "year": 2025,
                     "editions": {"en": "The House of Mists", "fr": "La Maison des Brumes"}},
            "OL2W": {"title": "Salt", "author": "OL1A", "year": 2024, "editions": {"en": "Salt"}},
            "OL3W": {"title": "Le Dernier Port", "author": "OL1A", "year": 2026, "editions": {"fr": "Le Dernier Port"}},
            "OL20W": {"title": "Glass", "author": "OL9A", "year": 2022, "editions": {"en": "Glass"}},
        }
        self.published = {("Le Dernier Port", "fr"): "2026-09-01"}
        self.releases = [
            {"title": "Claire Vautrin - La Maison des Brumes (2025) [EPUB]", "infoHash": "a1" * 20, "seeders": 12,
             "size": 3 * 2**20, "categories": [{"id": 7000}], "downloadUrl": "http://x/1", "indexerId": 1},
            {"title": "Claire Vautrin - The House of Mists [EPUB]", "infoHash": "a2" * 20, "seeders": 30,
             "size": 3 * 2**20, "categories": [{"id": 7000}], "downloadUrl": "http://x/2", "indexerId": 1},
            {"title": "Claire Vautrin - La Maison des Brumes [MP3]", "infoHash": "a3" * 20, "seeders": 30,
             "size": 300 * 2**20, "categories": [{"id": 7000}], "downloadUrl": "http://x/3", "indexerId": 1},
            {"title": "Claire Vautrin - La Maison des Brumes + 3 romans (Integrale) [EPUB]", "infoHash": "a4" * 20,
             "seeders": 50, "size": 9 * 2**20, "categories": [{"id": 7000}], "downloadUrl": "http://x/4",
             "indexerId": 1},
        ]

    def doc(self, ref, lang):
        w = self.works[ref]
        return {"ref": ref, "title": w["title"], "edition_title": w["editions"].get(lang),
                "edition_langs": [lang] if lang in w["editions"] else [],
                "authors": [{"ref": w["author"], "name": self.authors[w["author"]]}], "year": w["year"],
                "cover": None, "editions": len(w["editions"]), "languages": sorted(w["editions"]),
                "series": w.get("series")}

    def install(self, monkeypatch, books):
        cat = self

        async def work(ref):
            w = cat.works.get(ref)
            return w and {"ref": ref, "title": w["title"], "authors": [w["author"]], "description": "A made-up book.",
                          "cover": None, "year": w["year"], "subjects": []}

        async def editions(ref, limit=100):
            w = cat.works.get(ref)
            return w and {"total": len(w["editions"]), "langs": {lg: {"title": t, "isbn13": [], "count": 1}
                                                                for lg, t in w["editions"].items()}}

        async def work_summary(ref, lang="fr"):
            return cat.doc(ref, lang) if ref in cat.works else None

        async def author(ref):
            return {"ref": ref, "name": cat.authors[ref], "bio": "", "photo": None} if ref in cat.authors else None

        async def author_works(ref, limit=100):
            return [{"ref": r, "title": w["title"], "cover": None, "year": w["year"]} for r, w in cat.works.items()
                    if w["author"] == ref]

        async def author_newest(ref, lang="fr", limit=20):
            found = [cat.doc(r, lang) for r, w in cat.works.items() if w["author"] == ref and lang in w["editions"]]
            return sorted(found, key=lambda d: -(d["year"] or 0))

        async def search_works(q, lang="fr", limit=20):
            words = set(q.lower().split())
            return [cat.doc(r, lang) for r, w in cat.works.items()
                    if words & set(" ".join([w["title"], *w["editions"].values()]).lower().split())]

        async def search_authors(q, limit=10):
            return [{"ref": r, "name": n, "works": 3, "top_work": None} for r, n in cat.authors.items()
                    if set(q.lower().split()) & set(n.lower().split())]

        async def series_works(key, lang="fr", limit=40):
            return [cat.doc(r, lang) for r, w in cat.works.items() if (w.get("series") or {}).get("key") == key]

        async def describe(title, author="", lang=None):
            date = cat.published.get((title, lang))
            return {"title": title, "published": date, "description": ""} if date else None

        async def newest_by_author(name, lang=None, limit=20):
            return []

        async def prowlarr_many(terms, categories=None):
            return [dict(r) for r in cat.releases], 0

        for name, fn in (("work", work), ("editions", editions), ("work_summary", work_summary), ("author", author),
                         ("author_works", author_works), ("author_newest", author_newest),
                         ("search_works", search_works), ("search_authors", search_authors),
                         ("series_works", series_works)):
            monkeypatch.setattr(books.ol, name, fn)
        monkeypatch.setattr(books.gb, "describe", describe)
        monkeypatch.setattr(books.gb, "newest_by_author", newest_by_author)
        monkeypatch.setattr(books.core().svc, "prowlarr_many", prowlarr_many)


@pytest.fixture()
def bk(app_module, monkeypatch, tmp_path):
    main = app_module
    import books
    import releases_calendar as rc
    root = tmp_path / "books"
    root.mkdir()
    monkeypatch.setitem(main.KINDS["book"], "local", root)
    monkeypatch.setattr(rc, "today", lambda: TODAY)
    cat = FakeCatalogue()
    cat.install(monkeypatch, books)
    grabbed = []

    async def no_torrents(**params):
        return []

    async def fake_grab(entry, keys, user_id, lang="fr", override=False):
        titles = [entry["by_key"][k].title for k in keys]
        grabbed.append({"titles": titles, "user": user_id, "lang": lang, "folder": main.folder_for(entry, lang)})
        return {"added": titles, "skipped": [], "moved": 0, "errors": [], "folder": main.folder_for(entry, lang)}

    monkeypatch.setattr(main.svc.qbit, "torrents", no_torrents)
    monkeypatch.setattr(main, "grab_entry", fake_grab)
    main.cache.clear()
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami', 'x', 'member', 0)")
    return main, books, cat, root, grabbed


def uid(main, name):
    with main.db() as con:
        return con.execute("SELECT id FROM users WHERE username = ?", (name,)).fetchone()[0]


# ---------- The book page and its Get button ----------

def test_book_page_states_get_owned_and_no_french_edition(bk):
    main, books, cat, root, grabbed = bk
    admin = as_user(main, "admin")
    page = admin.get("/api/books/OL1W?lang=fr").json()
    assert page["title"] == "La Maison des Brumes" and page["original"] == "The House of Mists"
    assert page["ebook"]["state"] == "ready" and page["can_get"]
    assert page["ebook"]["best"]["title"] == "Claire Vautrin - La Maison des Brumes (2025) [EPUB]"  # not the box set
    assert {r["title"] for r in page["releases"]} == {"Claire Vautrin - La Maison des Brumes (2025) [EPUB]",
                                                      "Claire Vautrin - La Maison des Brumes + 3 romans (Integrale) [EPUB]"}
    assert dict(page["rejected"]) == {"wrong_medium": 1}  # the English one belongs to the English shelf
    assert [a["name"] for a in page["authors"]] == ["Claire Vautrin"] and not page["no_edition"]

    page = admin.post("/api/books/OL1W/get", json={"lang": "fr"}, headers=CSRF).json()
    assert grabbed == [{"titles": ["Claire Vautrin - La Maison des Brumes (2025) [EPUB]"], "user": uid(main, "admin"),
                        "lang": "fr", "folder": "Claire Vautrin/La Maison des Brumes"}]
    assert page["ebook"]["state"] == "wanted" and page["ebook"]["monitored"]
    s = books.row_of("OL1W", "fr")
    assert s["folder"] == "Claire Vautrin/La Maison des Brumes" and s["total"] == 1 and s["status"] == "FINISHED"

    book = root / "Claire Vautrin" / "La Maison des Brumes" / "La Maison des Brumes.epub"
    book.parent.mkdir(parents=True)
    book.write_bytes(b"PK\x03\x04 a book")
    page = admin.get("/api/books/OL1W?lang=fr").json()
    assert page["ebook"]["state"] == "owned" and page["ebook"]["file"] == "La Maison des Brumes.epub"

    en = admin.get("/api/books/OL2W?lang=fr").json()  # 'Salt' has no French edition and no French release
    assert en["no_edition"] and en["ebook"]["state"] == "none" and en["title"] == "Salt"


def test_a_book_not_out_yet_is_kept_for_its_release_day(bk):
    main, books, cat, root, grabbed = bk
    admin = as_user(main, "admin")
    cat.releases = []
    page = admin.get("/api/books/OL3W?lang=fr").json()
    assert page["ebook"]["state"] == "unreleased" and page["ebook"]["date"] == "2026-09-01"
    page = admin.post("/api/books/OL3W/get", json={"lang": "fr"}, headers=CSRF).json()
    assert page["ebook"]["state"] == "unreleased" and not grabbed
    import monitor
    s = books.row_of("OL3W", "fr")
    assert s["monitored"] and monitor.volume_rows(s["id"])[0]["release_date"] == "2026-09-01"
    assert monitor.wanted_gaps(s["id"], today=TODAY)["unreleased"] == [1]
    assert monitor.wanted_gaps(s["id"], today="2026-09-01")["missing"] == [1]  # wanted from its release day


def test_a_member_requests_a_book_and_the_approval_fetches_it_for_them(bk):
    main, books, cat, root, grabbed = bk
    member, admin = as_user(main, "ami"), as_user(main, "admin")
    page = member.get("/api/books/OL1W?lang=fr").json()
    assert not page["can_get"] and page["ebook"]["state"] == "ready"
    page = member.post("/api/books/OL1W/get", json={"lang": "fr"}, headers=CSRF).json()
    assert page["ebook"]["state"] == "requested" and not grabbed and books.row_of("OL1W", "fr") is None
    pending = admin.get("/api/admin/requests").json()["pending"]
    assert [(r["kind"], r["ref"], r["title"]) for r in pending] == [("book", "OL1W", "La Maison des Brumes")]
    res = admin.post(f"/api/admin/requests/{pending[0]['id']}/approve", headers=CSRF)
    assert res.status_code == 200, res.text
    assert grabbed and grabbed[0]["user"] == uid(main, "ami")  # the member's grab: they are told when it lands
    s = books.row_of("OL1W", "fr")
    assert s["monitored"] and s["user_id"] == uid(main, "ami")
    assert admin.get("/api/admin/requests").json()["pending"] == []


def test_book_search_lists_works_and_authors_with_their_states(bk):
    main, books, cat, root, grabbed = bk
    admin = as_user(main, "admin")
    admin.post("/api/books/OL1W/get", json={"lang": "fr"}, headers=CSRF)
    found = admin.get("/api/books/search?q=Claire Vautrin maison&lang=fr").json()
    assert [a["name"] for a in found["authors"]] == ["Claire Vautrin"]
    works = {w["ref"]: w for w in found["works"]}
    assert works["OL1W"]["title"] == "La Maison des Brumes" and works["OL1W"]["state"] == "wanted"
    assert works["OL1W"]["authors"] == ["Claire Vautrin"]  # names, ready to show


# ---------- Following an author ----------

def test_author_follow_baseline_new_books_side_books_and_late_translations(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    admin = as_user(main, "admin")
    res = admin.post("/api/books/author/OL1A/follow", json={"lang": "fr", "audiobook": True}, headers=CSRF).json()
    assert res["follow"] == {"ebook": True, "audiobook": False, "since": TODAY}  # ebook only without Audiobookshelf
    page = admin.get("/api/books/author/OL1A?lang=fr").json()
    assert page["follow"]["ebook"] and not page["follow"]["audiobook"]
    assert [w["ref"] for w in page["works"] if w["in_lang"]] == ["OL3W", "OL1W"]  # newest first
    assert [w["ref"] for w in page["works"] if not w["in_lang"]] == ["OL2W"]  # said: no French edition yet

    run(books.authors_pass())  # checked at follow time: nothing to do before tomorrow
    assert books.row_of("OL1W", "fr") is None
    with main.db() as con:
        con.execute("UPDATE author_follows SET last_check = 0")
    run(books.authors_pass())
    assert books.row_of("OL1W", "fr") is None and books.row_of("OL3W", "fr") is None  # the baseline is never fetched

    cat.works["OL4W"] = {"title": "Le Phare", "author": "OL1A", "year": 2026, "editions": {"fr": "Le Phare"}}
    cat.works["OL5W"] = {"title": "La Maison des Brumes : fiche de lecture", "author": "OL1A", "year": 2026,
                         "editions": {"fr": "La Maison des Brumes : fiche de lecture"}}
    cat.works["OL6W"] = {"title": "Old Tales", "author": "OL1A", "year": 1990, "editions": {"fr": "Contes anciens"}}
    cat.works["OL2W"]["editions"]["fr"] = "Sel"  # the French translation of a 2024 book comes out
    with main.db() as con:
        con.execute("UPDATE author_follows SET last_check = 0")
    run(books.authors_pass())
    new = books.row_of("OL4W", "fr")
    assert new and new["monitored"] and new["author_ref"] == "OL1A" and new["folder"] == "Claire Vautrin/Le Phare"
    assert books.row_of("OL2W", "fr")["title"] == "Sel"  # late translation: fetched
    assert books.row_of("OL5W", "fr") is None and books.row_of("OL6W", "fr") is None  # study guide, old backfill
    with main.db() as con:
        told = con.execute("SELECT series FROM history WHERE event = 'book_announced' ORDER BY id").fetchall()
        notes = con.execute("SELECT kind, title, link FROM notifications WHERE kind = 'book_announced' "
                            "ORDER BY id").fetchall()
    assert sorted(r[0] for r in told) == ["Le Phare", "Sel"]
    assert ("book_announced", "Le Phare", "#/livre/OL4W") in notes
    with main.db() as con:
        con.execute("UPDATE author_follows SET last_check = 0")
    run(books.authors_pass())
    with main.db() as con:  # told once only
        assert con.execute("SELECT COUNT(*) FROM history WHERE event = 'book_announced'").fetchone()[0] == 2


def test_an_author_followed_by_someone_else_stays_as_they_set_it(bk):
    main, books, *_ = bk
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at, trusted) VALUES ('noa', 'x', 'member', 0, 1)")
    admin, ami, noa = (as_user(main, name) for name in ("admin", "ami", "noa"))
    url = "/api/books/author/OL1A/follow"
    assert admin.post(url, json={"lang": "fr"}, headers=CSRF).status_code == 200

    def settings():
        return [(f["user_id"], f["ebook"], f["audiobook"], f["since"]) for f in books.follow_rows()]

    before = settings()
    res = ami.post(url, json={"lang": "fr", "ebook": False, "audiobook": True, "edit": True}, headers=CSRF)
    assert res.status_code == 200 and res.json()["follow"]["can_edit"] is False and settings() == before
    assert ami.get("/api/books/author/OL1A?lang=fr").json()["follow"]["can_edit"] is False
    refused = ami.delete(f"{url}?lang=fr", headers=CSRF)
    assert refused.status_code == 403 and "admin" in refused.json()["detail"] and settings() == before
    assert ami.post(url, json={"lang": "en"}, headers=CSRF).status_code == 200  # another language is another follow
    assert ami.delete(f"{url}?lang=en", headers=CSRF).status_code == 200 and settings() == before  # their own: theirs to end
    # Someone trusted may change it, as with a series, but not without having seen it.
    noa.post(url, json={"lang": "fr", "ebook": False, "audiobook": True}, headers=CSRF)
    assert settings() == before
    noa.post(url, json={"lang": "fr", "ebook": False, "edit": True}, headers=CSRF)
    assert [s[:3] for s in settings()] == [(before[0][0], 0, 0)]
    assert noa.delete(f"{url}?lang=fr", headers=CSRF).status_code == 200 and not settings()


def test_the_missing_books_of_a_long_series_are_all_asked_for(bk, monkeypatch):
    main, books, cat, _, _ = bk
    for n in range(1, 31):
        cat.works[f"OL{700 + n}W"] = {"title": f"The Ember Coast {n}", "author": "OL9A", "year": 2000 + n % 20,
                                      "editions": {"fr": f"La Côte des Braises {n}"},
                                      "series": {"key": "OL7S", "name": "The Ember Coast", "position": str(n)}}
    asked = []

    async def indexers(terms, categories=None):
        asked.append(terms)
        return [], 0

    monkeypatch.setattr(main.svc, "prowlarr_many", indexers)
    ami = as_user(main, "ami")
    strip = ami.get("/api/books/OL701W/series?lang=fr").json()
    missing = len(strip["missing"])
    asked.clear()
    res = ami.post("/api/books/OL701W/series/get", json={"lang": "fr"}, headers=CSRF)
    assert missing >= 29 and len(res.json()["wanted"]) == missing
    assert not asked  # the indexers are asked once the books are approved, not once per book before that


def test_a_member_following_an_author_gets_requests_not_downloads(bk):
    main, books, cat, root, grabbed = bk
    member = as_user(main, "ami")
    assert member.post("/api/books/author/OL9A/follow", json={"lang": "en"}, headers=CSRF).status_code == 200
    cat.works["OL21W"] = {"title": "Glass Harbor", "author": "OL9A", "year": 2026, "editions": {"en": "Glass Harbor"}}
    with main.db() as con:
        con.execute("UPDATE author_follows SET last_check = 0")
    run(books.authors_pass())
    assert books.row_of("OL21W", "en") is None and not grabbed
    with main.db() as con:
        rows = con.execute("SELECT kind, ref, lang, status, keys, user_id FROM requests").fetchall()
    assert rows == [("book", "OL21W", "en", "pending", "[]", uid(main, "ami"))]
    assert member.delete("/api/books/author/OL9A/follow?lang=en", headers=CSRF).json() == {"follow": None}


@pytest.mark.parametrize("how", ["deleted now", "deleted by an earlier version"])
def test_the_follow_of_a_deleted_member_downloads_nothing(bk, how):
    main, books, cat, root, grabbed = bk
    member = as_user(main, "ami")
    assert member.post("/api/books/author/OL9A/follow", json={"lang": "en"}, headers=CSRF).status_code == 200
    if how == "deleted now":
        assert as_user(main, "admin").delete(f"/api/admin/users/{uid(main, 'ami')}", headers=CSRF).status_code == 200
        assert not books.follow_rows()
    else:
        with main.db() as con:
            con.execute("DELETE FROM users WHERE username = 'ami'")
    cat.works["OL21W"] = {"title": "Glass Harbor", "author": "OL9A", "year": 2026, "editions": {"en": "Glass Harbor"}}
    with main.db() as con:
        con.execute("UPDATE author_follows SET last_check = 0")
    run(books.authors_pass())
    assert books.row_of("OL21W", "en") is None and not grabbed and not books.follow_rows()


# ---------- Books already on disk ----------

def test_scan_links_book_folders_to_their_work(bk):
    main, books, cat, root, grabbed = bk
    (root / "Claire Vautrin" / "La Maison des Brumes").mkdir(parents=True)
    (root / "Claire Vautrin" / "La Maison des Brumes" / "La Maison des Brumes.epub").write_bytes(b"PK\x03\x04")
    (root / "Someone Else" / "Unknown Book").mkdir(parents=True)
    (root / "Someone Else" / "Unknown Book" / "Unknown Book.epub").write_bytes(b"PK\x03\x04")
    (root / "Paul Ravel" / "Les Veilleurs" / "02 - Le Fleuve noir").mkdir(parents=True)
    assert books.work_folders(root) == ["Claire Vautrin/La Maison des Brumes", "Paul Ravel/Les Veilleurs/02 - Le Fleuve noir",
                                        "Someone Else/Unknown Book"]
    assert run(books.scan_library()) == 0
    s = books.row_of("OL1W", "fr")
    import monitor
    assert s and not s["monitored"] and s["folder"] == "Claire Vautrin/La Maison des Brumes"
    assert monitor.volume_rows(s["id"])[0]["has_file"] == 1
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM series_monitor WHERE kind = 'book'").fetchone()[0] == 1


def test_numbered_series_downloads_keep_three_folders(bk):
    main, *_ = bk
    t = {"category": "books", "save_path": "/data/books/Paul Ravel/Les Veilleurs/02 - Le Fleuve noir/x"}
    assert main.series_folder(t) == "Paul Ravel/Les Veilleurs/02 - Le Fleuve noir"
    t = {"category": "books", "save_path": "/data/books/Paul Ravel/Le Fleuve noir/extra"}
    assert main.series_folder(t) == "Paul Ravel/Le Fleuve noir"


def test_a_folder_holding_several_books_shows_the_one_named_like_the_work(bk):
    main, books, cat, root, grabbed = bk
    folder = "Claire Vautrin/Les Veilleurs/01 - The House of Mists"

    def owned(*names):
        work = root / folder
        shutil.rmtree(work, ignore_errors=True)
        for name in names:
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_bytes(b"PK")
        return books.disk_file("fr", folder).relative_to(work).as_posix()
    assert owned("pack/A Glass Harbour - Claire Vautrin.epub", "pack/The House of Mists - Claire Vautrin.epub",
                 "pack/The Salt Gate - Claire Vautrin.epub") == "pack/The House of Mists - Claire Vautrin.epub"
    assert owned("pack/The House of Mists 1 - The House of Mists.epub", "pack/The House of Mists 0 - Salt Gate.epub") \
        == "pack/The House of Mists 1 - The House of Mists.epub"  # a series named after its first book
    assert owned("01 - The House of Mists+2.epub", "01 - The House of Mists.epub") == "01 - The House of Mists.epub"
    french = "Claire Vautrin/La Maison des Brumes"
    for name in ("La Valse des Ombres.epub", "Brumes - Claire Vautrin.epub"):
        (root / french).mkdir(parents=True, exist_ok=True)
        (root / french / name).write_bytes(b"PK")
    assert books.disk_file("fr", french).name == "Brumes - Claire Vautrin.epub"  # "la" and "des" say nothing
    assert owned("The House of Mists.mobi", "x/book.epub") == "x/book.epub"  # the best format still comes first
    assert owned("b.epub", "a.epub") == "a.epub"  # no name says anything: the first one, as before


# ---------- Tidy and import: one file per work ----------

def test_book_tidy_names_the_file_after_its_folder_and_keeps_one_format():
    import book_tidy
    rel = "Vautrin.Maison.FRENCH.EPUB-x"
    plan = book_tidy.plan_book("Claire Vautrin/La Maison des Brumes",
                               [f"{rel}/Maison.Brumes.epub", f"{rel}/Maison.Brumes.mobi", f"{rel}/cover.jpg"],
                               {f"{rel}/Maison.Brumes.epub": "h1"}, ["epub", "azw3", "pdf"])
    assert [(m["from"], m["to"], bool(m.get("extra")), m["torrent"]) for m in plan["moves"]] == [
        (f"{rel}/Maison.Brumes.epub", "La Maison des Brumes.epub", False, "h1"),
        (f"{rel}/Maison.Brumes.mobi", f"{rel}/Maison.Brumes.mobi.extra", True, None)]
    assert plan["dirs"] == [] and plan["unmapped"] == []  # the cover stays, so does its folder
    plan = book_tidy.plan_book("Paul Ravel/Les Veilleurs/02 - Le Fleuve noir", ["x/Le.Fleuve.Noir.pdf",
                                                                                "x/Le.Fleuve.Noir.epub"], {}, ["pdf"])
    assert [m["to"] for m in plan["moves"]] == ["02 - Le Fleuve noir.pdf", "x/Le.Fleuve.Noir.epub.extra"]
    plan = book_tidy.plan_book("A/B", ["B.epub"], {}, ["epub"])
    assert plan["moves"] == [] and plan["clean"] == 1  # idempotent
    plan = book_tidy.plan_book("A/B", ["B.epub", "other/B.epub"], {}, ["epub"])
    assert [(m["from"], m["to"], m["duplicate"]) for m in plan["moves"]] == [("other/B.epub", "B+2.epub", True)]
    assert plan["dirs"] == ["other"]
    plan = book_tidy.plan_book("A/B", ["box/One.epub", "box/Two.epub", "box/Three.epub"], {}, ["epub"])
    assert plan["moves"] == [] and len(plan["unmapped"]) == 3  # a collection is left whole
    files = [{"name": "r/x.epub", "index": 0}, {"name": "r/x.mobi", "index": 1}, {"name": "r/x.azw3", "index": 2},
             {"name": "r/cover.jpg", "index": 3}, {"name": "r/y.pdf", "index": 4}]
    assert sorted(book_tidy.extra_formats(files, ["epub", "azw3", "pdf"])) == [1, 2]


@pytest.mark.parametrize("rename", [True, False])
def test_a_finished_book_download_is_imported_with_one_format(bk, monkeypatch, rename):
    """Renaming on: the book is filed as '<Title>.epub' and the other formats set aside. Renaming off: the files stay
    as downloaded, like a manga's, and the book is owned all the same."""
    main, books, cat, root, grabbed = bk
    import importer
    import settings
    work = root / "Claire Vautrin" / "La Maison des Brumes"
    rel = "Vautrin.Maison.FRENCH-x"
    (work / rel).mkdir(parents=True)
    for name in ("Maison.epub", "Maison.azw3", "Maison.pdf", "cover.jpg"):
        (work / rel / name).write_bytes(b"PK\x03\x04 " + name.encode())
    qb = {"files": [f"{rel}/Maison.epub", f"{rel}/Maison.azw3", f"{rel}/Maison.pdf", f"{rel}/cover.jpg"],
          "renamed": [], "tagged": []}
    calls = []

    async def torrents(**params):
        return [{"hash": "h1", "name": rel, "save_path": "/data/books/Claire Vautrin/La Maison des Brumes",
                 "content_path": f"/data/books/Claire Vautrin/La Maison des Brumes/{rel}", "progress": 1,
                 "state": "uploading", "category": "books", "tags": "lire,lire-b-OL1W,lire-lang-fr"}]

    async def files(h):
        return [{"name": n} for n in qb["files"]]

    async def rename_file(h, old, new):
        qb["renamed"].append((old, new))
        (work / old).rename(work / new)
        qb["files"] = [new if n == old else n for n in qb["files"]]

    async def scan_folder(folder):
        calls.append(folder)

    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(main.svc.qbit, "torrents", torrents)
    monkeypatch.setattr(main.svc.qbit, "files", files)
    monkeypatch.setattr(main.svc.qbit, "rename_file", rename_file)
    monkeypatch.setattr(main.svc.qbit, "add_tags", nothing)
    monkeypatch.setattr(main.svc.kavita, "scan_folder", scan_folder)
    monkeypatch.setattr(main.svc.kavita, "scan_library", nothing)
    monkeypatch.setattr(main.svc.kavita, "library", nothing)
    monkeypatch.setattr(importer, "ensure_covers", nothing)
    with main.db() as con:
        con.execute("INSERT INTO grabs (anilist_id, series, folder, release, info_hash, volumes, created_at, user_id) "
                    "VALUES (NULL, 'La Maison des Brumes', 'Claire Vautrin/La Maison des Brumes', 'x', 'h1', '1', 0, ?)",
                    (uid(main, "admin"),))
    settings.put({"media.rename": rename})
    importer.scan["tick"] = 1
    run(importer.scanner_pass())
    names = sorted(p.relative_to(work).as_posix() for p in work.rglob("*") if p.is_file())
    if rename:
        assert names == ["La Maison des Brumes.epub", f"{rel}/Maison.azw3.extra", f"{rel}/Maison.pdf.extra",
                         f"{rel}/cover.jpg"]
    else:
        assert names == [f"{rel}/Maison.azw3", f"{rel}/Maison.epub", f"{rel}/Maison.pdf", f"{rel}/cover.jpg"]
        assert not qb["renamed"] and books.disk_file("fr", "Claire Vautrin/La Maison des Brumes").name == "Maison.epub"
    assert calls[0] == "/books/Claire Vautrin/La Maison des Brumes"
    assert not list(work.rglob("*.cbz"))  # a book's cover is never packed as a comic
    with main.db() as con:
        link = con.execute("SELECT link FROM notifications WHERE kind = 'imported'").fetchone()
    assert link == ("#/livre/OL1W",)


# ---------- Free books: direct download rules ----------

def public(host):
    async def resolver(name):
        return {"www.gutenberg.org": ["152.19.134.47"], "files.example.org": ["93.184.216.34"],
                "intranet.example.org": ["10.0.0.5"], "mixed.example.org": ["93.184.216.34", "192.168.1.9"]}[name]
    return resolver


def transport_for(routes, seen=None):
    """A network made of `routes` (keyed by the address as written): requests arrive pinned to an IP, the name in
    their Host header and TLS server name; `seen` collects (ip, host header, sni) for each."""
    def handler(request):
        host = request.headers["host"]
        if seen is not None:
            seen.append((request.url.host, host, request.extensions.get("sni_hostname")))
        answer = routes[str(request.url.copy_with(host=host.split(":")[0]))]
        return answer() if callable(answer) else answer
    return httpx.MockTransport(handler)


EPUB = b"PK\x03\x04" + b"x" * 100


@pytest.mark.parametrize(("start", "routes", "code"), [
    ("ftp://files.example.org/a.epub", {}, "scheme"),
    ("file:///etc/passwd", {}, "scheme"),
    ("https://user:pw@files.example.org/a.epub", {}, "credentials"),
    ("http://127.0.0.1/a.epub", {}, "private_address"),
    ("http://[::1]/a.epub", {}, "private_address"),
    ("https://intranet.example.org/a.epub", {}, "private_address"),
    ("https://mixed.example.org/a.epub", {}, "private_address"),
    ("https://www.gutenberg.org/1.epub",
     {"https://www.gutenberg.org/1.epub": httpx.Response(302, headers={"location": "https://intranet.example.org/x"})},
     "private_address"),
    ("https://www.gutenberg.org/1.epub",
     {"https://www.gutenberg.org/1.epub": httpx.Response(302, headers={"location": "http://169.254.169.254/latest"})},
     "private_address"),
    ("https://www.gutenberg.org/1.epub",
     {"https://www.gutenberg.org/1.epub": httpx.Response(302, headers={"location": "/1.epub"})}, "redirects"),
    ("https://files.example.org/a.epub",
     {"https://files.example.org/a.epub": httpx.Response(200, headers={"content-length": str(10 * 2**20)},
                                                         content=EPUB)}, "too_big"),
    ("https://files.example.org/a.epub",
     {"https://files.example.org/a.epub": httpx.Response(200, content=b"PK\x03\x04" + b"x" * (3 * 2**20))}, "too_big"),
    ("https://files.example.org/a.epub",
     {"https://files.example.org/a.epub": httpx.Response(200, content=b"<html>503 Service Unavailable</html>")},
     "not_a_book"),
])
def test_free_book_downloads_refuse_what_breaks_a_rule(tmp_path, start, routes, code):
    import direct
    dest = tmp_path / "A" / "B" / "B.epub"

    async def go():
        await direct.download(start, dest, transport=transport_for(routes), resolver=public(None), max_bytes=2 * 2**20)
    with pytest.raises(direct.Refused) as err:
        run(go())
    assert err.value.code == code
    assert not dest.exists() and not list(tmp_path.rglob("*.part"))


def test_free_book_download_follows_public_redirects_and_never_overwrites(tmp_path):
    import direct
    dest = tmp_path / "Alexandre Dumas" / "Le Comte" / "Le Comte.epub"
    routes = {"https://www.gutenberg.org/ebooks/17989.epub3.images":
              httpx.Response(302, headers={"location": "https://files.example.org/cache/17989.epub"}),
              "https://files.example.org/cache/17989.epub": httpx.Response(200, content=EPUB)}

    seen = []

    async def go(target):
        return await direct.download("https://www.gutenberg.org/ebooks/17989.epub3.images", target,
                                     transport=transport_for(routes, seen), resolver=public(None))
    assert run(go(dest)) == dest and dest.read_bytes() == EPUB
    assert seen == [("152.19.134.47", "www.gutenberg.org", "www.gutenberg.org"),  # each hop to its checked address
                    ("93.184.216.34", "files.example.org", "files.example.org")]
    dest.write_bytes(b"mine")
    with pytest.raises(direct.Refused) as err:
        run(go(dest))
    assert err.value.code == "exists" and dest.read_bytes() == b"mine"
    with pytest.raises(direct.Refused) as err:
        run(go(tmp_path / "x.exe"))
    assert err.value.code == "extension"


def test_free_book_download_connects_to_the_address_it_checked(tmp_path):
    """DNS rebinding: the name resolves to a public address for the check, then to a private one. The connection
    goes to the checked address, resolved once; a host nobody checked never gets a connection."""
    import direct
    answers = [["93.184.216.34"], ["127.0.0.1"]]
    asked = []

    async def rebinding(name):
        asked.append(name)
        return answers[min(len(asked), 2) - 1]
    seen = []
    routes = {"https://files.example.org/a.epub": httpx.Response(200, content=EPUB)}
    dest = tmp_path / "A" / "A.epub"
    assert run(direct.download("https://files.example.org/a.epub", dest, transport=transport_for(routes, seen),
                               resolver=rebinding)) == dest
    assert asked == ["files.example.org"] and seen == [("93.184.216.34", "files.example.org", "files.example.org")]

    pinned = direct.PinnedTransport(transport_for(routes))
    with pytest.raises(direct.Refused) as err:
        run(pinned.handle_async_request(httpx.Request("GET", "https://files.example.org/a.epub")))
    assert err.value.code == "private_address"


def test_get_a_free_book_files_it_under_author_and_title(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    import direct

    async def by_ids(ids):
        return [{"id": 17989, "title": "Le Comte de Monte-Cristo, Tome I", "authors": ["Alexandre Dumas"],
                 "langs": ["fr"], "epub": "https://www.gutenberg.org/ebooks/17989.epub3.images", "cover": None,
                 "downloads": 5000}]

    real = direct.download

    async def download(url, dest, **kw):
        routes = {url: httpx.Response(200, content=EPUB)}
        return await real(url, dest, transport=transport_for(routes), resolver=public(None))

    async def nothing(*a, **k):
        return 3

    monkeypatch.setattr(books.gutendex, "by_ids", by_ids)
    monkeypatch.setattr(books.direct, "download", download)
    monkeypatch.setattr(main, "ensure_library", nothing)
    admin = as_user(main, "admin")
    res = admin.post("/api/books/free/17989/get", json={"lang": "fr"}, headers=CSRF)
    assert res.status_code == 200, res.text
    assert res.json()["folder"] == "Alexandre Dumas/Le Comte de Monte-Cristo, Tome I"
    assert (root / "Alexandre Dumas" / "Le Comte de Monte-Cristo, Tome I" / "Le Comte de Monte-Cristo, Tome I.epub").is_file()
    assert admin.post("/api/books/free/17989/get", json={"lang": "fr"}, headers=CSRF).status_code == 409


def test_cover_proxy_only_fetches_known_sources(bk):
    main, books, *_ = bk
    admin = as_user(main, "admin")
    assert admin.get("/api/books/cover/evil/1").status_code == 404
    assert admin.get("/api/books/cover/ol/12a").status_code == 404
    assert books.cover_path("https://covers.openlibrary.org/b/id/240727-L.jpg") == "/api/books/cover/ol?id=240727"
    assert books.cover_path("https://books.google.com/books/content?id=zyTCAlFPjgYC&printsec=frontcover") == \
        "/api/books/cover/gb?id=zyTCAlFPjgYC"
    assert books.cover_path("https://evil.example.org/x.jpg") is None


def test_a_book_cover_is_sent_as_the_webp_it_is(bk, monkeypatch):
    main, books, *_ = bk
    import io

    from PIL import Image
    art = io.BytesIO()
    Image.new("RGB", (60, 90), (200, 40, 40)).save(art, "JPEG")

    async def get(url, **k):
        assert url == "https://covers.openlibrary.org/b/id/240727-M.jpg"
        return httpx.Response(200, content=art.getvalue(), request=httpx.Request("GET", url))

    monkeypatch.setattr(main.svc.http, "get", get)
    admin = as_user(main, "admin")
    for _ in range(2):  # fetched, then from the kept thumbnail
        res = admin.get("/api/books/cover/ol/240727")
        assert res.status_code == 200 and res.headers["content-type"] == "image/webp"
        assert res.content[:4] == b"RIFF" and res.content[8:12] == b"WEBP"


# ---------- An old database ----------

def test_a_2_5_0_database_opens_with_books_on(tmp_path, monkeypatch):
    v250 = (Path(__file__).parent / "fixtures" / "db-2.5.0.sql").read_text(encoding="utf-8")
    old = sqlite3.connect(tmp_path / "lire.db")
    old.executescript(v250)
    old.close()
    main = fresh_app(monkeypatch, tmp_path)
    import books
    assert "book" in main.kinds.enabled() and main.CATEGORY_KIND["books"] == "book"
    admin = as_user(main, "admin")
    assert admin.get("/api/servarr/series").status_code == 200
    assert run(books.scan_library()) == 0  # no books folder mounted: nothing to do, no error
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM author_follows").fetchone()[0] == 0
    assert json.loads(json.dumps(run(books.discover("book")))) == {"books": True, "recent": []}
    assert time.time() > 0


# ---------- Manual import ----------

def test_manual_import_files_a_loose_book_into_its_work_folder(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    admin = as_user(main, "admin")
    admin.post("/api/books/OL1W/get", json={"lang": "fr"}, headers=CSRF)
    sid = books.row_of("OL1W", "fr")["id"]
    (root / "Claire Vautrin").mkdir()
    (root / "Claire Vautrin" / "Maison.Brumes.azw3").write_bytes(b"x" * 10)
    (root / "loose.cbz").write_bytes(b"x")

    async def nothing(*a, **k):
        return None
    monkeypatch.setattr(main.svc.kavita, "library", nothing)
    monkeypatch.setattr(main.svc.kavita, "scan_folder", nothing)
    monkeypatch.setattr(main.svc.kavita, "scan_library", nothing)
    listing = admin.get("/api/admin/manual-import").json()
    mine = [i for i in listing["items"] if i["root"] == "book:fr"]
    assert [i["path"] for i in mine] == ["Claire Vautrin/Maison.Brumes.azw3"]  # a cbz is no book of this shelf
    item = {"root": "book:fr", "path": "Claire Vautrin/Maison.Brumes.azw3", "target": {"series_id": sid}}
    plan = admin.post("/api/admin/manual-import/plan", json={"items": [item]}, headers=CSRF).json()["items"][0]
    assert plan["to"] == "Claire Vautrin/La Maison des Brumes/La Maison des Brumes.azw3" and not plan["blocked"]
    manga = {"root": "book:fr", "path": "Claire Vautrin/Maison.Brumes.azw3",
             "target": {"folder": "Berserk", "kind": "manga", "lang": "fr"}}
    assert admin.post("/api/admin/manual-import/plan", json={"items": [manga]},
                      headers=CSRF).json()["items"][0]["blocked"] == "not_book"
    report = admin.post("/api/admin/manual-import", json={"items": [item]}, headers=CSRF).json()
    assert report["moved"] == 1
    assert (root / "Claire Vautrin" / "La Maison des Brumes" / "La Maison des Brumes.azw3").is_file()


# ---------- What the automatic search and the latest uploads take ----------

def rel(title, n, seeders=9):
    return {"title": title, "infoHash": f"{n:040x}", "seeders": seeders, "size": 3 * 2**20, "categories": [{"id": 7020}],
            "downloadUrl": f"http://x/{n}", "indexerId": 1, "protocol": "torrent"}


def series_shelf(cat):
    def ser(n):
        return {"key": "OL7L", "name": "The Lantern Road", "position": n}
    cat.authors.update(OL5A="Maeve Calloway", OL7A="\u0424\u0451\u0434\u043e\u0440 \u041b\u0435\u0441\u043a\u043e\u0432", OL8A="Oliver Bowden")
    cat.works.update({
        "OL51W": {"title": "The Lantern Road", "author": "OL5A", "year": 2019, "editions": {"en": "The Lantern Road"}, "series": ser("1")},
        "OL52W": {"title": "A Crown of Reeds", "author": "OL5A", "year": 2020, "editions": {"en": "A Crown of Reeds"}, "series": ser("2")},
        "OL53W": {"title": "The Salt Gate", "author": "OL5A", "year": 2021, "editions": {"en": "The Salt Gate"}, "series": ser("3")},
        "OL71W": {"title": "The Fool", "author": "OL7A", "year": 1999, "editions": {"en": "The Fool"}},
        "OL81W": {"title": "Shadow Creed: Renaissance", "author": "OL8A", "year": 2009, "editions": {"en": "Shadow Creed: Renaissance"}},
        "OL82W": {"title": "Shadow Creed: Brotherhood", "author": "OL8A", "year": 2010, "editions": {"en": "Shadow Creed: Brotherhood"}}})


def wanted(bk, ref, releases):
    """(titles the daily search grabs, titles the latest uploads give) for one wanted book."""
    main, books, cat, root, grabbed = bk
    import monitor
    import profiles
    series_shelf(cat)
    cat.releases = releases
    grabbed.clear()
    main.cache.clear()
    s = monitor.one_series(books.ensure_row(run(books.load_book(ref)), "en", monitored=True, user_id=1)["id"])
    rss = monitor.rss_matches(s, releases, {1}, 1, profiles.profile(s["profile_id"], s["kind"]), [])
    run(monitor.search_series(s))
    return [t for g in grabbed for t in g["titles"]], [r.title for r, _ in rss]


def test_the_first_book_of_a_series_never_gets_another_one(bk):
    right = "Maeve Calloway - The Lantern Road (epub)"
    wrong = ["Maeve Calloway - The Lantern Road 02 - A Crown of Reeds (retail) (epub)", "The Lantern Road 3 - Maeve Calloway epub",
             "A Crown of Reeds (The Lantern Road) by Maeve Calloway [EPUB]", "Maeve Calloway - The Lantern Road 1-3 [EPUB]",
             "Maeve Calloway - The Lantern Road - The Salt Gate (epub)"]
    for title in wrong:
        assert wanted(bk, "OL51W", [rel(title, 1)]) == ([], []), title
    many = [rel(t, i, seeders=40) for i, t in enumerate(wrong, 2)]
    assert wanted(bk, "OL51W", [rel(right, 1, seeders=2), *many]) == ([right], [right])
    second = "The.Lantern.Road.-.A.Crown.of.Reeds.-.Maeve.Calloway.epub"
    assert wanted(bk, "OL52W", [rel(second, 1)]) == ([second], [second])


def test_the_latest_uploads_know_the_other_titles_of_the_author(bk):
    right, wrong = "Oliver Bowden - Shadow Creed: Renaissance [EPUB]", "Oliver Bowden - Shadow Creed: Brotherhood [EPUB]"
    assert wanted(bk, "OL81W", [rel(wrong, 1, 40), rel(right, 2)]) == ([right], [right])
    main, books, *_ = bk
    page = as_user(main, "admin").get("/api/books/OL81W?lang=en").json()
    assert "others" not in page["card"]


def test_an_author_the_catalogue_writes_in_another_alphabet(bk, monkeypatch):
    main, books, cat, root, grabbed = bk
    titles = [rel("Elena Bright - The Fool (epub)", 1, 40), rel("Fyodor Leskov - The Fool (epub)", 2)]
    assert wanted(bk, "OL71W", titles) == ([], [])  # nothing says whose book it is
    page = as_user(main, "admin").get("/api/books/OL71W?lang=en").json()
    assert [(r["title"], r["doubt"]) for r in page["releases"]] == [(t["title"], True) for t in titles]  # offered, marked
    assert page["ebook"]["best"] is None

    async def author(ref):
        return {"ref": ref, "name": cat.authors[ref], "alternate_names": ["Fyodor Leskov", "Leskov, F."]}
    monkeypatch.setattr(books.ol, "author", author)
    assert wanted(bk, "OL71W", titles) == ([titles[1]["title"]], [titles[1]["title"]])
    assert books.search_terms(run(books.card_for("OL71W"))) == ["The Fool leskov"]


def test_a_title_of_a_list_names_the_right_book(bk):
    main, books, cat, root, grabbed = bk
    series_shelf(cat)

    def found(title, author=""):
        return (run(books.find_work(title, author, "en")) or {}).get("ref")
    for title, ref in (("Shadow Creed: Brotherhood", "OL82W"), ("Shadow Creed: Renaissance", "OL81W"), ("Shadow Creed", None),
                       ("The Lantern Road", "OL51W"), ("A Crown of Reeds (The Lantern Road, #2)", "OL52W"),
                       ("The Lantern Road 3", None), ("The Lantern Road (The Lantern Road, #1)", "OL51W"),
                       ("The Lantern Road: A Novel", "OL51W")):
        assert found(title) == ref, title
    assert found("The Salt Gate", "Maeve Calloway") == "OL53W" and found("The Salt Gate", "Oliver Bowden") is None
    cat.works.pop("OL82W")
    assert found("Shadow Creed", "Oliver Bowden") == "OL81W"  # one book only starts so
    assert found("Shadow Creed: Brotherhood", "Oliver Bowden") is None
