import io
import zipfile

from pack import image_dirs, pack_images, volume_of  # noqa: E402
from PIL import Image


def jpg(path, shade):
    buf = io.BytesIO()
    Image.new("RGB", (20, 30), (shade, 0, 0)).save(buf, "JPEG")
    path.write_bytes(buf.getvalue())


def test_volume_names():
    assert volume_of("Tome 64") == 64
    assert volume_of("T07") == 7
    assert volume_of("12") == 12
    assert volume_of("Chapitre 120") is None
    assert volume_of("Tomes 61 à 69") is None
    assert volume_of("Bonus") is None


def test_image_folders_become_cbz_once(tmp_path):
    series = tmp_path / "Kingdom"
    raw = series / "Kingdom"
    for tome in ("Tome 64", "Tome 70"):
        (raw / tome).mkdir(parents=True)
        for page in (10, 2, 1):
            jpg(raw / tome / f"p{page}.jpg", page * 10)
    (raw / "Tome 70" / "p3.jpg.!qB").write_bytes(b"partial")
    (series / "Kingdom T61-69").mkdir()
    zipfile.ZipFile(series / "Kingdom T61-69" / "Kingdom T64.cbz", "w").close()

    made = pack_images(raw, series, "Kingdom")
    assert made == ["Kingdom T70.cbz"]
    with zipfile.ZipFile(series / "Kingdom T70.cbz") as cbz:
        assert cbz.namelist() == ["0001.jpg", "0002.jpg", "0003.jpg"]
    assert pack_images(raw, series, "Kingdom") == []
    assert [d.name for d, _ in image_dirs(series / "Kingdom T61-69")] == []


def test_a_volume_shipped_as_folders_of_chapters(tmp_path):
    series = tmp_path / "Kingdom"
    raw = series / "Kingdom"
    shades = {}
    for tome, chapters in (("Tome 70", ("Scan  Chapitre 99", "Scan  Chapitre 100")), ("Tome 71", ("101", "102"))):
        for chapter in chapters:
            (raw / tome / chapter).mkdir(parents=True)
            for page in (1, 2, 10):
                shades[(tome, chapter, page)] = len(shades) * 15
                jpg(raw / tome / chapter / f"{page}.jpg", shades[(tome, chapter, page)])
    (raw / "Tome 71" / "102" / "18.bin").write_bytes(b"<!DOCTYPE html>")
    (raw / "Chapitre 103").mkdir()
    jpg(raw / "Chapitre 103" / "1.jpg", 1)
    assert pack_images(raw, series, "Kingdom") == ["Kingdom T70.cbz", "Kingdom T71.cbz"]
    for tome, chapters in (("70", ("Scan  Chapitre 99", "Scan  Chapitre 100")), ("71", ("101", "102"))):
        with zipfile.ZipFile(series / f"Kingdom T{tome}.cbz") as cbz:
            assert cbz.namelist() == [f"{n:04d}.jpg" for n in range(1, 7)]
            seen = [Image.open(io.BytesIO(cbz.read(n))).getpixel((5, 5))[0] for n in cbz.namelist()]
        wanted = [shades[(f"Tome {tome}", c, page)] for c in chapters for page in (1, 2, 10)]
        assert all(abs(a - b) < 6 for a, b in zip(seen, wanted))
    assert pack_images(raw, series, "Kingdom") == []


def test_pages_are_packed_under_a_temporary_name_of_lire(tmp_path, monkeypatch):
    """A Lire killed meanwhile leaves a file it knows for its own at the next start."""
    import pack
    (tmp_path / "Tome 1").mkdir()
    jpg(tmp_path / "Tome 1" / "1.jpg", 9)
    seen, real = [], zipfile.ZipFile.write

    def write(self, *a, **k):
        seen.extend(p.name for p in tmp_path.iterdir() if p.is_file())
        return real(self, *a, **k)
    monkeypatch.setattr(zipfile.ZipFile, "write", write)
    assert pack_images(tmp_path / "Tome 1", tmp_path, "Kingdom") == ["Kingdom T01.cbz"]
    assert seen == [pack.unfinished(tmp_path / "Kingdom T01.cbz").name] and seen[0].startswith(".lire-")


def test_one_download_named_after_its_volume_holding_chapters(tmp_path):
    raw = tmp_path / "Kingdom T74"
    for chapter in ("Ch 12", "Ch 13"):
        (raw / chapter).mkdir(parents=True)
        jpg(raw / chapter / "1.jpg", 9)
    assert pack_images(raw, tmp_path, "Kingdom") == ["Kingdom T74.cbz"]
    with zipfile.ZipFile(tmp_path / "Kingdom T74.cbz") as cbz:
        assert len(cbz.namelist()) == 2
