"""Artwork of the shelf (art.py): covers per series and per volume, the strips cut from them, what surrounds the
volumes owned, and the cover of a download."""
import asyncio
import io

import httpx
import pytest
from conftest import app_module  # noqa: F401
from PIL import Image
from test_features import as_user


def run(coro):
    return asyncio.run(coro)


def png(size=(320, 455), color=(200, 40, 40)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


@pytest.fixture()
def shelf_app(app_module, monkeypatch):  # noqa: F811
    main = app_module
    calls = []

    async def cover(series_id):
        calls.append(("series", series_id))
        return png(), "image/png"

    async def volume_cover(volume_id):
        calls.append(("volume", volume_id))
        if volume_id == "404":
            raise httpx.HTTPStatusError("404", request=httpx.Request("GET", "http://x"), response=httpx.Response(404))
        return png(color=(40, 40, 200)), "image/png"

    monkeypatch.setattr(main.svc.kavita, "cover", cover)
    monkeypatch.setattr(main.svc.kavita, "volume_cover", volume_cover)
    client, _ = as_user(main, "admin")
    return main, client, calls


def size_of(res):
    assert res.status_code == 200 and res.headers["content-type"] == "image/webp"
    return Image.open(io.BytesIO(res.content)).size


def test_one_fetch_makes_the_cover_its_strip_and_its_swatch(shelf_app):
    _, client, calls = shelf_app
    assert size_of(client.get("/api/cover/volume/12?v=a&s=spine")) == (44, 300)
    assert size_of(client.get("/api/cover/volume/12?v=a")) == (320, 455)
    assert size_of(client.get("/api/cover/volume/12?v=a&s=glow")) == (24, 36)
    assert calls == [("volume", "12")]
    res = client.get("/api/cover/volume/12?v=a")
    assert "immutable" in res.headers["cache-control"]


def test_a_new_version_replaces_the_old_files_and_nothing_else(shelf_app):
    main, client, _ = shelf_app
    for url in ("/api/cover/1?v=a", "/api/cover/1?v=a&s=spine", "/api/cover/volume/1?v=a", "/api/cover/11?v=a"):
        assert client.get(url).status_code == 200
    assert len(list(main.COVER_DIR.glob("*.webp"))) == 4
    client.get("/api/cover/1?v=b&s=spine")
    names = sorted(p.name.rsplit("-", 1)[0] for p in main.COVER_DIR.glob("*.webp"))
    assert names == ["1", "11", "spine-1", "vol-1"]


def test_odd_ids_shapes_and_missing_artwork(shelf_app):
    _, client, _ = shelf_app
    assert client.get("/api/cover/volume/abc?v=a").status_code == 404
    assert client.get("/api/cover/volume/404?v=a&s=spine").status_code == 404
    assert size_of(client.get("/api/cover/volume/12?v=a&s=poster")) == (320, 455)  # an unknown shape is the cover


def test_the_shelf_shows_what_is_known_and_not_owned(shelf_app, monkeypatch):
    """Gaps come from the monitored volumes of that language, never from the count of the original edition."""
    main, _, _ = shelf_app
    import art
    import monitor
    with main.db() as con:
        sid = con.execute("INSERT INTO series_monitor (kind, ref, lang, title, folder, monitored, cover, query) VALUES "
                          "('manga', '30002', 'fr', 'Berserk', 'Berserk', 1, '/api/cover/7?v=x', 'berserk')").lastrowid
        for n, has, date in ((1, 1, None), (2, 0, None), (3, 0, "2999-01-01"), (4, 0, None)):
            con.execute("INSERT INTO series_volumes (series_id, number, has_file, release_date) VALUES (?,?,?,?)",
                        (sid, n, has, date))

    async def coming(*_):
        return {("lire-30002", "fr"): {4}}

    monkeypatch.setattr(monitor, "downloading_map", coming)
    sh = main.shelf("manga")
    series = {"id": 7, "name": "Berserk", "folderPath": f"{sh['kavita']}/Berserk"}
    out = run(art.shelf_around(main.svc.kavita, series, sh, {"title": "Berserk", "anilist_id": 30002, "volumes": 43}))
    assert [(g["n"], g["state"]) for g in out["gaps"]] == [(2, "missing"), (3, "unreleased"), (4, "downloading")]
    assert out["follow"] == {"id": sid} and out["find"] == {"ref": 30002, "q": "berserk"}
    alone = run(art.shelf_around(main.svc.kavita, {**series, "folderPath": f"{sh['kavita']}/Akira", "name": "Akira"}, sh,
                                 {"title": "Akira", "anilist_id": None}))
    assert alone["gaps"] == [] and alone["follow"] is None and alone["find"] is None
    assert run(art.cover_for("manga", "fr", "Berserk")) == "/api/cover/7?v=x"


def test_a_series_nobody_has_yet_downloads_with_the_picture_of_its_catalogue(shelf_app, monkeypatch):
    main, _, _ = shelf_app
    import art

    async def empty(*_):
        return {}

    monkeypatch.setattr(art, "folder_covers", empty)
    assert run(art.cover_for("manga", "fr", "Dandadan")) is None
    with main.db() as con:
        con.execute("INSERT INTO grabs (series, folder, release, created_at, cover) VALUES "
                    "('Dandadan', 'Dandadan', 'Dandadan T01', 1, 'https://s4.anilist.co/d.jpg')")
    assert run(art.cover_for("manga", "fr", "Dandadan")) == "https://s4.anilist.co/d.jpg"
