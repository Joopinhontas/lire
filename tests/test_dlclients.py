"""Download clients: each client against a fake of its API, then all of them behind one interface (paths,
categories, tags, priorities, what a client cannot do), usenet jobs settled into their series folder, and the
Settings > Download clients API."""
import asyncio
import base64
import hashlib
import json
import sqlite3
import xmlrpc.client
from urllib.parse import parse_qs

import httpx
import pytest
from test_features import CSRF, as_user

import db as database
import dlclients as dc

H = "ab" * 20
TORRENT = b"d8:announce0:4:infod6:lengthi3e4:name5:a.cbz12:piece lengthi16384e6:pieces20:" + b"x" * 20 + b"ee"


def run(coro):
    return asyncio.run(coro)


def mock(client, handler):
    client.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client


def cfg(kind, **kw):
    base = {"id": 1, "name": kind.capitalize(), "kind": kind, "url": "http://client.test"}
    return dc.Config(**{**base, **kw})


def test_hashes_of_torrents_and_magnets():
    info = TORRENT[TORRENT.index(b"4:info") + 6:-1]
    assert dc.torrent_hash(TORRENT) == hashlib.sha1(info).hexdigest()
    assert dc.torrent_hash(b"<?xml") is None and dc.torrent_hash(b"d3:foo") is None
    for broken in (b"d1:al-3:ee", b"d-3:ae", b"d1:a" + b"l" * 100_000):  # must end, and hold no hash
        assert dc.torrent_hash(broken) is None
    assert dc.magnet_hash(f"magnet:?xt=urn:btih:{H.upper()}&dn=x") == H
    assert dc.magnet_hash("magnet:?xt=urn:btih:" + base64.b32encode(bytes.fromhex(H)).decode()) == H


def test_paths_move_between_the_client_and_lire_folders_language_shelves_included():
    client, lire = {"manga": "/downloads/manga", "comics": "/downloads/bd"}, {"manga": "/data/manga", "comics": "/data/comics"}
    assert dc.swap_root("/downloads/manga/One Piece", client, lire) == "/data/manga/One Piece"
    assert dc.swap_root("/downloads/manga-lang/en/One Piece/", client, lire) == "/data/manga-lang/en/One Piece"
    assert dc.swap_root("/downloads/bd/Blacksad", client, lire) == "/data/comics/Blacksad"
    assert dc.swap_root("/downloads/mangaka/x", client, lire) == "/downloads/mangaka/x"  # not under a root
    assert dc.swap_root("/data/manga/X", lire, client) == "/downloads/manga/X"


# ---------- Each client against a fake ----------

def test_transmission_session_id_states_add_and_what_it_cannot_rename():
    calls = []

    def handler(request):
        if request.headers.get("x-transmission-session-id") != "s1":
            return httpx.Response(409, headers={"X-Transmission-Session-Id": "s1"})
        body = json.loads(request.content)
        calls.append(body)
        args = {}
        if body["method"] == "torrent-get" and "files" in body["arguments"]["fields"]:
            args = {"torrents": [{"files": [{"name": "Rel/a.cbz", "length": 10, "bytesCompleted": 5}],
                                  "fileStats": [{"wanted": True}]}]}
        elif body["method"] == "torrent-get":
            args = {"torrents": [{"hashString": H.upper(), "name": "Rel", "status": 4, "percentDone": 0.5,
                                  "rateDownload": 100, "rateUpload": 0, "sizeWhenDone": 1000, "leftUntilDone": 500,
                                  "eta": -1, "addedDate": 5, "doneDate": 0, "peersSendingToUs": 2,
                                  "peersGettingFromUs": 1, "queuePosition": 0,
                                  "uploadRatio": -1, "downloadDir": "/downloads/manga/X", "error": 0,
                                  "metadataPercentComplete": 1}]}
        elif body["method"] == "torrent-add":
            args = {"torrent-added": {"hashString": H, "id": 1, "name": "Rel"}}
        return httpx.Response(200, json={"result": "success", "arguments": args})

    t = mock(dc.Transmission(cfg("transmission")), handler)
    [item] = run(t.items())
    assert item["state"] == "downloading" and item["progress"] == 0.5 and item["eta"] == dc.INFINITE_ETA
    assert item["content_path"] == "/downloads/manga/X/Rel" and item["num_complete"] == 2 and item["ratio"] == 0
    assert run(t.add("file", TORRENT, "/downloads/manga/X", "lire", "manga")) == H
    assert calls[-1]["arguments"]["download-dir"] == "/downloads/manga/X" and "metainfo" in calls[-1]["arguments"]
    assert run(t.files(H)) == [{"index": 0, "name": "Rel/a.cbz", "size": 10, "progress": 0.5, "priority": 1}]
    run(t.rename_file(H, "Rel/a.cbz", "Rel/A T01.cbz"))  # same folder: Transmission can
    assert calls[-1] == {"method": "torrent-rename-path", "arguments": {"ids": [H], "path": "Rel/a.cbz",
                                                                        "name": "A T01.cbz"}}
    with pytest.raises(dc.Unsupported):  # out of its folder: it cannot, nothing is sent
        run(t.rename_file(H, "Rel/a.cbz", "A T01.cbz"))
    assert calls[-1]["method"] == "torrent-rename-path" and len([c for c in calls if c["method"] == "torrent-rename-path"]) == 1
    run(t.rename_file(H, "One Piece v01.cbz", "One Piece T01.cbz"))  # a single-file torrent: same (empty) folder
    assert calls[-1]["arguments"] == {"ids": [H], "path": "One Piece v01.cbz", "name": "One Piece T01.cbz"}


def test_deluge_signs_in_again_and_lists_qbittorrent_states():
    calls = []
    signed = {"in": False}

    def handler(request):
        body = json.loads(request.content)
        calls.append(body["method"])
        if body["method"] == "auth.login":
            signed["in"] = body["params"] == ["pw"]
            return httpx.Response(200, json={"result": signed["in"], "error": None, "id": body["id"]})
        if body["method"] == "web.connected":
            return httpx.Response(200, json={"result": True, "error": None, "id": body["id"]})
        if not signed["in"]:
            return httpx.Response(200, json={"result": None, "error": {"message": "Not authenticated", "code": 1},
                                             "id": body["id"]})
        result = {H: {"name": "Rel", "hash": H, "state": "Paused", "progress": 100.0, "is_finished": True,
                      "download_payload_rate": 0, "upload_payload_rate": 0, "total_wanted": 10, "total_done": 10,
                      "eta": 0, "time_added": 7.5, "completed_time": 9, "num_seeds": 0, "total_seeds": 3,
                      "num_peers": 0, "queue": -1, "ratio": 0.5, "save_path": "/downloads/manga/X"}}
        return httpx.Response(200, json={"result": result, "error": None, "id": body["id"]})

    d = mock(dc.Deluge(cfg("deluge", secret="pw")), handler)
    [item] = run(d.items())
    assert calls[:3] == ["core.get_torrents_status", "auth.login", "web.connected"]
    assert item["state"] == "pausedUP" and item["progress"] == 1 and item["priority"] == 0
    assert item["added_on"] == 7 and item["completion_on"] == 9 and item["num_complete"] == 3

    bad = mock(dc.Deluge(cfg("deluge", secret="wrong")), handler)
    signed["in"] = False
    with pytest.raises(dc.ClientDown):
        run(bad.items())


def rtorrent_handler(calls, rows=None):
    def handler(request):
        params, method = xmlrpc.client.loads(request.content)
        calls.append((method, params))
        result = {"d.multicall2": rows or [], "system.client_version": "0.9.8"}.get(method, 0)
        if method == "f.multicall":
            result = [["a.cbz", 10, 1, 1, 1], ["b.pdf", 5, 0, 1, 1]]
        return httpx.Response(200, text=xmlrpc.client.dumps((result,), methodresponse=True))
    return handler


def test_rtorrent_lists_adds_with_its_folder_and_never_moves_or_renames():
    calls = []
    row = [H.upper(), "Rel", 1, 1, 0, 100, 25, 50, 0, 0, "/downloads/manga/X/Rel", 1, 0, 11, 0, 4, 6]
    r = mock(dc.RTorrent(cfg("rtorrent", url="http://client.test/RPC2")), rtorrent_handler(calls, [row]))
    [item] = run(r.items())
    assert item["save_path"] == "/downloads/manga/X" and item["content_path"] == "/downloads/manga/X/Rel"
    assert item["state"] == "downloading" and item["progress"] == 0.25 and item["num_leechs"] == 2
    assert run(r.add("file", TORRENT, '/downloads/manga/X "q"', "lire", "manga")) == dc.torrent_hash(TORRENT)
    method, params = calls[-1]
    assert method == "load.raw_start" and params[2] == 'd.directory.set="/downloads/manga/X \\"q\\""'
    assert params[3] == 'd.custom1.set="manga"'
    assert [f["name"] for f in run(r.files(H))] == ["Rel/a.cbz", "Rel/b.pdf"]
    for action in (r.move([H], "/x"), r.rename_file(H, "Rel/a.cbz", "a.cbz"), r.queue_move([H], "top")):
        with pytest.raises(dc.Unsupported):
            run(action)
    run(r.delete([H], files=True))
    assert calls[-1] == ("d.erase", (H.upper(),))  # rTorrent never deletes data


def test_sabnzbd_queue_history_add_and_key_refused():
    calls = []

    def handler(request):
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        calls.append((request.method, q))
        if q.get("apikey") != "key":
            return httpx.Response(200, json={"status": False, "error": "API Key Incorrect"})
        if q["mode"] == "queue" and "name" not in q:
            return httpx.Response(200, json={"queue": {"kbpersec": "2", "slots": [
                {"nzo_id": "SABnzbd_nzo_1", "filename": "Rel A", "cat": "manga", "status": "Downloading",
                 "percentage": "40", "mb": "10", "mbleft": "6", "timeleft": "0:01:05"},
                {"nzo_id": "SABnzbd_nzo_2", "filename": "Rel B", "cat": "manga", "status": "Queued",
                 "percentage": "0", "mb": "1", "mbleft": "1", "timeleft": "0:00:00"}]}})
        if q["mode"] == "history" and "name" not in q:
            return httpx.Response(200, json={"history": {"slots": [
                {"nzo_id": "SABnzbd_nzo_3", "name": "Rel C", "category": "manga", "status": "Completed",
                 "storage": "/downloads/usenet/Rel C", "bytes": 300, "completed": 50, "download_time": 10},
                {"nzo_id": "SABnzbd_nzo_4", "name": "Rel D", "category": "manga", "status": "Failed",
                 "storage": "", "bytes": 0, "completed": 60, "download_time": 1, "fail_message": "missing"}]}})
        if q["mode"] == "addfile":
            assert b"<nzb" in request.content
            return httpx.Response(200, json={"status": True, "nzo_ids": ["SABnzbd_nzo_9"]})
        return httpx.Response(200, json={"status": True, "version": "4.4.0"})

    s = mock(dc.Sabnzbd(cfg("sabnzbd", secret="key")), handler)
    a, b, c, d = run(s.items())
    assert (a["state"], a["dlspeed"], a["eta"], a["size"]) == ("downloading", 2048, 65, 10 * 2**20)
    assert (b["state"], b["dlspeed"], b["priority"]) == ("queuedDL", 0, 2)
    assert (c["state"], c["progress"], c["content_path"]) == (dc.DONE_UP, 1, "/downloads/usenet/Rel C")
    assert (d["state"], d["progress"], d["error"]) == (dc.USENET_FAILED, 0, "missing")
    assert run(s.add("nzb", b"<nzb></nzb>", "/data/manga/X", "lire", "manga", name="Rel E")) == "SABnzbd_nzo_9"
    assert calls[-1][1]["cat"] == "manga" and calls[-1][1]["nzbname"] == "Rel E"
    with pytest.raises(dc.ClientError):
        run(s.add("magnet", "magnet:?", "/x", "lire", "manga"))
    run(s.queue_move(["SABnzbd_nzo_2"], "top"))
    assert calls[-1][1] == {**calls[-1][1], "mode": "switch", "value": "SABnzbd_nzo_2", "value2": "0"}
    with pytest.raises(dc.Unsupported):
        run(s.recheck(["SABnzbd_nzo_1"]))
    with pytest.raises(dc.ClientDown):
        run(mock(dc.Sabnzbd(cfg("sabnzbd", secret="nope")), handler).version())
    host = mock(dc.Sabnzbd(cfg("sabnzbd", secret="key")),
                lambda r: httpx.Response(403, text="Access denied - Hostname verification failed"))
    with pytest.raises(dc.ClientDown, match="host refused"):  # Settings tells which list to fix
        run(host.version())


def test_nzbget_groups_history_and_edits():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append((body["method"], body["params"]))
        assert request.headers["authorization"] == "Basic " + base64.b64encode(b"u:p").decode()
        result = {"status": {"DownloadRate": 300}, "version": "24.5",
                  "listgroups": [{"NZBID": 4, "NZBName": "Rel A", "Category": "manga", "Status": "DOWNLOADING",
                                  "FileSizeLo": 1000, "FileSizeHi": 0, "RemainingSizeLo": 250, "RemainingSizeHi": 0},
                                 {"NZBID": 5, "NZBName": "Rel B", "Category": "manga", "Status": "UNPACKING",
                                  "FileSizeLo": 10, "FileSizeHi": 0, "RemainingSizeLo": 0, "RemainingSizeHi": 0}],
                  "history": [{"NZBID": 3, "Name": "Rel C", "Category": "manga", "Status": "SUCCESS/UNPACK",
                               "FinalDir": "", "DestDir": "/downloads/usenet/Rel C", "FileSizeLo": 9,
                               "FileSizeHi": 0, "HistoryTime": 77, "Kind": "NZB"},
                              {"NZBID": 2, "Name": "Gone", "Status": "DELETED/MANUAL", "Kind": "NZB"}],
                  "append": 12, "editqueue": True}[body["method"]]
        return httpx.Response(200, json={"result": result})

    n = mock(dc.Nzbget(cfg("nzbget", username="u", secret="p")), handler)
    a, b, c = run(n.items())
    assert (a["remote"], a["state"], a["progress"], a["dlspeed"]) == ("4", "downloading", 0.75, 300)
    assert (b["state"], b["progress"]) == ("moving", 1)  # unpacking: not importable yet
    assert (c["state"], c["content_path"], c["completion_on"]) == (dc.DONE_UP, "/downloads/usenet/Rel C", 77)
    assert run(n.add("nzb", b"<nzb/>", "/x", "lire", "comics", name="Rel")) == "12"
    assert calls[-1][1][0] == "Rel.nzb" and calls[-1][1][2] == "comics"
    run(n.stop(["4", "3"]))  # only the queued job can be paused
    assert calls[-1] == ("editqueue", ["GroupPause", "", [4]])
    run(n.delete(["4", "3"]))
    assert calls[-2:] == [("editqueue", ["GroupFinalDelete", "", [4]]), ("editqueue", ["HistoryFinalDelete", "", [3]])]


def test_capabilities_say_what_each_client_cannot_do():
    caps = {k: dc.capabilities(k) for k in dc.KINDS}
    assert caps["qbittorrent"]["cannot"] == [] and caps["qbittorrent"]["rename"] == "full"
    assert caps["transmission"]["rename"] == "same_folder" and caps["deluge"]["rename"] == "full"
    assert caps["rtorrent"]["rename"] == "none" and {"move", "queue", "delete_files"} <= set(caps["rtorrent"]["cannot"])
    assert caps["sabnzbd"]["protocol"] == "usenet" and caps["sabnzbd"]["rename"] == "disk"
    assert "recheck" in caps["nzbget"]["cannot"] and "delete_files" in caps["nzbget"]["cannot"]


# ---------- All clients as one ----------

class Fake(dc.Client):
    """A client in memory: items are given, calls recorded."""
    kind, label = "fake", "Fake"

    def __init__(self, config, protocol=dc.TORRENT, can=frozenset({"pause", "queue"}), items=()):
        super().__init__(config)
        self.protocol, self.can, self.listed, self.calls = protocol, frozenset(can), list(items), []

    async def items(self):
        return [dict(i) for i in self.listed]

    async def add(self, kind, payload, save_path, tags, category, name=None):
        self.calls.append(("add", kind, save_path, tags, category, name))
        return "nzo_1" if self.protocol == dc.USENET else H

    async def stop(self, ids):
        self.calls.append(("stop", ids))

    async def top_priority(self, ids):
        self.calls.append(("top", ids))

    async def delete(self, ids, files=True):
        self.calls.append(("delete", ids, files))


@pytest.fixture()
def store(tmp_path):
    path = tmp_path / "lire.db"
    con = sqlite3.connect(path)
    database.migrate(con)
    con.close()
    return dc.ItemStore(lambda: sqlite3.connect(path))


def downloads(store, *clients):
    d = dc.Downloads(store)
    d.configure([c.cfg for c in clients], {"manga": "/data/manga", "comics": "/data/comics"},
                {"manga": "manga", "comics": "comics"})
    d.clients = list(clients)
    return d


def test_a_grab_goes_to_the_first_client_of_its_protocol_with_its_folders_and_category(store):
    slow = Fake(cfg("transmission", id=1, name="Slow", priority=5, roots={"manga": "/srv/manga", "comics": "/srv/bd"}))
    fast = Fake(cfg("transmission", id=2, name="Fast", priority=1, categories={"manga": "lire-manga", "comics": "bd"},
                    roots={"manga": "/downloads/manga", "comics": "/downloads/bd"}))
    off = Fake(cfg("transmission", id=3, name="Off", priority=1, enabled=False))
    d = downloads(store, slow, fast, off)
    run(d.add("file", TORRENT, "/data/manga-lang/en/One Piece", "lire,lire-13", category="manga", info_hash=H))
    assert fast.calls == [("add", "file", "/downloads/manga-lang/en/One Piece", "lire,lire-13", "lire-manga", None)]
    assert not slow.calls and not off.calls
    assert store.load(2)[H]["category"] == "manga" and store.load(2)[H]["tags"] == "lire,lire-13"
    with pytest.raises(dc.NoClient):  # no usenet client
        run(d.add("nzb", b"<nzb/>", "/data/manga/X", "lire"))
    assert not d.accepts(dc.USENET) and d.accepts(dc.TORRENT)


def test_items_read_with_lire_paths_categories_and_the_tags_lire_kept(store):
    item = {"remote": H, "hash": H, "name": "Rel", "category": "", "tags": "", "save_path": "/downloads/manga/X",
            "content_path": "/downloads/manga/X/Rel", "progress": 1, "state": "stalledUP"}
    by_hand = {**item, "remote": "cd" * 20, "hash": "cd" * 20, "save_path": "/downloads/bd/Y"}
    elsewhere = {**item, "remote": "ef" * 20, "hash": "ef" * 20, "save_path": "/movies"}
    t = Fake(cfg("transmission", roots={"manga": "/downloads/manga", "comics": "/downloads/bd"}),
             items=[item, by_hand, elsewhere])
    d = downloads(store, t)
    store.save(1, H, info_hash=H, category="manga", tags="lire,lire-13", save_path="/data/manga/X")
    a, b, c = run(d.torrents())
    assert (a["save_path"], a["content_path"], a["category"], a["tags"]) == (
        "/data/manga/X", "/data/manga/X/Rel", "manga", "lire,lire-13")
    assert (a["client"], a["client_name"], a["protocol"]) == (1, "Transmission", "torrent")
    assert (b["category"], b["tags"]) == ("comics", "")  # added by hand: its folder tells the shelf, not Lire's
    assert c["category"] == "" and c["save_path"] == "/movies"
    run(d.add_tags([H], "lire-scanned"))
    assert store.load(1)[H]["tags"] == "lire,lire-13,lire-scanned"
    run(d.delete([H], files=True))
    assert t.calls[-1] == ("delete", [H], False) and H not in store.load(1)  # Fake cannot delete files


def test_what_a_client_cannot_do_is_skipped_or_refused_never_half_done(store):
    r = Fake(cfg("rtorrent"), can=frozenset({"pause"}), items=[{"remote": H, "hash": H, "name": "Rel"}])
    d = downloads(store, r)
    run(d.top_priority([H]))  # a nicety: skipped
    assert r.calls == []
    with pytest.raises(dc.Unsupported):
        run(d.queue_move([H], "top"))
    with pytest.raises(ValueError):  # whatever the client: checked before any is asked
        run(d.rename_file(H, "Rel/a.cbz", "../a.cbz"))
    run(d.stop([H, "ff" * 20]))  # unknown hashes are ignored, like qBittorrent does
    assert r.calls == [("stop", [H])]


def test_a_client_that_does_not_answer_fails_the_listing(store):
    class Down(Fake):
        async def items(self):
            raise httpx.ConnectError("nothing there")

    d = downloads(store, Fake(cfg("transmission", id=1)), Down(cfg("deluge", id=2, name="Deluge")))
    with pytest.raises(dc.ClientDown, match="Deluge, ConnectError"):
        run(d.torrents())


def test_a_finished_usenet_job_moves_into_its_series_folder_never_over_a_file(store, tmp_path):
    lire = tmp_path / "manga"
    job = lire / ".usenet" / "Rel C"
    job.mkdir(parents=True)
    (job / "Rel C T01.cbz").write_bytes(b"x")
    (lire / "One Piece" / "Rel C").mkdir(parents=True)  # a folder of that name is already there
    sab = Fake(cfg("sabnzbd", roots={"manga": "/downloads/manga", "comics": "/downloads/bd"}), protocol=dc.USENET,
               items=[{"remote": "nzo_1", "name": "Rel C", "category": "manga", "state": dc.DONE_UP, "progress": 1,
                       "save_path": "/downloads/manga/.usenet", "content_path": "/downloads/manga/.usenet/Rel C"}])
    d = downloads(store, sab)
    usenet_hash = "12" * 20
    run(d.add("nzb", b"<nzb/>", "/data/manga/One Piece", "lire,lire-13,lire-lang-fr", category="manga",
              info_hash=usenet_hash, release="Rel C"))
    [before] = run(d.torrents())
    assert (before["hash"], before["state"], before["save_path"]) == (usenet_hash, "moving", "/data/manga/One Piece")

    def to_local(path):
        return lire / path.removeprefix("/data/manga/") if path.startswith("/data/manga/") else None

    run(d.settle(to_local))
    assert (lire / "One Piece" / "Rel C (2)" / "Rel C T01.cbz").read_bytes() == b"x" and not job.exists()
    assert not any((lire / "One Piece" / "Rel C").iterdir())
    [after] = run(d.torrents())
    assert (after["state"], after["content_path"]) == (dc.DONE_UP, "/data/manga/One Piece/Rel C (2)")
    run(d.settle(to_local))  # once only
    assert sorted(p.name for p in (lire / "One Piece").iterdir()) == ["Rel C", "Rel C (2)"]


def test_a_usenet_job_that_cannot_move_never_holds_back_the_next(store, tmp_path, monkeypatch):
    lire = tmp_path / "manga"
    for name in ("Rel A", "Rel B"):
        (lire / ".usenet" / name).mkdir(parents=True)
        (lire / ".usenet" / name / f"{name} T01.cbz").write_bytes(b"x")
    items = [{"remote": f"nzo_{n}", "name": f"Rel {n}", "category": "manga", "state": dc.DONE_UP, "progress": 1,
              "save_path": "/downloads/manga/.usenet", "content_path": f"/downloads/manga/.usenet/Rel {n}"}
             for n in ("A", "B")]
    sab = Fake(cfg("sabnzbd", roots={"manga": "/downloads/manga", "comics": "/downloads/bd"}), protocol=dc.USENET,
               items=items)
    remotes = iter(["nzo_A", "nzo_B"])

    async def add(*args, **kw):
        return next(remotes)

    sab.add = add
    d = downloads(store, sab)
    for n in ("A", "B"):
        run(d.add("nzb", b"<nzb/>", f"/data/manga/Series {n}", "lire", category="manga", info_hash=n * 40,
                  release=f"Rel {n}"))
    real = dc.os.rename

    def rename(src, dst):
        if "Rel A" in str(src):
            raise PermissionError("read-only")
        return real(src, dst)

    monkeypatch.setattr(dc.os, "rename", rename)

    def to_local(path):
        return lire / path.removeprefix("/data/manga/") if path.startswith("/data/manga/") else None

    run(d.settle(to_local))  # no exception: the watchdog pass goes on
    assert (lire / "Series B" / "Rel B" / "Rel B T01.cbz").exists() and (lire / ".usenet" / "Rel A").exists()


# ---------- Searching: usenet releases ----------

def test_usenet_releases_have_an_id_count_as_alive_and_ignore_minimum_seeders():
    import profiles
    from parse import MANGA_CATEGORIES, alias_tokens, analyse
    from plan import build_plan
    raw = {"title": "One Piece T01 FRENCH CBZ", "protocol": "usenet", "guid": "https://indexer.test/1", "seeders": 0,
           "size": 50 * 2**20, "categories": [7030], "downloadUrl": "https://p.test/1"}
    r = analyse(raw, [alias_tokens("One Piece")], categories=MANGA_CATEGORIES)
    assert r.protocol == "usenet" and len(r.info_hash) == 40 and r.alive and r.reject is None
    assert r.info_hash == analyse(dict(raw), [alias_tokens("One Piece")]).info_hash
    prof = {**profiles.DEFAULT_PROFILE, "min_seeders": 5}
    assert profiles.rejection(r, prof, []) is None
    dead = analyse({**raw, "protocol": "torrent", "guid": "t"}, [alias_tokens("One Piece")])
    assert not dead.alive and profiles.rejection(dead, prof, []) == "seeders"
    assert [p[0] for p in build_plan([r, dead], "Standard").picks] == [r]


def test_usenet_results_are_dropped_while_no_usenet_client_is_enabled(app_module, monkeypatch):
    main = app_module

    async def fake_get(url, params=None, headers=None, timeout=None):
        return httpx.Response(200, json=[{"title": "A", "protocol": "torrent"}, {"title": "B", "protocol": "usenet"}],
                              request=httpx.Request("GET", url))

    monkeypatch.setattr(main.svc.http, "get", fake_get)
    assert [x["title"] for x in run(main.svc.prowlarr_search("a"))] == ["A"]
    with main.db() as con:
        con.execute("INSERT INTO download_clients (name, kind, url, secret) VALUES ('SAB', 'sabnzbd', 'http://s', 'k')")
    main.dlclients.apply()
    assert [x["title"] for x in run(main.svc.prowlarr_search("a"))] == ["A", "B"]


# ---------- Settings > Download clients ----------

def test_clients_api_add_edit_test_remove_and_secrets_stay_write_only(app_module, monkeypatch):
    main = app_module
    client = as_user(main, "admin")[0]
    data = client.get("/api/admin/download-clients").json()
    [first] = data["clients"]  # the qBittorrent of QBIT_URL, following the environment
    assert (first["kind"], first["url"], first["inherited"]["url"], first["secret_set"]) == (
        "qbittorrent", "", "http://x", True)
    assert {k["kind"] for k in data["kinds"]} == set(dc.KINDS)
    body = {"name": "Seedbox", "kind": "transmission", "priority": 2, "url": "http://tr:9091/", "username": "u",
            "secret": "tr-secret-pass", "manga_root": "/downloads/manga/", "comics_category": "bd"}
    res = client.post("/api/admin/download-clients", json=body, headers=CSRF)
    assert res.status_code == 200 and "tr-secret-pass" not in res.text
    tr = next(c for c in res.json()["clients"] if c["name"] == "Seedbox")
    assert (tr["url"], tr["roots"]["manga"], tr["roots"]["comics"], tr["categories"]["comics"], tr["secret_set"]) == (
        "http://tr:9091", "/downloads/manga", "", "bd", True)
    live = main.svc.qbit.first("transmission").cfg
    assert live.roots == {"manga": "/downloads/manga", "comics": "/data/comics", "book": "/data/books",
                          "audiobook": "/data/books", "magazine": "/data/magazines"}  # 2.6 kinds: Lire's folders
    assert live.secret == "tr-secret-pass"
    assert main.redact.clean("tr-secret-pass") == "[redacted]"
    edited = client.put(f"/api/admin/download-clients/{tr['id']}", json={**body, "secret": "", "enabled": False},
                        headers=CSRF)
    assert edited.status_code == 200 and main.svc.qbit.first("transmission").cfg.secret == "tr-secret-pass"
    assert "Seedbox" not in [c.cfg.name for c in main.svc.qbit.enabled()]  # disabled: no grab, no listing
    assert client.put(f"/api/admin/download-clients/{tr['id']}", json={**body, "kind": "deluge"},
                      headers=CSRF).status_code == 400
    assert client.post("/api/admin/download-clients", json={**body, "url": "ftp://x"}, headers=CSRF).status_code == 400
    assert client.post("/api/admin/download-clients", json={**body, "manga_root": "rel"}, headers=CSRF).status_code == 400

    seen = {}

    async def version(self):
        seen["cfg"] = self.cfg
        return "4.0.6"

    monkeypatch.setattr(main.dlclients.Transmission, "version", version)  # the module the app imported
    res = client.post("/api/admin/download-clients/test", json={"id": tr["id"], "kind": "transmission", "url": ""},
                      headers=CSRF).json()
    assert res == {"ok": True, "detail": "version", "version": "4.0.6"}
    assert seen["cfg"].url == "http://tr:9091" and seen["cfg"].secret == "tr-secret-pass"  # blanks: the saved ones

    async def host_check(self):
        raise main.dlclients.ClientDown("host refused, HTTP 403")

    monkeypatch.setattr(main.dlclients.Transmission, "version", host_check)
    res = client.post("/api/admin/download-clients/test", json={"id": tr["id"], "kind": "transmission"}, headers=CSRF)
    assert res.json()["detail"] == "host_refused"
    assert client.put(f"/api/admin/download-clients/{tr['id']}", json={**body, "url": ""},
                      headers=CSRF).status_code == 400  # no address and nothing to fall back on
    assert client.delete(f"/api/admin/download-clients/{tr['id']}", headers=CSRF).status_code == 200
    assert [c["name"] for c in client.get("/api/admin/download-clients").json()["clients"]] == ["qBittorrent"]
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami', 'x', 'member', 0)")
    assert as_user(main, "ami")[0].get("/api/admin/download-clients").status_code == 403
