"""Artwork of the shelf (art.py): covers per series and per volume, the spines drawn from them, what surrounds the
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
    assert size_of(client.get("/api/cover/volume?id=12&v=a&s=spine")) == (72, 272)
    assert size_of(client.get("/api/cover/volume?id=12&v=a")) == (320, 455)
    assert size_of(client.get("/api/cover/volume?id=12&v=a&s=glow")) == (24, 36)
    assert calls == [("volume", "12")]
    res = client.get("/api/cover/volume?id=12&v=a")
    assert "immutable" in res.headers["cache-control"]


def test_a_new_version_replaces_the_old_files_and_nothing_else(shelf_app):
    main, client, _ = shelf_app
    for url in ("/api/cover/series?id=1&v=a", "/api/cover/series?id=1&v=a&s=spine", "/api/cover/volume?id=1&v=a", "/api/cover/series?id=11&v=a"):
        assert client.get(url).status_code == 200
    assert len(list(main.COVER_DIR.glob("*.webp"))) == 4
    client.get("/api/cover/series?id=1&v=b&s=spine")
    names = sorted(p.name.rsplit("-", 1)[0] for p in main.COVER_DIR.glob("*.webp"))
    assert names == ["1", "11", "spine-1", "vol-1"]


def test_odd_ids_shapes_and_missing_artwork(shelf_app):
    _, client, _ = shelf_app
    assert client.get("/api/cover/volume?id=abc&v=a").status_code == 404
    assert client.get("/api/cover/volume?id=404&v=a&s=spine").status_code == 404
    assert size_of(client.get("/api/cover/volume?id=12&v=a&s=poster")) == (320, 455)  # an unknown shape is the cover


def test_addresses_stored_before_still_answer(shelf_app):
    _, client, calls = shelf_app
    assert size_of(client.get("/api/cover/12?v=a")) == (320, 455)
    assert size_of(client.get("/api/cover/volume/12?v=a&s=spine")) == (72, 272)
    client.get("/api/cover/series?id=12&v=a")
    assert calls == [("series", "12"), ("volume", "12")]  # one file whatever the address


@pytest.mark.parametrize("color", [(255, 255, 255), (255, 240, 40), (250, 200, 160), (0, 0, 0), (120, 255, 200)])
def test_the_title_reads_on_every_spine(color):
    """White text on a plain colour taken from the cover: 5.5:1 whatever the cover."""
    import art
    colour = art.tone(Image.new("RGB", (320, 455), color))
    assert art.contrast_with_white([c / 255 for c in colour]) > 5.4
    drawn = Image.open(io.BytesIO(art.cut(png(color=color), "spine"))).convert("RGB")
    assert all(abs(a - b) < 8 for a, b in zip(drawn.getpixel((36, 265)), colour))  # the foot the page stretches


def test_the_picture_of_a_spine_is_the_face_and_not_the_background():
    import art
    cover = Image.new("RGB", (320, 455), (60, 60, 160))
    face = Image.effect_noise((90, 120), 60).convert("RGB")
    cover.paste(Image.blend(face, Image.new("RGB", face.size, (240, 180, 140)), 0.8), (200, 180))
    left, top, right, bottom = art.best_part(cover)
    assert left >= 180 and right <= 310 and top < 240 < bottom


def volumes(numbers):
    return [{"id": n, "minNumber": n, "name": str(n), "pages": 200, "lastModifiedUtc": f"2026-01-{n % 28 + 1:02d}",
             "chapters": [{"id": n, "pages": 200, "minNumber": n}]} for n in numbers]


def test_a_long_series_shows_its_spines_in_two_requests(shelf_app, monkeypatch):
    main, client, calls = shelf_app
    vols = volumes(range(1, 74))

    async def listed(series_id, key=None):
        return vols

    async def volume_cover(volume_id):
        calls.append(("volume", str(volume_id)))
        if int(volume_id) == 5 and "5" not in healed:
            raise httpx.HTTPStatusError("404", request=httpx.Request("GET", "http://x"), response=httpx.Response(404))
        return png(color=(int(volume_id) * 3, 0, 0)), "image/png"

    healed = set()
    monkeypatch.setattr(main.svc.kavita, "volumes", listed)
    monkeypatch.setattr(main.svc.kavita, "volume_cover", volume_cover)
    got = client.get("/api/library/9/volumes").json()["volumes"]
    sheets = list(dict.fromkeys(v["strip"]["src"] for v in got))
    assert len(got) == 73 and len(sheets) == 2
    first, second = client.get(sheets[0]), client.get(sheets[1])
    assert size_of(first) == (76 * 60, 272) and size_of(second) == (76 * 13, 272)
    assert "immutable" in second.headers["cache-control"] and "max-age=600" in first.headers["cache-control"]
    sheet = Image.open(io.BytesIO(first.content)).convert("RGBA")
    assert sheet.getpixel((4 * 76 + 38, 250))[3] == 0  # volume 5 has no cover: the plain colour of the page shows
    middle = sheet.getpixel((49 * 76 + 38, 250))
    for at in (0, 1, 74, 75):  # the edges are the spine's own colour, up to the next one
        assert all(abs(a - b) < 12 for a, b in zip(sheet.getpixel((49 * 76 + at, 250)), middle))
    # what the page computes from w and x falls on the volume's own strip
    for i in (0, 30, 59, 60, 72):
        strip, wide = got[i]["strip"], 76 * (60 if i < 60 else 13)
        assert abs(strip["w"] / 100 * 72 - wide) < 0.1
        assert abs(strip["x"] / 100 * (wide - 72) - ((i % 60) * 76 + 2)) < 0.1
    healed.add("5")
    calls.clear()
    assert "immutable" in client.get(sheets[0]).headers["cache-control"] and calls == [("volume", "5")]
    calls.clear()
    client.get(sheets[0])
    assert calls == []
    assert client.get(sheets[0].replace("id=9", "id=x/9")).status_code == 404
    vols.append(volumes([74])[0])  # a volume arrives: another address, the old one is not drawn again
    fresh = client.get("/api/library/9/volumes").json()["volumes"][0]["strip"]["src"]
    assert fresh != sheets[0] and size_of(client.get(fresh)) == (76 * 60, 272)
    assert len(list(main.COVER_DIR.glob("sheet-9-0-*.webp"))) == 1


def test_a_page_of_covers_does_not_look_like_a_robot():
    """CrowdSec's http-crawl-non_statics bans whoever asks for more than 40 different file names in a burst (the last
    part of the path, without the query): every picture of a kind has the same one."""
    import books
    import main
    import readers
    paths = {readers.cover_url({"id": n, "coverImage": "x"}).split("?")[0] for n in range(99)}
    paths |= {readers.volume_cover_url({"id": n}, "komga").split("?")[0] for n in range(99)}
    paths |= {books.cover_path(f"https://covers.openlibrary.org/b/id/{n}-L.jpg").split("?")[0] for n in range(99)}
    paths |= {v["strip"]["src"].split("?")[0] for v in main.art.place_strips(9, main.svc.kavita, [{"volumeId": n, "cover": f"/api/cover/volume?id={n}&v=1"} for n in range(99)])}
    assert paths == {"/api/cover/series", "/api/cover/volume", "/api/books/cover/ol", "/api/cover/spines"}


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
