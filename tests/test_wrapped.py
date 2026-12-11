import time

import httpx
from test_features import as_user, lire  # noqa: F401  (fixture)
from test_watchdog import app_module  # noqa: F401  (fixture)


def chapter(cid, read, when, pages=100):
    return {"id": cid, "pages": pages, "pagesRead": read, "lastReadingProgressUtc": when}


def volume(vid, number, *chapters):
    return {"id": vid, "minNumber": number, "chapters": list(chapters)}


def test_year_in_review_aggregates_one_year_only(app_module):  # noqa: F811
    import wrapped
    akira = {"id": 1, "name": "Akira", "pages": 300, "pagesRead": 300, "coverImage": "a"}
    kingdom = {"id": 2, "name": "Kingdom", "pages": 1000, "pagesRead": 250, "coverImage": "k"}
    berserk = {"id": 3, "name": "Berserk", "pages": 400, "pagesRead": 100}
    old = {"id": 4, "name": "Old", "pages": 100, "pagesRead": 100}
    items = [
        # started before this year, finished this year
        (akira, [volume(11, 1, chapter(111, 100, "2025-11-30T22:00:00")),
                 volume(12, 2, chapter(121, 100, "2026-02-01T10:00:00")),
                 volume(13, 3, chapter(131, 100, "2026-02-03T10:00:00"))], ["Action", "Sci-Fi"]),
        # started this year, half way through volume 3, plus a special read in full
        (kingdom, [volume(21, 1, chapter(211, 100, "2026-03-05T10:00:00")),
                   volume(22, 2, chapter(221, 100, "2026-03-06T10:00:00")),
                   volume(23, 3, chapter(231, 50, "2026-03-09T10:00:00")),
                   volume(24, 100000, chapter(241, 0, "")),
                   volume(25, 4), volume(26, 5), volume(27, 6), volume(28, 7)], ["Action", "Historical"]),
        # read chapter by chapter: loose chapters count as chapters, not volumes
        (berserk, [volume(31, -100000, chapter(311, 20, "2026-12-01T08:00:00", pages=20),
                          chapter(312, 20, "2026-12-02T08:00:00", pages=20),
                          chapter(313, 10, "2026-12-03T08:00:00", pages=20))], []),
        # nothing this year
        (old, [volume(41, 1, chapter(411, 100, "2024-05-01T10:00:00"))], ["Drama"]),
    ]
    out = wrapped.wrap(2026, items)
    assert out["empty"] is False
    assert out["pages"] == 200 + 250 + 50
    assert (out["volumes"], out["chapters"], out["series"]) == (2 + 2, 2, 3)
    assert out["started"] == 2  # Kingdom and Berserk; Akira was started in 2025
    assert out["finished"] == 1  # Akira
    assert out["top"]["name"] == "Kingdom" and out["top"]["pages"] == 250 and out["top"]["volumes"] == 2
    assert out["top"]["cover"] == "/api/cover/2?v=k"
    assert out["longest"] is None  # Kingdom is both the top and the longest
    assert out["genres"][0] == {"name": "Action", "share": 50}  # 450 of 900 weighted pages
    assert [g["name"] for g in out["genres"]] == ["Action", "Historical", "Sci-Fi"]
    assert out["months"][1] == 200 and out["months"][2] == 250 and out["months"][11] == 50
    assert out["busiest"] == {"month": 3, "pages": 250}
    assert out["first"] == {"id": 1, "name": "Akira", "cover": "/api/cover/1?v=a", "date": "2026-02-01", "volume": 2}
    assert out["last"]["name"] == "Berserk" and out["last"]["volume"] is None and out["last"]["date"] == "2026-12-03"


def test_longest_series_differs_from_top(app_module):  # noqa: F811
    import wrapped
    long = {"id": 1, "name": "Long", "pages": 9000, "pagesRead": 100}
    short = {"id": 2, "name": "Short", "pages": 300, "pagesRead": 300}
    items = [(long, [volume(10 + i, i, chapter(100 + i, 100 if i == 1 else 0, "2026-04-01T00:00:00")) for i in range(1, 41)], []),
             (short, [volume(51, 1, chapter(511, 300, "2026-05-01T00:00:00", pages=300))], [])]
    out = wrapped.wrap(2026, items)
    assert out["top"]["name"] == "Short" and out["longest"]["name"] == "Long" and out["longest"]["owned"] == 40
    assert out["genres"] == []


def test_empty_year(app_module):  # noqa: F811
    import wrapped
    s = {"id": 1, "name": "Akira", "pages": 100, "pagesRead": 100}
    assert wrapped.wrap(2026, []) == {"year": 2026, "empty": True}
    assert wrapped.wrap(2026, [(s, [volume(1, 1, chapter(1, 100, "2025-01-01T00:00:00"))], ["Action"])]) == \
        {"year": 2026, "empty": True}


def test_default_year_is_last_year_in_january(app_module):  # noqa: F811
    import wrapped
    jan = time.mktime((2027, 1, 15, 12, 0, 0, 0, 0, 0))
    dec = time.mktime((2026, 12, 15, 12, 0, 0, 0, 0, 0))
    assert wrapped.years(jan) == {"default": 2026, "allowed": [2027, 2026]}
    assert wrapped.years(dec)["default"] == 2026


def fake_reader(main, monkeypatch, *, down=False):
    year = time.gmtime().tm_year
    series = [{"id": 1, "name": "Akira", "pages": 200, "pagesRead": 200, "coverImage": "c1"},
              {"id": 2, "name": "Kingdom", "pages": 300, "pagesRead": 0}]
    volumes = {1: [volume(11, 1, chapter(111, 100, f"{year}-01-02T10:00:00")),
                   volume(12, 2, chapter(121, 100, f"{year}-01-03T10:00:00"))]}
    calls = {"volumes": 0, "metadata": []}

    async def library(name="Mangas"):
        if down:
            raise httpx.ConnectError("down")
        return 7 if name == "Mangas" else 0

    async def recent(limit=24, library_id=None, api_key=None):
        return series

    async def vols(series_id, api_key=None):
        calls["volumes"] += 1
        return volumes.get(series_id, [])

    async def metadata(series_id, api_key=None):
        calls["metadata"].append((series_id, api_key))
        return {"genres": [{"id": 1, "title": "Action"}]}

    monkeypatch.setattr(main.svc.kavita, "library", library)
    monkeypatch.setattr(main.svc.kavita, "recent_series", recent)
    monkeypatch.setattr(main.svc.kavita, "volumes", vols)
    monkeypatch.setattr(main.svc.kavita, "metadata", metadata, raising=False)
    main.features._overview.clear()  # a reader overview cached by an earlier test would hide the fakes
    return year, calls


def test_wrapped_route_uses_the_readers_key_and_caches(lire, monkeypatch):  # noqa: F811
    main, features = lire
    import wrapped
    wrapped._cache.clear()
    year, calls = fake_reader(main, monkeypatch)
    member, _ = as_user(main, "ami")
    out = member.get(f"/api/wrapped?year={year}").json()
    assert out["available"] and out["pages"] == 200 and out["volumes"] == 2 and out["finished"] == 1
    assert out["genres"] == [{"name": "Action", "share": 100}]
    assert calls["metadata"] == [(1, "member-key")]
    features._overview.clear()
    assert member.get(f"/api/wrapped?year={year}").json()["pages"] == 200
    assert calls["volumes"] == 1  # second answer from the cache
    assert member.get(f"/api/wrapped?year={year - 1}").json()["empty"] is True
    assert member.get(f"/api/wrapped?year={year - 2}").status_code == 400


def test_wrapped_when_kavita_is_down_or_unlinked(lire, monkeypatch):  # noqa: F811
    main, _ = lire
    import wrapped
    wrapped._cache.clear()
    year, _ = fake_reader(main, monkeypatch, down=True)
    member, _ = as_user(main, "ami")
    assert member.get(f"/api/wrapped?year={year}").json()["reason"] == "kavita_down"
    with main.db() as con:
        con.execute("UPDATE users SET kavita_key = NULL WHERE username = 'ami'")
    assert member.get(f"/api/wrapped?year={year}").json()["reason"] == "no_kavita"
