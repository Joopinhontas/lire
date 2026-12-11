import asyncio
import time

import httpx
import pytest
from test_features import CSRF, as_user, lire  # noqa: F401  (fixture)
from test_follow import entry_from
from test_watchdog import app_module  # noqa: F401  (fixture)


def kvol(number, top=None):
    return {"id": number, "minNumber": number, "maxNumber": number if top is None else top}


# ---------- Gap detection (pure) ----------

def test_gaps_between_owned_volumes_and_up_to_the_known_total(app_module):  # noqa: F811
    import collection
    owned = app_module.svc.owned_numbers([kvol(n) for n in range(1, 13)] + [kvol(15)])
    assert collection.gaps(owned) == [13, 14]  # unknown total: only the holes
    assert collection.gaps(owned, 17) == [13, 14, 16, 17]  # known total: the latest ones too
    assert collection.gaps(owned, 10) == [13, 14]  # a total below what is owned changes nothing


def test_specials_loose_chapters_and_packs(app_module):  # noqa: F811
    import collection
    svc = app_module.svc
    special, loose = {"minNumber": 100000, "maxNumber": 100000}, {"minNumber": -100000, "maxNumber": -100000}
    # a T01-T03 file covers three volumes; specials and loose chapters carry no number
    owned = svc.owned_numbers([kvol(1, 3), kvol(5), special, loose])
    assert owned == {1, 2, 3, 5}
    assert collection.gaps(owned, 6) == [4, 6]
    # only specials or loose chapters: nothing to judge, even with a known total
    assert collection.gaps(svc.owned_numbers([special, loose]), 12) == []


def test_one_shots_and_complete_series(app_module):  # noqa: F811
    import collection
    assert collection.gaps({1}, 1) == []
    assert collection.gaps({1}) == []
    assert collection.gaps({1}, None) == []
    assert collection.gaps(set(range(1, 11)), 10) == []


def test_mangaupdates_count_reads_the_status_line(app_module):  # noqa: F811
    count = app_module.svc.mangaupdates_count
    assert count({"status": "80 Volumes (Ongoing)", "completed": False}) == {"volumes": 80, "status": "RELEASING"}
    assert count({"status": "13 Volumes (Complete)\n\n(Japanese)", "completed": True}) == {"volumes": 13, "status": "FINISHED"}
    assert count({"status": "1 Volume (Complete)"}) == {"volumes": 1, "status": "FINISHED"}
    assert count({"status": "Ongoing"}) is None
    assert count({"status": None}) is None


def test_mangaupdates_exact_match_cache_and_outage(app_module, monkeypatch):  # noqa: F811
    svc = app_module.svc
    svc._mangaupdates_cache.clear()
    calls = []

    class Answer:
        def __init__(self, body):
            self.body = body

        def raise_for_status(self):
            pass

        def json(self):
            return self.body

    async def post(url, json=None, timeout=None):
        calls.append(("search", json["search"]))
        return Answer({"results": [{"hit_title": "Kingdom Hearts", "record": {"series_id": 9, "title": "Kingdom Hearts"}},
                                   {"hit_title": "Kingdom", "record": {"series_id": 4, "title": "Kingdom"}}]})

    async def get(url, timeout=None):
        calls.append(("detail", url.rsplit("/", 1)[-1]))
        return Answer({"status": "80 Volumes (Ongoing)", "completed": False})

    monkeypatch.setattr(svc.http, "post", post)
    monkeypatch.setattr(svc.http, "get", get)
    assert asyncio.run(svc.mangaupdates_total(["Kingdom"])) == {"volumes": 80, "status": "RELEASING"}
    assert calls == [("search", "Kingdom"), ("detail", "4")]
    assert asyncio.run(svc.mangaupdates_total(["Kingdom"]))["volumes"] == 80 and len(calls) == 2  # cached
    assert asyncio.run(svc.mangaupdates_total(["Nothing Alike"])) is None  # no exact title: unknown

    async def down(*a, **k):
        raise httpx.ConnectTimeout("slow")

    monkeypatch.setattr(svc.http, "post", down)
    assert asyncio.run(svc.mangaupdates_total(["Vagabond"])) is None


# ---------- Routes (Kavita, AniList and MangaUpdates mocked) ----------

@pytest.fixture()
def library(lire, monkeypatch):  # noqa: F811
    main, _ = lire
    import collection
    collection._cache.clear()
    series = [
        {"id": 1, "name": "Berserk", "coverImage": "c1"},   # holes, AniList knows nothing, MangaUpdates does
        {"id": 2, "name": "Akira", "coverImage": "c2"},     # complete
        {"id": 3, "name": "Kingdom", "coverImage": "c3"},   # AniList count: the latest are missing
        {"id": 4, "name": "Specials", "coverImage": "c4"},  # specials only
    ]
    volumes = {1: [kvol(1), kvol(3)], 2: [kvol(1, 6)], 3: [kvol(1, 2)],
               4: [{"id": 9, "minNumber": 100000, "maxNumber": 100000}]}
    totals = {1: None, 2: 6, 3: 4, 4: None}
    looked_up = []

    async def lib(name="Mangas"):
        return 7 if name == "Mangas" else 0

    async def recent(limit=24, library_id=None, api_key=None):
        return series

    async def vols(series_id, api_key=None):
        return volumes[series_id]

    async def details(s):
        return {"title": s["name"], "volumes": totals[s["id"]], "status": "RELEASING", "anilist_id": 30000 + s["id"]}

    async def mu(titles):
        looked_up.append(titles[0])
        return {"volumes": 5, "status": "RELEASING"} if titles[0] == "Berserk" else None

    monkeypatch.setattr(main.svc.kavita, "library", lib)
    monkeypatch.setattr(main.svc.kavita, "recent_series", recent)
    monkeypatch.setattr(main.svc.kavita, "volumes", vols)
    monkeypatch.setattr(main, "series_details", details)
    monkeypatch.setattr(main.svc, "mangaupdates_total", mu)
    return main, looked_up


def test_collection_lists_series_with_missing_volumes(library):
    main, looked_up = library
    member, _ = as_user(main, "ami")
    data = member.get("/api/collection").json()
    got = {s["name"]: s for s in data["series"]}
    assert set(got) == {"Berserk", "Kingdom"}
    assert got["Berserk"]["missing"] == [2, 4, 5] and got["Berserk"]["source"] == "mangaupdates"
    assert got["Kingdom"]["missing"] == [3, 4] and got["Kingdom"]["source"] == "anilist"
    assert got["Kingdom"]["cover"] == "/api/cover/3?v=c3" and got["Kingdom"]["owned"] == 2
    assert looked_up == ["Berserk"]  # asked only when AniList has no count, never for specials only
    assert data["approval_required"] is True


def test_ignore_is_per_reader(library):
    main, _ = library
    member, _ = as_user(main, "ami")
    admin, _ = as_user(main, "admin")
    assert member.post("/api/collection/3/ignore", json={"ignored": True}, headers=CSRF).status_code == 200
    assert {s["name"]: s["ignored"] for s in member.get("/api/collection").json()["series"]}["Kingdom"] is True
    assert {s["name"]: s["ignored"] for s in admin.get("/api/collection").json()["series"]}["Kingdom"] is False
    member.post("/api/collection/3/ignore", json={"ignored": False}, headers=CSRF)
    assert {s["name"]: s["ignored"] for s in member.get("/api/collection").json()["series"]}["Kingdom"] is False


def test_plan_targets_only_the_missing_volumes_then_grab_follows_approval(library, monkeypatch):
    main, _ = library
    entry = entry_from(main, ["Berserk - Tome 01 [CBZ]", "Berserk - Tome 02 [CBZ]", "Berserk - Tome 03 [CBZ]",
                              "Berserk - Tome 04 [CBZ]", "Berserk - Tome 01 a 03 [CBZ]"])
    entry.update(queries={"Berserk"}, at=time.time(), anilist_id=30001)
    searched = []

    async def load_series(aid, query, refresh):
        searched.append((aid, query))
        main.cache[aid] = entry
        return entry

    grabbed = []

    async def fake_grab(e, keys, user_id, lang="fr"):
        grabbed.append(keys)
        return {"added": ["x"], "skipped": [], "moved": 0, "errors": [], "folder": "Berserk"}

    monkeypatch.setattr(main, "load_series", load_series)
    monkeypatch.setattr(main, "grab_entry", fake_grab)
    member, _ = as_user(main, "ami")
    plan = member.post("/api/collection/1/plan", headers=CSRF).json()
    assert searched == [(30001, "Berserk")]
    assert plan["covered"] == [2, 4] and plan["uncovered"] == [5] and plan["approval_required"] is True
    titles = sorted(entry["by_key"][k].title for k in plan["keys"])
    assert titles == ["Berserk - Tome 02 [CBZ]", "Berserk - Tome 04 [CBZ]"]  # never the pack of owned volumes
    # the untrusted member's grab becomes a request; nothing starts
    res = member.post(f"/api/series/{plan['ref']}/grab", json={"keys": plan["keys"], "lang": plan["lang"]}, headers=CSRF)
    assert res.json()["request"]["volumes"] == [2, 4] and not grabbed
    admin, _ = as_user(main, "admin")
    res = admin.post(f"/api/series/{plan['ref']}/grab", json={"keys": plan["keys"], "lang": plan["lang"]}, headers=CSRF)
    assert "request" not in res.json() and grabbed == [plan["keys"]]


def test_plan_for_a_complete_or_unknown_series(library, monkeypatch):
    main, _ = library
    member, _ = as_user(main, "ami")
    assert member.post("/api/collection/2/plan", headers=CSRF).status_code == 404

    async def unknown(s):
        return {"title": s["name"], "volumes": None, "status": None, "anilist_id": None}

    import collection
    collection._cache.clear()
    monkeypatch.setattr(main, "series_details", unknown)
    assert member.post("/api/collection/1/plan", headers=CSRF).status_code == 409


def test_collection_when_kavita_is_down(library, monkeypatch):
    main, _ = library

    async def down(name="Mangas"):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(main.svc.kavita, "library", down)
    member, _ = as_user(main, "ami")
    assert member.get("/api/collection").status_code == 502
