"""An indexer may give no info hash, only a .torrent: the grab is followed by the hash that file holds."""
import asyncio

import pytest

TITLE = "Berserk - Tome 01 [CBZ] [FR]"
TORRENT = b"d4:infod6:lengthi3e4:name5:a.cbz12:piece lengthi16384e6:pieces20:" + b"x" * 20 + b"ee"
MAGNET_HASH = "ab" * 20


@pytest.fixture()
def bench(app_module, monkeypatch):
    """The real grab path, with a download client that lists what it was given, as qBittorrent does."""
    main = app_module
    client, sent, link = [], [], ["file", TORRENT]

    async def fetch(url):
        return tuple(link)

    async def add(kind, payload, save, tags, category="manga", **_):
        sent.append(kind)
        client.append({"hash": main.dlclients.payload_hash(kind, payload), "tags": tags, "category": category,
                       "save_path": save, "progress": 0.1})

    async def torrents(**_):
        return list(client)

    async def library(*a):
        return {"id": 1}

    monkeypatch.setattr(main.svc, "fetch_torrent", fetch)
    monkeypatch.setattr(main.svc.qbit, "add", add)
    monkeypatch.setattr(main.svc.qbit, "torrents", torrents)
    monkeypatch.setattr(main, "ensure_library", library)

    def search():
        """A series entry as a new search builds it: nothing learned earlier is on its releases."""
        raw = {"title": TITLE, "seeders": 5, "size": 10, "guid": "one", "indexerId": 1, "categories": [7030],
               "downloadUrl": "http://prowlarr.test/1"}
        r = main.analyse(raw, [main.alias_tokens("Berserk")])
        return {"card": {"id": 30002, "title": "Berserk"}, "folder": "Berserk", "folders": {}, "releases": [r],
                "by_key": {main.release_key(raw): r}, "names": ["Berserk"], "fr": [], "kind": "manga",
                "tag": "lire-30002", "anilist_id": 30002}

    def press(entry):
        return asyncio.run(main.grab_entry(entry, list(entry["by_key"]), 1))

    def rows(sql):
        with main.db() as con:
            return [tuple(row) for row in con.execute(sql)]

    return main, search, press, rows, sent, link


def test_the_grab_is_matched_to_its_download_until_it_arrives(bench):
    main, search, press, rows, _, _ = bench
    import importer
    import monitor
    entry = search()
    assert press(entry)["added"] == [TITLE]
    stored = main.dlclients.torrent_hash(TORRENT)
    assert rows("SELECT info_hash FROM grabs") == [(stored,)]
    assert rows("SELECT info_hash FROM history WHERE event = 'grabbed'") == [(stored,)]
    assert entry["releases"][0].info_hash == stored  # the page that sent it shows it on its way
    assert asyncio.run(monitor.downloading_map()) == {("lire-30002", "fr"): {1}}
    importer.landed([stored])
    assert rows("SELECT kind, title FROM notifications") == [("imported", "Berserk")]


def test_a_second_press_does_not_send_it_again(bench):
    _, search, press, rows, sent, _ = bench
    entry = search()
    press(entry)
    for again in (entry, search()):  # the same page, then a new search
        assert press(again) == {"added": [], "skipped": [TITLE], "moved": 0, "errors": [], "folder": "Berserk"}
    assert sent == ["file"] and len(rows("SELECT id FROM grabs")) == 1


def test_a_link_that_leads_to_a_magnet_gives_the_hash_too(bench):
    _, search, press, rows, _, link = bench
    link[:] = ["magnet", f"magnet:?xt=urn:btih:{MAGNET_HASH.upper()}"]
    press(search())
    assert rows("SELECT info_hash FROM grabs") == [(MAGNET_HASH,)]


def test_a_replacement_reads_the_hash_as_well(bench):
    main, search, _, rows, _, _ = bench
    entry = search()
    asyncio.run(main.add_release(entry, entry["releases"][0], None))  # what replace_source calls
    assert rows("SELECT info_hash FROM grabs") == [(main.dlclients.torrent_hash(TORRENT),)]
