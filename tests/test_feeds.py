"""Free magazines from their publisher (feeds.py, textepub.py): feeds and index pages, safe downloads, archives.
No test touches the network: every request goes to an httpx mock, every host name to a fake resolver. The feeds
below are made up, shaped like the real ones checked by hand (an RSS feed, an Atom feed, an index page)."""
import asyncio
import io
import re
import tarfile
import zipfile

import httpx
import pytest

import feeds
import textepub

RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Zine Hebdo</title><link>https://zine.example/</link>
<item><title>Zine Hebdo #3</title><link>https://zine.example/download/ZineHebdo_003.pdf</link>
  <guid isPermaLink="false">a3</guid><pubDate>Mon, 27 Jul 2026 13:05:00 +0000</pubDate></item>
<item><title>Zine Hebdo #2</title><link>/download/ZineHebdo_002_beta1.pdf</link>
  <pubDate>Thu, 19 Feb 2026 10:00:00 +0000</pubDate></item>
<item><title>Zine Hebdo #1</title><enclosure url="https://zine.example/download/ZineHebdo_001.pdf" length="1234"
  type="application/pdf"/><pubDate>Sat, 04 Oct 2025 08:00:00 +0000</pubDate></item>
<item><title>Release party photos</title><link>https://zine.example/party.html</link></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Zine Hebdo</title>
<entry><title>Zine Hebdo #3</title><link href="https://zine.example/download/ZineHebdo_003.pdf" />
  <updated>2026-07-27T13:05:00Z</updated></entry>
<entry><title>Zine Hebdo #2</title><link href="https://zine.example/download/ZineHebdo_002.pdf" />
  <updated>2026-02-19T10:00:00Z</updated></entry>
</feed>"""

INDEX = b"""<html><head><title>Proof Journal mirror</title></head><body>
<a href="/journal/journal00.pdf">0x00</a> <a href="/journal/journal01.pdf">0x01</a>
<a href="journal22.pdf">0x22</a> <a href="/journal/journal01.pdf">again</a>
<a href="https://elsewhere.example/journal02.pdf">another host</a> <a href="/about.html">about</a>
<a href="/tgz/journal7.tar.gz">archive</a></body></html>"""

PUBLIC = {"zine.example": ["93.184.216.34"], "mirror.example": ["151.101.1.1"], "cdn.example": ["151.101.65.1"],
          "intranet.example": ["10.0.0.5"], "mixed.example": ["151.101.1.1", "127.0.0.1"],
          "elsewhere.example": ["151.101.2.2"]}


def run(coro):
    return asyncio.run(coro)


def as_written(request) -> str:
    """The address a pinned request was made for: it arrives at an IP, its host name in the Host header and SNI."""
    return str(request.url.copy_with(host=request.headers["host"].split(":")[0]))


@pytest.fixture()
def net(monkeypatch):
    """A fake web: {url: handler or (status, headers, body)}; records the requests made. Requests go through feeds'
    own PinnedTransport, so they reach the fake web at the address that was checked."""
    routes, seen = {}, []

    async def resolve(host):
        if host not in PUBLIC:
            raise OSError("unknown host")
        return PUBLIC[host]

    def handler(request):
        seen.append(request)
        route = routes.get(as_written(request))
        if route is None:
            return httpx.Response(404)
        if callable(route):
            return route(request)
        status, headers, body = route
        return httpx.Response(status, headers=headers, content=body)

    monkeypatch.setattr(feeds, "resolve", resolve)
    monkeypatch.setattr(feeds.pinned, "inner", httpx.MockTransport(handler))
    monkeypatch.setattr(feeds.pinned, "pins", {})
    return routes, seen


# ---------- Reading feeds and index pages ----------

def test_rss_items_are_the_issue_files_with_their_dates_and_sizes():
    title, items = feeds.parse_feed(RSS, "https://zine.example/rss.xml")
    assert title == "Zine Hebdo"
    assert [i["url"] for i in items] == ["https://zine.example/download/ZineHebdo_003.pdf",
                                         "https://zine.example/download/ZineHebdo_002_beta1.pdf",
                                         "https://zine.example/download/ZineHebdo_001.pdf"]
    assert [i["date"] for i in items] == ["2026-07-27", "2026-02-19", "2025-10-04"]
    assert items[2]["size"] == 1234 and items[0]["size"] == 0
    assert [feeds.item_key(i) for i in items] == [(3, False), (2, False), (1, False)]


def test_atom_feeds_read_the_same():
    title, items = feeds.parse_feed(ATOM, "https://zine.example/atom.xml")
    assert title == "Zine Hebdo" and [i["date"] for i in items] == ["2026-07-27", "2026-02-19"]
    assert [feeds.item_key(i)[0] for i in items] == [3, 2]


def test_a_page_that_is_not_a_feed_is_refused():
    with pytest.raises(feeds.Refused) as err:
        feeds.parse_feed(b"<html><body>hello</body></html>", "https://zine.example/")
    assert err.value.code == "not_a_feed"
    with pytest.raises(feeds.Refused):
        feeds.parse_feed(b"not xml at all <", "https://zine.example/")


def test_index_pages_keep_same_host_issue_files_once_each():
    title, items = feeds.parse_index(INDEX, "https://mirror.example/journal/")
    assert title == "Proof Journal mirror"
    assert [i["url"] for i in items] == ["https://mirror.example/journal/journal00.pdf",
                                         "https://mirror.example/journal/journal01.pdf",
                                         "https://mirror.example/journal/journal22.pdf",
                                         "https://mirror.example/tgz/journal7.tar.gz"]
    assert [feeds.item_key(i)[0] for i in items] == [0, 1, 22, 7]  # '0x22' issues are their digits


def test_item_keys_from_file_names_and_dated_titles():
    assert feeds.item_key({"title": "", "url": "https://x.example/phrack73.tar.gz"}) == (73, False)
    assert feeds.item_key({"title": "Revue Libre HS 4", "url": "https://x.example/a.pdf"}) == (4, True)
    dated = {"title": "Revue Libre, mars 2026", "url": "https://x.example/r.pdf", "date": "2026-03-20"}
    assert feeds.item_key(dated, "date") == (202603, False)
    assert feeds.item_key({"title": "Latest", "url": "https://x.example/r.pdf", "date": "2026-05-02"}, "date") == (
        202605, False)


def test_reading_a_feed_with_etag_and_last_modified(net):
    routes, seen = net

    def rss(request):
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, headers={"etag": '"v1"', "last-modified": "Mon, 27 Jul 2026 13:05:00 GMT",
                                            "content-type": "application/rss+xml"}, content=RSS)
    routes["https://zine.example/rss.xml"] = rss
    got = run(feeds.read({"url": "https://zine.example/rss.xml", "mode": "auto"}))
    assert got["mode"] == "rss" and len(got["items"]) == 3 and got["etag"] == '"v1"'
    again = run(feeds.read({"url": "https://zine.example/rss.xml", "mode": "rss"}, got["etag"], got["modified"]))
    assert again["status"] == 304 and again["items"] is None
    assert seen[-1].headers["if-modified-since"] == "Mon, 27 Jul 2026 13:05:00 GMT"


def test_auto_mode_tells_an_index_page_from_a_feed(net):
    routes, _ = net
    routes["https://mirror.example/journal/"] = (200, {"content-type": "text/html"}, INDEX)
    got = run(feeds.read({"url": "https://mirror.example/journal/", "mode": "auto"}))
    assert got["mode"] == "index" and len(got["items"]) == 4


# ---------- Where Lire may go ----------

def test_only_http_and_https_to_public_addresses(net):
    for url, code in (("file:///etc/passwd", "bad_scheme"), ("ftp://zine.example/a.pdf", "bad_scheme"),
                      ("http://127.0.0.1/rss.xml", "private_address"), ("http://[::1]/rss.xml", "private_address"),
                      ("http://169.254.169.254/latest", "private_address"), ("http://10.1.2.3/x", "private_address"),
                      ("https://intranet.example/rss.xml", "private_address"),
                      ("https://mixed.example/rss.xml", "private_address"),
                      ("https://nowhere.example/rss.xml", "unreachable")):
        with pytest.raises(feeds.Refused) as err:
            run(feeds.fetch_page(url))
        assert err.value.code == code, url
    assert not net[1]  # nothing was even asked


def test_a_redirect_to_a_private_address_is_refused(net):
    routes, seen = net
    routes["https://zine.example/rss.xml"] = (302, {"location": "http://192.168.1.10/rss.xml"}, b"")
    with pytest.raises(feeds.Refused) as err:
        run(feeds.fetch_page("https://zine.example/rss.xml"))
    assert err.value.code == "private_address" and len(seen) == 1
    routes["https://zine.example/moved.xml"] = (301, {"location": "https://cdn.example/rss.xml"}, b"")
    routes["https://cdn.example/rss.xml"] = (200, {}, RSS)
    assert run(feeds.fetch_page("https://zine.example/moved.xml"))["status"] == 200  # public hops are followed
    loop = {"location": "https://zine.example/loop.xml"}
    routes["https://zine.example/loop.xml"] = (302, loop, b"")
    with pytest.raises(feeds.Refused) as err:
        run(feeds.fetch_page("https://zine.example/loop.xml"))
    assert err.value.code == "too_many_redirects"


def test_credentials_in_a_feed_address_are_refused(net):
    with pytest.raises(feeds.Refused) as err:
        run(feeds.fetch_page("https://user:pw@zine.example/rss.xml"))
    assert err.value.code == "credentials" and not net[1]


def test_feeds_connect_to_the_address_they_checked(net, monkeypatch, tmp_path):
    """DNS rebinding: the name resolves to a public address for the check, then to a private one. The page and the
    download both go to the checked address, resolved once per hop; Host and the TLS server name keep the name."""
    routes, seen = net
    routes["https://zine.example/rss.xml"] = (200, {}, RSS)
    routes["https://zine.example/download/ZineHebdo_003.pdf"] = (200, {}, b"%PDF-1.7")
    asked = []

    async def rebinding(host):
        asked.append(host)
        return ["93.184.216.34"] if len(asked) % 2 else ["127.0.0.1"]
    monkeypatch.setattr(feeds, "resolve", rebinding)
    assert run(feeds.fetch_page("https://zine.example/rss.xml"))["status"] == 200
    assert asked == ["zine.example"]
    asked.clear()
    got = run(feeds.download("https://zine.example/download/ZineHebdo_003.pdf", tmp_path))
    assert got.read_bytes() == b"%PDF-1.7" and asked == ["zine.example"]
    assert [(r.url.host, r.headers["host"], r.extensions.get("sni_hostname")) for r in seen] == [
        ("93.184.216.34", "zine.example", "zine.example")] * 2
    asked.clear()  # the next check gets the private answer: refused before any connection
    monkeypatch.setattr(feeds, "resolve", lambda host: asyncio.sleep(0, ["127.0.0.1"]))
    with pytest.raises(feeds.Refused) as err:
        run(feeds.fetch_page("https://zine.example/rss.xml"))
    assert err.value.code == "private_address" and len(seen) == 2


def test_a_host_nobody_checked_never_gets_a_connection(net):
    with pytest.raises(feeds.direct.Refused) as err:  # the shared client used without feeds.send: no pin, no request
        run(feeds.client.get("https://zine.example/rss.xml"))
    assert err.value.code == "private_address" and not net[1]


def test_addresses_are_logged_without_their_query():
    assert feeds.safe("https://user:pw@zine.example/rss.xml?token=abc") == "https://zine.example/rss.xml"


# ---------- Downloads ----------

def test_download_goes_through_a_part_file_then_its_name(net, tmp_path):
    routes, _ = net
    routes["https://zine.example/download/ZineHebdo_003.pdf"] = (200, {"content-length": "8"}, b"%PDF-1.7")
    got = run(feeds.download("https://zine.example/download/ZineHebdo_003.pdf", tmp_path))
    assert got == tmp_path / "ZineHebdo_003.pdf" and got.read_bytes() == b"%PDF-1.7"
    assert [p.name for p in tmp_path.iterdir()] == ["ZineHebdo_003.pdf"]
    again = run(feeds.download("https://zine.example/download/ZineHebdo_003.pdf", tmp_path))
    assert again.name == "ZineHebdo_003+2.pdf"  # nothing is ever overwritten


def test_size_cap_and_extension_allowlist(net, tmp_path):
    routes, _ = net
    routes["https://zine.example/big.pdf"] = (200, {"content-length": str(10**9)}, b"x")
    with pytest.raises(feeds.Refused) as err:
        run(feeds.download("https://zine.example/big.pdf", tmp_path))
    assert err.value.code == "too_big"

    def endless(request):
        return httpx.Response(200, content=b"x" * 5000)  # no announced length
    routes["https://zine.example/sneaky.pdf"] = endless
    with pytest.raises(feeds.Refused):
        run(feeds.download("https://zine.example/sneaky.pdf", tmp_path, cap=1000))
    assert not list(tmp_path.iterdir())  # the half-written part is gone
    for url in ("https://zine.example/setup.exe", "https://zine.example/issue.html", "https://zine.example/run.sh"):
        with pytest.raises(feeds.Refused) as err:
            run(feeds.download(url, tmp_path))
        assert err.value.code == "bad_extension"


def zip_bytes(members):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return out.getvalue()


def tar_bytes(members, links=()):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for name, target in links:
            info = tarfile.TarInfo(name)
            info.type, info.linkname = tarfile.SYMTYPE, target
            tar.addfile(info)
    return out.getvalue()


def test_archives_keep_only_readable_files_and_never_escape(tmp_path):
    good = tmp_path / "good.zip"
    good.write_bytes(zip_bytes({"issue/Zine 4.pdf": b"%PDF", "issue/readme.txt": b"hi", "issue/run.sh": b"rm -rf"}))
    files = feeds.unpack(good, tmp_path / "out")
    assert [f.name for f in files] == ["Zine 4.pdf"] and files[0].parent == tmp_path / "out"
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["Zine 4.pdf"]  # nothing else extracted
    for name, data in (("evil.zip", zip_bytes({"../../evil.pdf": b"%PDF"})),
                       ("abs.zip", zip_bytes({"/etc/evil.pdf": b"%PDF"})),
                       ("evil.tar.gz", tar_bytes({"../evil.pdf": b"%PDF"})),
                       ("link.tar.gz", tar_bytes({"a.pdf": b"%PDF"}, links=[("b.pdf", "/etc/passwd")]))):
        bad = tmp_path / name
        bad.write_bytes(data)
        with pytest.raises(feeds.Refused) as err:
            feeds.unpack(bad, tmp_path / f"x-{name}")
        assert err.value.code == "path_escape", name
    assert not (tmp_path.parent / "evil.pdf").exists() and not (tmp_path / "evil.pdf").exists()
    tar = tmp_path / "ok.tar.gz"
    tar.write_bytes(tar_bytes({"dir/Zine 5.pdf": b"%PDF", "dir/notes.md": b"#"}))
    assert [f.name for f in feeds.unpack(tar, tmp_path / "t")] == ["Zine 5.pdf"]


# ---------- Text archives to EPUB (Phrack) ----------

ARTICLE = """---
title: 'Loading the Tiny Kernel'
author: someone
---
    |=--------------------------------------------=|
    int main(void) { return 0; }
"""


def test_a_text_archive_becomes_an_epub_with_its_series_and_issue(net, tmp_path):
    routes, _ = net
    archive = tar_bytes({"./1.txt": b"Introduction\n\nWelcome to issue 7.\n", "./10.txt": ARTICLE.encode(),
                         "./2.txt": "Caf\xe9 & <tags>\n".encode("latin-1"), "./image.bin": b"\x00\x01"})
    routes["https://mirror.example/tgz/journal7.tar.gz"] = (200, {}, archive)
    files = run(feeds.fetch_issue("https://mirror.example/tgz/journal7.tar.gz", tmp_path / ".lire-feed", "phrack", 7,
                                  "Zine Texte"))
    assert len(files) == 1 and files[0].suffix == ".epub"
    book = zipfile.ZipFile(files[0])
    names = book.namelist()
    assert names[0] == "mimetype" and book.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
    assert book.read("mimetype") == b"application/epub+zip"
    opf = book.read("OEBPS/content.opf").decode()
    assert '<meta name="calibre:series" content="Zine Texte"/>' in opf
    assert '<meta name="calibre:series_index" content="7"/>' in opf and "group-position\">7<" in opf
    chapters = [n for n in names if re.fullmatch(r"OEBPS/c\d{3}\.xhtml", n)]
    assert len(chapters) == 3
    first, second, third = (book.read(n).decode() for n in chapters)
    assert "Introduction" in first and "Caf\xe9 &amp; &lt;tags&gt;" in second  # number order, escaped, latin-1 read
    assert "<h1>Loading the Tiny Kernel</h1>" in third and "someone" in third and "int main" in third
    import xml.etree.ElementTree as ET
    for n in names:
        if n.endswith((".opf", ".xhtml", ".ncx", ".xml")):
            ET.fromstring(book.read(n))  # well-formed
    assert not list((tmp_path / ".lire-feed").glob("*.tar.gz"))  # the archive itself is gone


def test_hostile_text_archives_are_refused():
    with pytest.raises(textepub.BadArchive):
        textepub.phrack(b"not a tar", 1)
    with pytest.raises(textepub.BadArchive):
        textepub.phrack(tar_bytes({"a.bin": b"x"}), 1)  # no text
    many = tar_bytes({f"{i}.txt": b"x" for i in range(textepub.MAX_FILES + 1)})
    with pytest.raises(textepub.BadArchive):
        textepub.phrack(many, 1)
