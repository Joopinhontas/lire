"""The notice of a new version: what GitHub's list of releases becomes, when it is read, who is told."""
import asyncio
import json
import shutil
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from test_connect import add, wire  # noqa: F401  (fixture)
from test_features import as_user
from test_ops import admin

OLD = "2026-01-01T00:00:00Z"


def release(tag, body="### Fixed\n- Something.", at=OLD, **more):
    return {"tag_name": tag, "draft": False, "prerelease": False, "published_at": at, "body": body,
            "html_url": f"https://github.com/Joopinhontas/lire/releases/tag/{tag}", **more}


@pytest.fixture()
def github(app_module, monkeypatch):
    """The app at version 3.7.0, with GitHub's answer in `github.answer` and the requests it received."""
    import system
    import updates

    class Hub:
        answer = [release("v3.7.0")]
        status = 200
        seen: list = []
    hub = Hub()
    hub.seen = []

    def handler(request):
        hub.seen.append(request)
        if isinstance(hub.answer, Exception):
            raise hub.answer
        text = hub.answer if isinstance(hub.answer, str) else json.dumps(hub.answer)
        return httpx.Response(hub.status, text=text)
    monkeypatch.setattr(app_module.svc, "http", httpx.AsyncClient(transport=httpx.MockTransport(handler), headers=app_module.svc.UA))
    monkeypatch.setattr(system, "VERSION", "3.7.0")
    hub.main, hub.updates = app_module, updates
    hub.run = lambda: asyncio.run(updates.update_pass())
    return hub


def later(hub, seconds):
    """Move the last check back in time."""
    hub.updates._state["tried"] = time.time() - seconds


def test_the_newest_release_is_offered_with_what_changed_since(github):
    github.answer = [release("v3.7.1"), release("v3.10.0", "### Added\n- **Ten**."), release("v3.9.0"), release("v3.7.0"), release("v3.6.0")]
    github.run()
    found = github.updates.available()
    assert found["version"] == "3.10.0" and found["url"].endswith("/v3.10.0")  # by number, not by date nor by letter
    assert [n["version"] for n in found["notes"]] == ["3.10.0", "3.9.0", "3.7.1"]
    assert found["notes"][0]["text"] == "### Added\n- **Ten**."


@pytest.mark.parametrize("odd", [
    release("v4.0.0", draft=True), release("v4.0.0", prerelease=True), release("v4.0.0-rc1"), release("nightly"),
    release("v4.0.0", at=None), {"tag_name": None}, {}, "v4.0.0", None])
def test_what_is_not_a_finished_version_is_never_offered(github, odd):
    github.answer = [odd, release("v3.7.0")]
    github.run()
    assert github.updates.available() is None


def test_a_release_waits_for_its_image(github):
    """The image is built after the release is published: until then, pulling would bring the old one back."""
    just_now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 60))
    github.answer = [release("v3.8.0", at=just_now), release("v3.7.0")]
    github.run()
    assert github.updates.available() is None
    github.answer[0]["published_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - github.updates.SETTLE - 5))
    later(github, 90000)
    github.run()
    assert github.updates.available()["version"] == "3.8.0"


def test_the_notice_ends_once_lire_is_updated(github, monkeypatch):
    import system
    github.answer = [release("v3.8.0")]
    github.run()
    assert github.updates.available()
    monkeypatch.setattr(system, "VERSION", "3.8.0")  # restarted on the new image, GitHub not read again yet
    assert github.updates.available() is None


def test_github_is_read_once_a_day_and_told_nothing(github):
    github.run()
    github.run()
    assert len(github.seen) == 1
    later(github, 86400 + 5)
    github.run()
    assert len(github.seen) == 2
    github.main.LOOPS["updates"] = {"forced": True}  # System > Tasks > Run now
    github.run()
    assert len(github.seen) == 3
    asked = github.seen[0]
    assert asked.url.host == "api.github.com" and asked.method == "GET" and not asked.content
    assert "3.7.0" not in str(asked.url) + str(dict(asked.headers))  # not even the version installed here


def test_switched_off_nothing_is_read_nor_shown(github):
    import settings
    github.answer = [release("v3.8.0")]
    github.run()
    settings.put({"general.update_check": False})
    later(github, 90000)
    github.run()
    assert len(github.seen) == 1 and github.updates.available() is None


@pytest.mark.parametrize("answer, status", [
    (httpx.ConnectError("no route"), 200), (httpx.ReadTimeout("slow"), 200), ({"message": "rate limit"}, 403),
    ("<html>sign in</html>", 200), ({"message": "not a list"}, 200), ("", 302)])
def test_github_out_of_reach_keeps_what_was_known(github, answer, status, caplog):
    """A server without access to the Internet, or behind a filter: no alarm, no failed task, tried again in an hour."""
    github.answer = [release("v3.8.0")]
    github.run()
    github.answer, github.status = answer, status
    later(github, 90000)
    github.run()
    assert github.updates.available()["version"] == "3.8.0"
    assert not [r for r in caplog.records if r.levelname in ("WARNING", "ERROR")]
    github.run()
    assert len(github.seen) == 2  # not at once
    later(github, 3700)
    github.run()
    assert len(github.seen) == 3


def test_long_notes_are_cut(github):
    github.answer = [release(f"v3.{n}.0", "x" * 50000) for n in range(8, 40)]
    github.run()
    notes = github.updates.available()["notes"]
    assert len(notes) == github.updates.MAX_NOTES and all(len(n["text"]) <= github.updates.MAX_TEXT for n in notes)
    assert notes[0]["version"] == "3.39.0"


def test_a_link_that_leaves_github_is_not_kept(github):
    github.answer = [release("v3.8.0", html_url="javascript:alert(1)")]
    github.run()
    assert github.updates.available()["url"] == "https://github.com/Joopinhontas/lire/releases/tag/v3.8.0"


def test_only_admins_see_it(github):
    from fastapi.testclient import TestClient
    github.answer = [release("v3.8.0")]
    github.run()
    boss = admin(github.main)
    seen = boss.get("/api/admin/system/update").json()
    assert seen["installed"] == "3.7.0" and seen["enabled"] is True and seen["update"]["version"] == "3.8.0" and seen["checked"]
    assert TestClient(github.main.app).get("/api/admin/system/update").status_code == 401
    with github.main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami', 'x', 'member', 0)")
    assert as_user(github.main, "ami")[0].get("/api/admin/system/update").status_code == 403


def test_connections_are_told_once_a_version(wire):  # noqa: F811
    main, connect, sent, _ = wire
    import system
    import updates
    here = tuple(int(n) for n in system.VERSION.split("."))
    new, newer = f"{here[0]}.{here[1] + 1}.0", f"{here[0]}.{here[1] + 2}.0"

    def known(version):
        updates._state.update(tried=time.time(), releases=[{"version": version, "at": 1.0, "url": updates.PAGE, "text": ""}])
        asyncio.run(updates.update_pass())
        assert connect.wait_idle()
    known(new)
    assert sent == []  # nobody asked for it
    assert "update_available" in connect.EVENTS and "update_available" not in connect.DEFAULT_EVENTS
    add(main, "webhook", {"url": "https://hooks.example.org/lire"}, ["update_available"], lang="en")
    known(new)
    known(new)
    assert [s["json"]["event"] for s in sent] == ["update_available"]
    assert new in sent[0]["json"]["message"] and system.VERSION in sent[0]["json"]["message"]
    assert sent[0]["json"]["url"] == "https://lire.example.org/#/systeme"
    known(newer)
    assert len(sent) == 2 and newer in sent[1]["json"]["message"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_the_notes_are_shown_as_text_never_as_the_page_s_own_html():
    def html(text):
        script = Path(__file__).with_name("update_notes.mjs")
        return subprocess.run(["node", str(script)], input=text, capture_output=True, text=True, check=True).stdout
    assert html("Hi.\n\n### Added\n- **One**: `x`\n  goes on\n- two\n\n1. a\n") == \
        "<p>Hi.</p><h5>Added</h5><ul><li><b>One</b>: <code>x</code> goes on</li><li>two</li><li>a</li></ul>"
    assert html("```bash\na && b\n**c**\n```\nend") == '<pre class="ops-code">a &#38;&#38; b\n**c**</pre><p>end</p>'
    assert html("[g](https://example.org/a)") == \
        '<p><a href="https://example.org/a" target="_blank" rel="noopener noreferrer">g</a></p>'
    hostile = html('<img src=x onerror=alert(1)> [a](javascript:alert(1)) [b](https://x.example/"onmouseover=alert(1)')
    assert "<img" not in hostile and 'href="javascript' not in hostile and '"onmouseover' not in hostile
