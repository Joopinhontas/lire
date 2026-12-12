"""Plain-text magazine issues as EPUB, so Kavita and Komga can open them. Pure Python, nothing executed.

Phrack publishes each issue as a tar.gz of text files ('1.txt' ... '17.txt'), each article optionally opening with
a small front matter block ('---', 'title: ...', 'author: ...', '---'). `phrack()` turns one archive into one EPUB 3
book (with an EPUB 2 table of contents too): one chapter per text file in number order, kept as preformatted text
(the ASCII art and code must not reflow), the issue number in the Calibre series metadata that Kavita and Komga read
('Phrack' #73).

The archive is read in memory, never extracted to disk: only regular files ending in .txt are read, at most
MAX_FILES of them and MAX_TEXT bytes in all, so a hostile archive can neither escape a folder nor fill memory."""
import html
import io
import re
import tarfile
import time
import uuid
import zipfile

MAX_FILES = 400
MAX_TEXT = 64 * 1024 * 1024
FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)


class BadArchive(Exception):
    """Not a readable text archive (or one over the limits)."""


def decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def texts(data: bytes) -> list[tuple[str, str]]:
    """(file name, text) of the .txt files of a tar.gz, in number order ('2.txt' before '10.txt')."""
    out, total = [], 0
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
            for member in tar:
                if not member.isreg() or not member.name.lower().endswith(".txt"):
                    continue
                total += member.size
                if len(out) >= MAX_FILES or total > MAX_TEXT:
                    raise BadArchive("too large")
                handle = tar.extractfile(member)
                out.append((member.name.rsplit("/", 1)[-1], decode(handle.read() if handle else b"")))
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise BadArchive(exc.__class__.__name__) from exc
    if not out:
        raise BadArchive("no text")

    def order(item):
        digits = re.match(r"\d+", item[0])
        return (0, int(digits.group()), item[0]) if digits else (1, 0, item[0])
    return sorted(out, key=order)


def article(name: str, text: str) -> tuple[str, str, str]:
    """(title, author, body) of one text file: its front matter when it has one, else its first non-empty line."""
    title, author = "", ""
    front = FRONT.match(text)
    if front:
        for line in front.group(1).splitlines():
            key, _, value = line.partition(":")
            if key.strip().lower() == "title":
                title = value.strip().strip("'\"")
            elif key.strip().lower() == "author":
                author = value.strip().strip("'\"")
        text = text[front.end():]
    if not title:
        first = next((ln.strip(" |=-[]") for ln in text.splitlines() if ln.strip(" |=-[]")), "")
        title = first[:80] or name
    return title, author, text


def chapter(title: str, author: str, body: str, lang: str) -> str:
    by = f"<p class=\"by\">{html.escape(author)}</p>" if author else ""
    return (f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
            f'<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{lang}" lang="{lang}"><head><title>'
            f'{html.escape(title)}</title><link rel="stylesheet" type="text/css" href="style.css"/></head><body>'
            f'<h1>{html.escape(title)}</h1>{by}<pre>{html.escape(body)}</pre></body></html>')


STYLE = "body{margin:0 4%}h1{font-size:1.3em}.by{font-style:italic}pre{white-space:pre-wrap;font-size:.8em;" \
        "font-family:monospace;line-height:1.25}"


def build(title: str, series: str, index: int, articles: list[tuple[str, str, str]], lang: str = "en",
          publisher: str = "", day: str = "") -> bytes:
    """An EPUB 3 book from (title, author, text) articles; `series` and `index` go into the Calibre series fields and
    the EPUB 3 collection, which Kavita and Komga read as series and issue number."""
    book_id = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, f'lire:{series}:{index}')}"
    modified = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(0))
    files = [(f"c{i:03d}.xhtml", t, a, b) for i, (t, a, b) in enumerate(articles, 1)]
    manifest = "".join(f'<item id="c{i:03d}" href="{f}" media-type="application/xhtml+xml"/>'
                       for i, (f, *_rest) in enumerate(files, 1))
    spine = "".join(f'<itemref idref="c{i:03d}"/>' for i in range(1, len(files) + 1))
    esc = html.escape
    opf = (f'<?xml version="1.0" encoding="utf-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
           f'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/" '
           f'xmlns:opf="http://www.idpf.org/2007/opf"><dc:identifier id="id">{book_id}</dc:identifier>'
           f'<dc:title>{esc(title)}</dc:title><dc:language>{lang}</dc:language>'
           + (f"<dc:publisher>{esc(publisher)}</dc:publisher>" if publisher else "")
           + (f"<dc:date>{esc(day)}</dc:date>" if day else "")
           + f'<meta property="dcterms:modified">{modified}</meta>'
           f'<meta property="belongs-to-collection" id="series">{esc(series)}</meta>'
           f'<meta refines="#series" property="collection-type">series</meta>'
           f'<meta refines="#series" property="group-position">{index}</meta>'
           f'<meta name="calibre:series" content="{esc(series)}"/>'
           f'<meta name="calibre:series_index" content="{index}"/></metadata>'
           f'<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
           f'<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
           f'<item id="css" href="style.css" media-type="text/css"/>{manifest}</manifest>'
           f'<spine toc="ncx">{spine}</spine></package>')
    nav = (f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" '
           f'xmlns:epub="http://www.idpf.org/2007/ops" lang="{lang}"><head><title>{esc(title)}</title></head><body>'
           f'<nav epub:type="toc" id="toc"><h1>{esc(title)}</h1><ol>'
           + "".join(f'<li><a href="{f}">{esc(t)}</a></li>' for f, t, *_rest in files) + "</ol></nav></body></html>")
    ncx = (f'<?xml version="1.0" encoding="utf-8"?>\n<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
           f'<head><meta name="dtb:uid" content="{book_id}"/></head><docTitle><text>{esc(title)}</text></docTitle><navMap>'
           + "".join(f'<navPoint id="n{i}" playOrder="{i}"><navLabel><text>{esc(t)}</text></navLabel>'
                     f'<content src="{f}"/></navPoint>' for i, (f, t, *_rest) in enumerate(files, 1))
           + "</navMap></ncx>")
    container = ('<?xml version="1.0" encoding="utf-8"?>\n<container version="1.0" '
                 'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile '
                 'full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/content.opf", opf, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/nav.xhtml", nav, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/toc.ncx", ncx, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/style.css", STYLE, compress_type=zipfile.ZIP_DEFLATED)
        for f, t, a, b in files:
            z.writestr(f"OEBPS/{f}", chapter(t, a, b, lang), compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()


def phrack(data: bytes, issue: int, series: str = "Phrack") -> bytes:
    """One Phrack issue (its tar.gz) as an EPUB."""
    return build(f"{series} #{issue}", series, issue, [article(n, t) for n, t in texts(data)], "en", "Phrack")
