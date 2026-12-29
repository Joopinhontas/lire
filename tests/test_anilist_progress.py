"""Reading progress sent to AniList. AniList is a fake behind the real HTTP client, answering as graphql.anilist.co does;
Kavita's answers are given by hand."""
import asyncio
import base64
import json
import logging
import time

import httpx
import pytest
from test_features import CSRF, as_user, lire  # noqa: F401  (fixture)

ME = {"id": 5001, "name": "reader_one"}


def code(user_id=ME["id"], exp=None):
    """A made up AniList code: a JWT, whose payload says when it ends."""
    def part(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
    return ".".join((part({"alg": "RS256", "typ": "JWT"}), part({"sub": str(user_id), "exp": exp or time.time() + 3e7}),
                     f"signature-of-{user_id}"))


class FakeAniList:
    """One account and its list, a catalogue, and the refusals of the real thing."""

    def __init__(self):
        self.users = {code(exp=4e9): ME}
        self.catalogue, self.entries = {}, {}
        self.calls, self.saved = [], []
        self.refuse = None  # a function of the request that answers in place of AniList

    def add(self, mid, title, volumes=None, chapters=None, status="RELEASING", synonyms=(), fmt="MANGA"):
        self.catalogue[mid] = {"id": mid, "status": status, "volumes": volumes, "chapters": chapters, "format": fmt,
                               "title": {"romaji": title, "english": None, "native": None}, "synonyms": list(synonyms)}

    def __call__(self, request):
        if request.url.host != "graphql.anilist.co":
            raise httpx.ConnectError("no network in tests", request=request)
        body = json.loads(request.content)
        query, v = body["query"], body.get("variables") or {}
        auth = request.headers.get("authorization", "")
        what = "save" if "SaveMediaListEntry" in query else "viewer" if "Viewer" in query else \
            "entries" if "mediaListEntry" in query else "lists" if "MediaListCollection" in query else "search"
        self.calls.append(what)
        if self.refuse and (answer := self.refuse(what)):
            return answer
        user = self.users.get(auth.removeprefix("Bearer "))
        if auth and not user:
            return httpx.Response(400, json={"data": None, "errors": [{"message": "Invalid token", "status": 400}]})
        if what in ("save", "viewer") and not user:
            field = "SaveMediaListEntry" if what == "save" else "Viewer"
            return httpx.Response(401, json={"errors": [{"message": "Unauthorized.", "status": 401}], "data": {field: None}})
        if what == "viewer":
            return httpx.Response(200, json={"data": {"Viewer": user}})
        if what == "save":
            entry = self.entries.setdefault(v["id"], {"status": "CURRENT", "progressVolumes": 0, "progress": 0})
            entry.update({k: v[name] for k, name in (("status", "status"), ("progressVolumes", "volumes"),
                                                     ("progress", "chapters")) if v.get(name) is not None})
            self.saved.append(v)
            return httpx.Response(200, json={"data": {"SaveMediaListEntry": {"id": 1, **entry}}})
        if what == "entries":
            assert len(v["ids"]) <= 50
            media = [{**self.catalogue[i], "mediaListEntry": self.entries.get(i) if user else None}
                     for i in v["ids"] if i in self.catalogue]
            return httpx.Response(200, json={"data": {"Page": {"media": media}}})
        if what == "lists":
            return httpx.Response(200, json={"data": {"MediaListCollection": {"lists": []}}})
        words = v["q"].lower().split()
        media = [m for m in self.catalogue.values()
                 if any(w in t.lower() for w in words for t in (m["title"]["romaji"], *m["synonyms"]))]
        return httpx.Response(200, json={"data": {"Page": {"media": media}}})


def volume(vid, lo, read, hi=None, pages=100):
    return {"id": vid, "minNumber": lo, "maxNumber": hi or lo, "pages": pages, "pagesRead": read,
            "chapters": [{"id": vid * 10, "pages": pages, "pagesRead": read, "files": [{"filePath": f"/x/f{vid}.cbz"}],
                          "lastReadingProgressUtc": "2026-01-01T10:00" if read else ""}]}


class Shelf:
    """What Kavita holds: {series name: volumes}, one library per shelf."""

    def __init__(self):
        self.libraries, self.down = {"Mangas": {}}, False

    def read(self, name, *numbers, owned=0, library="Mangas"):
        """Volumes `numbers` of a series are read, the others up to `owned` are there."""
        top = max([owned, *numbers])
        self.libraries.setdefault(library, {})[name] = [volume(n, n, 100 if n in numbers else 0) for n in range(1, top + 1)]


@pytest.fixture()
def world(lire, monkeypatch):  # noqa: F811
    main, features = lire
    import anilist
    import anilist_progress
    import settings
    import upstream
    settings.put({"lists.anilist_client_id": "4242"})
    fake, shelf = FakeAniList(), Shelf()
    monkeypatch.setattr(main.svc, "http", httpx.AsyncClient(transport=httpx.MockTransport(fake), event_hooks=upstream.HOOKS))
    monkeypatch.setattr(anilist_progress, "PAUSE", 0)
    ids = {}

    def number(library, name):
        return ids.setdefault((library, name), len(ids) + 1)

    async def library(name="Mangas"):
        if shelf.down:
            raise httpx.ConnectError("down")
        return list(shelf.libraries).index(name) + 1 if name in shelf.libraries else None

    async def recent(limit=30, library_id=None, api_key=None):
        name = list(shelf.libraries)[(library_id or 1) - 1]
        root = "/manga" if name == "Mangas" else "/manga-lang/en"
        return [{"id": number(name, s), "name": s, "folderPath": f"{root}/{s}", "pages": 100 * len(vols),
                 "pagesRead": sum(v["pagesRead"] for v in vols)} for s, vols in shelf.libraries[name].items()]

    async def volumes(series_id, api_key=None):
        return next(shelf.libraries[lib][name] for (lib, name), i in ids.items() if i == series_id)
    for name, answer in (("library", library), ("recent_series", recent), ("volumes", volumes)):
        monkeypatch.setattr(main.svc.kavita, name, answer)

    class World:
        pass
    w = World()
    w.main, w.anilist, w.progress, w.al, w.shelf, w.settings = main, anilist, anilist_progress, fake, shelf, settings
    w.member, w.uid = as_user(main, "ami")

    def later():
        """The next pass, with nothing kept from the last look at the reader."""
        features._overview.clear()
        return asyncio.run(anilist.sync_pass())

    def follow(ref, folder, lang="fr"):
        with main.db() as con:
            con.execute("INSERT INTO series_monitor (kind, ref, lang, title, folder) VALUES ('manga', ?, ?, ?, ?)",
                        (str(ref), lang, folder, folder))
    w.later, w.follow = later, follow
    return w


def connect(w, value=None):
    return w.member.post("/api/anilist/connect", json={"code": value or code(exp=4e9)}, headers=CSRF)


def started(w):
    """Connected, with what was read before as the starting point."""
    assert connect(w).status_code == 200
    return w


# ---------- Signing in ----------

def test_nothing_shows_without_an_anilist_application(world):
    world.settings.put({"lists.anilist_client_id": ""})
    assert world.member.get("/api/anilist").json() == {"linked": False}
    assert connect(world).status_code == 404


def test_the_page_gives_the_address_that_shows_the_code(world):
    data = world.member.get("/api/anilist").json()
    assert data["progress"]["authorize"] == "https://anilist.co/api/v2/oauth/authorize?client_id=4242&response_type=token"
    assert not data["progress"]["connected"] and not data["progress"]["on"]


@pytest.mark.parametrize("around", ["{}", "  {}\n", "https://anilist.co/api/v2/oauth/pin#access_token={}&token_type=Bearer&expires_in=1"])
def test_a_code_links_the_account_and_starts_from_now(world, around):
    world.al.add(30002, "Berserk")
    world.follow(30002, "Berserk")
    world.shelf.read("Berserk", 1, 2)
    res = connect(world, around.format(code(exp=4e9)))
    assert res.status_code == 200 and res.json()["linked"] and res.json()["username"] == "reader_one"
    assert res.json()["progress"]["connected"] and res.json()["progress"]["on"]
    world.later()
    assert world.al.saved == []


@pytest.mark.parametrize("bad", ["not a code", code(user_id=9), "a.b"])
def test_a_code_anilist_refuses_changes_nothing(world, bad):
    res = connect(world, bad)
    assert res.status_code == 400 and "AniList" in res.json()["detail"]
    assert world.anilist.link_of(world.uid) is None


def test_the_code_of_another_account_is_refused(world):
    connect(world)
    world.al.users[code(user_id=7, exp=4e9)] = {"id": 7, "name": "someone_else"}
    res = connect(world, code(user_id=7, exp=4e9))
    assert res.status_code == 409 and "someone_else" in res.json()["detail"] and "reader_one" in res.json()["detail"]
    assert world.anilist.link_of(world.uid)["anilist_id"] == 5001


def test_the_code_is_never_given_back_nor_logged(world, caplog):
    secret = code(exp=4e9)
    with caplog.at_level(logging.DEBUG):
        answers = [connect(world).text, world.member.get("/api/anilist").text, world.member.get("/api/anilist/progress").text]
        world.later()
        logging.getLogger("lire").warning("quoted by an error: %s", secret)
    assert not [a for a in answers if secret in a or secret.split(".")[2] in a]
    assert "token" not in world.anilist.link_of(world.uid)
    record = logging.LogRecord("lire", logging.WARNING, __file__, 1, "Bearer %s", (secret,), None)
    assert world.main.redact.filter(record) and secret.split(".")[1] not in record.getMessage()


def test_unlinking_forgets_the_code(world):
    connect(world)
    assert world.member.delete("/api/anilist", headers=CSRF).status_code == 200
    with world.main.db() as con:
        assert con.execute("SELECT COUNT(*) FROM anilist_links").fetchone()[0] == 0


def test_a_name_given_by_hand_forgets_the_code_of_before(world):
    connect(world)
    world.al.refuse = lambda what: httpx.Response(200, json={"data": {"User": {"id": 9, "name": "other"}}})
    world.member.post("/api/anilist/link", json={"username": "other"}, headers=CSRF)
    assert world.progress.code_of(world.uid) is None


def test_the_reader_app_being_down_still_keeps_the_account(world):
    world.shelf.down = True
    res = connect(world).json()
    assert res["progress"]["connected"] and not res["progress"]["on"]
    refused = world.member.put("/api/anilist/progress", json={"on": True}, headers=CSRF)
    assert refused.status_code == 502 and not world.member.get("/api/anilist").json()["progress"]["on"]


# ---------- What is sent ----------

def test_a_volume_read_after_that_is_sent(world):
    world.al.add(30002, "Berserk")
    world.follow(30002, "Berserk")
    world.shelf.read("Berserk", 1, owned=4)
    started(world)
    world.shelf.read("Berserk", 1, 2, 3, owned=4)
    world.later()
    assert world.al.entries[30002] == {"status": "CURRENT", "progressVolumes": 3, "progress": 0}
    world.later()
    assert len(world.al.saved) == 1
    view = world.member.get("/api/anilist").json()["progress"]
    assert view["sent"] == [{"title": "Berserk", "volumes": 3}] and view["sent_at"]


def test_nothing_is_asked_of_anilist_while_nothing_is_read(world):
    world.al.add(30002, "Berserk")
    world.follow(30002, "Berserk")
    world.shelf.read("Berserk", 1)
    started(world)
    world.al.calls.clear()
    world.later()
    assert world.al.calls == []


@pytest.mark.parametrize("before, read, after", [
    ({"status": "CURRENT", "progressVolumes": 5}, 3, None),  # further on AniList: never lowered
    ({"status": "PLANNING", "progressVolumes": 0}, 3, "CURRENT"),
    ({"status": "PAUSED", "progressVolumes": 1}, 3, "PAUSED"),
    ({"status": "DROPPED", "progressVolumes": 1}, 3, "DROPPED"),
    ({"status": "REPEATING", "progressVolumes": 1}, 3, "REPEATING"),
    ({"status": "COMPLETED", "progressVolumes": 2}, 3, None),
])
def test_what_the_reader_set_on_anilist_is_kept(world, before, read, after):
    world.al.add(30002, "Berserk")
    world.follow(30002, "Berserk")
    world.al.entries[30002] = {"progress": 0, **before}
    started(world)
    world.shelf.read("Berserk", *range(1, read + 1))
    world.later()
    assert world.al.entries[30002] == ({"progress": 0, **before} if after is None else
                                       {"status": after, "progressVolumes": read, "progress": 0})


@pytest.mark.parametrize("status, volumes, read, owned, expected", [
    ("FINISHED", 3, 3, 3, ("COMPLETED", 3, 30)),
    ("RELEASING", 3, 3, 3, ("CURRENT", 3, 0)),
    ("FINISHED", None, 3, 3, ("CURRENT", 3, 0)),
    ("FINISHED", 5, 3, 5, ("CURRENT", 3, 0)),
    ("FINISHED", 3, 4, 6, ("CURRENT", 3, 0)),  # an edition cut in more volumes: neither over the count nor finished
    ("FINISHED", 3, 6, 6, ("COMPLETED", 3, 30)),
])
def test_finished_only_when_everything_is_read(world, status, volumes, read, owned, expected):
    world.al.add(30002, "Berserk", volumes=volumes, chapters=30, status=status)
    world.follow(30002, "Berserk")
    started(world)
    world.shelf.read("Berserk", *range(1, read + 1), owned=owned)
    world.later()
    entry = world.al.entries[30002]
    assert (entry["status"], entry["progressVolumes"], entry["progress"]) == expected


def test_a_volume_known_but_not_owned_is_not_everything_read(world):
    world.al.add(30002, "Berserk", volumes=3, status="FINISHED")
    world.follow(30002, "Berserk")
    with world.main.db() as con:
        con.execute("INSERT INTO series_volumes (series_id, number) SELECT id, 6 FROM series_monitor")
    started(world)
    world.shelf.read("Berserk", 1, 2, 3)
    world.later()
    assert world.al.entries[30002]["status"] == "CURRENT"


def test_a_file_of_several_volumes_counts_for_its_last(world):
    vols = [volume(1, 1, 100, hi=3), volume(2, 4, 40), volume(3, 100000, 100), volume(4, 7.5, 100), volume(5, -100000, 100)]
    vols[4]["chapters"][0]["files"] = [{"filePath": "/x/Berserk 012.cbz"}]
    assert world.progress.volumes_read(vols) == ({1, 2, 3}, {1, 2, 3, 4})
    komga = [{**volume(6, 1, 100, hi=5), "numbers": [1, 5]}]
    assert world.progress.volumes_read(komga) == ({1, 5}, {1, 5})


def test_a_volume_kavita_filed_as_a_chapter_counts_by_its_name(world):
    vols = [{"id": 1, "minNumber": -100000, "maxNumber": -100000, "pages": 200, "pagesRead": 100, "chapters": [
        {"id": 1, "pages": 100, "pagesRead": 100, "files": [{"filePath": "/x/Berserk Tome 01.cbz"}]},
        {"id": 2, "pages": 100, "pagesRead": 0, "files": [{"filePath": "/x/Berserk Tome 02.cbz"}]}]}]
    assert world.progress.volumes_read(vols) == ({1}, {1, 2})


def test_two_languages_of_a_series_are_one_entry(world):
    world.al.add(30002, "Berserk")
    world.follow(30002, "Berserk")
    world.follow(30002, "Berserk", lang="en")
    world.shelf.libraries[world.main.shelf("manga", "en")["library"]] = {}
    started(world)
    world.shelf.read("Berserk", 1, 2, 3, 4)
    world.shelf.read("Berserk", 1, 2, library=world.main.shelf("manga", "en")["library"])
    world.later()
    assert [(v["id"], v["volumes"]) for v in world.al.saved] == [(30002, 4)]
    world.shelf.read("Berserk", 1, 2, 3, library=world.main.shelf("manga", "en")["library"])
    world.later()
    assert len(world.al.saved) == 1


def test_only_manga_is_sent(world):
    world.al.add(1, "Largo")
    comics = world.main.shelf("comics")["library"]
    started(world)
    world.shelf.read("Largo", 1, 2, library=comics)
    world.later()
    assert world.al.saved == [] and world.member.get("/api/anilist/progress").json() == {"pending": 0, "unknown": []}


def test_lowered_by_hand_on_anilist_stays_lowered_until_more_is_read(world):
    world.al.add(30002, "Berserk")
    world.follow(30002, "Berserk")
    started(world)
    world.shelf.read("Berserk", 1, 2, 3)
    world.later()
    world.al.entries[30002]["progressVolumes"] = 1
    world.later()
    assert world.al.entries[30002]["progressVolumes"] == 1
    world.shelf.read("Berserk", 1, 2, 3, 4)
    world.later()
    assert world.al.entries[30002]["progressVolumes"] == 4


def test_the_reader_app_being_silent_sends_nothing_and_loses_nothing(world):
    world.al.add(30002, "Berserk")
    world.follow(30002, "Berserk")
    started(world)
    world.shelf.read("Berserk", 1, 2)
    world.shelf.down = True
    world.later()
    assert world.al.saved == [] and world.member.get("/api/anilist").json()["progress"]["on"]
    world.shelf.down = False
    world.later()
    assert world.al.entries[30002]["progressVolumes"] == 2


# ---------- Which AniList entry ----------

def test_a_series_is_recognised_only_when_it_is_certain(world):
    world.al.add(1, "Hana Saga", synonyms=["La Saga d'Hana"])
    world.al.add(2, "Hana Saga Zero")
    world.al.add(3, "Kumo")
    world.al.add(4, "Kumo")
    world.al.add(5, "Yoru", fmt="NOVEL")
    started(world)
    for name in ("La saga d’Hana", "Hana", "Kumo", "Yoru"):
        world.shelf.read(name, 1)
    world.later()
    assert [v["id"] for v in world.al.saved] == [1]
    told = world.member.get("/api/anilist/progress").json()
    assert told == {"pending": 0, "unknown": ["Hana", "Kumo", "Yoru"]}


def test_what_lire_downloaded_names_the_series(world):
    world.al.add(77, "Something Else Entirely")
    with world.main.db() as con:
        con.execute("INSERT INTO grabs (anilist_id, series, folder, created_at) VALUES (77, 'x', 'Mon Manga', 0)")
    started(world)
    world.shelf.read("Mon Manga", 1)
    world.later()
    assert [v["id"] for v in world.al.saved] == [77]


def test_a_folder_that_got_two_series_is_not_certain(world):
    with world.main.db() as con:
        for aid in (77, 78):
            con.execute("INSERT INTO grabs (anilist_id, series, folder, created_at) VALUES (?, 'x', 'Mon Manga', 0)", (aid,))
    started(world)
    world.shelf.read("Mon Manga", 1)
    world.later()
    assert world.al.saved == [] and world.member.get("/api/anilist/progress").json()["unknown"] == ["Mon Manga"]


def test_a_name_is_searched_once(world):
    started(world)
    world.shelf.read("Hana", 1)
    world.later()
    world.main.svc._search_cache.clear()
    world.al.calls.clear()
    world.later()
    world.member.get("/api/anilist/progress")
    assert "search" not in world.al.calls


# ---------- What was read before ----------

def test_what_was_read_before_is_sent_when_asked(world):
    for mid, name, read in ((1, "Hana", 3), (2, "Kumo", 2), (3, "Yoru", 1)):
        world.al.add(mid, name)
        world.follow(mid, name)
        world.shelf.read(name, *range(1, read + 1))
    world.al.entries[3] = {"status": "CURRENT", "progressVolumes": 1, "progress": 0}
    started(world)
    world.later()
    assert world.al.saved == [] and world.member.get("/api/anilist/progress").json()["pending"] == 2
    res = world.member.post("/api/anilist/progress/send", headers=CSRF)
    assert res.status_code == 200 and res.json() == {"pending": 2}
    world.later()
    assert {v["id"]: v["volumes"] for v in world.al.saved} == {1: 3, 2: 2}
    assert world.member.get("/api/anilist/progress").json()["pending"] == 0


def test_a_long_list_goes_in_several_passes(world, monkeypatch):
    monkeypatch.setattr(world.progress, "WRITES_PER_PASS", 2)
    for mid in range(1, 6):
        world.al.add(mid, f"Series {mid}")
        world.follow(mid, f"Series {mid}")
        world.shelf.read(f"Series {mid}", 1)
    started(world)
    world.member.post("/api/anilist/progress/send", headers=CSRF)
    waits = [world.later() for _ in range(4)]
    assert sorted(v["id"] for v in world.al.saved) == [1, 2, 3, 4, 5]
    assert waits[0] == waits[1] == world.progress.SOON and waits[2] is waits[3] is None


def test_switched_off_nothing_goes_and_on_again_starts_from_then(world):
    world.al.add(1, "Hana")
    world.follow(1, "Hana")
    started(world)
    assert not world.member.put("/api/anilist/progress", json={"on": False}, headers=CSRF).json()["progress"]["on"]
    assert world.member.post("/api/anilist/progress/send", headers=CSRF).status_code == 409
    world.shelf.read("Hana", 1, 2)
    world.later()
    world.member.put("/api/anilist/progress", json={"on": True}, headers=CSRF)
    world.later()
    assert world.al.saved == []


# ---------- When AniList says no ----------

def alerts(w):
    return [n["kind"] for n in w.member.get("/api/notifications").json()["items"]]


@pytest.mark.parametrize("answer", [
    (401, {"errors": [{"message": "Unauthorized.", "status": 401}], "data": {"Page": None}}),
    (400, {"data": None, "errors": [{"message": "Invalid token", "status": 400}]}),
])
def test_a_code_that_ended_stops_the_sending_and_is_told_once(world, answer):
    world.al.add(1, "Hana")
    world.follow(1, "Hana")
    started(world)
    world.shelf.read("Hana", 1)
    world.al.refuse = lambda what: httpx.Response(answer[0], json=answer[1]) if what == "entries" else None
    world.later()
    world.later()
    view = world.member.get("/api/anilist").json()
    assert view["username"] == "reader_one" and view["progress"]["expired"] and not view["progress"]["connected"]
    assert alerts(world) == ["anilist_expired"]
    world.al.refuse = None
    assert connect(world).json()["progress"]["on"]  # what was read meanwhile goes
    world.later()
    assert world.al.entries[1]["progressVolumes"] == 1


def test_a_code_past_its_date_is_not_even_tried(world):
    ended = code(exp=time.time() - 5)
    world.al.users[ended] = ME
    world.al.add(1, "Hana")
    world.follow(1, "Hana")
    connect(world, ended)
    world.shelf.read("Hana", 1)
    world.al.calls.clear()
    world.later()
    assert world.al.calls == [] and alerts(world) == ["anilist_expired"]


def test_too_many_requests_waits_as_long_as_asked(world, monkeypatch):
    world.al.add(1, "Hana")
    world.follow(1, "Hana")
    started(world)
    world.shelf.read("Hana", 1)
    world.al.refuse = lambda what: httpx.Response(429, headers={"Retry-After": "40"}, json={
        "data": None, "errors": [{"message": "Too Many Requests.", "status": 429}]})
    assert 40 <= world.later() <= 60
    world.al.refuse, calls = None, len(world.al.calls)
    world.later()
    assert len(world.al.calls) == calls and world.al.saved == []
    monkeypatch.setattr(world.progress, "_quiet", {"until": 0.0})
    world.later()
    assert world.al.entries[1]["progressVolumes"] == 1


def test_anilist_suspended_is_tried_again_later(world, monkeypatch):
    world.al.add(1, "Hana")
    world.follow(1, "Hana")
    started(world)
    world.shelf.read("Hana", 1)
    world.al.refuse = lambda what: httpx.Response(403, json={"data": None, "errors": [{"message": "disabled", "status": 403}]})
    world.later()
    view = world.member.get("/api/anilist").json() if world.al.refuse is None else None
    world.al.refuse = None
    view = world.member.get("/api/anilist").json()["progress"]
    assert view["connected"] and view["on"] and view["failed"] and alerts(world) == []
    monkeypatch.setattr(world.progress, "_quiet", {"until": 0.0})
    world.later()
    assert world.al.entries[1]["progressVolumes"] == 1
    assert not world.member.get("/api/anilist").json()["progress"]["failed"]


def test_an_entry_anilist_refuses_does_not_hold_back_the_others(world):
    for mid, name in ((1, "Hana"), (2, "Kumo")):
        world.al.add(mid, name)
        world.follow(mid, name)
    started(world)
    world.shelf.read("Hana", 1)
    world.shelf.read("Kumo", 1)
    tries = []

    def refuse(what):
        if what == "save":
            tries.append(what)
            if len(tries) == 1:
                return httpx.Response(400, json={"data": None, "errors": [{"message": "validation", "status": 400}]})
    world.al.refuse = refuse
    world.later()
    assert len(world.al.saved) == 1 and world.member.get("/api/anilist").json()["progress"]["connected"]
    world.later()
    assert len(tries) == 2  # not asked again at every pass


def test_one_reader_in_trouble_never_stops_the_others(world):
    world.al.add(1, "Hana")
    world.follow(1, "Hana")
    started(world)
    admin, _ = as_user(world.main, "admin")
    gone = code(user_id=6, exp=4e9)
    world.al.users[gone] = {"id": 6, "name": "chief"}
    admin.post("/api/anilist/connect", json={"code": gone}, headers=CSRF)
    del world.al.users[gone]
    world.shelf.read("Hana", 1)
    world.later()
    assert [v["id"] for v in world.al.saved] == [1]


def test_lire_brings_its_own_application_which_can_be_emptied(world):
    assert world.settings.FIELDS["lists.anilist_client_id"][3] == "62150"
    assert not [key for key in world.settings.FIELDS if key.startswith("lists.") and "secret" in key]
    world.settings.put({"lists.anilist_client_id": ""})
    assert world.settings.get("lists.anilist_client_id") == ""
