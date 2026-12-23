
import pytest
from conftest import fresh_app
from fastapi.testclient import TestClient


class FakeResponse:
    def __init__(self, data, status=200):
        self._data, self.status_code = data, status

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx
            raise httpx.HTTPStatusError("err", request=None, response=None)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    main = fresh_app(monkeypatch, tmp_path, OIDC_ISSUER="https://id.example", OIDC_CLIENT_ID="lire",
                     OIDC_CLIENT_SECRET="s", PUBLIC_URL="https://lire.example")
    main._oidc_meta.update(authorization_endpoint="https://id.example/authorize",
                           token_endpoint="https://id.example/token", userinfo_endpoint="https://id.example/userinfo")

    async def fake_post(url, **kw):
        return FakeResponse({"access_token": "at"})

    async def fake_get(url, **kw):
        return FakeResponse({"sub": "sub-lucas", "preferred_username": "Lucas", "email": "lucas@example.org", "email_verified": True})

    monkeypatch.setattr(main.svc.http, "post", fake_post)
    monkeypatch.setattr(main.svc.http, "get", fake_get)
    return main, TestClient(main.app, base_url="https://lire.example", follow_redirects=False)


def test_session_announces_single_sign_on(client):
    _, c = client
    assert c.get("/api/session").json()["oidc"] == {"name": "SSO", "accounts": False}


def test_forged_state_is_refused(client):
    _, c = client
    start = c.get("/api/auth/oidc/start")
    assert start.status_code == 303 and "code_challenge_method=S256" in start.headers["location"]
    r = c.get("/api/auth/oidc/callback", params={"code": "x", "state": "not-the-one"})
    assert r.status_code == 303 and "login_error=sso_expired" in r.headers["location"]


def test_first_sign_in_creates_member_and_session(client):
    main, c = client
    start = c.get("/api/auth/oidc/start")
    state = dict(p.split("=", 1) for p in start.headers["location"].split("?", 1)[1].split("&"))["state"]
    r = c.get("/api/auth/oidc/callback", params={"code": "x", "state": state})
    assert r.status_code == 303 and r.headers["location"] == "/"
    with main.db() as con:
        assert con.execute("SELECT role FROM users WHERE username = 'lucas'").fetchone() == ("member",)
    assert c.get("/api/session").json()["user"] == {"username": "lucas", "role": "member"}


def test_kavita_key_of_someone_else_is_refused(client, monkeypatch):
    main, c = client
    start = c.get("/api/auth/oidc/start")
    state = dict(p.split("=", 1) for p in start.headers["location"].split("?", 1)[1].split("&"))["state"]
    c.get("/api/auth/oidc/callback", params={"code": "x", "state": state})

    async def other_owner(url, **kw):
        return FakeResponse({"username": "marc"})

    monkeypatch.setattr(main.svc.kavita.client, "post", other_owner)
    r = c.post("/api/me/kavita-key", json={"key": "k" * 32}, headers={"X-Lire": "1"})
    assert r.status_code == 403


def test_new_friend_gets_kavita_and_sign_in_accounts(client, monkeypatch):
    import asyncio
    main, _ = client
    made = {}

    async def fake_kavita_user(username, password):
        return "kavita-key"

    async def fake_ensure(username, email):
        made["email"] = email
        return {"id": "pid-1", "username": username}

    async def fake_link(user_id, ttl="168h"):
        return f"https://id.example/lc/{user_id}"

    monkeypatch.setattr(main.svc.kavita, "create_user", fake_kavita_user)
    monkeypatch.setattr(main.svc.pocket, "enabled", True)
    monkeypatch.setattr(main.svc.pocket, "ensure_user", fake_ensure)
    monkeypatch.setattr(main.svc.pocket, "login_link", fake_link)
    res = asyncio.run(main.create_user(main.NewUser(username="Lucas")))
    assert res["sso_link"] == "https://id.example/lc/pid-1" and res["sso_note"] is None
    assert made["email"] == "lucas@lire.invalid"


def sign_in(main, c, monkeypatch, sub, username):
    async def fake_get(url, **kw):
        return FakeResponse({"sub": sub, "preferred_username": username})

    monkeypatch.setattr(main.svc.http, "get", fake_get)
    c.cookies.clear()
    start = c.get("/api/auth/oidc/start")
    state = dict(p.split("=", 1) for p in start.headers["location"].split("?", 1)[1].split("&"))["state"]
    r = c.get("/api/auth/oidc/callback", params={"code": "x", "state": state})
    return r, c.get("/api/session").json()["user"]


def test_provider_user_named_like_the_admin_never_gets_the_admin(client, monkeypatch):
    main, c = client
    _, user = sign_in(main, c, monkeypatch, "sub-intruder", "admin")
    assert user == {"username": "admin-2", "role": "member"}
    with main.db() as con:
        assert con.execute("SELECT oidc_sub, role FROM users WHERE id = 1").fetchone() == (None, "admin")


def test_account_made_before_subject_linking_keeps_working(client, monkeypatch):
    main, c = client
    with main.db() as con:  # what the migration leaves for a member created by an earlier single sign-on
        con.execute("INSERT INTO users (username, pw_hash, role, created_at, sso_legacy) "
                    "VALUES ('owner','x','member',0,1)")
        uid = con.execute("SELECT id FROM users WHERE username = 'owner'").fetchone()[0]
    _, user = sign_in(main, c, monkeypatch, "sub-owner", "owner")
    assert user == {"username": "owner", "role": "member"}
    with main.db() as con:
        row = con.execute("SELECT id, oidc_sub, sso_legacy FROM users WHERE username = 'owner'").fetchone()
    assert row == (uid, "sub-owner", 0)
    # the name is claimed once: someone else taking it at the provider gets a separate account
    assert sign_in(main, c, monkeypatch, "sub-other", "owner")[1] == {"username": "owner-2", "role": "member"}
    # and the owner is still recognised after being renamed at the provider
    assert sign_in(main, c, monkeypatch, "sub-owner", "renamed")[1] == {"username": "owner", "role": "member"}


def test_local_account_is_not_handed_to_a_namesake(client, monkeypatch):
    main, c = client
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami','x','member',0)")
    assert sign_in(main, c, monkeypatch, "sub-x", "ami")[1] == {"username": "ami-2", "role": "member"}
    r, user = sign_in(main, c, monkeypatch, "", "someone")
    assert user is None and "login_error=sso_user" in r.headers["location"]


def test_migration_marks_existing_members_only(client, tmp_path):
    import sqlite3
    main, _ = client
    old = tmp_path / "old"
    old.mkdir()
    con = sqlite3.connect(old / "lire.db")
    con.execute("""CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE NOT NULL,
                   pw_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'member', created_at REAL NOT NULL)""")
    con.execute("INSERT INTO users (username, pw_hash, role, created_at) "
                "VALUES ('boss','x','admin',0), ('owner','x','member',0)")
    con.commit()
    con.close()
    main.STATE_DIR = old
    for _ in range(2):
        with main.db() as con:
            rows = con.execute("SELECT username, sso_legacy, oidc_sub FROM users ORDER BY id").fetchall()
    assert rows == [("boss", 0, None), ("owner", 1, None)]
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('later','x','member',0)")
        assert con.execute("SELECT sso_legacy FROM users WHERE username = 'later'").fetchone() == (0,)


def test_admin_made_account_is_linked_to_the_provider_user(client, monkeypatch):
    import asyncio
    main, c = client

    async def fake_ensure(username, email):
        return {"id": "pid-7", "username": username}

    async def fake_link(user_id, ttl="168h"):
        return "https://id.example/lc/x"

    monkeypatch.setattr(main.svc.pocket, "enabled", True)
    monkeypatch.setattr(main.svc.pocket, "ensure_user", fake_ensure)
    monkeypatch.setattr(main.svc.pocket, "login_link", fake_link)
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami','x','member',0)")
    asyncio.run(main.sso_link("ami"))
    asyncio.run(main.sso_link("admin"))
    with main.db() as con:
        assert con.execute("SELECT oidc_sub FROM users WHERE username = 'admin'").fetchone() == (None,)
    assert sign_in(main, c, monkeypatch, "pid-7", "ami")[1] == {"username": "ami", "role": "member"}


def start_link(main, c, uid=1):
    c.cookies.clear()
    c.cookies.set(main.COOKIE_SECURE, main.make_session(uid, 1))
    r = c.post("/api/me/sso/link", headers={"X-Lire": "1"})
    assert r.status_code == 200
    return dict(p.split("=", 1) for p in r.json()["url"].split("?", 1)[1].split("&"))["state"]


def provider_says(main, monkeypatch, sub, username="someone"):
    async def fake_get(url, **kw):
        return FakeResponse({"sub": sub, "preferred_username": username})

    monkeypatch.setattr(main.svc.http, "get", fake_get)


def sub_of(main, uid):
    with main.db() as con:
        return con.execute("SELECT oidc_sub FROM users WHERE id = ?", (uid,)).fetchone()[0]


def test_admin_links_his_identity_then_signs_in_with_it(client, monkeypatch):
    main, c = client
    assert c.post("/api/me/sso/link", headers={"X-Lire": "1"}).status_code == 401
    state = start_link(main, c)
    provider_says(main, monkeypatch, "sub-boss", "another-name")
    assert c.get("/api/session").json()["sso_linked"] is False
    r = c.get("/api/auth/oidc/callback", params={"code": "x", "state": state})
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert sub_of(main, 1) == "sub-boss" and c.get("/api/session").json()["sso_linked"] is True
    assert sign_in(main, c, monkeypatch, "sub-boss", "another-name")[1] == {"username": "admin", "role": "admin"}
    assert c.delete("/api/me/sso/link", headers={"X-Lire": "1"}).json() == {"ok": True}
    assert sub_of(main, 1) is None


def test_link_state_is_useless_to_another_session(client, monkeypatch):
    main, c = client
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at) VALUES ('ami','x','member',0)")
        ami = con.execute("SELECT id FROM users WHERE username = 'ami'").fetchone()[0]
    state = start_link(main, c)
    provider_says(main, monkeypatch, "sub-intruder")
    for session in (main.make_session(ami, 1), None, main.make_session(1, 2)):
        c.cookies.delete(main.COOKIE_SECURE)
        if session:
            c.cookies.set(main.COOKIE_SECURE, session)
        r = c.get("/api/auth/oidc/callback", params={"code": "x", "state": state})
        assert r.status_code == 303 and "login_error=sso_expired" in r.headers["location"]
    assert sub_of(main, 1) is None and sub_of(main, ami) is None
    with main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 2  # and nobody was created on the way


def test_identity_already_linked_elsewhere_is_refused(client, monkeypatch):
    main, c = client
    with main.db() as con:
        con.execute("INSERT INTO users (username, pw_hash, role, created_at, oidc_sub) "
                    "VALUES ('ami','x','member',0,'sub-ami')")
    state = start_link(main, c)
    provider_says(main, monkeypatch, "sub-ami")
    r = c.get("/api/auth/oidc/callback", params={"code": "x", "state": state})
    assert r.status_code == 409 and sub_of(main, 1) is None


def kavita_with_sso(main, monkeypatch, web="/kavita", enabled=True):
    """Kavita served at `web`, its single sign-on switched on or off; returns the paths Lire asked Kavita."""
    asked = []
    get = main.svc.kavita.client.get

    async def web_base():
        return web

    async def kavita_get(path, **kw):
        asked.append(path)
        return FakeResponse({"enabled": enabled}) if path == "/settings/oidc" else await get(path, **kw)

    monkeypatch.setattr(main.svc.kavita, "web_base", web_base)
    monkeypatch.setattr(main.svc.kavita.client, "get", kavita_get)
    return asked


def test_kavita_readers_learn_the_way_back_through_the_provider(client, monkeypatch):
    """The page needs Kavita's sign-in path (it adds the book as returnUrl) and whether this person uses the provider:
    people with a Kavita password are never sent there."""
    main, c = client
    asked = kavita_with_sso(main, monkeypatch)
    r, user = sign_in(main, c, monkeypatch, "sub-lucas", "Lucas")
    assert r.headers["location"] == "/kavita/oidc/login?returnUrl=%2F%3Fsigned%3D1" and user["username"] == "lucas"
    session = c.get("/api/session").json()
    assert session["sso_linked"] is True and session["reader"]["name"] == "kavita"
    assert session["reader"]["sso"] == "/kavita/oidc/login?returnUrl=%2F%3Fsigned%3D1"
    c.get("/api/session")
    assert asked.count("/settings/oidc") == 1  # asked once, not on every page load
    c.cookies.clear()
    assert c.post("/api/login", json={"username": "admin", "password": "boot-pass"}).status_code == 200
    assert c.get("/api/session").json()["sso_linked"] is False


def test_no_kavita_sign_in_path_without_its_provider_or_outside_lire(client, monkeypatch):
    main, c = client
    kavita_with_sso(main, monkeypatch, enabled=False)
    c.post("/api/login", json={"username": "admin", "password": "boot-pass"})
    assert c.get("/api/session").json()["reader"]["sso"] is None
    main.svc._kavita_oidc.update(at=0.0)
    kavita_with_sso(main, monkeypatch, web="https://kavita.example")
    assert c.get("/api/session").json()["reader"]["sso"] is None
