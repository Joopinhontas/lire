import asyncio
import time

import httpx
from fastapi.testclient import TestClient

from test_auth import app_module  # noqa: F401  (fixture)


def test_a_loop_survives_any_error(app_module, monkeypatch):  # noqa: F811
    main = app_module
    passes, naps = [], []
    real_sleep = asyncio.sleep

    async def fast_sleep(seconds):
        naps.append(seconds)
        await real_sleep(0)

    async def step():
        passes.append(1)
        if len(passes) <= 3:
            raise [ValueError("bug"), httpx.ConnectError("down"), KeyError("x")][len(passes) - 1]

    async def run():
        task = asyncio.create_task(main.run_forever("t", step, 45))
        while len(passes) < 5:
            await real_sleep(0)
        alive = not task.done()
        task.cancel()
        return alive

    monkeypatch.setattr(main.asyncio, "sleep", fast_sleep)
    assert asyncio.run(run())
    assert naps[1:5] == [90, 180, 300, 45]  # backs off while failing (capped), back to normal after a good pass
    assert main.LOOPS["t"]["beat"] > time.time() - 5


def test_scanner_pass_survives_startup_failures(app_module, monkeypatch):  # noqa: F811
    main = app_module
    calls = []

    async def broken(*a, **k):
        raise RuntimeError("kavita answered nonsense")

    async def no_torrents(**params):
        calls.append("torrents")
        return []

    monkeypatch.setattr(main, "prepare_libraries", broken)
    monkeypatch.setattr(main, "ensure_covers", broken)
    monkeypatch.setattr(main.svc.qbit, "torrents", no_torrents)
    asyncio.run(main.scanner_pass())
    assert calls == ["torrents", "torrents"] and main.scan["tick"] == 1


def test_healthz_reports_dead_and_stalled_loops(app_module):  # noqa: F811
    main = app_module
    client = TestClient(main.app)
    assert client.get("/healthz").json() == {"ok": True}

    class Task:
        def __init__(self, ended):
            self.ended = ended

        def done(self):
            return self.ended

    now = time.time()
    main.LOOPS.update(scanner={"task": Task(True), "beat": now, "stale": 900},
                      watchdog={"task": Task(False), "beat": now - 2000, "stale": 1800},
                      follow={"task": Task(False), "beat": now - 2000, "stale": 3600})
    r = client.get("/healthz")
    assert r.status_code == 503
    assert r.json() == {"ok": False, "loops": {"scanner": "dead", "watchdog": "stalled"}}


def test_loops_start_with_the_app_and_stay_up_when_services_are_down(app_module, monkeypatch):  # noqa: F811
    main = app_module

    async def down(*a, **k):
        raise httpx.ConnectError("nothing listens there")

    monkeypatch.setattr(main.svc.qbit, "torrents", down)
    monkeypatch.setattr(main.svc.kavita, "request", down)
    with TestClient(main.app) as client:
        time.sleep(0.3)
        assert set(main.LOOPS) == set(main.LOOP_PLAN) >= {"scanner", "watchdog", "tidy", "anilist", "backup",
                                                          "monitor_refresh", "monitor_search", "monitor_rss"}
        assert client.get("/healthz").json() == {"ok": True}
        assert not any(state["task"].done() for state in main.LOOPS.values())
