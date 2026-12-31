"""Lire's tags kept in its database instead of qBittorrent (Config.tags_in_lire)."""
import asyncio
import itertools
import re
import sqlite3
import time
from pathlib import Path

import pytest

import db as database
import dlclients as dc

A, B, C = "aa" * 20, "bb" * 20, "cc" * 20
SEEN = {A: "lire, lire-105398, lire-lang-fr, lire-picked, lire-scanned", B: "lire, lire-b-OL893414W, lire-lang-en, films",
        C: "films, lire-later"}


def run(coro):
    return asyncio.run(coro)


class Stopped(BaseException):
    pass


class Qbit(dc.QBittorrent):
    """qBittorrent's tags in memory, listed `lag` seconds late. `gate(call)` may refuse a call, or stop the process."""

    def __init__(self, config):
        super().__init__(config)
        self.on, self.names, self.calls, self.now, self.lag = {}, set(), [], [0.0], 0
        self.gate = lambda call: None

    def put(self, h, tags, added_on=100, **more):
        self.on[h] = {"added_on": added_on, "tags": [(-1e9, dc.split_tags(tags))], **more}
        self.names |= set(dc.split_tags(tags))

    def tags_of(self, h, at=None):
        return next(tags for when, tags in reversed(self.on[h]["tags"]) if at is None or when <= at)

    def called(self, *call):
        self.gate(call)
        self.calls.append(call)

    async def items(self):
        return [{"remote": t.get("remote", h), "hash": h, "name": h[:2], "category": "manga", "save_path": "/data/manga/X",
                 "content_path": f"/data/manga/X/{h[:2]}", "progress": 1, "state": "stalledUP", "added_on": t["added_on"],
                 "tags": ", ".join(self.tags_of(h, self.now[0] - self.lag))} for h, t in self.on.items()]

    def write(self, ids, change):
        for h, t in self.on.items():
            if t.get("remote", h) in ids:
                t["tags"].append((self.now[0], change(self.tags_of(h))))

    async def add(self, kind, payload, save_path, tags, category="manga", name=None, flatten=False):
        self.called("add", tags, category)
        self.put(A, tags)
        return A

    async def add_tags(self, ids, tags):
        self.called("addTags", tuple(ids), tags)
        self.names |= set(dc.split_tags(tags))
        self.write(ids, lambda have: [*dict.fromkeys(have + dc.split_tags(tags))])

    async def remove_tags(self, ids, tags):
        self.called("removeTags", tuple(ids), tuple(tags))
        self.write(ids, lambda have: [x for x in have if x not in tags])

    async def tags(self):
        self.called("tags")
        return sorted(self.names)

    async def delete_tags(self, tags):
        self.called("deleteTags", tuple(tags))
        self.names -= set(tags)
        self.write(list(self.on), lambda have: [x for x in have if x not in tags])

    async def delete(self, ids, files=True):
        self.called("delete", tuple(ids))
        self.on = {h: t for h, t in self.on.items() if h not in ids}


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    path = tmp_path / "lire.db"
    con = sqlite3.connect(path)
    database.migrate(con)
    con.close()
    return Lab(dc.ItemStore(lambda: sqlite3.connect(path)), monkeypatch)


class Lab:
    def __init__(self, store, monkeypatch, cid=1):
        self.store, self.cid = store, cid
        self.client = Qbit(self.config(False))
        real = time.time
        monkeypatch.setattr(time, "time", lambda: real() + self.client.now[0])
        self.restart(False)

    def config(self, on):
        return dc.Config(id=self.cid, name="qB", kind="qbittorrent", url="http://q", tags_in_lire=on)

    def restart(self, on=None):
        """Another process: only the database and the client are left."""
        self.client.cfg = self.config(self.client.cfg.tags_in_lire if on is None else on)
        self.d = dc.Downloads(self.store)
        self.d.configure([self.client.cfg])
        self.d.clients = [self.client]

    def known(self):
        return {t["hash"]: set(dc.split_tags(t["tags"])) for t in run(self.d.torrents())}

    def passes(self, n=1, every=5):
        for _ in range(n):
            self.known()
            run(self.d.move_tags())
            self.client.now[0] += every

    def shown(self):
        return {h: set(self.client.tags_of(h)) for h in self.client.on}


@pytest.fixture()
def full(lab):
    for h, tags in SEEN.items():
        lab.client.put(h, tags)
    lab.client.names |= {"lire-m-Q12", "lire-a-faire", "empty"}
    return lab


BEFORE = {h: set(dc.split_tags(tags)) for h, tags in SEEN.items()}
QUIET = {A: {"lire"}, B: {"lire", "films"}, C: {"films", "lire-later"}}


def test_every_tag_lire_writes_is_its_own_and_none_of_the_user_is(app_module):
    import book_packs
    import importer
    import kinds
    import magazines
    main = app_module
    works = ("OL72W", "gb:zyTCAlFPjgYC", "gb:a_b-c1")
    refs = {kinds.ANILIST: ("105398",), kinds.QUERY: ("asterix-et-obelix", "bd"), kinds.OPENLIBRARY: works,
            kinds.WIKIDATA: ("Q123", "Q123" + magazines.HS, "m:paged-out", "m:paged-out" + magazines.HS)}
    own = [kinds.tag(k.name, ref) for k in kinds.KINDS.values() for ref in refs[k.source]]  # a new source has to be told here
    own += [f"lire-lang-{x}" for x in main.LANGS] + [book_packs.WITH_TAG + x for x in works]
    named = [x for p in Path(dc.__file__).parent.glob("*.py") for x in re.findall(r'^[A-Z_]*TAG = "(lire-[^"]*)"', p.read_text(), re.M)]
    assert {importer.SCANNED_TAG, main.PICKED_TAG, main.STALLED_TAG, dc.APART_TAG, dc.PLACED_TAG, book_packs.WITH_TAG} == set(named)
    own += [x for x in named if x != book_packs.WITH_TAG]
    assert all(dc.OWN_RE.fullmatch(x) for x in own)
    assert not any(dc.OWN_RE.fullmatch(x) for x in (
        "lire", "films", "lire-later", "lire-a-faire", "lire-b-plage", "lire-b-gb:", "lire-m-moi", "lire-m-m:", "lire-lang-", "lire-langue-fr", "Lire-scanned",
        "lire-scanned2", "a-lire-105398", "lire-105398-x", "lire-"))


@pytest.mark.parametrize("lag", [0, 1, 30])
def test_the_switch_moves_the_tags_and_back(full, lag):
    lab, client = full, full.client
    client.lag = lag
    lab.passes(3)
    assert client.calls == [] and lab.known() == BEFORE  # off: as before
    lab.restart(True)
    lab.passes(12)
    assert lab.known() == BEFORE and lab.shown() == QUIET
    lab.passes(5, every=45)
    assert client.names == {"lire", "films", "lire-later", "lire-m-Q12", "lire-a-faire", "empty"}
    calls = len(client.calls)
    lab.passes(5)
    assert len(client.calls) == calls  # nothing left to do, nothing asked
    lab.restart(False)
    for _ in range(12):
        lab.passes()
        assert lab.known() == BEFORE
    assert lab.shown() == BEFORE
    lab.passes(3, every=700)
    assert not lab.store.kept(1) and lab.known() == BEFORE
    calls = len(client.calls)
    lab.passes(3, every=700)
    assert len(client.calls) == calls


@pytest.mark.parametrize("on", [True, False])
@pytest.mark.parametrize("lag", [0, 30])
def test_the_switch_cut_short_anywhere_loses_nothing(tmp_path, monkeypatch, on, lag):
    """Stopped before and after each write, to the client and to the database, then started again."""
    for step in itertools.count():
        path = tmp_path / f"{step}.db"
        con = sqlite3.connect(path)
        database.migrate(con)
        con.close()
        lab = Lab(dc.ItemStore(lambda path=path: sqlite3.connect(path)), monkeypatch)
        for h, tags in SEEN.items():
            lab.client.put(h, tags)
        if not on:
            lab.restart(True)
            lab.passes(12)
        lab.client.lag, left, stopped = lag, [step], False
        lab.restart(on)

        def tick(*_):
            left[0] -= 1
            if left[0] < 0:
                raise Stopped
        save, forget, lab.client.gate = lab.store.save, lab.store.forget, tick
        lab.store.save = lambda *a, tick=tick, save=save, **k: (tick(), save(*a, **k))
        lab.store.forget = lambda *a, tick=tick, forget=forget: (tick(), forget(*a))
        try:
            lab.passes(12, every=5 if on else 300)
        except Stopped:
            stopped = True
        lab.store.save, lab.store.forget, lab.client.gate = save, forget, lambda call: None
        lab.restart()
        assert lab.known() == BEFORE, step
        for _ in range(12):
            lab.passes()
            assert lab.known() == BEFORE, step
        assert lab.shown() == (QUIET if on else BEFORE), step
        if not stopped:
            break
    assert step >= 4


@pytest.mark.parametrize("refused", ["removeTags", "tags", "deleteTags", "addTags"])
def test_a_client_that_refuses_is_told_and_nothing_is_lost(full, refused):
    lab, client = full, full.client

    def gate(call):
        if call[0] == refused:
            raise dc.ClientDown("HTTP 403", "login_refused", "qB")
    client.gate = gate
    lab.restart(True)
    if refused == "addTags":
        lab.passes(5, every=45)
        assert not lab.d.untidy
        lab.restart(False)
    tried = []
    client.gate = lambda call: (tried.append(call), gate(call))
    lab.passes(5, every=45)
    assert lab.known() == BEFORE and lab.d.untidy[1][1] == "HTTP 403"
    assert [c[0] for c in tried].count(refused) == 1  # not at every pass
    run(lab.d.add_tags([B], "lire-scanned"))
    assert "lire-scanned" in lab.known()[B]
    client.gate = lambda call: None
    client.now[0] += dc.UNTIDY
    lab.passes(2)
    assert not lab.d.untidy and lab.known() == {**BEFORE, B: BEFORE[B] | {"lire-scanned"}}
    assert (lab.shown() == QUIET) == (refused != "addTags")


def test_a_database_that_cannot_be_written_leaves_the_tags_in_the_client(full):
    lab = full
    lab.restart(True)

    def full_disk(*_a, **_k):
        raise sqlite3.OperationalError("database or disk is full")
    lab.store.save = full_disk
    lab.passes(2)
    assert lab.known() == BEFORE == lab.shown() and lab.d.untidy[1][1] == "database or disk is full"


def test_a_grab_shows_its_category_the_tag_lire_and_those_of_the_user(lab):
    lab.restart(True)
    run(lab.d.add("magnet", f"magnet:?xt=urn:btih:{A}", "/data/manga/X", "lire,lire-105398,lire-lang-fr,mine", category="manga"))
    assert lab.client.calls == [("add", "lire,mine", "manga")]
    lab.client.lag = 1e6  # its list never shows a later tag: they are known at once
    run(lab.d.add_tags([A], "lire-picked"))
    run(lab.d.add_tags([A], "lire-scanned"))
    assert lab.known()[A] == {"lire", "mine", "lire-105398", "lire-lang-fr", "lire-picked", "lire-scanned"}
    assert len(lab.client.calls) == 1
    lab.restart()
    assert lab.known()[A] == {"lire", "mine", "lire-105398", "lire-lang-fr", "lire-picked", "lire-scanned"}


@pytest.mark.parametrize("error,left", [(dc.ClientError("415"), False), (dc.AlreadyAdded("409"), True), (dc.ClientDown("timeout"), True)])
def test_a_grab_that_fails_keeps_what_lire_knew(lab, error, left):
    lab.restart(True)
    grab = ("magnet", f"magnet:?xt=urn:btih:{A}", "/data/manga/X", "lire,lire-2,lire-lang-fr")

    def gate(call):
        raise error
    lab.client.gate = gate
    with pytest.raises(type(error)):
        run(lab.d.add(*grab))
    assert (A in lab.store.kept(1)) == left  # it is there, or may be
    if not left:
        lab.store.keep(1, A, ["lire-1", "lire-scanned"], 100)
        with pytest.raises(type(error)):
            run(lab.d.add(*grab))
        assert lab.store.kept(1)[A] == (["lire-1", "lire-scanned"], 100)


def test_two_grabs_of_one_torrent_the_refusal_last(lab):
    lab.restart(True)
    second, sent = asyncio.Event(), []

    async def add(kind, payload, save_path, tags, category="manga", name=None, flatten=False):
        sent.append(tags)
        if len(sent) == 1:
            await second.wait()
            raise dc.AlreadyAdded("409")
        lab.client.put(A, tags)
        second.set()
        return A
    lab.client.add = add
    grab = ("magnet", f"magnet:?xt=urn:btih:{A}", "/data/manga/X", "lire,lire-2,lire-lang-fr")

    async def both():
        return await asyncio.gather(lab.d.add(*grab), lab.d.add(*grab), return_exceptions=True)
    assert isinstance(run(both())[0], dc.AlreadyAdded)
    assert lab.known()[A] == {"lire", "lire-2", "lire-lang-fr"}


@pytest.mark.parametrize("on", [True, False])
def test_a_grab_on_its_way_while_the_setting_changes(lab, on):
    lab.client.put(B, "lire, lire-7, lire-lang-fr")
    lab.restart(not on)
    lab.passes(2)

    def saved(call):
        if call[0] == "add":
            lab.client.gate = lambda call: None
            lab.client.cfg = lab.config(on)
            lab.d.configure([lab.client.cfg])
            lab.d.clients = [lab.client]
    lab.client.gate, lab.client.lag = saved, 30
    run(lab.d.add("magnet", f"magnet:?xt=urn:btih:{A}", "/data/manga/X", "lire,lire-7,lire-9,lire-lang-fr", category="manga"))
    lab.passes(60)
    want = {"lire", "lire-7", "lire-9", "lire-lang-fr"}
    assert lab.known()[A] == want and lab.shown()[A] == ({"lire"} if on else want)
    assert not on or lab.client.names == {"lire"}


@pytest.mark.parametrize("way", ["grab", "handover"])
def test_a_torrent_not_shown_yet_when_the_setting_is_saved_keeps_its_tags(lab, way):
    client, real, hidden = lab.client, lab.client.items, [None, 0]
    client.put(B, "lire, lire-7, lire-lang-fr")

    async def items():
        return [t for t in await real() if t["hash"] != hidden[0] or client.now[0] >= hidden[1]]
    client.items = items
    lab.passes(1)
    if way == "grab":
        hidden[:] = A, client.now[0] + 60
        run(lab.d.add("magnet", f"magnet:?xt=urn:btih:{A}", "/data/manga/X", "lire,lire-8,lire-lang-fr", category="manga"))
    else:
        client.put(A, "")
        client.lag = 60
        lab.passes(15)
        run(lab.d.add_tags([A], "lire,lire-8,lire-lang-fr"))
    lab.restart(True)
    lab.passes(60)
    assert lab.known()[A] == {"lire", "lire-8", "lire-lang-fr"} and lab.shown() == {A: {"lire"}, B: {"lire"}}
    assert client.names == {"lire"}


def test_names_the_user_made_with_the_shape_of_lires_are_not_deleted(full):
    full.client.names |= {"lire-2026", "lire-c-plus-tard"}
    full.client.put("dd" * 20, "lire-2025")
    full.restart(True)
    full.passes(8, every=45)
    assert {"lire-2025", "lire-2026", "lire-c-plus-tard"} <= full.client.names
    assert "lire-105398" not in full.client.names and full.shown()["dd" * 20] == {"lire-2025"}


def test_a_v2_magnet_whose_metadata_brings_a_v1_hash(lab):
    client, real, v1 = lab.client, lab.client.items, []

    async def items():
        return [{**t, "remote": B, "hash": v1[0] if v1 else B} for t in await real()]

    async def add(kind, payload, save_path, tags, category="manga", name=None, flatten=False):
        client.put(B, tags)
        return B
    client.items, client.add = items, add
    lab.restart(True)
    run(lab.d.add("magnet", f"magnet:?xt=urn:btmh:1220{B}{'b' * 24}", "/data/manga/X", "lire,lire-5,lire-lang-fr", category="manga"))
    assert lab.known() == {B: {"lire", "lire-5", "lire-lang-fr"}}
    v1.append(A)
    assert lab.known() == {A: {"lire", "lire-5", "lire-lang-fr"}} and set(lab.store.kept(1)) == {A}


@pytest.mark.parametrize("on", [True, False])
def test_settings_saved_while_two_clients_are_tagged(lab, monkeypatch, on):
    other = Lab(lab.store, monkeypatch, cid=2)
    lab.client.put(A, "lire, lire-1")
    other.client.put(B, "lire, lire-2")
    clients = [lab.client, other.client]
    for c in clients:
        c.cfg = dc.Config(id=c.cfg.id, name=f"qB{c.cfg.id}", kind="qbittorrent", url="http://q", tags_in_lire=on)

    def saved(call=None):
        lab.d.configure([c.cfg for c in clients])
        lab.d.clients = clients
    saved()
    lab.known()
    lab.client.gate = saved
    run(lab.d.add_tags([A, B], "lire-scanned,mine"))
    assert lab.known() == {A: {"lire", "lire-1", "lire-scanned", "mine"}, B: {"lire", "lire-2", "lire-scanned", "mine"}}


def test_the_same_torrent_added_again_is_another_one(full):
    lab, client = full, full.client
    lab.restart(True)
    lab.passes(2)
    del client.on[A]
    lab.passes()
    client.put(A, "lire", added_on=200)
    assert lab.known()[A] == {"lire"}  # handed over by hand: nothing of the first one
    run(lab.d.delete([A]))
    assert A not in lab.store.kept(1)
    del client.on[B]
    lab.known()
    client.put(B, "", added_on=300)
    assert lab.known()[B] == set()


def test_a_tag_just_put_on_a_torrent_that_is_not_lires_survives_the_sweep(full):
    lab, client = full, full.client
    client.lag = 60
    lab.known()
    run(lab.d.add_tags([C], "lire-9"))
    lab.restart(True)
    lab.passes(3)
    assert "lire-9" in lab.shown()[C]


def test_saving_the_settings_tries_again_at_once(full):
    lab = full
    lab.restart(True)
    lab.d.untidy[1] = (time.time() + dc.UNTIDY, "HTTP 403")
    lab.d.configure([lab.client.cfg])
    assert not lab.d.untidy


def test_a_torrent_is_handed_over_and_taken_back_by_hand_with_the_tag_lire(full):
    lab, client = full, full.client
    lab.restart(True)
    lab.passes(2)
    client.put(C, "lire", added_on=5)
    assert lab.known()[C] == {"lire"}
    run(lab.d.add_tags([C], "lire-scanned"))
    assert lab.known()[C] == {"lire", "lire-scanned"} and lab.shown()[C] == {"lire"}
    client.write([A], lambda have: [])
    assert lab.known()[A] == set()
    client.put("dd" * 20, "", added_on=7)  # taken over from a search: the client shows it, Lire knows the rest
    lab.known()
    run(lab.d.add_tags(["dd" * 20], "lire,lire-9,lire-lang-fr,lire-apart", category="manga"))
    assert lab.shown()["dd" * 20] == {"lire"} and lab.known()["dd" * 20] == {"lire", "lire-9", "lire-lang-fr", "lire-apart"}


def test_a_hybrid_torrent_listed_under_another_hash(lab):
    lab.client.put(A, "lire, lire-1, lire-lang-fr", remote=B)
    lab.known()
    run(lab.d.add_tags([A], "lire-picked"))
    lab.restart(True)
    lab.passes(2)
    run(lab.d.add_tags([A], "lire-scanned"))
    know = {A: {"lire", "lire-1", "lire-lang-fr", "lire-picked", "lire-scanned"}}
    assert lab.known() == know and lab.shown() == {A: {"lire"}}
    lab.restart(False)
    lab.passes(2)
    assert lab.known() == know and lab.shown() == know


def test_switched_off_and_on_again_before_the_client_shows_it(full):
    lab = full
    lab.client.lag = 60
    for on in (True, False, True, False, True, False):
        lab.restart(on)
        for _ in range(2):
            lab.passes()
            assert lab.known() == BEFORE
        run(lab.d.add_tags([B], "lire-lang-en"))
    lab.passes(8, every=300)
    assert lab.known() == BEFORE and lab.shown() == BEFORE and not lab.store.kept(1)


def test_two_clients_with_the_same_torrent(lab, monkeypatch):
    other = Lab(lab.store, monkeypatch, cid=2)
    lab.client.put(A, "lire, lire-1")
    other.client.put(A, "lire, lire-2")
    lab.restart(True)
    lab.passes(2)
    other.passes(2)
    assert lab.known() == {A: {"lire", "lire-1"}} and other.known() == {A: {"lire", "lire-2"}}
    assert other.shown() == {A: {"lire", "lire-2"}} and set(lab.store.kept(1)) == {A} and not lab.store.kept(2)


def test_a_lost_database_leaves_the_tag_lire_only(full):
    lab = full
    lab.restart(True)
    lab.passes(2)
    lab.store.forget(1, [A, B])
    assert lab.known() == QUIET


def test_the_setting_is_only_for_qbittorrent_and_told_in_health(app_module):
    from test_dlclients import CSRF, as_user
    main = app_module
    client = as_user(main, "admin")[0]
    [first] = client.get("/api/admin/download-clients").json()["clients"]
    assert first["tags_in_lire"] is False
    url, body = f"/api/admin/download-clients/{first['id']}", {"name": "qB", "kind": "qbittorrent", "url": "http://x"}
    [saved] = client.put(url, json={**body, "tags_in_lire": True}, headers=CSRF).json()["clients"]
    assert saved["tags_in_lire"] and main.svc.qbit.first().cfg.tags_in_lire
    res = client.post("/api/admin/download-clients", json={"name": "T", "kind": "transmission", "url": "http://t",
                                                           "tags_in_lire": True}, headers=CSRF).json()
    assert [c["tags_in_lire"] for c in res["clients"]] == [True, False]
    main.svc.qbit.untidy[first["id"]] = (0, "HTTP 403")
    [told] = [i for i in client.get("/api/admin/system/health").json()["items"] if i["code"] == "tags_left"]
    assert told == {"level": "warning", "code": "tags_left", "params": {"client": "qB", "err": "HTTP 403"}}
