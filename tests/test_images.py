import io

from PIL import Image


def encoded(fmt, mode="RGB", size=(900, 1400)):
    out = io.BytesIO()
    Image.new(mode, size, 120 if mode in ("L", "P") else (200, 30, 30)).save(out, fmt)
    return out.getvalue()


def test_cover_thumbnails_are_small_webp(app_module):  # noqa: F811
    for fmt, mode in (("JPEG", "RGB"), ("PNG", "RGBA"), ("PNG", "P"), ("WEBP", "RGB"), ("GIF", "L")):
        thumbnail = app_module.make_thumbnail(encoded(fmt, mode))
        with Image.open(io.BytesIO(thumbnail)) as image:
            assert image.format == "WEBP" and image.mode == "RGB"
            assert image.width <= 400 and image.height <= 600 and max(image.size) >= 400


def test_a_large_jpeg_is_decoded_small(app_module, monkeypatch):
    decoded, convert = [], Image.Image.convert

    def spy(image, *args, **kwargs):
        decoded.append(image.size)
        return convert(image, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "convert", spy)
    thumbnail = app_module.make_thumbnail(encoded("JPEG", size=(2400, 3200)))
    assert decoded[0] == (600, 800)
    with Image.open(io.BytesIO(thumbnail)) as image:
        assert image.size == (400, 533)


def test_broken_cover_raises_oserror(app_module):  # noqa: F811
    try:
        app_module.make_thumbnail(b"not an image")
    except OSError:  # the cover endpoints answer 404 on OSError
        return
    raise AssertionError("a broken image must raise OSError")
