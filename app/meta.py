"""Shared plumbing of the metadata sources of books, audiobooks and magazines: openlibrary.py, googlebooks.py,
wikidata.py, gutendex.py and librivox.py.

- One HTTP client that names Lire in its User-Agent: Open Library allows about 3 requests a second to an
  identified application (1 to anonymous ones), and Wikidata asks every client to identify itself.
- A polite pace per host: requests to one host are spaced by PACE seconds, whoever makes them, so a loop and a
  page searching at the same time never burst.
- Answers cached in the `release_dates` table (the cache table of the calendar) under '<source>:' keys: an answer
  for the TTL its caller gives, "not found" too, a failure for FAILED_TTL only. A source that is down only means
  less metadata; nothing waits on it.

Callers cache what they keep (normalised, small), not the raw answer. Secrets (the Google Books key) are passed
as `secret_params`: sent, never part of a cache key, never logged."""
import asyncio
import json
import logging
import re
import time
from urllib.parse import urlencode, urlsplit

import httpx

log = logging.getLogger("lire")

USER_AGENT = "Lire (+https://github.com/Joopinhontas/lire)"
client = httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0), follow_redirects=True,
                           headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
PACE = {"openlibrary.org": 0.35, "www.wikidata.org": 0.2, "www.googleapis.com": 0.2, "gutendex.com": 1.0,
        "librivox.org": 1.0}  # seconds between two requests to one host
DEFAULT_PACE = 1.0
DAY = 86400
FAILED_TTL = 3600
_next: dict[str, float] = {}  # host -> earliest time of its next request
clock, sleep = time.monotonic, asyncio.sleep  # replaced by tests


class Unavailable(Exception):
    """The source is unreachable, refused the request or answered something unreadable."""


def db():
    import main
    return main.db()


async def turn(host: str):
    """Wait for this host's next free slot and take it. No lock: reading and booking the slot happen without an
    await in between, so concurrent callers queue up one PACE apart."""
    now = clock()
    at = max(now, _next.get(host, 0.0))
    _next[host] = at + PACE.get(host, DEFAULT_PACE)
    if at > now:
        await sleep(at - now)


async def get_json(url: str, params: dict | None = None, secret_params: dict | None = None, timeout: float | None = None):
    """The JSON answer of a GET, None for a 404. Raises Unavailable for anything else that is not a JSON answer."""
    await turn(urlsplit(url).hostname or "")
    kw = {"timeout": timeout} if timeout else {}
    try:
        r = await client.get(url, params={**(params or {}), **(secret_params or {})}, **kw)
    except httpx.HTTPError as exc:  # never the URL: it may carry a key
        raise Unavailable(exc.__class__.__name__) from exc
    if r.status_code == 404:
        return None
    if r.status_code >= 400:
        raise Unavailable(f"HTTP {r.status_code}")
    try:
        return r.json()
    except ValueError as exc:  # a proxy's HTML page instead of the answer
        raise Unavailable("not JSON") from exc


def cache_key(source: str, path: str, params: dict | None = None) -> str:
    return f"{source}:{path}?{urlencode(sorted((params or {}).items()))}"


def cached(key: str, ttl: float):
    """(value,) when a fresh answer is cached (value may be None: not found), None otherwise."""
    with db() as con:
        row = con.execute("SELECT data, fetched_at FROM release_dates WHERE key = ?", (key,)).fetchone()
    if not row:
        return None
    age = time.time() - row[1]
    if row[0] is None:  # a failure: tried again after FAILED_TTL
        return (None,) if age < FAILED_TTL else None
    return (json.loads(row[0])["v"],) if age < ttl else None


def store(key: str, value, failed: bool = False):
    with db() as con:
        con.execute("INSERT OR REPLACE INTO release_dates (key, data, fetched_at) VALUES (?,?,?)",
                    (key, None if failed else json.dumps({"v": value}), time.time()))


async def remember(key: str, ttl: float, produce):
    """The cached value of `key`, else `await produce()` stored for `ttl` seconds. A source that is unavailable
    gives None, remembered for FAILED_TTL."""
    hit = cached(key, ttl)
    if hit is not None:
        return hit[0]
    try:
        value = await produce()
    except Unavailable as exc:
        log.info("%s unavailable (%s)", key.split(":", 1)[0], exc)
        store(key, None, failed=True)
        return None
    store(key, value)
    return value


def text(value) -> str:
    """A plain string from Open Library's text fields, which are either a string or {"type", "value"}."""
    if isinstance(value, dict):
        value = value.get("value")
    return value.strip() if isinstance(value, str) else ""


def year(value) -> int | None:
    """The year of a loosely written date ('January 1938', '2014-11-25', 'Dec 06, 2012', 1937)."""
    found = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", str(value or ""))
    return int(found.group(1)) if found else None
