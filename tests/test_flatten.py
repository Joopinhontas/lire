"""Audiobooks (M3): a release's files are lifted into the work folder, the way Audiobookshelf reads one book per
folder. A single m4b is named after the work, an MP3 folder and CD folders keep their track names, an ebook that
came with them joins the work (or is set aside when the work already has one), and files a torrent holds move
through the download client. The import of a grabbed audiobook does it end to end, and only when renaming is on."""
import asyncio

import pytest
import test_books
from test_books import CSRF, as_user, uid  # noqa: F401

import fake_abs

bk = test_books.bk  # the books fixture: made-up catalogue, books folder, grabs recorded

W = "Claire Vautrin/La Maison des Brumes"
R = "Vautrin.Maison.Brumes.FRENCH.AUDIOBOOK-x"


def run(coro):
    return asyncio.run(coro)


def plan(files, held=None, formats=("m4b", "mp3")):
    import book_tidy
    return book_tidy.plan_book(W, files, held or {}, list(formats))


def moves(p):
    return [(m["from"], m["to"]) for m in p["moves"]]


# ---------- The plan ----------

def test_a_single_m4b_is_named_after_the_work():
    p = plan([f"{R}/Maison.Brumes.m4b", f"{R}/cover.jpg"], {f"{R}/Maison.Brumes.m4b": "h1"})
    assert moves(p) == [(f"{R}/Maison.Brumes.m4b", "La Maison des Brumes.m4b")]
    assert p["moves"][0]["torrent"] == "h1" and p["moves"][0]["audio"]
    assert plan(["La Maison des Brumes.m4b"])["moves"] == []  # idempotent
    assert moves(plan(["Maison.m4b"])) == [("Maison.m4b", "La Maison des Brumes.m4b")]  # already lifted, renamed


def test_an_mp3_folder_is_lifted_with_its_track_names():
    tracks = [f"{R}/{n:02d} - Chapitre {n}.mp3" for n in (1, 2, 3)]
    p = plan(tracks)
    assert moves(p) == [(t, t.split("/", 1)[1]) for t in tracks]
    assert p["dirs"] == [R]  # the empty release folder goes
    assert plan([t.split("/", 1)[1] for t in tracks])["moves"] == []  # tracks at the root: already in place


def test_cd_folders_are_lifted_and_kept():
    files = [f"{R}/CD1/01.mp3", f"{R}/CD1/02.mp3", f"{R}/CD2/01.mp3"]
    p = plan(files)
    assert moves(p) == [(f, f.split("/", 1)[1]) for f in files]  # 'CD1/01.mp3': the two '01.mp3' never collide


def test_an_ebook_alongside_joins_the_work_or_is_set_aside():
    files = [f"{R}/Maison.m4b", f"{R}/Maison.epub"]
    assert sorted(moves(plan(files))) == [(f"{R}/Maison.epub", "La Maison des Brumes.epub"),
                                          (f"{R}/Maison.m4b", "La Maison des Brumes.m4b")]
    p = plan([*files, "La Maison des Brumes.epub"])  # the work already has its ebook
    assert sorted(moves(p)) == [(f"{R}/Maison.epub", f"{R}/Maison.epub.extra"),
                                (f"{R}/Maison.m4b", "La Maison des Brumes.m4b")]


def test_a_second_audio_release_is_a_duplicate_left_in_its_folder():
    p = plan(["La Maison des Brumes.m4b", "Other.Release/01.mp3", "Other.Release/02.mp3"])
    assert p["moves"] == [] and "Other.Release" in p["duplicates"][1] and not p["unmapped"]
    p = plan(["A/01.mp3", "A/02.mp3", "B/Maison.m4b"])  # two releases at once: the better format is kept
    assert moves(p) == [("B/Maison.m4b", "La Maison des Brumes.m4b")] and "A" in p["duplicates"][1]


# ---------- The import ----------

@pytest.mark.parametrize("rename", [True, False])
def test_a_grabbed_audiobook_is_lifted_through_the_client_and_scanned_by_audiobookshelf(bk, monkeypatch, rename):
    main, books, cat, root, grabbed = bk
    import importer
    import settings
    monkeypatch.setattr(books, "MATCH_GAP", 0)
    work = root / "Claire Vautrin" / "La Maison des Brumes"
    (work / R / "CD1").mkdir(parents=True)
    (work / R / "CD2").mkdir()
    names = [f"{R}/CD1/01.mp3", f"{R}/CD1/02.mp3", f"{R}/CD2/01.mp3", f"{R}/cover.jpg"]
    for name in names:
        (work / name).write_bytes(b"ID3 " + name.encode())
    qb = {"files": list(names), "renamed": []}

    async def torrents(**params):
        return [{"hash": "h9", "name": R, "save_path": "/data/books/Claire Vautrin/La Maison des Brumes",
                 "content_path": f"/data/books/Claire Vautrin/La Maison des Brumes/{R}", "progress": 1,
                 "state": "uploading", "category": "audiobooks", "tags": "lire,lire-a-OL1W,lire-lang-fr"}]

    async def files(h):
        return [{"name": n} for n in qb["files"]]

    async def rename_file(h, old, new):  # qBittorrent moves the file inside the torrent's save folder
        qb["renamed"].append((old, new))
        (work / new).parent.mkdir(parents=True, exist_ok=True)
        (work / old).rename(work / new)
        qb["files"] = [new if n == old else n for n in qb["files"]]

    kavita_scans = []

    async def scan_folder(folder):
        kavita_scans.append(folder)

    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(main.svc.qbit, "torrents", torrents)
    monkeypatch.setattr(main.svc.qbit, "files", files)
    monkeypatch.setattr(main.svc.qbit, "rename_file", rename_file)
    monkeypatch.setattr(main.svc.qbit, "add_tags", nothing)
    monkeypatch.setattr(main.svc.kavita, "scan_folder", scan_folder)
    monkeypatch.setattr(main.svc.kavita, "library", nothing)
    monkeypatch.setattr(importer, "ensure_covers", nothing)
    with main.db() as con:
        con.execute("INSERT INTO grabs (anilist_id, series, folder, release, info_hash, volumes, created_at, user_id) "
                    "VALUES (NULL, 'La Maison des Brumes', ?, 'x', 'h9', '1', 0, ?)", (W, uid(main, "admin")))
    settings.put({"media.rename": rename})  # (applying settings resets the services: Audiobookshelf after)
    fake = fake_abs.install(monkeypatch, disk={"/books": str(root)})
    importer.scan["tick"] = 1

    async def go():
        await importer.scanner_pass()
        await asyncio.gather(*list(books._tasks))
    run(go())
    on_disk = sorted(p.relative_to(work).as_posix() for p in work.rglob("*") if p.is_file())
    if rename:
        assert qb["renamed"] == [(f"{R}/CD1/01.mp3", "CD1/01.mp3"), (f"{R}/CD1/02.mp3", "CD1/02.mp3"),
                                 (f"{R}/CD2/01.mp3", "CD2/01.mp3")]  # through the client: it keeps seeding
        assert on_disk == ["CD1/01.mp3", "CD1/02.mp3", "CD2/01.mp3", f"{R}/cover.jpg"]
    else:
        assert qb["renamed"] == [] and on_disk == sorted(names)
    assert not kavita_scans  # Kavita never lists audio files
    lib = next(iter(fake.libraries.values()))
    assert lib["name"] == "Audiobooks" and lib["settings"]["audiobooksOnly"] and lib["provider"] == "audible.fr"
    assert fake.scans == [lib["id"]]
    items = [it for it in fake.items.values() if it["libraryId"] == lib["id"]]
    assert [it["relPath"] for it in items] == [W]  # one item per work folder, discs merged
    assert fake.matched and fake.matched[0][0] == items[0]["id"]
