"""Download clients, the cases that lost a download: torrents of every generation known by one hash, jobs a client no
longer holds, names a client reads its own way, a client that is stopped, and a usenet job that cannot be moved."""
import errno
import hashlib
import json
import time
import xmlrpc.client
from urllib.parse import parse_qs

import httpx
import pytest
from test_dlclients import H, TORRENT, Fake, cfg, downloads, mock, run, store  # noqa: F401

import dlclients as dc

LAYERS = b"12:piece lengthi16384e"
HYBRID = (b"d4:infod9:file treede6:lengthi3e12:meta versioni2e4:name5:a.cbz" + LAYERS + b"6:pieces20:" + b"x" * 20 + b"ee")
V2 = b"d4:infod9:file treede12:meta versioni2e4:name5:a.cbz" + LAYERS + b"ee"


def info_of(torrent):
    return torrent[torrent.index(b"4:info") + 6:-1]


# ---------- One hash per torrent ----------

def test_a_torrent_is_known_by_its_v1_hash_or_its_cut_v2_one():
    assert dc.torrent_hash(HYBRID) == hashlib.sha1(info_of(HYBRID)).hexdigest()
    v2 = hashlib.sha256(info_of(V2)).hexdigest()
    assert dc.torrent_hash(V2) == v2[:40] and dc.v2_only("file", V2) and not dc.v2_only("file", HYBRID)
    assert dc.magnet_hash(f"magnet:?xt=urn:btmh:1220{v2}&dn=x") == v2[:40]
    assert dc.magnet_hash(f"magnet:?xt=urn:btmh:1220{v2}&xt=urn:btih:{H}") == H  # a hybrid: v1
    assert dc.magnet_hash(f"magnet:?xt=urn%3Abtih%3A{H}") == H
    assert dc.magnet_hash("magnet:?xt=urn:btih:" + "z" * 40) is None


def test_a_hostile_torrent_file_ends_quickly():
    for data in (b"d4:info" + b"l" * 6_000_000, b"d4:infod1:al" + b"0:" * 6_000_000 + b"eee", b"d" + b"1" * 6_000_000,
                 b"d4:infod1:ai" + b"1" * 6_000_000, b"d4:info" + b"9" * 6_000_000 + b":x", b"d4:infod99999999999:x",
                 b"d4:infoi5ee", b"d4:info3:abce"):
        start = time.perf_counter()
        assert dc.torrent_hash(data) is None
        assert time.perf_counter() - start < 5
    for cut in range(len(TORRENT)):
        assert dc.torrent_hash(TORRENT[:cut]) is None
    nested = b"d4:infod1:a" + b"l" * 5000 + b"e" * 5000 + b"6:pieces0:ee"  # deep, and whole
    assert dc.torrent_hash(nested) == hashlib.sha1(info_of(nested)).hexdigest()


def qbittorrent(handler, **kw):
    q = dc.QBittorrent(cfg("qbittorrent", username="u", secret="p", **kw))
    q.client = httpx.AsyncClient(base_url="http://client.test/api/v2", transport=httpx.MockTransport(handler))
    return q


def test_qbittorrent_lists_a_hybrid_under_its_v1_hash_and_is_asked_by_its_own(store):  # noqa: F811
    asked = []

    def handler(request):
        if request.url.path.endswith("/torrents/info"):
            base = {"name": "Rel", "category": "manga", "tags": "lire", "progress": 0, "state": "forcedMetaDL"}
            return httpx.Response(200, json=[{**base, "hash": "cd" * 20, "infohash_v1": H, "infohash_v2": "cd" * 32},
                                             {**base, "hash": "ef" * 20, "infohash_v1": "", "infohash_v2": "ef" * 32}])
        asked.append(request.content.decode())
        return httpx.Response(200)

    d = downloads(store, qbittorrent(handler))
    a, b = run(d.torrents())
    assert (a["hash"], b["hash"], a["state"]) == (H, "ef" * 20, "metaDL")
    run(d.recheck([H]))
    assert asked == ["hashes=" + "cd" * 20]


def test_a_client_without_tags_that_names_a_hybrid_by_its_v2_hash_is_translated(store):  # noqa: F811
    class Deluge(Fake):
        async def add(self, kind, payload, *a, **kw):
            return "cd" * 20

    item = {"remote": "cd" * 20, "hash": "cd" * 20, "name": "Rel", "save_path": "/data/manga/X", "state": "stalledDL"}
    d = downloads(store, client := Deluge(cfg("deluge"), items=[item]))
    v1 = dc.torrent_hash(HYBRID)
    assert run(d.add("file", HYBRID, "/data/manga/X", "lire,lire-1", "manga", info_hash="ee" * 20)) == v1
    [t] = run(d.torrents())
    assert t["hash"] == v1 and t["tags"] == "lire,lire-1"
    run(d.stop([v1]))
    assert client.calls[-1] == ("stop", ["cd" * 20])


def test_what_is_no_torrent_is_never_sent(store):  # noqa: F811
    d = downloads(store, client := Fake(cfg("transmission")))
    for kind, payload in (("file", b"download limit reached"), ("magnet", "magnet:?dn=x")):
        with pytest.raises(dc.BadRelease):
            run(d.add(kind, payload, "/data/manga/X", "lire"))
    assert client.calls == []


# ---------- What each client says and does ----------

def answers(*responses):
    left = list(responses)
    return lambda request: left.pop(0) if len(left) > 1 else left[0]


@pytest.mark.parametrize(("login", "code"), [
    (httpx.Response(200, text="Fails."), "login_refused"), (httpx.Response(401), "login_refused"),
    (httpx.Response(403, text="Your IP address has been banned after too many failed authentication attempts."), "banned")])
def test_qbittorrent_says_why_it_does_not_let_lire_in(login, code):
    q = qbittorrent(lambda r: login if r.url.path.endswith("/auth/login") else httpx.Response(403))
    with pytest.raises(dc.ClientDown) as err:
        run(q.version())
    assert err.value.code == code and dc.client_words(err.value)[0] == code
    assert "Qbittorrent" in dc.client_words(err.value)[1]


def test_another_program_at_the_address_is_not_a_client():
    page = answers(httpx.Response(200, text="<html>hello</html>"))
    for client in (qbittorrent(page), mock(dc.Transmission(cfg("transmission")), page),
                   mock(dc.Deluge(cfg("deluge")), page), mock(dc.Sabnzbd(cfg("sabnzbd")), page),
                   mock(dc.Nzbget(cfg("nzbget")), page), mock(dc.RTorrent(cfg("rtorrent")), page)):
        with pytest.raises(dc.ClientDown):
            run(client.version())
    with pytest.raises(dc.ClientDown):
        run(qbittorrent(page).items())


def test_a_host_name_and_a_certificate_refused_have_their_own_words():
    t = mock(dc.Transmission(cfg("transmission")), answers(httpx.Response(421, text="Misdirected Request")))
    with pytest.raises(dc.ClientDown) as err:
        run(t.version())
    assert err.value.code == "host_refused"

    def self_signed(request):
        raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: self-signed certificate")

    with pytest.raises(dc.ClientDown) as err:
        run(mock(dc.Transmission(cfg("transmission")), self_signed).version())
    assert err.value.code == "certificate"


@pytest.mark.parametrize("answer", [httpx.Response(409, text="Conflict"), httpx.Response(200, text="Fails.")])
def test_qbittorrent_tells_a_torrent_it_holds_from_one_it_refuses(answer):
    held = [{"hash": "cd" * 20, "infohash_v1": dc.torrent_hash(HYBRID), "name": "Rel", "state": "stalledUP"}]
    q = qbittorrent(lambda r: answer if r.url.path.endswith("/add") else httpx.Response(200, json=held))
    with pytest.raises(dc.AlreadyAdded) as err:
        run(q.add("file", HYBRID, "/x", "lire"))
    assert dc.client_words(err.value)[0] == "already_added"
    with pytest.raises(dc.ClientError) as err:
        run(q.add("file", TORRENT, "/x", "lire"))
    assert dc.client_words(err.value)[0] == "client_refused"


def test_transmission_and_deluge_say_when_they_hold_the_torrent():
    t = mock(dc.Transmission(cfg("transmission")), answers(httpx.Response(200, json={
        "result": "success", "arguments": {"torrent-duplicate": {"hashString": H}}})))
    d = mock(dc.Deluge(cfg("deluge")), answers(httpx.Response(200, json={
        "result": None, "error": {"code": 4, "message": f"Failure: [AddTorrentError: Torrent already in session ({H})."}})))
    for client in (t, d):
        with pytest.raises(dc.AlreadyAdded):
            run(client.add("file", TORRENT, "/x", "lire", "manga"))


def test_deluge_keeps_a_finished_torrent_in_its_series_folder():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"result": H, "error": None})

    run(mock(dc.Deluge(cfg("deluge")), handler).add("file", TORRENT, "/downloads/manga/X", "lire", "manga"))
    assert sent[-1]["params"][2] == {"download_location": "/downloads/manga/X", "add_paused": False,
                                     "move_completed": False}


def rtorrent(rows, files=(), refuse=()):
    calls = []

    def handler(request):
        params, method = xmlrpc.client.loads(request.content)
        calls.append((method, params))
        if method in refuse:
            return httpx.Response(200, text=xmlrpc.client.dumps(xmlrpc.client.Fault(-506, "not defined"), methodresponse=True))
        result = {"d.multicall2": rows, "f.multicall": [list(f) for f in files]}.get(method, 0)
        return httpx.Response(200, text=xmlrpc.client.dumps((result,), methodresponse=True))

    return mock(dc.RTorrent(cfg("rtorrent")), handler), calls


#        hash        name  st ac co size done dn up ra directory             multi ha load fin pc pa wanted meta
ROW = [H.upper(), "Rel", 1, 1, 0, 100, 50, 0, 0, 0, "/downloads/manga/X/Rel", 1, 0, 11, 0, 0, 0, 0, 0]


def test_rtorrent_makes_the_series_folder_before_it_starts():
    r, calls = rtorrent([])
    run(r.add("file", TORRENT, "/downloads/manga/New one", "lire", "manga"))
    assert [m for m, _ in calls][-2:] == ["execute.throw", "load.raw_start"]
    assert calls[-2][1] == ("", "mkdir", "-p", "/downloads/manga/New one")
    r, calls = rtorrent([], refuse=("execute.throw",))  # a rTorrent that runs no command: the torrent is still added
    run(r.add("file", TORRENT, "/downloads/manga/X", "lire", "manga"))
    assert calls[-1][0] == "load.raw_start"


def test_rtorrent_is_never_given_a_torrent_it_holds_or_cannot_read():
    r, calls = rtorrent([[dc.torrent_hash(TORRENT).upper(), *ROW[1:]]])
    with pytest.raises(dc.AlreadyAdded):
        run(r.add("file", TORRENT, "/x", "lire", "manga"))
    with pytest.raises(dc.ClientError):
        run(r.add("file", V2, "/x", "lire", "manga"))
    assert not any(m.startswith("load") for m, _ in calls)


def test_rtorrent_names_a_single_file_inside_its_release_folder():
    r, _ = rtorrent([ROW], files=[("a.cbz", 10, 1, 1, 1)])
    assert [f["name"] for f in run(r.files(H))] == ["Rel/a.cbz"]
    r, _ = rtorrent([[*ROW[:10], "/downloads/manga/X", 0, *ROW[12:]]], files=[("a.cbz", 10, 1, 1, 1)])
    assert [f["name"] for f in run(r.files(H))] == ["a.cbz"]


def test_rtorrent_without_the_files_lire_skipped_is_finished():
    done, skipped, half = ("a.cbz", 50, 4, 4, 1), ("a.pdf", 50, 0, 4, 0), ("b.cbz", 50, 2, 4, 1)
    r, calls = rtorrent([ROW], files=[done, skipped])
    [t] = run(r.items())
    assert (t["progress"], t["state"], t["amount_left"]) == (1, "stalledUP", 0)
    run(r.items())
    assert len([m for m, _ in calls if m == "f.multicall"]) == 1  # looked at once
    for row, files in ((ROW, [done, half]), (ROW, [skipped]), ([*ROW[:17], 9, 0], [done, skipped])):
        [t] = run(rtorrent([row], files)[0].items())
        assert t["progress"] == 0.5 and t["state"] == "stalledDL"


def test_rtorrent_magnet_without_its_file_list_is_searching():
    r, _ = rtorrent([[*ROW[:5], 1, 0, *ROW[7:18], 1]], files=[(f"{H}.meta", 1, 0, 1, 1)])
    [t] = run(r.items())
    assert t["state"] == "metaDL" and run(r.files(H)) == []


def sabnzbd(queue=(), history=(), sticky=False):
    """A SABnzbd that refuses to remove from the queue a job it no longer has there."""
    held = {"queue": list(queue), "history": list(history)}
    calls = []

    def handler(request):
        q = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        calls.append(q)
        if q.get("name") == "delete":
            if q["value"] not in held[q["mode"]]:
                return httpx.Response(200, json={"status": False, "nzo_ids": []})
            if not sticky:
                held[q["mode"]].remove(q["value"])
            return httpx.Response(200, json={"status": True})
        if q["mode"] == "addfile":
            return httpx.Response(200, json={"status": True, "nzo_ids": ["nzo_9"]})
        slots = [{"nzo_id": i, "status": "Completed", "storage": f"/d/{i}"} for i in held[q["mode"]]]
        return httpx.Response(200, json={q["mode"]: {"slots": slots}})

    return mock(dc.Sabnzbd(cfg("sabnzbd", secret="key")), handler), held, calls


def test_sabnzbd_removes_a_job_wherever_it_is():
    for where in ("queue", "history"):
        s, held, calls = sabnzbd(**{where: ["nzo_1"]})
        run(s.delete(["nzo_1"], files=False))
        assert held == {"queue": [], "history": []}
        assert {c["del_files"] for c in calls if c.get("name") == "delete"} == {"0"}  # not asked for
    s, _, _ = sabnzbd()
    run(s.delete(["nzo_1"], files=True))  # already gone: done
    s, held, _ = sabnzbd(history=["nzo_1"], sticky=True)
    with pytest.raises(dc.ClientError):  # still there: said
        run(s.delete(["nzo_1"], files=True))


def test_nzbget_takes_a_title_again_and_removing_a_job_already_gone_is_done():
    sent, history = [], [{"NZBID": 3, "Name": "Rel", "Status": "SUCCESS/UNPACK", "Kind": "NZB"}]

    def handler(request):
        body = json.loads(request.content)
        sent.append(body)
        result = {"append": 12, "listgroups": [], "history": history, "editqueue": False}[body["method"]]
        return httpx.Response(200, json={"result": result})

    n = mock(dc.Nzbget(cfg("nzbget")), handler)
    run(n.add("nzb", b"<nzb/>", "/x", "lire", "comics", name="Peak / Pic T05"))
    assert sent[-1]["params"][0] == "Peak + Pic T05.nzb" and sent[-1]["params"][8] == "FORCE"
    run(n.delete(["7"]))
    with pytest.raises(dc.ClientError):
        run(n.delete(["3"]))


def test_a_job_name_says_the_same_thing_to_every_usenet_client():
    from parse import parse_volumes
    s, _, calls = sabnzbd()
    run(s.add("nzb", b"<nzb/>", "/x", "lire", "manga", name="Le Pic / The Peak T05 [CBZ]"))
    assert calls[-1]["nzbname"] == "Le Pic + The Peak T05 [CBZ]"
    for title in ("Le Pic / The Peak T05 [CBZ]", "Peak Vol 1/3", "Peak T01/T02 [CBZ]", "Peak\\Pic T07"):
        assert parse_volumes(dc.job_name(title))[0] == parse_volumes(title)[0]
    for title in ("Peak {{x}} T05", "Peak password=x T05", "Peak \x07T05\n", "../../Peak T05", " / Peak T05 / ",
                  "Peak " * 100 + "T05"):
        name = dc.job_name(title)
        assert not any(x in name for x in ("/", "\\", "{{", "}}", "password=", "\x07", "\n")) and name[0] != "."
        assert name.endswith("T05") and len(name.encode()) <= 200
    assert dc.job_name("Peak T05 (2020) [EN]") == "Peak T05 (2020) [EN]"  # an ordinary title is left alone
    assert dc.job_name("/") == dc.job_name("") == dc.job_name(None) == "release"
    assert len(dc.job_name("\u5cf0" * 200).encode()) <= 200


# ---------- A client that is stopped ----------

class Switch(Fake):
    """A client that can be stopped."""
    up = True
    asked = 0

    async def items(self):
        self.asked += 1
        if not self.up:
            raise httpx.ConnectError("nothing there")
        return await super().items()


def two_clients(store):  # noqa: F811
    item = {"name": "Rel", "category": "manga", "save_path": "/data/manga/X", "progress": 0.4, "state": "downloading",
            "dlspeed": 5}
    a = Switch(cfg("transmission", id=1, name="A"), items=[{**item, "remote": H, "hash": H}])
    b = Switch(cfg("transmission", id=2, name="B", priority=2), items=[{**item, "remote": "cd" * 20, "hash": "cd" * 20}])
    return downloads(store, a, b), a, b


def test_a_stopped_client_only_holds_back_what_it_holds(store):  # noqa: F811
    d, a, b = two_clients(store)
    run(d.torrents())
    a.up = False
    first, second = run(d.torrents())
    assert (first["hash"], first["state"], first["dlspeed"], first["progress"]) == (H, dc.OFFLINE, 0, 0.4)
    assert second["state"] == "downloading" and d.offline() == ["A"]
    run(d.add("file", TORRENT, "/data/manga/X", "lire"))  # the next client of the protocol
    assert b.calls and not a.calls
    a.up = True
    assert run(d.torrents())[0]["state"] == "downloading" and d.offline() == []
    run(d.add("file", TORRENT, "/data/manga/X", "lire"))
    assert a.calls


def test_a_client_lire_knows_nothing_of_or_the_only_one_still_fails_the_listing(store):  # noqa: F811
    d, a, b = two_clients(store)
    a.up = False
    with pytest.raises(dc.ClientDown, match="A, ConnectError"):  # what it holds is unknown
        run(d.torrents())
    a.up = True
    run(d.torrents())
    run(d.add("file", TORRENT, "/data/manga/X", "lire"))  # it holds one more thing than was listed
    a.up = False
    with pytest.raises(dc.ClientDown):
        run(d.torrents())
    d, a, b = two_clients(store)
    run(d.torrents())
    a.up = b.up = False
    with pytest.raises(dc.ClientDown):  # none answers
        run(d.torrents())


def test_a_client_that_keeps_lire_waiting_is_not_asked_again_at_once(store, monkeypatch):  # noqa: F811
    d, a, _ = two_clients(store)
    run(d.torrents())
    a.up, asked = False, a.asked
    run(d.torrents())
    run(d.torrents())
    assert a.asked == asked + 2  # refused at once: asked each time
    now = [time.time()]

    async def slow():
        a.asked += 1
        now[0] += 10
        raise httpx.ConnectTimeout("")

    monkeypatch.setattr(dc.time, "time", lambda: now[0])
    a.items = slow
    for _ in range(3):
        run(d.torrents())
    assert a.asked == asked + 3
    now[0] += dc.RETRY_DOWN
    run(d.torrents())
    assert a.asked == asked + 4


# ---------- Folders ----------

def test_clients_with_one_folder_for_two_kinds_keep_each_item_on_its_shelf():
    client = {"manga": "/downloads", "comics": "/downloads"}
    lire = {"manga": "/data/manga", "comics": "/data/comics"}
    assert dc.swap_root("/downloads/X", client, lire, "comics") == "/data/comics/X"
    assert dc.swap_root("/downloads/X", client, lire, "manga") == "/data/manga/X"
    assert dc.swap_root("/downloads/bd/X", {"manga": "/downloads", "comics": "/downloads/bd"}, lire, "manga") == \
        "/data/comics/X"  # the closest folder first


class Usenet:
    """Usenet jobs in a client, with the library of a temporary folder."""

    def __init__(self, store, tmp_path):  # noqa: F811
        self.lire = tmp_path / "manga"
        self.sab = Fake(cfg("sabnzbd", roots={"manga": "/downloads/manga"}), protocol=dc.USENET)
        self.d = downloads(store, self.sab)
        self.store = store

    def job(self, n, path, name=None, state=dc.DONE_UP, folder=None):
        self.sab.listed.append({"remote": f"nzo_{n}", "name": name or f"Rel {n}", "category": "manga", "state": state,
                                "progress": 1, "save_path": "", "content_path": path})
        self.store.save(1, f"nzo_{n}", info_hash=str(n) * 40, category="manga", tags="lire",
                        save_path=folder or f"/data/manga/Series {n}")

    def settle(self):
        run(self.d.settle(lambda p: self.lire / p[len("/data/manga/"):] if f"{p}/".startswith("/data/manga/") else None))
        return run(self.d.torrents())


@pytest.fixture()
def usenet(store, tmp_path):  # noqa: F811
    u = Usenet(store, tmp_path)
    (u.lire / ".usenet").mkdir(parents=True)
    return u


def fill(folder, name="T01.cbz"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(b"x" * 100)
    return folder


def across_disks(monkeypatch):
    real = dc.os.rename

    def rename(src, dst):
        if ".usenet" in str(src):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real(src, dst)

    monkeypatch.setattr(dc.os, "rename", rename)


def test_a_copy_across_disks_cut_short_never_looks_finished(usenet, monkeypatch):
    src = fill(usenet.lire / ".usenet" / "Rel 1")
    fill(src, "T02.cbz")
    usenet.job(1, "/downloads/manga/.usenet/Rel 1")
    across_disks(monkeypatch)
    real, copied = dc.shutil.copytree, []

    def killed(a, b, **kw):  # stopped in the middle: nothing cleans up
        real(a, b, **kw)
        next(b.iterdir()).unlink()
        copied.append(b)
        raise KeyboardInterrupt

    monkeypatch.setattr(dc.shutil, "copytree", killed)
    with pytest.raises(KeyboardInterrupt):
        usenet.settle()
    series = usenet.lire / "Series 1"
    assert copied[0].exists() and list(series.iterdir()) == [] and len(list(src.iterdir())) == 2
    monkeypatch.setattr(dc.shutil, "copytree", real)
    [t] = usenet.settle()
    assert t["content_path"] == "/data/manga/Series 1/Rel 1" and len(list((series / "Rel 1").iterdir())) == 2
    assert not src.exists() and not copied[0].exists() and sorted(p.name for p in series.iterdir()) == ["Rel 1"]


def test_a_copy_that_fails_leaves_the_source_and_nothing_else(usenet, monkeypatch):
    src = fill(usenet.lire / ".usenet" / "Rel 1")
    usenet.job(1, "/downloads/manga/.usenet/Rel 1")
    across_disks(monkeypatch)

    def full(a, b):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(dc.shutil, "copytree", lambda a, b, **kw: (b.mkdir(), full(a, b)))
    [t] = usenet.settle()
    assert (t["state"], t["problem"]["code"]) == ("moving", "not_moved") and (src / "T01.cbz").exists()
    assert sorted(p.name for p in usenet.lire.iterdir()) == [".usenet", "Series 1"]


def test_a_name_taken_during_the_copy_is_never_written_over(usenet, monkeypatch):
    fill(usenet.lire / ".usenet", "Rel 1.cbz")
    usenet.job(1, "/downloads/manga/.usenet/Rel 1.cbz")
    across_disks(monkeypatch)
    real, series = dc.shutil.copy2, usenet.lire / "Series 1"

    def slow(a, b, **kw):
        real(a, b, **kw)
        (series / "Rel 1.cbz").write_bytes(b"another file")

    monkeypatch.setattr(dc.shutil, "copy2", slow)
    assert usenet.settle()[0]["problem"]["code"] == "not_moved"
    assert (series / "Rel 1.cbz").read_bytes() == b"another file"
    monkeypatch.setattr(dc.shutil, "copy2", real)
    [t] = usenet.settle()
    assert t["content_path"] == "/data/manga/Series 1/Rel 1 (2).cbz" and t["problem"] is None


def test_a_job_finished_where_lire_cannot_see_says_so(usenet):
    usenet.job(1, "/config/complete/Rel 1")
    [t] = usenet.settle()
    assert t["state"] == "moving"  # never imported
    assert t["problem"] == {"code": "unseen_folder", "path": "/config/complete/Rel 1"}
    fill(usenet.lire / ".usenet" / "Rel 1")
    usenet.sab.listed[0]["content_path"] = "/downloads/manga/.usenet/Rel 1"  # the category is corrected
    [t] = usenet.settle()
    assert t["problem"] is None and t["state"] == dc.DONE_UP


def test_the_folder_of_several_jobs_is_never_moved_as_one_of_them(usenet):
    box = usenet.lire / ".usenet"
    fill(box / "Rel 2")
    usenet.job(1, "/downloads/manga/.usenet")  # a category without a folder per job
    usenet.job(2, "/downloads/manga/.usenet/Rel 2", state="moving")
    first, _ = usenet.settle()
    assert first["problem"]["code"] == "shared_folder" and (box / "Rel 2" / "T01.cbz").exists()
    usenet.sab.listed.clear()
    usenet.job(3, "/downloads/manga")  # the library itself
    assert usenet.settle()[0]["problem"]["code"] == "shared_folder" and usenet.lire.exists()
    usenet.sab.listed.clear()
    usenet.job(4, "/downloads/manga/.usenet", folder="/data/manga/.usenet/inside")
    assert usenet.settle()[0]["problem"]["code"] == "shared_folder" and (box / "Rel 2").exists()


def test_two_jobs_in_one_folder_move_together_once_both_are_done(usenet):
    src = fill(usenet.lire / ".usenet" / "Rel")
    for n, state in ((1, dc.DONE_UP), (2, "moving")):
        usenet.job(n, "/downloads/manga/.usenet/Rel", name="Rel", state=state, folder="/data/manga/Series")
    usenet.settle()
    assert src.exists()  # the second is still at work in there
    usenet.sab.listed[1]["state"] = dc.DONE_UP
    a, b = usenet.settle()
    assert a["content_path"] == b["content_path"] == "/data/manga/Series/Rel" and not src.exists()
    assert a["state"] == b["state"] == dc.DONE_UP


def test_the_empty_folder_a_job_leaves_goes_but_no_other(usenet):
    for n, extra in ((1, None), (2, "other.txt")):
        box = fill(usenet.lire / ".usenet" / f"Rel {n}")
        if extra:
            (box / extra).write_bytes(b"x")
        usenet.job(n, f"/downloads/manga/.usenet/Rel {n}/T01.cbz")
    usenet.settle()
    assert (usenet.lire / "Series 1" / "T01.cbz").exists() and (usenet.lire / "Series 2" / "T01.cbz").exists()
    assert [p.name for p in (usenet.lire / ".usenet").iterdir()] == ["Rel 2"]


def test_every_client_failure_has_a_code_and_words():
    down = dc.ClientDown("HTTP 502", client="Box")
    assert dc.client_words(down)[0] == "qbittorrent_down" and "Box, HTTP 502" in dc.client_words(down)[1]
    assert dc.client_words(dc.ClientDown("Box, HTTP 502", client="Box"))[1].count("Box") == 1
    for exc, code in ((dc.Unsupported("Box", "move"), "client_cannot"), (dc.NoClient("usenet"), "no_client"),
                      (dc.BadRelease("x"), "bad_release"), (dc.ClientError("no", "Box"), "client_refused"),
                      (httpx.ReadTimeout(""), "qbittorrent_down")):
        assert dc.client_words(exc)[0] == code and dc.client_words(exc)[1]
