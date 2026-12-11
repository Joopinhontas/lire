import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

from test_auth import ENV

FIX = Path(__file__).parent / "fixtures"


def drop_app_modules():
    """Forget the stateful app modules (pure helpers like parse stay), so a fresh import sees this test's fakes."""
    for name in ("main", "services", "features", "notify", "tidy", "wrapped", "collection"):
        sys.modules.pop(name, None)


@pytest.fixture()
def app_module(tmp_path, monkeypatch):
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
    drop_app_modules()
    import main  # noqa: PLC0415
    main.bootstrap_admin()
    return main


def berserk_entry(main):
    raws = json.load(open(FIX / "Berserk.json"))
    for r in raws:
        r["downloadUrl"] = "http://prowlarr/" + (r["infoHash"] or r["title"])
    releases = [main.analyse(r, [main.alias_tokens("Berserk")]) for r in raws]
    return {"at": 0, "card": {"title": "Berserk"}, "folder": "Berserk", "releases": releases, "queries": set(),
            "by_key": {main.release_key(r.raw): r for r in releases}, "names": ["Berserk"], "fr": [],
            "kind": "manga", "tag": "lire-30002", "anilist_id": 30002}


def torrent_of(release, **extra):
    return {"hash": release.info_hash.upper(), "name": release.title, "category": "manga", "progress": 0.2,
            "tags": "lire, lire-30002, lire-lang-fr", "state": "stalledDL", **extra}


@pytest.fixture()
def qbit(app_module, monkeypatch):
    """Berserk loaded from the fixture and a recording qBittorrent; any file deletion fails the test."""
    main = app_module
    entry = berserk_entry(main)
    calls = {"added": [], "stopped": [], "tagged": [], "entry": entry}

    async def fake_load(anilist_id, query, refresh):
        return entry

    async def fake_fetch(url):
        return "magnet", "magnet:?xt=urn:btih:x"

    async def fake_add(kind, payload, save, tags, category="manga"):
        calls["added"].append(save)

    async def noop(*a, **k):
        return None

    async def fake_stop(hashes):
        calls["stopped"].extend(hashes)

    async def fake_tags(hashes, tags):
        calls["tagged"].append((hashes, tags))

    async def forbidden(hashes):
        raise AssertionError("the watchdog must never delete downloaded files")

    monkeypatch.setattr(main, "load_series", fake_load)
    monkeypatch.setattr(main.svc, "fetch_torrent", fake_fetch)
    monkeypatch.setattr(main.svc.qbit, "add", fake_add)
    monkeypatch.setattr(main.svc.qbit, "top_priority", noop)
    monkeypatch.setattr(main.svc.qbit, "stop", fake_stop)
    monkeypatch.setattr(main.svc.qbit, "add_tags", fake_tags)
    monkeypatch.setattr(main.svc.qbit, "delete", forbidden)
    return main, calls


def grabbed(main):
    with main.db() as con:
        return con.execute("SELECT release, info_hash FROM grabs").fetchall()


def test_stalled_pack_is_paused_and_replaced_without_deleting(qbit):
    main, calls = qbit
    entry = calls["entry"]
    pack = next(r for r in entry["releases"] if r.title.startswith("Berserk (01-41+)"))
    torrent = torrent_of(pack)
    result = asyncio.run(main.replace_source(pack.info_hash, [torrent]))
    assert result["replaced"] and result["reason"] is None and result["added"]
    assert calls["stopped"] == [torrent["hash"]] and calls["tagged"] == [([torrent["hash"]], "lire-stalled")]
    assert calls["added"] and all(path.endswith("/Berserk") for path in calls["added"])
    assert pack.info_hash in main.failed_hashes()
    covered = set()
    for title, _ in grabbed(main):
        covered |= next(r.volumes for r in entry["releases"] if r.title == title)
    assert set(range(1, 42)) <= covered
    assert pack.title not in [title for title, _ in grabbed(main)]


def test_replacing_twice_grabs_nothing_twice(qbit):
    main, calls = qbit
    entry = calls["entry"]
    pack = next(r for r in entry["releases"] if r.title.startswith("Berserk (01-41+)"))
    torrent = torrent_of(pack)
    asyncio.run(main.replace_source(pack.info_hash, [torrent]))
    first = grabbed(main)
    # the pause failed the first time: the replacements are in qBittorrent, the stalled torrent still runs
    listing = [torrent, *({"hash": h, "tags": "lire, lire-30002, lire-lang-fr", "category": "manga"} for _, h in first)]
    result = asyncio.run(main.replace_source(pack.info_hash, listing))
    assert result == {"replaced": True, "added": [], "reason": None}
    assert grabbed(main) == first and len(calls["stopped"]) == 2


def test_no_alternative_leaves_the_torrent_alone(qbit):
    main, calls = qbit
    entry = calls["entry"]
    for r in entry["releases"]:
        if r.title != "Berserk - T43 [Fan] [CBZ] [FR]":
            r.seeders = 0
    lone = next(r for r in entry["releases"] if r.title == "Berserk - T43 [Fan] [CBZ] [FR]")
    result = asyncio.run(main.replace_source(lone.info_hash, [torrent_of(lone)]))
    assert result == {"replaced": False, "added": [], "reason": "no_alternative"}
    assert calls["stopped"] == [] and calls["added"] == [] and lone.info_hash not in main.failed_hashes()
    assert asyncio.run(main.replace_source("0" * 40, []))["reason"] == "unknown_torrent"
    foreign = {"hash": "a" * 40, "tags": "", "category": "manga"}
    assert asyncio.run(main.replace_source("a" * 40, [foreign]))["reason"] == "not_lire"


def test_blacklist_expires(app_module):
    main = app_module
    with main.db() as con:
        con.execute("INSERT INTO failed VALUES ('old', 'x', ?), ('recent', 'y', ?)",
                    (time.time() - main.FAILED_TTL - 60, time.time() - 3600))
    assert main.failed_hashes() == {"recent"}


def test_watchdog_waits_hours_and_skips_paused_or_replaced(app_module, monkeypatch):
    main = app_module
    asked = []

    async def fake_replace(info_hash, torrents=None):
        asked.append(info_hash)
        return {"replaced": False, "added": [], "reason": "no_alternative"}

    monkeypatch.setattr(main, "replace_source", fake_replace)
    base = {"category": "manga", "progress": 0.2, "dlspeed": 0}
    torrents = [{**base, "hash": "a" * 40, "tags": "lire, lire-1", "state": "stalledDL"},
                {**base, "hash": "b" * 40, "tags": "lire, lire-1", "state": "metaDL"},
                {**base, "hash": "c" * 40, "tags": "lire, lire-1", "state": "pausedDL"},
                {**base, "hash": "d" * 40, "tags": "lire, lire-1, lire-stalled", "state": "stalledDL"}]
    assert main.STALL_AFTER == 6 * 3600 and main.DEAD_AFTER["metaDL"] == 3600
    asyncio.run(main.watchdog(torrents))
    assert set(main.watch) == {"a" * 40, "b" * 40} and asked == []
    for w in main.watch.values():
        w["since"] -= 2 * 3600  # two hours without a byte: only the one still looking for metadata is given up
    asyncio.run(main.watchdog(torrents))
    assert asked == ["b" * 40]
    for w in main.watch.values():
        w["since"] -= 5 * 3600
    asyncio.run(main.watchdog(torrents))
    assert asked == ["b" * 40, "a" * 40]  # and a failed attempt is not retried at every pass


def test_pause_falls_back_on_older_qbittorrent(app_module):
    import httpx
    main = app_module
    paths = []

    def handler(request):
        paths.append(request.url.path)
        return httpx.Response(404 if request.url.path.endswith("/torrents/stop") else 200)

    qbit = main.svc.Qbit()
    qbit.client = httpx.AsyncClient(base_url="http://qbit.test/api/v2", transport=httpx.MockTransport(handler))
    asyncio.run(qbit.stop(["abc"]))
    assert paths == ["/api/v2/torrents/stop", "/api/v2/torrents/pause"]
