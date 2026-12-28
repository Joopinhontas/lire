"""The real spine of a volume, cut from the jacket its file holds (jackets.py). Pictures are made up here."""
import asyncio
import io
import random
import zipfile

import pytest
from conftest import app_module  # noqa: F401
from PIL import Image, ImageDraw
from test_features import as_user

HIGH, WIDE, SPINE = 900, 600, 70
RED = (190, 30, 30)


def picture(seed, size=(WIDE, HIGH)):
    """A cover like no other: large blocks of colour."""
    rnd, image = random.Random(seed), Image.new("RGB", size)
    draw = ImageDraw.Draw(image)
    for _ in range(60):
        x, y = rnd.randrange(size[0]), rnd.randrange(size[1])
        draw.rectangle((x, y, x + rnd.randrange(40, 260), y + rnd.randrange(40, 260)), fill=tuple(rnd.randrange(256) for _ in range(3)))
    return image


def jacket(front, flap=200, mirrored=False):
    """Flap, back, spine (red), front, flap; `mirrored`: a book read from right to left has its front on the left."""
    whole = Image.new("RGB", (2 * flap + 2 * WIDE + SPINE, HIGH), (230, 230, 230))
    back = picture("back")
    whole.paste(front if mirrored else back, (flap, 0))
    whole.paste(RED, (flap + WIDE, 0, flap + WIDE + SPINE, HIGH))
    whole.paste(back if mirrored else front, (flap + WIDE + SPINE, 0))
    return whole


def write(path, pictures):
    with zipfile.ZipFile(path, "w") as z:
        for i, image in enumerate(pictures):
            out = io.BytesIO()
            image.save(out, "JPEG", quality=88)
            z.writestr(f"{i + 1}.jpg", out.getvalue())  # 10.jpg comes after 9.jpg
    return path


def pages(n=12):
    return [Image.new("L", (WIDE, HIGH), 250 - i) for i in range(n)]


def is_red(image):
    return all(abs(a - b) < 40 for x in (1, 24, 46) for y in (5, 320, 630) for a, b in zip(image.getpixel((x, y)), RED))


@pytest.mark.parametrize("flap,mirrored", [(200, False), (200, True), (0, False)])
def test_the_spine_is_cut_whatever_side_the_cover_is(app_module, tmp_path, flap, mirrored):  # noqa: F811
    import jackets
    front = picture(1)
    found = jackets.spine_of(write(tmp_path / "a.cbz", [front, *pages(), jacket(front, flap, mirrored)]))
    assert found.size == (48, 640) and is_red(found)


def test_a_wide_picture_is_not_always_a_jacket(app_module, tmp_path):  # noqa: F811
    """A logo, a double page, the jacket of another volume, the cover alone twice: no spine is made up."""
    import jackets
    front = picture(1)
    twice = Image.new("RGB", (2 * WIDE, HIGH))
    twice.paste(front, (0, 0))
    twice.paste(front, (WIDE, 0))
    logo = Image.new("RGB", (1460, 550), "white")
    logo.paste((20, 20, 20), (60, 150, 1400, 420))
    for i, wide in enumerate((logo, picture(5, (1300, HIGH)), jacket(picture(2)), twice)):
        assert jackets.spine_of(write(tmp_path / f"{i}.cbz", [front, *pages(), wide])) is None
    assert jackets.spine_of(write(tmp_path / "none.cbz", [front, *pages()])) is None
    (tmp_path / "broken.cbz").write_bytes(b"not a zip")
    assert jackets.spine_of(tmp_path / "broken.cbz") is None


@pytest.fixture()
def series(app_module, monkeypatch, tmp_path):  # noqa: F811
    """Three volumes in the manga folder; `whole` says which ones hold their jacket."""
    import jackets
    main = app_module
    jackets._unreadable.clear()
    monkeypatch.setitem(main.KINDS["manga"], "local", tmp_path / "manga")
    sh = main.shelf("manga", "fr")
    folder = sh["local"] / "Panda Lunaire"
    folder.mkdir(parents=True)

    def build(whole, numbers=(1, 2, 3)):
        for n in numbers:
            front = picture(n)
            write(folder / f"Panda Lunaire T{n:02d}.cbz", [front, *pages(), *([jacket(front)] if n in whole else [])])
        return [{"id": n, "minNumber": n, "name": str(n), "pages": 200, "lastModifiedUtc": "2026-01-01", "chapters": [
            {"id": n, "pages": 200, "minNumber": n, "files": [{"filePath": f"{sh['kavita']}/Panda Lunaire/Panda Lunaire T{n:02d}.cbz"}]}]} for n in numbers]

    state = {"vols": [], "opened": []}

    async def listed(series_id, key=None):
        return state["vols"]

    async def cover(volume_id):
        out = io.BytesIO()
        picture(int(volume_id)).save(out, "PNG")
        return out.getvalue(), "image/png"

    seen = jackets.spine_of
    monkeypatch.setattr(jackets, "spine_of", lambda path: state["opened"].append(path.name) or seen(path))
    monkeypatch.setattr(main.svc.kavita, "volumes", listed)
    monkeypatch.setattr(main.svc.kavita, "volume_cover", cover)
    return main, as_user(main, "admin")[0], build, state


def look(main, series_id=9):
    import jackets
    asyncio.run(jackets.search(main.svc.kavita, series_id))


def test_a_series_shows_its_real_spines_once_they_are_found(series):
    import jackets
    main, client, build, state = series
    state["vols"] = build({1, 2, 3})
    assert jackets.real(main.svc.kavita, asyncio.run(main.volume_list(main.svc.kavita, 9))) is None
    look(main)
    got = client.get("/api/library/9/volumes").json()
    assert got["looking"] is False and all(v["strip"]["real"] for v in got["volumes"])
    res = client.get(got["volumes"][0]["strip"]["src"])
    sheet = Image.open(io.BytesIO(res.content)).convert("RGB")
    assert sheet.size == (52 * 3, 640) and is_red(sheet.crop((54, 0, 102, 640)))
    state["opened"].clear()
    look(main)
    assert state["opened"] == []  # the files are read once


def test_one_volume_without_a_jacket_and_the_whole_shelf_is_drawn(series):
    main, client, build, state = series
    state["vols"] = build({1, 3})
    look(main)
    assert state["opened"] == ["Panda Lunaire T01.cbz", "Panda Lunaire T02.cbz"]  # no need to open the third
    got = client.get("/api/library/9/volumes").json()
    assert got["looking"] is False and not any(v["strip"]["real"] for v in got["volumes"])
    assert Image.open(io.BytesIO(client.get(got["volumes"][0]["strip"]["src"]).content)).size == (76 * 3, 272)


def test_the_answer_never_waits_for_the_search_and_never_shows_a_path(series, monkeypatch):
    import jackets
    main, client, build, state = series
    state["vols"] = build({1})
    started = []

    async def search(rd, series_id):
        started.append(str(series_id))

    monkeypatch.setattr(jackets, "search", search)
    res = client.get("/api/library/9/volumes")
    assert res.json()["looking"] is True and "filePath" not in res.text and ".cbz" not in res.text
    assert not any(v["strip"]["real"] for v in res.json()["volumes"])


def test_files_lire_cannot_open_are_not_asked_again_and_again(series):
    main, client, build, state = series
    vols = state["vols"] = build(set())
    vols[0]["chapters"][0]["files"][0]["filePath"] = "/elsewhere/a.cbz"
    look(main)
    assert state["opened"] == [] and client.get("/api/library/9/volumes").json()["looking"] is False
    assert not list(main.COVER_DIR.glob("jacket-*"))  # nothing kept: looked at again after a restart
