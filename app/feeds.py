"""Free magazines straight from their publisher: an RSS or Atom feed, or one index page listing the issues.

A magazine whose card names a feed ({"url", "mode": "rss" | "index", "convert"}) is fetched from there and never
from the indexers. `poll()` reads the feed (at most every POLL_EVERY seconds, with ETag and If-Modified-Since), maps
each item to an issue through parse_mag (its title, else its file name), records it in `feed_items` (the URL is the
key: nothing is fetched twice) and downloads the monitored issues the shelf lacks, a few per pass.

Feed addresses come from an admin, but what they point to is not trusted:
- http and https only, no user:password in the address; every hop of a redirect is checked, and an address that
  resolves to a private, loopback, link-local or reserved network is refused (the first one included). The checks
  are direct.py's: the name is resolved once per hop and the connection goes to that checked address
  (direct.PinnedTransport), so a DNS answer that changes in between (rebinding) cannot send it elsewhere; the Host
  header, the TLS server name and the certificate check keep the host's own name;
- a download goes to '<name>.part' and is renamed into place only once complete; it stops at MAX_BYTES (announced
  or counted), and only ALLOWED extensions are taken;
- archives are read with a path-escape guard (members leaving the folder, links and devices are refused) and only
  their PDF, CBZ and EPUB files are kept; Phrack's text archives become EPUB in memory (textepub.py);
- nothing downloaded is ever executed, and addresses are logged without their query string."""
import asyncio
import email.utils
import logging
import re
import shutil
import tarfile
import time
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import urljoin, urlsplit

import httpx

import direct
import parse_mag
import textepub

log = logging.getLogger("lire")

USER_AGENT = "Lire (+https://github.com/Joopinhontas/lire)"
MAX_BYTES = 500 * 1024 * 1024  # one download
MAX_PAGE = 5 * 1024 * 1024  # one feed or index page
MAX_REDIRECTS = 5
POLL_EVERY = 12 * 3600
PER_PASS = 3  # downloads per pass and magazine: a whole back catalogue arrives over a few passes
ALLOWED = (".pdf", ".cbz", ".epub", ".zip", ".tar.gz", ".tgz")
KEPT = (".pdf", ".cbz", ".epub")  # what an archive may hold that Lire keeps
pinned = direct.PinnedTransport()  # every request goes to the address check() verified for its host
client = httpx.AsyncClient(transport=pinned, timeout=httpx.Timeout(60.0, connect=15.0), follow_redirects=False,
                           headers={"User-Agent": USER_AGENT}, trust_env=False)  # no proxy from the environment


class Refused(Exception):
    """A feed address or download Lire will not follow. `code` is shown to the admin, translated."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def safe(url: str) -> str:
    """An address as it may be logged: no query string, no user info."""
    parts = urlsplit(url or "")
    return f"{parts.scheme}://{parts.hostname or ''}{parts.path}"


def extension(url: str) -> str | None:
    """The allowed extension an address ends with ('.tar.gz' counts as one), None otherwise."""
    path = urlsplit(url).path.lower()
    return next((ext for ext in sorted(ALLOWED, key=len, reverse=True) if path.endswith(ext)), None)


# ---------- Addresses that may be fetched ----------

resolve = direct.resolve  # the addresses a host name resolves to (replaced by tests)
CODES = {"scheme": "bad_scheme", "dns": "unreachable"}  # direct.py's refusal codes, as feeds name them


async def check(url: str) -> str:
    """The checked address to connect to for `url`; Refused unless it is http(s), without credentials, to a host
    that resolves to public addresses only (direct.check_url)."""
    try:
        return await direct.check_url(url, resolve)
    except direct.Refused as exc:
        raise Refused(CODES.get(exc.code, exc.code)) from exc


async def send(url: str, method: str = "GET", headers: dict | None = None) -> httpx.Response:
    """One hop, redirects not followed: `url` is checked, then sent to the address that was checked, never to a
    fresh DNS answer. A streamed response; the caller closes it."""
    pinned.pins[urlsplit(url).hostname] = await check(url)
    try:
        return await client.send(client.build_request(method, url, headers=headers or {}), stream=True)
    except httpx.HTTPError as exc:
        raise Refused("unreachable") from exc
    except direct.Refused as exc:  # no checked address for this host: nothing was sent
        raise Refused(exc.code) from exc


async def open_url(url: str, method: str = "GET", headers: dict | None = None) -> httpx.Response:
    """A streamed response, redirects followed by hand so every hop is checked. The caller closes it."""
    for _ in range(MAX_REDIRECTS + 1):
        response = await send(url, method, headers)
        if response.has_redirect_location:  # not is_redirect: a 304 is a 3xx too
            await response.aclose()
            url = urljoin(url, response.headers.get("location", ""))
            continue
        return response
    raise Refused("too_many_redirects")


async def fetch_picture(url: str, hosts, limit: int = 5 * 1024 * 1024) -> bytes:
    """A picture of at most `limit` bytes, every hop on one of `hosts` and checked like a feed."""
    for _ in range(4):
        if urlsplit(url).hostname not in hosts:
            raise Refused("bad_host")
        r = await send(url)
        try:
            if r.has_redirect_location:
                url = urljoin(url, r.headers.get("location", ""))
                continue
            r.raise_for_status()
            body = bytearray()
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) > limit:
                    raise Refused("too_big")
            return bytes(body)
        finally:
            await r.aclose()
    raise Refused("too_many_redirects")


async def fetch_page(url: str, etag: str = "", modified: str = "") -> dict:
    """{status, content, etag, modified, url, type} of a feed or index page; status 304 when unchanged."""
    headers = {}
    if etag:
        headers["If-None-Match"] = etag
    if modified:
        headers["If-Modified-Since"] = modified
    response = await open_url(url, headers=headers)
    try:
        if response.status_code == 304:
            return {"status": 304, "content": b"", "etag": etag, "modified": modified, "url": str(response.url)}
        if response.status_code >= 400:
            raise Refused("http_error")
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > MAX_PAGE:
                raise Refused("too_big")
        return {"status": response.status_code, "content": bytes(body), "url": str(response.url),
                "etag": response.headers.get("etag", ""), "modified": response.headers.get("last-modified", ""),
                "type": response.headers.get("content-type", "")}
    finally:
        await response.aclose()


# ---------- Reading feeds and index pages ----------

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child(node, name):
    return next((c for c in node if _local(c.tag) == name), None)


def _day(text: str) -> str | None:
    text = (text or "").strip()
    if not text:
        return None
    if re.match(r"^\d{4}-\d\d-\d\d", text):
        return text[:10]
    try:
        return email.utils.parsedate_to_datetime(text).date().isoformat()
    except (TypeError, ValueError, IndexError):
        return None


def parse_feed(content: bytes, base: str) -> tuple[str, list[dict]]:
    """(channel title, items) of an RSS 2.0 or Atom feed: [{url, title, date, size}] for each item whose enclosure or
    link ends with an allowed extension."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise Refused("not_a_feed") from exc
    kind = _local(root.tag)
    if kind == "rss":
        channel = _child(root, "channel")
        if channel is None:
            raise Refused("not_a_feed")
        nodes, head = [c for c in channel if _local(c.tag) == "item"], channel
    elif kind == "feed":
        nodes, head = [c for c in root if _local(c.tag) == "entry"], root
    else:
        raise Refused("not_a_feed")
    title_node = _child(head, "title")
    items = []
    for node in nodes:
        links = []
        size = 0
        for c in node:
            name = _local(c.tag)
            if name == "enclosure" and c.get("url"):
                links.insert(0, c.get("url"))
                size = int(c.get("length") or 0) if str(c.get("length") or "").isdigit() else 0
            elif name == "link":
                links.append(c.get("href") or (c.text or "").strip())
        url = next((urljoin(base, u) for u in links if u and extension(urljoin(base, u))), None)
        if not url:
            continue
        title = (_child(node, "title").text or "").strip() if _child(node, "title") is not None else ""
        when = next((_day(c.text) for c in node if _local(c.tag) in ("pubdate", "published", "updated", "date")
                     and _day(c.text)), None)
        items.append({"url": url, "title": title, "date": when, "size": size})
    return (title_node.text or "").strip() if title_node is not None else "", items


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.title, self._in_title = [], "", False

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)
        self._in_title = tag == "title"

    def handle_endtag(self, tag):
        self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def parse_index(content: bytes, base: str) -> tuple[str, list[dict]]:
    """(page title, items) of an index page: its links on the same host ending with an allowed extension, once
    each, in page order."""
    reader = _Links()
    reader.feed(content.decode("utf-8", "replace"))
    host = urlsplit(base).hostname
    seen, items = set(), []
    for href in reader.links:
        url = urljoin(base, href.strip())
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or parts.hostname != host or not extension(url) or url in seen:
            continue
        seen.add(url)
        items.append({"url": url, "title": PurePosixPath(parts.path).name, "date": None, "size": 0})
    return reader.title.strip(), items


def item_key(item: dict, numbering: str = parse_mag.NUMBER) -> tuple[int | None, bool]:
    """(issue key, hors-série) of a feed item: from its title, else from its file name ('PagedOut_009.pdf',
    'phrack73.tar.gz': the first number of the name). Dated titles use the item's cover month or its date."""
    issue = parse_mag.issue_of(item.get("title") or "")
    if numbering == parse_mag.DAY:
        said = issue.days[:1] or [int(d.replace("-", "")) for d in re.findall(r"^\d{4}-\d\d-\d\d", item.get("date") or "")]
        return (said[0] if said else None), issue.hs
    if numbering == parse_mag.DATE:
        month = issue.months[0] if issue.months else parse_mag.month_of(item.get("date"))
        return month, issue.hs
    if len(issue.numbers) == 1 or issue.double:
        return min(issue.numbers), issue.hs
    stem = PurePosixPath(urlsplit(item["url"]).path).name
    found = re.search(r"(?<!\d)0*(\d{1,4})(?!\d)", re.sub(r"0x(?=\d)", "", stem, flags=re.I))
    return (int(found.group(1)) if found else None), issue.hs


async def read(feed: dict, etag: str = "", modified: str = "") -> dict:
    """{status, title, items, etag, modified, mode} of a feed; mode 'auto' (the add-by-address form) tells an RSS
    or Atom feed from an index page by its content."""
    page = await fetch_page(feed["url"], etag, modified)
    if page["status"] == 304:
        return {**page, "title": "", "items": None, "mode": feed.get("mode")}
    mode = feed.get("mode") or "auto"
    if mode == "auto":
        head = page["content"][:600].lstrip().lower()
        mode = "rss" if head.startswith((b"<?xml", b"<rss", b"<feed")) or "xml" in page.get("type", "") else "index"
    title, items = (parse_feed if mode == "rss" else parse_index)(page["content"], page["url"])
    return {**page, "title": title, "items": items, "mode": mode}


async def sizes(items: list[dict], limit: int = 40):
    """Fill the size of the items a feed did not announce, by HEAD requests (four at a time)."""
    gate = asyncio.Semaphore(4)

    async def one(item):
        async with gate:
            try:
                response = await open_url(item["url"], method="HEAD")
            except Refused:
                return
            await response.aclose()
            length = response.headers.get("content-length", "")
            item["size"] = int(length) if length.isdigit() else 0
    await asyncio.gather(*(one(i) for i in items[:limit] if not i.get("size")))


# ---------- Downloads ----------

def _free(path: Path) -> Path:
    """`path`, or '<stem>+2<ext>'... when it is taken: nothing is ever overwritten."""
    if not path.exists():
        return path
    stem, ext = (path.name[:-7], ".tar.gz") if path.name.endswith(".tar.gz") else (path.stem, path.suffix)
    for n in range(2, 1000):
        other = path.with_name(f"{stem}+{n}{ext}")
        if not other.exists():
            return other
    raise Refused("name_taken")


async def download(url: str, folder: Path, cap: int = MAX_BYTES) -> Path:
    """Stream one file into `folder` ('<file>.part', renamed once complete); returns the file. Refused when the
    extension is not allowed or the file passes `cap` bytes."""
    ext = extension(url)
    if not ext:
        raise Refused("bad_extension")
    response = await open_url(url)
    try:
        if response.status_code >= 400:
            raise Refused("http_error")
        final_ext = extension(str(response.url)) or ext
        announced = response.headers.get("content-length", "")
        if announced.isdigit() and int(announced) > cap:
            raise Refused("too_big")
        folder.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^\w.+-]+", "_", PurePosixPath(urlsplit(url).path).name)[:120] or f"download{final_ext}"
        part = folder / f".{name}.part"
        size = 0
        try:
            with open(part, "wb") as out:
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > cap:
                        raise Refused("too_big")
                    out.write(chunk)
            target = _free(folder / name)
            part.rename(target)  # atomic: a half-written file never carries the final name
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        return target
    finally:
        await response.aclose()


def inside(root: Path, name: str) -> Path:
    """`root / name` when it stays inside `root`, else Refused('path_escape')."""
    target = (root / name).resolve()
    base = root.resolve()
    if target != base and base not in target.parents:
        raise Refused("path_escape")
    return target


def unpack(archive: Path, dest: Path, cap: int = MAX_BYTES) -> list[Path]:
    """The PDF, CBZ and EPUB files of a zip or tar archive, written into `dest` (a fresh folder). A member that
    would land outside it, a link or a device refuses the whole archive; nothing else is extracted."""
    dest.mkdir(parents=True, exist_ok=True)
    out, total = [], 0
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            members = [i for i in z.infolist() if not i.is_dir()]
            for info in members:
                inside(dest, info.filename)
                if (info.external_attr >> 16) & 0o170000 == 0o120000:  # a symbolic link
                    raise Refused("path_escape")
            for info in members:
                if not info.filename.lower().endswith(KEPT):
                    continue
                total += info.file_size
                if total > cap:
                    raise Refused("too_big")
                target = _free(inside(dest, PurePosixPath(info.filename).name))
                with z.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                out.append(target)
        return out
    try:
        with tarfile.open(archive, "r:*") as tar:
            members = tar.getmembers()
            for m in members:
                inside(dest, m.name)
                if m.issym() or m.islnk() or m.isdev() or m.isfifo():
                    raise Refused("path_escape")
            for m in members:
                if not m.isreg() or not m.name.lower().endswith(KEPT):
                    continue
                total += m.size
                if total > cap:
                    raise Refused("too_big")
                target = _free(inside(dest, PurePosixPath(m.name).name))
                with tar.extractfile(m) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                out.append(target)
    except tarfile.TarError as exc:
        raise Refused("bad_archive") from exc
    return out


def convert(archive: Path, how: str, key: int, series: str) -> Path:
    """A text archive turned into one EPUB next to it (Phrack); the archive itself is removed."""
    if how != "phrack":
        raise Refused("bad_archive")
    try:
        book = textepub.phrack(archive.read_bytes(), key, series)
    except textepub.BadArchive as exc:
        raise Refused("bad_archive") from exc
    target = _free(archive.with_name(f".{archive.name}.epub"))
    target.write_bytes(book)
    archive.unlink()
    return target


async def fetch_issue(url: str, work: Path, convert_how: str | None, key: int, series: str) -> list[Path]:
    """Download one feed item into `work` (a hidden '.lire-feed' folder of the shelf, which neither tidy nor the
    readers look into) and return the readable files it gave: the file itself, an archive's PDF/CBZ/EPUB files, or
    the converted EPUB. The caller moves them into the magazine folder."""
    got = await download(url, work)
    try:
        if got.name.endswith((".tar.gz", ".tgz")) and convert_how:
            return [await asyncio.to_thread(convert, got, convert_how, key, series)]
        if got.name.endswith((".zip", ".tar.gz", ".tgz")):
            files = await asyncio.to_thread(unpack, got, work / f"x{int(time.time() * 1000)}")
            got.unlink(missing_ok=True)
            return files
        return [got]
    except BaseException:
        got.unlink(missing_ok=True)
        raise
