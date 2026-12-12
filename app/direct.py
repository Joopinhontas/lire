"""Direct downloads: a file fetched over HTTP straight into a library folder, with no indexer and no download client
(the free public domain books of Gutendex, the tracks of LibriVox's free audiobooks; magazine feeds may use it too).

The address comes from a third party, so every rule is checked on every hop:
- http or https only, default ports or any port of a public host, no user:password in the address;
- the host must resolve to public addresses only: loopback, private, link-local, multicast and reserved ranges are
  refused, on the first address and after every redirect (redirects are followed by hand, at most MAX_REDIRECTS);
- the name is resolved once per hop and the connection goes to that checked address (PinnedTransport): a DNS answer
  that changes between the check and the connection (rebinding) cannot send it elsewhere. The URL keeps the name,
  so the Host header, the TLS server name and the certificate check are the host's own;
- the file name must end with an allowed extension, and the body must look like that format (an EPUB is a zip);
- the size is capped, from Content-Length when sent and while reading in any case;
- the body is written to '<name>.part' and renamed into place only when complete, and never over an existing file.
Nothing here deletes anything but its own '.part' file."""
import asyncio
import ipaddress
import socket
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

MAX_REDIRECTS = 5
MAX_BYTES = 60 * 2**20  # a novel is a few MB; an illustrated one rarely 50
TIMEOUT = 60.0
MAX_AUDIO_BYTES = 400 * 2**20  # one track of a free audiobook (LibriVox tracks are 64 kbps MP3, a few dozen MB)
# What the first bytes of a file must be: one prefix, or any of several (an MP3 starts with its ID3 tag or a frame).
MAGIC = {".epub": b"PK\x03\x04", ".cbz": b"PK\x03\x04", ".pdf": b"%PDF",
         ".mp3": (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2", b"\xff\xe3")}
USER_AGENT = "Lire (+https://github.com/Joopinhontas/lire)"


class Refused(Exception):
    """The address, a redirect or the file broke a rule: nothing was written."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def public_ip(text: str) -> bool:
    try:
        ip = ipaddress.ip_address(text.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local
                                 or ip.is_private or ip.is_unspecified)


async def resolve(host: str) -> list[str]:
    infos = await asyncio.to_thread(socket.getaddrinfo, host, None, proto=socket.IPPROTO_TCP)
    return sorted({info[4][0] for info in infos})


async def check_url(url: str, resolver=resolve) -> str:
    """The IP address to connect to, or Refused: scheme, credentials, and every address the host resolves to."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Refused("scheme")
    if parts.username or parts.password:
        raise Refused("credentials")
    host = parts.hostname
    try:
        addresses = [host] if _is_ip(host) else await resolver(host)
    except OSError as exc:
        raise Refused("dns") from exc
    if not addresses or not all(public_ip(a) for a in addresses):
        raise Refused("private_address")
    return addresses[0].split("%")[0]


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.split("%")[0])
        return True
    except ValueError:
        return False


class PinnedTransport(httpx.AsyncBaseTransport):
    """Sends each request to the address check_url verified for its host, never to a fresh DNS answer.

    The request keeps its URL name for the Host header; the TLS server name (SNI) and the certificate check use that
    name too (httpcore's 'sni_hostname'). A host with no checked address is refused: nothing connects unchecked."""

    def __init__(self, inner: httpx.AsyncBaseTransport | None = None):
        self.inner = inner or httpx.AsyncHTTPTransport()
        self.pins: dict[str, str] = {}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        address = self.pins.get(host)
        if address is None:
            raise Refused("private_address")
        request.url = request.url.copy_with(host=address)
        request.extensions = {**request.extensions, "sni_hostname": host}
        return await self.inner.handle_async_request(request)

    async def aclose(self):
        await self.inner.aclose()


async def download(url: str, dest: Path, *, exts=(".epub",), max_bytes=MAX_BYTES,
                   transport: httpx.AsyncBaseTransport | None = None, resolver=resolve) -> Path:
    """Fetch `url` into `dest` (its folder is made). Returns `dest`; raises Refused (rules) or httpx.HTTPError.
    `transport`: what carries the pinned requests (tests); the network by default."""
    dest = Path(dest)
    if dest.suffix.lower() not in exts:
        raise Refused("extension")
    if dest.exists():
        raise Refused("exists")
    pinned = PinnedTransport(transport)
    client = httpx.AsyncClient(transport=pinned, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT},
                               follow_redirects=False, trust_env=False)  # no proxy from the environment
    part = dest.with_name(dest.name + ".part")
    try:
        for _ in range(MAX_REDIRECTS + 1):
            pinned.pins[urlsplit(url).hostname] = await check_url(url, resolver)
            async with client.stream("GET", url, follow_redirects=False) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        raise Refused("redirect")
                    url = urljoin(url, location)
                    continue
                resp.raise_for_status()
                length = resp.headers.get("content-length")
                if length and length.isdigit() and int(length) > max_bytes:
                    raise Refused("too_big")
                dest.parent.mkdir(parents=True, exist_ok=True)
                size, head = 0, b""
                with part.open("wb") as out:
                    async for chunk in resp.aiter_bytes():
                        size += len(chunk)
                        if size > max_bytes:
                            raise Refused("too_big")
                        if len(head) < 8:
                            head += chunk[:8 - len(head)]
                        out.write(chunk)
                magic = MAGIC.get(dest.suffix.lower())
                if size == 0 or (magic and not head.startswith(magic)):
                    raise Refused("not_a_book")
                if dest.exists():
                    raise Refused("exists")
                part.rename(dest)
                return dest
        raise Refused("redirects")
    finally:
        if part.exists():
            part.unlink()
        await client.aclose()
