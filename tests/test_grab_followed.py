"""What Lire learned about a release stays true: after a new search, a restart, for the grabs of older versions, for a
replacement, and while the client that holds the download is stopped."""
import asyncio
import json
import time

from test_features import as_user
from test_grab_hash import TITLE, TORRENT, bench  # noqa: F401

import dlclients as dc

HASH = dc.torrent_hash(TORRENT)


def listing(main, monkeypatch, *torrents, down=()):
    async def fake(**_):
        return [dict(t) for t in torrents]
    monkeypatch.setattr(main.svc.qbit, "torrents", fake)
    monkeypatch.setattr(main.svc.qbit, "offline", lambda: list(down))


def torrent(**more):
    return {"hash": HASH, "name": TITLE, "tags": "lire,lire-30002,lire-lang-fr", "category": "manga",
            "save_path": "/data/manga/Berserk", "progress": 0.1, "state": "stalledDL", **more}


def test_a_new_search_and_a_restart_still_know_the_release(bench):  # noqa: F811
    main, search, press, *_ = bench
    press(search())
    assert search()["releases"][0].info_hash == HASH
    main.KNOWN_HASHES.clear()  # Lire restarts
    assert search()["releases"][0].info_hash is None
    main.recall_hashes()
    entry = search()
    [r] = entry["releases"]
    assert r.info_hash == HASH and main.release_view("k", r, r.volumes, {HASH: torrent()})["state"] == "downloading"
    main.activity.block(HASH, TITLE)
    assert r.info_hash in main.failed_hashes()


def test_what_the_indexer_says_never_wins_over_the_torrent_itself(bench):  # noqa: F811
    main, search, press, rows, *_ = bench
    entry = search()
    [r] = entry["releases"]
    r.info_hash = r.raw["infoHash"] = "ee" * 20  # the other hash of a hybrid
    press(entry)
    assert rows("SELECT info_hash FROM grabs") == [(HASH,)]
    r.raw["infoHash"] = "EF" * 32  # a v2 hash, whole, of a release Lire never fetched
    assert main.analyse({**r.raw, "guid": "two"}, [{"berserk"}]).info_hash == "ef" * 20


def test_a_release_set_aside_under_another_name_is_refused_with_the_reason(bench):  # noqa: F811
    main, search, press, _, sent, _ = bench
    main.activity.block(HASH, "the same torrent, from another indexer")
    entry = search()
    [error] = press(entry)["errors"]
    assert error["error"] in ("cette sortie est dans la liste noire", "this release is on the blocklist") and not sent
    res = asyncio.run(main.grab_entry(search(), list(entry["by_key"]), 1, override=True))
    assert res["added"] == [TITLE]  # chosen by hand in the interactive search


def test_the_same_torrent_from_two_indexers_is_sent_once(bench):  # noqa: F811
    main, search, press, _, sent, _ = bench
    entry = search()
    raw = {**entry["releases"][0].raw, "guid": "two", "indexerId": 2}
    entry["by_key"][main.release_key(raw)] = main.analyse(raw, [main.alias_tokens("Berserk")])
    res = press(entry)
    assert (len(res["added"]), len(res["skipped"]), len(sent)) == (1, 1, 1)


def old_grab(main, release=TITLE, folder="Berserk"):
    with main.db() as con:
        con.execute("INSERT INTO grabs (anilist_id, series, folder, release, volumes, created_at, user_id) "
                    "VALUES (30002, 'Berserk', ?, ?, '1', ?, 1)", (folder, release, time.time()))


def test_grabs_of_older_versions_find_their_download_again(bench):  # noqa: F811
    main, _, _, rows, *_ = bench
    old_grab(main)
    for others in ([torrent(name="Berserk - Tome 02")], [torrent(tags="")],  # another release, not sent by Lire
                   [torrent(save_path="/data/manga/Other")],
                   [torrent(), torrent(hash="cd" * 20)]):  # two of them: in doubt, neither
        main.adopt_grabs(others)
        assert rows("SELECT info_hash FROM grabs") == [(None,)]
    main.adopt_grabs([torrent(name="berserk_-_tome 01 [CBZ][FR].cbz")])
    assert rows("SELECT info_hash FROM grabs") == [(HASH,)]
    old_grab(main)  # the torrent already belongs to a grab
    main.adopt_grabs([torrent()])
    assert rows("SELECT info_hash FROM grabs ORDER BY id") == [(HASH,), (None,)]


def replaceable(main, search, monkeypatch, fetched):
    """The series page with three more releases of volume 1, without a hash like the first; `fetched`: their torrents."""
    entry = search()
    for n in range(2, 2 + len(fetched)):
        raw = {**entry["releases"][0].raw, "guid": str(n), "seeders": 50 - n, "downloadUrl": f"http://prowlarr.test/{n}",
               "title": f"Berserk - Tome 01 [CBZ] [FR] {n}"}
        r = main.analyse(raw, [main.alias_tokens("Berserk")])
        entry["releases"].append(r)
        entry["by_key"][main.release_key(raw)] = r

    async def load(tag):
        return entry

    async def fetch(url):
        return "magnet", f"magnet:?xt=urn:btih:{fetched[int(url[-1]) - 2]}"

    async def quiet(*a, **k):
        return None

    monkeypatch.setattr(main, "entry_for_tag", load)
    monkeypatch.setattr(main.svc, "fetch_torrent", fetch)
    for name in ("stop", "add_tags"):
        monkeypatch.setattr(main.svc.qbit, name, quiet)
    return entry


def test_a_stalled_download_whose_indexer_gave_no_hash_is_replaced(bench, monkeypatch):  # noqa: F811
    main, search, _, rows, sent, _ = bench
    old_grab(main)
    main.adopt_grabs([torrent()])
    dead, good = "11" * 20, "22" * 20
    main.activity.block(dead, "set aside")
    replaceable(main, search, monkeypatch, [dead, HASH, good])  # one set aside, the stalled one itself, a good one
    res = asyncio.run(main.replace_source(HASH, [torrent()]))
    assert res == {"replaced": True, "added": ["Berserk - Tome 01 [CBZ] [FR] 4"], "reason": None}
    assert rows("SELECT info_hash FROM grabs ORDER BY id") == [(HASH,), (good,)] and len(sent) == 1
    assert HASH in main.failed_hashes()


def test_a_replacement_already_on_its_way_is_enough(bench, monkeypatch):  # noqa: F811
    main, search, _, _, sent, _ = bench
    old_grab(main)
    main.adopt_grabs([torrent()])
    replaceable(main, search, monkeypatch, ["33" * 20])
    res = asyncio.run(main.replace_source(HASH, [torrent(), torrent(hash="33" * 20)]))
    assert res["replaced"] and res["added"] == [] and not sent


# ---------- A client that is stopped, a job that stays where it is ----------

def test_downloads_of_a_stopped_client_wait(bench, monkeypatch):  # noqa: F811
    main, *_ = bench
    import importer
    import monitor
    arrived, asked = torrent(hash="cd" * 20, progress=1, state=dc.OFFLINE), []

    async def imported(*a):
        asked.append(a)

    async def replaced(*a):
        raise AssertionError("not stalled: its client is stopped")

    monkeypatch.setattr(importer, "import_folder", imported)
    monkeypatch.setattr(main, "replace_source", replaced)
    monkeypatch.setitem(importer.scan, "tick", 1)
    listing(main, monkeypatch, torrent(state=dc.OFFLINE), arrived, down=["Box"])
    asyncio.run(importer.scanner_pass())
    asyncio.run(main.watchdog_pass())
    assert asked == [] and main.watch == {}
    with main.db() as con:
        con.execute("INSERT INTO grabs (anilist_id, series, folder, release, info_hash, volumes, created_at) "
                    "VALUES (30002, 'Berserk', 'Berserk', ?, ?, '1', 0)", (TITLE, HASH))
    assert asyncio.run(monitor.downloading_map()) == {("lire-30002", "fr"): {1}}  # still on its way: not searched again
    client = as_user(main, "admin")[0]
    data = client.get("/api/admin/queue").json()
    assert data["offline"] == ["Box"] and {i["state"] for i in data["items"]} == {"offline"}
    assert all(i["can"] == [] for i in data["items"])
    page = client.get("/api/downloads").json()
    assert page["offline"] == ["Box"] and "offline" in {i["state"] for g in page["groups"] for i in g["items"]}
    listing(main, monkeypatch, torrent(tags="lire,lire-30002,lire-scanned", progress=1, state=dc.OFFLINE))
    assert client.get("/api/admin/queue").json()["items"] == []  # imported long ago: no news


def test_a_finished_job_that_stays_in_its_client_is_shown_with_the_reason(bench, monkeypatch):  # noqa: F811
    main, *_ = bench
    problem = {"code": "unseen_folder", "path": "/config/complete/Rel"}
    listing(main, monkeypatch, torrent(progress=1, state="moving", problem=problem))
    client = as_user(main, "admin")[0]
    [item] = client.get("/api/admin/queue").json()["items"]
    assert item["state"] == "error" and item["problem"] == problem
    [group] = client.get("/api/downloads").json()["groups"]
    assert group["items"][0]["state"] == "error"


def test_a_guid_is_never_written_down(bench):  # noqa: F811
    main, search, press, rows, *_ = bench
    entry = search()
    entry["releases"][0].raw["guid"] = "http://tracker.test/dl?passkey=secret"
    press(entry)
    assert len(rows("SELECT * FROM release_hashes")) == 1 and "secret" not in json.dumps(rows("SELECT * FROM release_hashes"))
