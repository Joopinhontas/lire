"""Connections (notifications that leave Lire): every provider against a fake transport, the routing of events to
server and reader connections, retries, the write-only secrets and the health watch."""
import asyncio
import json
import logging
import smtplib

import httpx
import pytest
from test_features import CSRF, as_user, berserk, lire  # noqa: F401  (fixtures)

DISCORD = "https://discord.com/api/webhooks/123/abc-DEF_1"


@pytest.fixture()
def wire(app_module, monkeypatch):
    """The app with a fake HTTP transport: every request is recorded, answers come from `wire.answers` (FIFO, then
    200)."""
    import connect
    sent, answers = [], []

    def handler(request: httpx.Request):
        body = request.content.decode()
        sent.append({"method": request.method, "url": str(request.url), "headers": dict(request.headers),
                     "body": body, "json": json.loads(body) if body.startswith("{") else None})
        answer = answers.pop(0) if answers else 200
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, json={"description": "nope"} if answer >= 400 else {"ok": True})

    monkeypatch.setattr(connect, "TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setattr(connect, "BACKOFF", (0, 0))
    app_module.svc.PUBLIC_URL = "https://lire.example.org"
    return app_module, connect, sent, answers


def add(main, kind, config, events, user_id=None, enabled=True, name=None, lang=None):
    with main.db() as con:
        return con.execute("INSERT INTO connections (user_id, kind, name, enabled, events, config, lang, created_at) "
                           "VALUES (?,?,?,?,?,?,?,0)", (user_id, kind, name or kind, int(enabled), json.dumps(events),
                                                        json.dumps(config), lang)).lastrowid


def last(main, cid):
    with main.db() as con:
        return con.execute("SELECT last_ok, last_detail FROM connections WHERE id = ?", (cid,)).fetchone()


# ---------- Providers ----------

def test_every_provider_speaks_its_own_api(wire):
    main, connect, sent, _ = wire
    msg = connect.message("grabbed", "fr", series="Berserk <Deluxe>", volumes="1-3", release="Berserk T01-03",
                          link="#/series/4")
    assert msg["title"] == "Téléchargement lancé" and msg["url"] == "https://lire.example.org/#/series/4"
    assert msg["text"] == "Berserk <Deluxe>, tomes 1-3\nBerserk T01-03"
    cases = {
        "discord": {"webhook": DISCORD, "username": "Lire"},
        "telegram": {"bot_token": "123:tok", "chat_id": "-100200", "server": "https://api.telegram.org"},
        "ntfy": {"server": "https://ntfy.example.org", "topic": "lire-alerts", "token": "tk_secret", "priority": 4},
        "gotify": {"server": "https://gotify.example.org", "token": "AppTok", "priority": 6},
        "pushover": {"user_key": "uKey", "app_token": "aTok", "device": "phone"},
        "slack": {"webhook": "https://hooks.slack.com/services/T/B/x"},
        "webhook": {"url": "https://hooks.example.org/lire", "token": "wh-secret"},
    }
    for kind, cfg in cases.items():
        assert connect.attempt(kind, cfg, msg) == "HTTP 200"
    discord, telegram, ntfy, gotify, pushover, slack, webhook = sent
    embed = discord["json"]["embeds"][0]
    assert discord["url"] == DISCORD and embed["title"] == "Téléchargement lancé" and embed["url"] == msg["url"]
    assert discord["json"]["allowed_mentions"] == {"parse": []}  # a series name never pings @everyone
    assert telegram["url"] == "https://api.telegram.org/bot123:tok/sendMessage"
    assert telegram["json"]["chat_id"] == "-100200" and "Berserk &lt;Deluxe&gt;" in telegram["json"]["text"]
    assert telegram["json"]["parse_mode"] == "HTML" and 'href="https://lire.example.org/#/series/4"' in telegram["json"]["text"]
    assert ntfy["url"] == "https://ntfy.example.org/" and ntfy["headers"]["authorization"] == "Bearer tk_secret"
    assert ntfy["json"] == {"topic": "lire-alerts", "title": "Téléchargement lancé", "message": msg["text"],
                            "priority": 4, "tags": ["books"], "click": msg["url"]}
    assert gotify["url"] == "https://gotify.example.org/message" and gotify["headers"]["x-gotify-key"] == "AppTok"
    assert gotify["json"]["priority"] == 6 and gotify["json"]["extras"]["client::notification"]["click"]["url"] == msg["url"]
    assert pushover["url"] == connect.PUSHOVER_URL and "user=uKey" in pushover["body"] and "device=phone" in pushover["body"]
    assert slack["json"]["text"].startswith("*Téléchargement lancé*\nBerserk &lt;Deluxe&gt;")
    assert webhook["headers"]["authorization"] == "Bearer wh-secret"
    payload = webhook["json"]
    assert {k: payload[k] for k in ("app", "event", "title", "series", "volumes", "release", "url")} == {
        "app": "lire", "event": "grabbed", "title": "Téléchargement lancé", "series": "Berserk <Deluxe>",
        "volumes": "1-3", "release": "Berserk T01-03", "url": "https://lire.example.org/#/series/4"}
    assert payload["version"] and payload["at"].endswith("Z")


def test_email_uses_starttls_or_ssl_and_logs_in(wire, monkeypatch):
    _, connect, _, _ = wire
    seen = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=None, context=None):
            seen.append(("open", host, port, "ssl" if context else "plain"))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            seen.append(("starttls",))

        def login(self, user, password):
            if password != "good":
                raise smtplib.SMTPAuthenticationError(535, b"no")
            seen.append(("login", user))

        def send_message(self, mail):
            seen.append(("send", mail["Subject"], mail["To"], mail.get_content()))

    monkeypatch.setattr(connect, "SMTP", FakeSMTP)
    monkeypatch.setattr(connect, "SMTP_SSL", FakeSMTP)
    msg = connect.message("imported", "en", series="Blacksad", volumes="7")
    cfg = {"host": "mail.example.org", "port": 587, "security": "starttls", "username": "lire", "password": "good",
           "sender": "lire@example.org", "to": "a@example.org, b@example.org"}
    assert connect.attempt("email", cfg, msg) == "SMTP OK"
    assert seen[:3] == [("open", "mail.example.org", 587, "plain"), ("starttls",), ("login", "lire")]
    assert seen[3][1:3] == ("Lire: Added to the library", "a@example.org, b@example.org")
    assert seen[3][3].startswith("Blacksad, volume 7\n")
    seen.clear()
    assert connect.attempt("email", {**cfg, "security": "ssl", "port": 465}, msg) == "SMTP OK"
    assert seen[0] == ("open", "mail.example.org", 465, "ssl") and ("starttls",) not in seen
    with pytest.raises(connect.Failed) as err:
        connect.attempt("email", {**cfg, "password": "bad"}, msg)
    assert not err.value.retry and "535" in err.value.detail


# ---------- Sending: background, retries, failures recorded ----------

def test_retries_with_backoff_then_gives_up_with_a_warning(wire, caplog):
    main, connect, sent, answers = wire
    ok = add(main, "ntfy", {"server": "https://ntfy.example.org", "topic": "t1"}, ["imported"])
    answers.extend([503, 429])  # two bad answers, the third try gets through
    assert connect.publish("imported", series="Berserk", volumes="2") == 1
    assert connect.wait_idle(5) and len(sent) == 3 and last(main, ok) == (1, "HTTP 200")
    with main.db() as con:
        con.execute("UPDATE connections SET enabled = 0 WHERE id = ?", (ok,))
    refused = add(main, "gotify", {"server": "https://g.example.org", "token": "AppTok"}, ["imported"])
    answers.append(401)  # a refusal is final: no second try
    sent.clear()
    with caplog.at_level(logging.INFO, logger="lire"):
        connect.publish("imported", series="Berserk", volumes="3")
        assert connect.wait_idle(5)
    assert len(sent) == 1 and last(main, refused) == (0, "HTTP 401 nope")
    assert any("failed after 1 try: HTTP 401" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)
    answers.extend([httpx.ConnectError("boom AppTok")] * 3)  # unreachable: three tries, then a warning
    sent.clear()
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="lire"):
        connect.publish("imported", series="Berserk", volumes="4")
        assert connect.wait_idle(5)
    assert len(sent) == 3 and last(main, refused) == (0, "ConnectError")
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "failed after 3 tries: ConnectError" in warnings[0] and "AppTok" not in warnings[0]


def test_publish_never_raises_and_never_blocks(wire, monkeypatch):
    main, connect, sent, _ = wire
    add(main, "webhook", {"url": "https://hooks.example.org/x"}, ["renamed"])
    with main.db() as con:
        con.execute("INSERT INTO connections (kind, name, events, config, created_at) VALUES ('ntfy', 'broken', "
                    "'[\"renamed\"]', 'not json', 0)")
    assert connect.publish("renamed", series="x") == 0  # a broken row: nothing raised, nothing sent
    with main.db() as con:
        con.execute("DELETE FROM connections WHERE name = 'broken'")
    gate = __import__("threading").Event()
    monkeypatch.setattr(connect, "attempt", lambda *a: gate.wait(5) and "HTTP 200")
    import events
    started = __import__("time").monotonic()
    events.emit("renamed", series="Berserk", kind="manga", lang="fr", moved=3, skipped=0)
    assert __import__("time").monotonic() - started < 1  # the sender waits, the action does not
    gate.set()
    assert connect.wait_idle(5)


# ---------- Routing ----------

def test_events_reach_the_connections_that_picked_them_once(lire, monkeypatch):  # noqa: F811
    main, _ = lire
    import connect
    sent = []
    monkeypatch.setattr(connect, "attempt", lambda kind, cfg, msg: sent.append((kind, cfg, msg)) or "HTTP 200")
    entry = berserk(main)

    async def fake_grab(*a, **k):
        return {"added": ["x"], "skipped": [], "moved": 0, "errors": [], "folder": "Berserk"}

    async def fake_load(*a, **k):
        return entry

    monkeypatch.setattr(main, "grab_entry", fake_grab)
    monkeypatch.setattr(main, "load_series", fake_load)
    member, member_id = as_user(main, "ami")
    admin, _ = as_user(main, "admin")
    add(main, "webhook", {"url": "https://hooks.example.org/all"}, list(connect.EVENTS), name="all")
    add(main, "slack", {"webhook": "https://hooks.slack.com/x"}, ["grabbed"], enabled=False, name="off")
    add(main, "ntfy", {"topic": "ami-topic"}, list(connect.READER_EVENTS), user_id=member_id, lang="en", name="mine")
    import settings
    settings.put({"connect.reader_ntfy_server": "https://ntfy.example.org"})
    keys = list(entry["by_key"])
    rid = member.post("/api/series/30002/grab", json={"keys": keys[:1], "lang": "fr"}, headers=CSRF).json()["request"]["id"]
    member.post("/api/series/30002/grab", json={"keys": keys[1:2], "lang": "fr"}, headers=CSRF)  # merged: no second
    assert admin.post(f"/api/admin/requests/{rid}/approve", headers=CSRF).status_code == 200
    rid = member.post("/api/series/30002/grab", json={"keys": keys[2:3], "lang": "fr"}, headers=CSRF).json()["request"]["id"]
    admin.post(f"/api/admin/requests/{rid}/refuse", json={"reason": "already on paper"}, headers=CSRF)
    assert connect.wait_idle(5)
    got = [(name, m["event"]) for kind, cfg, m in sent for name in [cfg.get("url") or cfg.get("topic")]]
    assert got == [("https://hooks.example.org/all", "request_created"),
                   ("https://hooks.example.org/all", "request_approved"), ("ami-topic", "request_approved"),
                   ("https://hooks.example.org/all", "request_created"),
                   ("https://hooks.example.org/all", "request_refused"), ("ami-topic", "request_refused")]
    created, approved_admin, approved_mine, _, refused_admin, refused_mine = [m for _, _, m in sent]
    assert created["text"] == "Berserk\ndemandée par ami" and created["url"] == ""  # no PUBLIC_URL: no link
    assert approved_admin["text"] == "Berserk, tomes 1-2\ndemandée par ami"
    assert approved_mine["title"] == "Request approved" and approved_mine["text"] == "Berserk, volumes 1-2"
    assert refused_mine["text"] == "Berserk\nReason: already on paper" and "ami" not in refused_mine["text"]
    assert refused_admin["text"].endswith("Raison : already on paper")
    assert sent[2][1]["server"] == "https://ntfy.example.org"  # the reader's ntfy server is the admin's choice
    sent.clear()
    import importer
    with main.db() as con:
        con.execute("INSERT INTO grabs (anilist_id, series, folder, release, info_hash, volumes, created_at, user_id) "
                    "VALUES (30002, 'Berserk', 'Berserk', 'r', 'aa', '3', 0, ?)", (member_id,))
    importer.landed(["AA"])
    settings.put({"connect.readers": False})  # switched off: readers' connections fall silent
    importer.landed(["AA"])
    assert connect.wait_idle(5)
    assert [(cfg.get("topic"), m["event"], m["text"]) for _, cfg, m in sent] == [("ami-topic", "imported", "Berserk, volume 3")]


def test_history_events_reach_server_connections_whatever_the_bell(app_module, monkeypatch):
    main = app_module
    import connect
    import events
    sent = []
    monkeypatch.setattr(connect, "attempt", lambda kind, cfg, msg: sent.append(msg) or "HTTP 200")
    add(main, "discord", {"webhook": DISCORD}, ["imported", "failed", "upgraded", "renamed"])
    events.emit("imported", series="Berserk", release="Berserk T05 [CBZ]", info_hash="A" * 40, kind="manga", lang="fr")
    events.emit("upgraded", series="Berserk", volumes="4", admins=True, link="#/series/1")
    events.emit("failed", series="Berserk", release="Berserk T06", reason="stalled", hours=6.5, admins=False)
    events.emit("renamed", series="Berserk", moved=2, skipped=0)
    events.emit("grabbed", series="Berserk", volumes="7")  # not picked
    assert connect.wait_idle(5)
    assert [(m["event"], m["text"]) for m in sent] == [
        ("imported", "Berserk\nBerserk T05 [CBZ]"), ("upgraded", "Berserk, tome 4"),
        ("failed", "Berserk\nbloqué depuis 6,5 h\nBerserk T06"), ("renamed", "Berserk : 2 fichiers renommés")]
    assert sent[0]["details"]["kind"] == "manga"


def test_health_watch_tells_new_problems_once_then_their_end(app_module, monkeypatch):
    main = app_module
    import connect
    import system
    sent = []
    monkeypatch.setattr(connect, "attempt", lambda kind, cfg, msg: sent.append(msg) or "HTTP 200")
    problems = [{"level": "error", "code": "service_down", "params": {"service": "qbittorrent", "err": "ConnectError"}}]

    async def fake_health(fresh=False):
        return {"items": [dict(p) for p in problems]}

    monkeypatch.setattr(system, "health", fake_health)
    asyncio.run(connect.health_pass())  # nobody listens: nothing computed, nothing sent
    add(main, "gotify", {"server": "https://g.example.org", "token": "t"}, ["health_issue", "health_restored"])
    for _ in range(3):  # seen twice in a row before it is news, and told once
        asyncio.run(connect.health_pass())
    connect.wait_idle(5)
    assert [(m["event"], m["text"]) for m in sent] == [("health_issue", "qBittorrent ne répond pas (ConnectError).")]
    connect._streak.clear()  # a restart: what was told is remembered
    asyncio.run(connect.health_pass())
    asyncio.run(connect.health_pass())
    problems.clear()
    asyncio.run(connect.health_pass())
    asyncio.run(connect.health_pass())
    connect.wait_idle(5)
    assert [m["event"] for m in sent] == ["health_issue", "health_restored"]
    assert sent[1]["title"] == "Problème résolu" and sent[1]["text"] == "Résolu : qBittorrent ne répond pas (ConnectError)."


def test_health_watch_does_not_flap_and_names_the_new_services(app_module, monkeypatch):
    main = app_module
    import connect
    import system
    sent = []
    monkeypatch.setattr(connect, "attempt", lambda kind, cfg, msg: sent.append(msg) or "HTTP 200")
    down = [{"level": "error", "code": "service_down", "params": {"service": "downloads", "err": "SAB: ClientDown"}}]
    state = {"items": down}

    async def fake_health(fresh=False):
        return {"items": [dict(p) for p in state["items"]]}

    monkeypatch.setattr(system, "health", fake_health)
    add(main, "gotify", {"server": "https://g.example.org", "token": "t"}, ["health_issue", "health_restored"])
    for items in (down, down, [], down, down, [], down, down):  # one good pass between bad ones is not "restored"
        state["items"] = items
        asyncio.run(connect.health_pass())
    connect.wait_idle(5)
    assert [(m["event"], m["text"]) for m in sent] == [
        ("health_issue", "Le client de téléchargement ne répond pas (SAB: ClientDown).")]
    assert connect.health_text("en", {"code": "key_refused", "params": {"service": "komga"}}) == \
        "Komga refuses the API key."


def test_a_token_a_header_cannot_carry_fails_once_without_a_crash(wire):
    main, connect, sent, _ = wire
    msg = connect.message("grabbed", "fr", series="Berserk", volumes="1", release="Berserk T01", link="")
    with pytest.raises(connect.Failed) as err:
        connect.attempt("ntfy", {"server": "https://ntfy.example.org", "topic": "t", "token": "tk_sécret-é123"}, msg)
    assert err.value.retry is False  # no retry: the same token fails the same way


# ---------- API ----------

def test_admin_manages_connections_and_secrets_stay_write_only(lire, monkeypatch):  # noqa: F811
    main, _ = lire
    import connect
    tried = []
    monkeypatch.setattr(connect, "attempt", lambda kind, cfg, msg: tried.append((kind, cfg, msg)) or "HTTP 200")
    admin, _ = as_user(main, "admin")
    member, _ = as_user(main, "ami")
    assert member.get("/api/admin/connections").status_code == 403
    data = admin.get("/api/admin/connections").json()
    assert set(data["providers"]) == {"discord", "telegram", "ntfy", "gotify", "pushover", "slack", "email", "webhook"}
    assert "health_issue" in data["events"] and "request_created" in data["events"] and not data["items"]
    body = {"kind": "telegram", "name": "Phone", "events": ["grabbed", "nope", "grabbed"],
            "config": {"bot_token": "123456:SECRET-token", "chat_id": "-100200"}}
    assert admin.post("/api/admin/connections", json={**body, "config": {"chat_id": "x"}}, headers=CSRF).status_code == 400
    made = admin.post("/api/admin/connections", json=body, headers=CSRF).json()
    assert made["events"] == ["grabbed"] and made["secrets"] == {"bot_token": True}
    assert made["config"] == {"chat_id": "-100200", "server": "https://api.telegram.org"}
    assert "SECRET" not in json.dumps(admin.get("/api/admin/connections").json())
    changed = admin.put(f"/api/admin/connections/{made['id']}", headers=CSRF,
                        json={**body, "enabled": False, "config": {"bot_token": "", "chat_id": "@lire_news"}}).json()
    assert not changed["enabled"] and changed["config"]["chat_id"] == "@lire_news"
    with main.db() as con:  # the blank secret kept the saved one
        assert json.loads(con.execute("SELECT config FROM connections").fetchone()[0])["bot_token"] == "123456:SECRET-token"
    res = admin.post("/api/admin/connections/test", headers=CSRF,
                     json={**body, "id": made["id"], "config": {"bot_token": "", "chat_id": "@lire_news"}}).json()
    assert res == {"ok": True, "detail": "HTTP 200"} and tried[-1][1]["bot_token"] == "123456:SECRET-token"
    assert tried[-1][2]["event"] == "test" and "Phone" in tried[-1][2]["text"]
    assert "SECRET" not in main.redact.clean("https://api.telegram.org/bot123456:SECRET-token/x")  # the log filter
    assert admin.delete(f"/api/admin/connections/{made['id']}", headers=CSRF).json() == {"ok": True}
    assert admin.delete(f"/api/admin/connections/{made['id']}", headers=CSRF).status_code == 404

    def refuse(kind, cfg, msg):
        raise connect.Failed("HTTP 401 Unauthorized", False)

    monkeypatch.setattr(connect, "attempt", refuse)
    res = admin.post("/api/admin/connections/test", headers=CSRF,
                     json={"kind": "gotify", "config": {"server": "https://g.example.org", "token": "bad"}}).json()
    assert res == {"ok": False, "detail": "HTTP 401 Unauthorized"}
    relay = {"kind": "discord", "config": {"webhook": "http://relay.lan/api/webhooks/1/x"}}
    assert admin.post("/api/admin/connections", json=relay, headers=CSRF).status_code == 200  # admins: any address


def test_readers_own_connections(lire, monkeypatch):  # noqa: F811
    main, _ = lire
    import connect
    tried = []
    monkeypatch.setattr(connect, "attempt", lambda kind, cfg, msg: tried.append((kind, cfg, msg)) or "HTTP 200")
    member, member_id = as_user(main, "ami")
    admin, _ = as_user(main, "admin")
    mine = member.get("/api/me/connections").json()
    assert mine["allowed"] and set(mine["providers"]) == {"ntfy", "discord"} and mine["ntfy_server"] == "https://ntfy.sh"
    assert [f["name"] for f in mine["providers"]["ntfy"]] == ["topic", "token"]  # no server: the admin chose it
    post = lambda body: member.post("/api/me/connections", json=body, headers={**CSRF, "X-Lire-Lang": "en"})  # noqa: E731
    assert post({"kind": "webhook", "config": {"url": "http://10.0.0.1/"}}).status_code == 400  # not for readers
    assert post({"kind": "discord", "config": {"webhook": "http://10.0.0.1/api/webhooks/1/x"}}).status_code == 400
    made = post({"kind": "ntfy", "events": ["imported", "grabbed"],
                 "config": {"topic": "ami-secret-topic", "server": "http://10.0.0.1"}}).json()
    assert made["events"] == ["imported"] and made["config"] == {"topic": "ami-secret-topic"}
    assert post({"kind": "discord", "events": ["request_refused"], "config": {"webhook": DISCORD}}).status_code == 200
    assert admin.get("/api/admin/connections").json()["items"] == []  # the server list holds the server's only
    other, _ = as_user(main, "admin")
    assert other.put(f"/api/me/connections/{made['id']}", json={"kind": "ntfy", "config": {}}, headers=CSRF).status_code == 404
    res = member.post("/api/me/connections/test", json={"kind": "ntfy", "config": {"topic": "ami-secret-topic"}},
                      headers={**CSRF, "X-Lire-Lang": "en"}).json()
    assert res["ok"] and tried[-1][1]["server"] == "https://ntfy.sh" and tried[-1][2]["title"] == "Lire test"
    post({"kind": "ntfy", "config": {"topic": "third"}})
    assert post({"kind": "ntfy", "config": {"topic": "fourth"}}).status_code == 400  # three at most
    with main.db() as con:
        assert con.execute("SELECT lang FROM connections WHERE id = ?", (made["id"],)).fetchone()[0] == "en"
    import settings
    settings.put({"connect.readers": False})
    assert member.get("/api/me/connections").json()["allowed"] is False
    assert member.post("/api/me/connections/test", json={"kind": "ntfy", "config": {"topic": "x"}},
                       headers=CSRF).status_code == 403
    assert member.delete(f"/api/me/connections/{made['id']}", headers=CSRF).json() == {"ok": True}  # removal stays open

    async def gone(name):
        return None

    monkeypatch.setattr(main.svc.kavita, "delete_user", gone)
    assert admin.delete(f"/api/admin/users/{member_id}", headers=CSRF).status_code == 200
    with main.db() as con:  # a deleted account takes its connections along
        assert con.execute("SELECT COUNT(*) FROM connections").fetchone()[0] == 0
