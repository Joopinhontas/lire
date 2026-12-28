"""Work a button starts that outlasts the page (commands.py): approving a request and "Search now"."""
import asyncio

import pytest
from test_upstream import notes, world  # noqa: F401  the fixture


@pytest.fixture()
def slow(world, monkeypatch):  # noqa: F811
    """The download links answer once `gate` is set, long after the page got its answer."""
    main = world.main
    import commands
    monkeypatch.setattr(commands, "GRACE", 0.05)
    world.shelf, world.gate, world.asked, world.refused = [], asyncio.Event(), [], set()
    read = main.svc.fetch_torrent

    async def link(url):
        world.asked.append(url)
        await world.gate.wait()
        if url in world.refused:
            raise main.httpx.HTTPStatusError("no", request=main.httpx.Request("GET", url),
                                             response=main.httpx.Response(429))
        return await read(url)
    monkeypatch.setattr(main.svc, "fetch_torrent", link)
    monkeypatch.setattr(main.svc, "TRIES", 1)
    return world


async def asked_by_ami(world, volumes=(1, 2, 3)):  # noqa: F811
    """A member's request, waiting for approval."""
    main = world.main
    import features
    entry = await main.load_entry("manga", "900001", "", False)
    keys = [k for k, r in entry["by_key"].items() if set(r.volumes) & set(volumes)]
    with main.db() as con:
        ami = main.get_user_by_id(con.execute("SELECT id FROM users WHERE username = 'ami'").fetchone()[0])
    return features.hold(entry, keys, ami, "fr")["request"]["id"]


async def settled(check, tries=200):
    for _ in range(tries):
        if res := await check():
            return res
        await asyncio.sleep(0.01)
    raise AssertionError("never settled")


def lists(c):
    async def read():
        return (await c.get("/api/admin/requests")).json()
    return read


async def decided(c, rid):
    async def check():
        data = await lists(c)()
        return next((r for r in [*data["pending"], *data["recent"]] if r["id"] == rid and not r["approving"]), None)
    return await settled(check)


def test_a_quick_approval_answers_with_its_result(slow):
    async def go(c):
        slow.gate.set()
        rid = await asked_by_ami(slow)
        res = (await c.post(f"/api/admin/requests/{rid}/approve")).json()
        assert "started" not in res and len(res["added"]) == 3 and res["request"]["status"] == "approved"
    slow.scenario(go)
    assert [k for k, _ in notes(slow.main, "ami")] == ["request_approved"] and "not_sent" not in dict(notes(slow.main))


def test_a_long_approval_goes_on_without_the_page_and_runs_once(slow):
    async def go(c):
        rid = await asked_by_ami(slow)
        first = await c.post(f"/api/admin/requests/{rid}/approve")
        assert first.status_code == 200 and first.json()["started"] and first.json()["request"]["approving"]
        assert first.json()["request"]["status"] == "pending"  # a restart now leaves it to approve again
        again = await c.post(f"/api/admin/requests/{rid}/approve")
        assert again.json()["started"] and len(slow.asked) == 3
        for path in (f"/api/requests/{rid}", f"/api/admin/requests/{rid}/refuse"):  # too late: said, not ignored
            res = await (c.delete(path) if path.startswith("/api/r") else c.post(path, json={"reason": ""}))
            assert res.status_code == 409 and "already being downloaded" in res.json()["detail"]
        slow.gate.set()
        done = await decided(c, rid)
        assert done["status"] == "approved" and done["not_sent"] is None and len(slow.sent) == len(slow.asked) == 3
        assert (await c.post(f"/api/admin/requests/{rid}/approve")).status_code == 409
    slow.scenario(go)
    assert [k for k, _ in notes(slow.main, "ami")] == ["request_approved"]


def test_what_is_asked_during_an_approval_is_another_request(slow):
    async def go(c):
        rid = await asked_by_ami(slow, (1, 2))
        await c.post(f"/api/admin/requests/{rid}/approve")
        assert await asked_by_ami(slow, (1, 2)) == rid  # nothing more than what is being sent
        more = await asked_by_ami(slow, (2, 3))
        assert more != rid
        slow.gate.set()
        assert (await decided(c, rid))["volumes"] == [1, 2]
        assert [(r["id"], r["volumes"]) for r in (await lists(c)())["pending"]] == [(more, [3])]
    slow.scenario(go)


def test_a_failed_approval_says_why_and_can_be_tried_again(slow):
    async def go(c):
        rid = await asked_by_ami(slow)
        slow.refused = {f"http://prowlarr.test/dl/{n}" for n in (1, 2, 3)}
        assert (await c.post(f"/api/admin/requests/{rid}/approve")).json()["started"]
        slow.gate.set()
        left = await decided(c, rid)
        assert left["status"] == "pending" and "too many requests" in left["failed"]
        assert [k for k, _ in notes(slow.main)][-1] == "not_sent" and "too many requests" in notes(slow.main)[-1][1]
        assert notes(slow.main, "ami") == []  # still waiting, as they left it
        slow.refused = {"http://prowlarr.test/dl/3"}
        res = (await c.post(f"/api/admin/requests/{rid}/approve")).json()
        assert len(res["added"]) == 2 and len(res["errors"]) == 1
        done = await decided(c, rid)
        assert done["status"] == "approved" and done["failed"] is None and "too many requests" in done["not_sent"]
    slow.scenario(go)
    told = notes(slow.main, "ami")
    assert [k for k, _ in told] == ["request_approved", "not_sent"] and "too many requests" in told[1][1]


def test_an_approval_waits_for_a_reader_that_is_silent(slow):
    async def go(c):
        rid = await asked_by_ami(slow)
        slow.down("kavita.test")
        res = await c.post(f"/api/admin/requests/{rid}/approve")
        assert res.status_code == 502 and "Kavita" in res.json()["detail"] and not slow.asked
        assert "Kavita" in (await decided(c, rid))["failed"]
    slow.scenario(go)


def followed(world):  # noqa: F811
    import monitor
    sid, _ = monitor.monitor_series("manga", "900001", "fr", title="Paper Orchard", user_id=1)
    monitor.add_volumes(sid, set(range(1, 7)), True)
    with world.main.db() as con:
        con.execute("UPDATE series_monitor SET names = ?, folder = 'Paper Orchard', refreshed_at = 1 WHERE id = ?",
                    ('["Paper Orchard"]', sid))
    return sid


def test_a_long_search_goes_on_without_the_page_and_runs_once(slow):
    sid = followed(slow)

    async def go(c):
        path = f"/api/servarr/series/{sid}"
        res = (await c.post(f"{path}/search", json={})).json()
        assert res["started"] and res["result"] is None and res["series"]["searching"]
        assert (await c.post(f"{path}/search", json={})).json()["started"] and len(slow.asked) == 4  # four at a time
        assert all(i["searching"] for i in (await c.get("/api/servarr/wanted?kind=missing")).json()["items"])
        slow.refused = {"http://prowlarr.test/dl/6"}
        slow.gate.set()

        async def end():
            series = (await c.get(path)).json()
            return None if series["searching"] else series
        last = (await settled(end))["last_result"]
        assert last["grabbed"] == [1, 2, 3, 4, 5] and "too many requests" in last["not_sent"]
        assert len(slow.sent) == 5 and len(slow.asked) == 6
    slow.scenario(go)
    assert [k for k, _ in notes(slow.main)] == ["grabbed", "not_sent"]


def test_two_searches_of_a_series_follow_each_other(slow, monkeypatch):
    """All its volumes, then one of them: started together, both would find volume 2 missing."""
    sid = followed(slow)
    import monitor
    at_work, most = [0], [0]

    async def search(s, *a):
        at_work[0] += 1
        most[0] = max(most[0], at_work[0])
        await slow.gate.wait()
        at_work[0] -= 1
        return {"at": 0, "grabbed": [], "upgraded": [], "review": [], "missing": [], "error": None}
    monkeypatch.setattr(monitor, "search_series", search)

    async def go(c):
        for body in ({}, {"numbers": [2]}):
            assert (await c.post(f"/api/servarr/series/{sid}/search", json=body)).json()["started"]
        slow.gate.set()

        async def end():
            return not (await c.get(f"/api/servarr/series/{sid}")).json()["searching"]
        await settled(end)
    slow.scenario(go)
    assert most == [1]


def test_a_search_that_fails_after_the_page_leaves_its_reason(slow, monkeypatch):
    sid = followed(slow)
    import monitor

    async def search(s, *a):
        await slow.gate.wait()
        raise slow.main.httpx.ConnectError("nothing listens there")
    monkeypatch.setattr(monitor, "search_series", search)

    async def go(c):
        assert (await c.post(f"/api/servarr/series/{sid}/search", json={})).json()["started"]
        slow.gate.set()

        async def end():
            series = (await c.get(f"/api/servarr/series/{sid}")).json()
            return None if series["searching"] else series
        assert "unavailable" in (await settled(end))["last_result"]["error"]
        quick = await c.post(f"/api/servarr/series/{sid}/search", json={})
        assert quick.status_code == 502 and quick.json()["error"] == "search_down"  # in time: said to the page
    slow.scenario(go)
    assert [k for k, _ in notes(slow.main)] == ["not_sent"]
