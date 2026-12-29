import asyncio
import json
import logging
import math
import os
import re
import time
import unicodedata
from collections import Counter
from contextvars import ContextVar

import httpx
from pathlib import Path, PurePosixPath
from urllib.parse import urlencode

from dlclients import USENET, ClientDown, Config, Downloads, ItemStore, NoClient, QBittorrent, Unsupported  # noqa: F401
import upstream
from parse import MARKER, alias_tokens, fold, parse_volumes, tokens

log = logging.getLogger("lire")
PROWLARR_URL = os.environ["PROWLARR_URL"].rstrip("/")
PROWLARR_KEY = os.environ["PROWLARR_API_KEY"]
QBIT_URL = os.environ.get("QBIT_URL", "").rstrip("/")  # the first download client, when there is one
QBIT_USER = os.environ.get("QBIT_USER", "")
QBIT_PASS = os.environ.get("QBIT_PASSWORD", "")
KAVITA_URL = os.environ.get("KAVITA_URL", "").rstrip("/")  # optional since 2.5.0: Komga can be the only reader
KAVITA_KEY = os.environ.get("KAVITA_API_KEY", "")
MANGA_SAVE_ROOT = os.environ.get("MANGA_SAVE_ROOT", "/data/manga")
COMICS_SAVE_ROOT = os.environ.get("COMICS_SAVE_ROOT", "/data/comics")
KAVITA_COMICS_ROOT = os.environ.get("KAVITA_COMICS_ROOT", "/comics")
KAVITA_MANGA_ROOT = os.environ.get("KAVITA_MANGA_ROOT", "/manga")
KAVITA_LIBRARY = os.environ.get("KAVITA_LIBRARY", "Mangas")
KAVITA_COMICS_LIBRARY = os.environ.get("KAVITA_COMICS_LIBRARY", "Comics & BD")
# kinds.BOOK / kinds.COMIC, else the kind itself -> (Kavita LibraryType, FileTypeGroup list, metadata provider, read the
# metadata of the files): Manga = 0, Comic = 1, Book = 2; Archive = 1, Epub = 2, Pdf = 3 (Images = 4 is left out: Lire
# packs loose images). The title inside a magazine's PDF is whatever its layout program wrote: read, it makes one series
# per issue ("TW_0141_layout.indd"), so magazines go by their file names.
KAVITA_LIBRARY_TYPES = {"book": (2, [2, 3], 2, True), "comic": (1, [1, 2, 3], 4, False),
                        "manga": (0, [1, 2, 3], 3, True), "comics": (1, [1, 2, 3], 4, True)}
PROWLARR_CATEGORIES = os.environ.get("PROWLARR_CATEGORIES", "7000")

OLLAMA_URL = os.environ.get("OLLAMA_URL", "").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "mistral:7b")
UA = {"User-Agent": "lire/1.0 (+https://github.com/Joopinhontas/lire)"}
http = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0), headers=UA, follow_redirects=False,
                         event_hooks=upstream.HOOKS)

ANILIST_FIELDS = """
id format status volumes popularity chapters countryOfOrigin
title { romaji english native }
synonyms
coverImage { extraLarge large color }
startDate { year }
description(asHtml: false)
staff(perPage: 2, sort: [RELEVANCE]) { nodes { name { full } } }
"""


def latin(s):
    return bool(s) and all(ord(c) < 0x250 or c in "’‘" for c in s)


def anilist_card(m):
    title = m["title"]
    authors = [n["name"]["full"] for n in (m.get("staff") or {}).get("nodes", []) if n]
    desc = re.sub(r"<[^>]+>|\s*\(Source:[^)]*\)", "", m.get("description") or "").strip()
    cover = m.get("coverImage") or {}
    return {
        "id": m["id"],
        "title": title.get("english") or title.get("romaji"),
        "romaji": title.get("romaji"),
        "english": title.get("english"),
        "synonyms": [s for s in m.get("synonyms") or [] if latin(s)],
        "format": m.get("format"),
        "status": m.get("status"),
        "volumes": m.get("volumes"),
        "chapters": m.get("chapters"),
        "year": (m.get("startDate") or {}).get("year"),
        "cover": cover.get("extraLarge") or cover.get("large"),
        "color": cover.get("color"),
        "authors": authors,
        "description": desc[:900],
        "country": m.get("countryOfOrigin"),
        "popularity": m.get("popularity") or 0,
    }


class AniListCodeRefused(httpx.HTTPError):
    """AniList does not take a reader's code any more (it lasts a year, and can be revoked), or never did."""


async def _ask_anilist(query, variables, headers=None):
    for attempt in range(3):
        r = await http.post("https://graphql.anilist.co", json={"query": query, "variables": variables}, headers=headers)
        if r.status_code < 500 or attempt == 2:
            return r
        await asyncio.sleep(0.5 * (attempt + 1))  # AniList answers the odd 500 under load


async def anilist(query, variables):
    return _anilist_data(await _ask_anilist(query, variables))


async def anilist_as(code, query, variables):
    """The same in the name of the reader who gave this code (anilist_progress.py)."""
    r = await _ask_anilist(query, variables, {"Authorization": f"Bearer {code}"})
    if r.status_code == 401 or r.status_code == 400 and "invalid token" in r.text.lower():
        raise AniListCodeRefused("code refused by AniList")
    return _anilist_data(r)


def _anilist_data(r):
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, dict) or not data.get("data"):
        raise upstream.BadAnswer("no data from AniList")
    return data["data"]


async def kitsu_titles(q):
    try:
        r = await http.get("https://kitsu.io/api/edge/manga", params={"filter[text]": q, "page[limit]": 3},
                           headers={"Accept": "application/vnd.api+json"})
        r.raise_for_status()
        return [d["attributes"]["canonicalTitle"] for d in r.json().get("data", [])
                if d["attributes"].get("canonicalTitle")]
    except httpx.HTTPError:
        return []


SEARCH_QUERY = ("query ($q: String) { Page(perPage: 12) { media(search: $q, type: MANGA, isAdult: false, "
                "sort: [SEARCH_MATCH, POPULARITY_DESC]) { " + ANILIST_FIELDS + " } } }")


_search_cache: dict[str, tuple[float, list]] = {}


async def anilist_cover(name):
    query = "query ($q: String) { Media(search: $q, type: MANGA, isAdult: false) { coverImage { extraLarge large } } }"
    try:
        media = (await anilist(query, {"q": name})).get("Media") or {}
    except httpx.HTTPError:
        return None
    cover = media.get("coverImage") or {}
    return cover.get("extraLarge") or cover.get("large")


async def search_series(q):
    key = " ".join(tokens(q))
    hit = _search_cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    result = await _search_series(q)
    if len(_search_cache) > 500:
        _search_cache.clear()
    _search_cache[key] = (time.time(), result)
    return result


async def _search_series(q):
    media = (await anilist(SEARCH_QUERY, {"q": q}))["Page"]["media"]
    if not media:
        for alt in await kitsu_titles(q):
            media = (await anilist(SEARCH_QUERY, {"q": alt}))["Page"]["media"]
            if media:
                break
    return [anilist_card(m) for m in media if m.get("format") in ("MANGA", "ONE_SHOT")]


DISCOVER_QUERY = ("query ($sort: [MediaSort]) { Page(perPage: 18) { media(type: MANGA, isAdult: false, countryOfOrigin: JP, "
                  "format_in: [MANGA, ONE_SHOT], genre_not_in: [\"Ecchi\", \"Hentai\"], sort: $sort) { " + ANILIST_FIELDS + " } } }")
_discover: dict[str, tuple[float, list]] = {}


async def discover(kind):
    """Trending or all-time popular Japanese manga, refreshed every six hours."""
    hit = _discover.get(kind)
    if hit and time.time() - hit[0] < 21600:
        return hit[1]
    sort = ["TRENDING_DESC", "POPULARITY_DESC"] if kind == "trending" else ["POPULARITY_DESC"]
    cards = [anilist_card(m) for m in (await anilist(DISCOVER_QUERY, {"sort": sort}))["Page"]["media"]]
    _discover[kind] = (time.time(), cards)
    return cards


COMICS_PICKS = json.loads((Path(__file__).parent / "data" / "comics_picks.json").read_text())
_news: dict[str, tuple[float, list]] = {}
NEWS_CUT = re.compile(r"\b(?:t\d+|tomes?|vol(?:ume)?s?|partie|integrale|int[eé]grale|fr|vf|french|cbz|cbr|pdf|(?:19|20)\d\d)\b",
                      re.IGNORECASE)


def news_title(raw):
    """Series-ish name of a release: '.'/'_' as spaces, tags dropped, cut at the first volume or format marker."""
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", re.sub(r"[._]", " ", raw))
    text = NEWS_CUT.split(text)[0]
    return re.sub(r"\s+", " ", text).strip(" -:") or raw


async def latest_releases(categories, limit=12):
    """Latest releases of these categories on the configured indexers, one line per series."""
    key = ",".join(map(str, sorted(categories)))
    hit = _news.get(key)
    if hit and time.time() - hit[0] < 1800:
        return hit[1]
    params = [("query", ""), ("type", "search"), ("limit", "100")]
    params += [("categories", c.strip()) for c in PROWLARR_CATEGORIES.split(",") if c.strip()]
    r = await http.get(f"{PROWLARR_URL}/api/v1/search", params=params, headers={"X-Api-Key": PROWLARR_KEY}, timeout=90)
    r.raise_for_status()
    seen, out = set(), []
    rows = [x for x in r.json() if {c["id"] if isinstance(c, dict) else c for c in x.get("categories", [])} & categories]
    for x in sorted(rows, key=lambda x: x.get("publishDate") or "", reverse=True):
        title = news_title(x["title"])
        if " ".join(tokens(title)) in seen or len(title) < 3:
            continue
        seen.add(" ".join(tokens(title)))
        out.append({"title": title, "release": x["title"], "date": x.get("publishDate"), "seeders": x.get("seeders") or 0,
                    "size": x.get("size") or 0})
        if len(out) >= limit:
            break
    _news[key] = (time.time(), out)
    return out


async def openlibrary_cover(cover_id):
    r = await http.get(f"https://covers.openlibrary.org/b/id/{cover_id}-L.jpg", follow_redirects=True, timeout=30)
    r.raise_for_status()
    return r.content


async def series_card(anilist_id):
    query = "query ($id: Int) { Media(id: $id, type: MANGA) { " + ANILIST_FIELDS + " } }"
    return anilist_card((await anilist(query, {"id": anilist_id}))["Media"])


_mangadex_cache: dict[int, tuple[float, dict]] = {}
MANGADEX_NONE = 86400  # an entry that is not there may be added: asked again after a day


async def mangadex_entry(card):
    """MangaDex attributes of the entry linked to this AniList id (French titles and synopsis live there); {} when
    there is none. Raises when MangaDex could not say: kept as "none", one bad minute would hide the French title,
    and with it the volumes already owned, until the next restart."""
    at, found = _mangadex_cache.get(card["id"], (0.0, {}))
    if found or time.time() - at < MANGADEX_NONE:
        return found
    failed = None
    for q in filter(None, [card.get("english"), card.get("romaji")]):
        try:
            r = await http.get("https://api.mangadex.org/manga",
                               params={"title": q, "limit": 5, "order[relevance]": "desc"})
            r.raise_for_status()
            rows = r.json().get("data", [])
        except httpx.HTTPError as exc:
            failed = exc
            continue
        match = [m["attributes"] for m in rows
                 if str((m["attributes"].get("links") or {}).get("al")) == str(card["id"])]
        if match:
            found = match[0]
            break
    if failed and not found:
        raise failed
    _mangadex_cache[card["id"]] = (time.time(), found)
    return found


async def french_titles(card):
    a = await mangadex_entry(card)
    return [t["fr"] for t in a.get("altTitles", []) if "fr" in t], a.get("lastVolume")


async def french_synopsis(card):
    text = ((await mangadex_entry(card)).get("description") or {}).get("fr") or ""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.split(r"\n-{3,}|\n\*\*", text)[0]
    return re.sub(r"[*_]{1,2}", "", text).strip()[:1500]


def _variants(name):
    yield name
    if ":" in name:
        yield name.split(":")[0]


def search_terms(card, fr, query):
    terms, seen = [], set()
    for t in filter(None, [query, *fr, card.get("english"), card.get("romaji")]):
        for candidate in _variants(t):
            key = " ".join(tokens(candidate))
            if len(key) >= 3 and key not in seen:
                seen.add(key)
                terms.append(candidate.strip())
    return terms[:5]


def loose_aliases(card, fr, names):
    """Names that are only short forms of the title: colon prefixes and the reader's own search words."""
    full = {tuple(alias_tokens(n)) for n in filter(None, [*fr, card.get("english"), card.get("romaji"),
                                                           *card.get("synonyms", [])])}
    return {tuple(alias_tokens(n)) for n in names} - full


def match_aliases(card, fr, query):
    out = []
    for n in filter(None, [query, *fr, card.get("english"), card.get("romaji"), *card.get("synonyms", [])]):
        for candidate in _variants(n):
            if len(" ".join(tokens(candidate))) >= 3 and candidate not in out:
                out.append(candidate)
    return out


PAGE, MAX_PAGES = 100, 5  # results asked per search, pages read at most
FULL = 90  # a page counts as full from here: Prowlarr drops a few results itself (duplicates, other categories)


class Found(list):
    """The releases of a search. `cut`: an indexer probably had more than it gave."""
    cut = False


async def prowlarr_search(term, categories=None, indexer=None):
    """One indexer search; `categories` (a kind's search set) replaces the shared PROWLARR_CATEGORIES; `indexer`: that
    one only, else all of them.

    Prowlarr hands `limit` and `offset` over to each indexer and most of them know no pages: a next page is asked
    only of those that do (`supportsPagination`), and only after a full one, as Sonarr does. The others give one page
    of a size of their own: 50, 75 or 100 results sharp are taken for a full one."""
    out = await _prowlarr_page(term, categories, indexer)
    if out is None:
        return None
    found = Found(out)
    if term:
        for i, n in Counter(x.get("indexerId") for x in out).items():
            paged, page = n >= FULL and i in await paged_indexers(), 1
            while paged and n >= FULL and page < MAX_PAGES:
                try:
                    more = await _prowlarr_page(term, categories, i, page * PAGE) or []
                except httpx.HTTPError as exc:  # the pages already read still count
                    log.warning("next page: %s", upstream.brief(exc))
                    break
                n, page = len(more), page + 1
                found += more
            found.cut |= n >= FULL if paged else n in (50, 75) or n >= PAGE
    if not qbit.accepts(USENET):  # newznab results only count once a usenet client can take them
        found[:] = [x for x in found if x.get("protocol") != USENET]
    return found


async def _prowlarr_page(term, categories, indexer, offset=0):
    params = [("query", term), ("type", "search"), ("limit", str(PAGE))] + ([("offset", str(offset))] if offset else [])
    cats = [str(c) for c in sorted(categories)] if categories else PROWLARR_CATEGORIES.split(",")
    params += [("categories", c.strip()) for c in cats if c.strip()]
    if indexer is not None:
        params.append(("indexerIds", str(indexer)))
    r = await http.get(f"{PROWLARR_URL}/api/v1/search", params=params, headers={"X-Api-Key": PROWLARR_KEY},
                       timeout=90)
    if indexer is not None and r.status_code == 400:  # Prowlarr set this one aside for a while: the others count
        return None
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, list):
        raise upstream.BadAnswer("no list of releases")
    return data


class ProwlarrDown(httpx.HTTPError):
    """Every search of a batch failed: Prowlarr is unreachable or refuses the requests."""


QbitDown = ClientDown  # historical name: a download client is unreachable, refuses the login or a request fails


async def prowlarr_many(terms, categories=None):
    """(releases, failed): merged results of one search per term and how many of those searches failed.
    Raises ProwlarrDown when none went through, so an outage is never mistaken for 'no result'. `categories`: the
    kind's own search categories (books), else the shared ones."""
    results = await asyncio.gather(*(prowlarr_search(t) if categories is None else prowlarr_search(t, categories)
                                     for t in terms), return_exceptions=True)
    errors = [res for res in results if isinstance(res, Exception)]
    if errors and len(errors) == len(results):
        raise ProwlarrDown(errors[0].__class__.__name__) from errors[0]
    merged, seen = Found(), set()
    for res in results:
        if isinstance(res, Exception):
            continue
        merged.cut |= getattr(res, "cut", False)
        for r in res:
            key = (r.get("infoHash") or "").lower() or r.get("guid")
            if key in seen:
                continue
            seen.add(key)
            merged.append(r)
    return merged, len(errors)


_indexers: tuple[float, list] = (0.0, [])
_paged: set = set()  # those of them whose results have pages


async def paged_indexers():
    await prowlarr_indexers()
    return _paged


async def prowlarr_indexers():
    """Ids of the indexers Prowlarr searches, kept ten minutes; [] when it does not say (then ask them all at once)."""
    global _indexers, _paged
    if time.time() - _indexers[0] < 600:
        return _indexers[1]
    try:
        r = await http.get(f"{PROWLARR_URL}/api/v1/indexer", headers={"X-Api-Key": PROWLARR_KEY}, timeout=10)
        r.raise_for_status()
        rows = r.json()
        ids = [i["id"] for i in rows if i.get("enable") and i.get("supportsSearch", True)
               and (i.get("protocol") != USENET or qbit.accepts(USENET))]
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        log.warning("indexer list: %s", exc.__class__.__name__)
        return []
    _indexers, _paged = (time.time(), ids), {i["id"] for i in rows if i.get("supportsPagination")}
    return ids


async def prowlarr_stream(terms, categories=None):
    """The searches of prowlarr_many, one indexer at a time and as they land: yields (number of searches, releases, the
    exception of that search, or None for an indexer Prowlarr set aside). A slow indexer only delays its own releases. The requests an indexer receives are
    the same as with prowlarr_many, in the order of `terms`, under Prowlarr's own rate limits."""
    ids = await prowlarr_indexers() or [None]
    extra = {} if categories is None else {"categories": categories}

    async def one(term, i):
        try:
            return await prowlarr_search(term, **extra, **({} if i is None else {"indexer": i}))
        except Exception as exc:  # noqa: BLE001  handed to the caller, which counts it
            return exc

    tasks = [asyncio.create_task(one(term, i)) for term in terms for i in ids]
    try:
        for next_done in asyncio.as_completed(tasks):
            yield len(tasks), await next_done
    finally:
        for task in tasks:
            task.cancel()


# True in work that goes on in the background: a link refused for too many requests is asked again after a pause.
patient: ContextVar[bool] = ContextVar("patient", default=False)
TRIES, PAUSE, LONGEST_PAUSE = 3, 15, 60  # per link; seconds, when the service gives no time and at most


async def fetch_patiently(download_url, deadline):
    """fetch_torrent, asked again after a 429 in background work: once the service allows it (Retry-After), when that
    is soon and before `deadline` (monotonic, shared by a batch: a long limit must not hold it for hours)."""
    for left in reversed(range(TRIES)):
        try:
            return await fetch_torrent(download_url)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 429 or not left or not patient.get():
                raise
            asked = upstream.retry_after(exc.response)
            pause = PAUSE if asked is None else asked
            if pause > LONGEST_PAUSE or time.monotonic() + pause > deadline:
                raise
            await asyncio.sleep(pause)


async def fetch_torrent(download_url):
    """Return ('magnet', uri), ('file', bytes) or ('nzb', bytes) for a Prowlarr download link."""
    url = download_url
    for _ in range(5):
        r = await http.get(url, timeout=60)
        if r.is_redirect:
            loc = r.headers.get("location", "")
            if loc.startswith("magnet:"):
                return "magnet", loc
            url = str(httpx.URL(url).join(loc))
            continue
        r.raise_for_status()
        if r.content[:1] == b"d":
            return "file", r.content
        if b"<nzb" in r.content[:2048]:
            return "nzb", r.content
        text = r.text.strip()
        if text.startswith("magnet:"):
            return "magnet", text
        raise RuntimeError("unexpected indexer response")
    raise RuntimeError("too many redirects")


def Qbit(cfg=None):  # noqa: N802  historical name: one qBittorrent, from the QBIT_* settings by default
    return QBittorrent(cfg or Config(0, "qBittorrent", "qbittorrent", QBIT_URL, QBIT_USER, QBIT_PASS))


def _db():
    import main
    return main.db()


# Every download client as one (dlclients.Downloads); `qbit` is its historical name, kept so callers read as before.
qbit = downloads = Downloads(ItemStore(_db))


READER_SEGMENT = {3: "book", 4: "pdf"}


def kavita_email(username):
    """Placeholder address shared by a reader's Kavita and sign-in accounts (Kavita links accounts by email)."""
    return f"{username.lower()}@lire.invalid"


def volume_number(volume):
    number = volume.get("minNumber") or 0
    return number if 0 < number < 100000 else None


DECIMAL_RE = re.compile(rf"{MARKER}[\s.]*#?\d{{1,3}}\.\d(?!\d)")  # "v12.5", never "T01.02" (two volumes)
BARE_LIST_RE = re.compile(rf"({MARKER}[\s._]*#?(\d{{1,3}}))((?:[\s._]+\d{{1,3}}(?!\d))+)(?=([\s._]*[a-z]{{2}})?)")


def named_volumes(name) -> set:
    """Whole volumes a file name states. A file is counted as owned on this, so less is said than in a release name:
    "v12.5" is a side volume, neither 12 nor 5, and the 100 of "v07 100 Demons" belongs to the title. Numbers without
    their own marker count only when they go on from the one before ("T01 02 03") and no word follows."""
    def bare(m):
        numbers = [int(m.group(2)), *map(int, re.findall(r"\d+", m.group(3)))]
        follows = all(b == a + 1 for a, b in zip(numbers, numbers[1:])) and not m.group(4)
        return m.group(0) if follows else m.group(1) + " "

    return {n for n in parse_volumes(BARE_LIST_RE.sub(bare, DECIMAL_RE.sub(" ", fold(name))))[0] if 0 < n < 400}


def volume_files(volumes, albums=False):
    """({volume number: [file paths]}, number of books without a volume number) from Kavita's volume list.
    Kavita's own parse comes first (a "T01-T03" file counts for 1, 2 and 3). A book it filed as a chapter still
    counts when its file name states a volume ("Tome #01") and, on a comics shelf (`albums`) holding no numbered
    volume at all, under its album number ("Series - 03 - Title"). Everything else (chapters, one-shots, guides,
    side volumes such as 12.5) is only counted. A volume that lists its `numbers` (Komga's "v01, v05") holds those
    only, not what stands between."""
    out: dict[int, list] = {}
    rest = []
    for v in volumes:
        lo, hi = v.get("minNumber") or 0, v.get("maxNumber") or 0
        chapters = v.get("chapters") or []
        numbers = v.get("numbers") or range(math.ceil(lo), math.floor(hi) + 1) if 0 < lo <= hi < 400 else ()
        if not numbers:
            rest += [(c, lo) for c in chapters]
            continue
        paths = [f["filePath"] for c in chapters for f in c.get("files") or [] if f.get("filePath")]
        for n in numbers:
            out.setdefault(n, []).extend(paths or [""])
    albums = albums and not out
    loose = 0
    for c, lo in rest:
        paths = [f["filePath"] for f in c.get("files") or [] if f.get("filePath")]
        named = set().union(*(named_volumes(Path(p).stem) for p in paths)) if paths else set()
        number = c.get("minNumber") or 0
        if not named and albums and lo < 0 and not c.get("isSpecial") and number == int(number) and 0 < number < 400:
            named = {int(number)}
        for n in named:
            out.setdefault(n, []).extend(paths)
        loose += not named
    return out, loose


def owned_numbers(volumes, albums=False):
    return set(volume_files(volumes, albums)[0])


def resume_point(volumes):
    """Where to pick up: the chapter read most recently, or when it is finished the first unfinished one after it,
    then before it. Everything read: the one after it, someone is reading the series again.

    Kavita's own continue point is the first unfinished chapter in order, so someone who started at volume 2
    would be sent back to page 0 of volume 1. Volumes marked read in one go carry the same date (or dates in any
    order): the later one counts, and none of them is offered again."""
    ordered = []
    for volume in sorted(volumes, key=lambda v: (v.get("minNumber") or 0) if 0 < (v.get("minNumber") or 0) < 100000 else 10**6):
        for chapter in sorted(volume.get("chapters") or [], key=lambda c: c.get("minNumber") or 0):
            ordered.append((volume, chapter))
    touched = [i for i, (_, c) in enumerate(ordered) if (c.get("pagesRead") or 0) > 0]
    if not touched:
        return None
    def finished(i):  # without a page count, the reader has not analysed it: not read
        chapter = ordered[i][1]
        return bool(chapter.get("pages")) and (chapter.get("pagesRead") or 0) >= chapter["pages"]

    last = max(touched, key=lambda i: (ordered[i][1].get("lastReadingProgressUtc") or "", i))
    if finished(last):
        left = [i for i in range(len(ordered)) if not finished(i)]
        last = next((i for i in left if i > last), left[0] if left else min(last + 1, len(ordered) - 1))
    volume, chapter = ordered[last]
    return {"volume": volume_number(volume), "page": chapter.get("pagesRead") or 0,
            "pages": chapter.get("pages") or 0, "chapter": chapter["id"], "of": volume}


class KeyRefused(httpx.HTTPStatusError):
    """A reader does not take the key it was sent (`key`) any more: revoked, replaced, or its account is gone."""

    def __init__(self, response, key):
        super().__init__(f"key refused by {response.request.url.host}", request=response.request, response=response)
        self.key = key


LIBRARY_TTL = 60  # seconds the readers' library ids are kept: one deleted and made again gets another id


def refusal(exc) -> str:
    """What a reader answered when it refused a request, in one short line: ASP.NET validation errors or plain text
    from Kavita, violations or a message from Komga, else the status code."""
    r = exc.response
    try:
        data = r.json()
    except ValueError:
        data = r.text.strip()
    parts = []
    if isinstance(data, dict):
        errors = data.get("errors")
        if isinstance(errors, dict):
            parts = [str(m) for v in errors.values() for m in (v if isinstance(v, list) else [v])]
        elif isinstance(data.get("violations"), list):
            parts = [str(v.get("message") or "") for v in data["violations"] if isinstance(v, dict)]
        parts = parts or [str(data.get("message") or data.get("title") or "")]
    elif isinstance(data, str) and not data.startswith("<"):  # an HTML error page says nothing useful
        parts = [data]
    text = " ".join(" ".join(p for p in parts if p).split())
    return text[:200] or f"HTTP {r.status_code}"


class Kavita:
    name, label = "kavita", "Kavita"

    def __init__(self):
        self.client = httpx.AsyncClient(base_url=f"{KAVITA_URL}/api", timeout=30, headers=UA)
        self.tokens: dict[str, tuple[str, float]] = {}
        self.libraries: dict[str, int] = {}
        self.roots: dict[str, list] = {}  # library name -> its folders as Kavita sees them
        self.listed = 0.0
        self.image_key = False  # True once a Kavita that wants its key in the URL of pictures has been detected
        self.legacy = False  # True once a Kavita too old for the x-api-key header has been detected

    @property
    def configured(self):
        return bool(KAVITA_URL and KAVITA_KEY)

    def valid_id(self, value):
        return str(value).isdigit() and len(str(value)) < 12

    def lib_name(self, sh):
        return sh["library"]

    def root(self, sh):
        return sh["kavita"]

    async def token_for(self, api_key=None):
        """Session token for Kavita versions without header keys (their only sign-in takes the key in the URL)."""
        key = api_key or KAVITA_KEY
        hit = self.tokens.get(key)
        if hit and time.time() - hit[1] < 3000:
            return hit[0]
        r = await self.client.post("/Plugin/authenticate", params={"apiKey": key, "pluginName": "lire"})
        if r.status_code in (400, 401):
            raise KeyRefused(r, key)
        r.raise_for_status()
        token = r.json()["token"]
        self.tokens[key] = (token, time.time())
        return token

    async def request(self, method, path, api_key=None, **kw):
        key = api_key or KAVITA_KEY
        if not self.legacy:  # the key travels in a header, never in a URL that ends up in logs
            r = await self.client.request(method, path, headers={"x-api-key": key}, **kw)
            if r.status_code != 401:
                r.raise_for_status()
                return r
            await self.token_for(key)  # raises when the key itself is wrong
            self.legacy = True
            logging.getLogger("lire").info("kavita refuses the x-api-key header: using session tokens instead")
        for attempt in (0, 1):
            token = await self.token_for(key)
            r = await self.client.request(method, path, headers={"Authorization": f"Bearer {token}"}, **kw)
            if r.status_code == 401 and attempt == 0:
                self.tokens.pop(key, None)
                continue
            r.raise_for_status()
            return r

    @staticmethod
    def folders(libs):
        """{library name: its folders} from Kavita's list of libraries."""
        return {lib["name"]: [f.replace("\\", "/").rstrip("/") for f in lib.get("folders") or []] for lib in libs}

    async def library(self, name=KAVITA_LIBRARY):
        if name not in self.libraries or time.time() - self.listed > LIBRARY_TTL:
            libs = (await self.request("GET", "/Library/libraries")).json()
            self.libraries = {lib["name"]: lib["id"] for lib in reversed(libs)}
            self.roots, self.listed = self.folders(libs), time.time()
        return self.libraries.get(name, 0)

    async def manga_library(self):
        return await self.library(KAVITA_LIBRARY)

    async def reading_state(self, series, library_id, api_key=None):
        """Where this reader stands in a series, and the URL path that reopens the reader right there."""
        sid = series["id"]
        segment = READER_SEGMENT.get(series.get("format"), "manga")
        found = resume_point(await self.volumes(sid, api_key))
        if found is None:  # nothing read yet: Kavita's own continue point is the first volume
            point = (await self.request("GET", "/Reader/continue-point", api_key, params={"seriesId": sid})).json()
            volume = (await self.request("GET", "/Series/volume", api_key, params={"volumeId": point["volumeId"]})).json()
            found = {"volume": volume_number(volume), "page": point.get("pagesRead") or 0,
                     "pages": point.get("pages") or 0, "chapter": point["id"], "of": volume}
        return {"volume": found["volume"], "page": found["page"], "pages": found["pages"], "of": found["of"],
                "path": f"/library/{library_id}/series/{sid}/{segment}/{found['chapter']}"}

    async def login_key(self, username, password):
        r = await self.client.post("/Account/login", json={"username": username, "password": password, "apiKey": ""})
        r.raise_for_status()
        user = r.json()  # Kavita 0.8.9 leaves apiKey empty and lists the same key as "opds"
        return user.get("apiKey") or next((k["key"] for k in user.get("authKeys") or [] if k.get("name") == "opds"), None)

    async def owned_volumes(self, aliases, library_name=KAVITA_LIBRARY, albums=False):
        lib = await self.library(library_name)
        wanted = {" ".join(tokens(a)) for a in aliases}
        owned, series = set(), {}
        # A search that fails raises: "nothing found" would have volumes already here fetched again.
        asked = [alias for alias in dict.fromkeys(aliases) if alias.strip()][:4]
        for res in await asyncio.gather(*(self.request("GET", "/Search/search", params={"queryString": alias})
                                          for alias in asked)):
            for s in res.json().get("series", []):
                names = {" ".join(tokens(s.get(k) or "")) for k in ("name", "localizedName", "originalName")}
                if s.get("libraryId") == lib and names & wanted:
                    series[s["seriesId"]] = s.get("name")
        for res in await asyncio.gather(*(self.request("GET", "/Series/volumes", params={"seriesId": sid}) for sid in series)):
            owned |= owned_numbers(res.json(), albums)
        return owned, series

    async def create_library(self, name, template, folder):
        """Clone an existing library's settings onto a new folder, open it to every reader, return its id."""
        libs = (await self.request("GET", "/Library/libraries")).json()
        base = next((lib for lib in libs if lib["name"] == template), None)
        if base is None:
            raise httpx.HTTPError(f"no Kavita library named {template}")
        body = {k: v for k, v in base.items() if k not in ("lastScanned", "coverImage")}
        body.update(id=0, name=name, folders=[folder],
                    fileGroupTypes=base.get("libraryFileTypes") or [1, 2, 3, 4])
        await self.must_see(folder)
        await self.request("POST", "/Library/create", json=body)
        return await self._opened(name)

    async def new_library(self, name, folder, kind_library):
        """A library made from scratch for books (Kavita type Book: EPUB and PDF), comics (type Comic: archives, PDF
        and EPUB), manga or magazines, open to every reader; returns its id. Nothing is copied from the manga
        library: its type and file groups would read a book folder wrongly."""
        kind_type, groups, provider, metadata = KAVITA_LIBRARY_TYPES[kind_library]
        body = {"id": 0, "name": name, "type": kind_type, "folders": [folder], "folderWatching": True,
                "includeInDashboard": True, "includeInRecommended": True, "includeInSearch": True,
                "manageCollections": True, "manageReadingLists": True, "allowScrobbling": False,
                "allowMetadataMatching": False, "enableMetadata": metadata, "removePrefixForSortName": False,
                "inheritWebLinksFromFirstChapter": False, "fileGroupTypes": groups, "excludePatterns": [],
                "metadataProvider": provider}  # required since Kavita 0.9.2, ignored before
        await self.must_see(folder)
        await self.request("POST", "/Library/create", json=body)
        return await self._opened(name)

    async def must_see(self, folder):
        """Kavita makes a library on a folder it cannot see without a word, and it stays empty. Raises when its own
        folder list, from the parent, lacks this one; a Kavita that cannot say (another system's path, a refusal) is
        taken at its word."""
        if not folder.startswith("/"):
            return
        try:
            r = await self.request("GET", "/Library/list", params={"path": str(PurePosixPath(folder).parent)})
            seen = [entry["fullPath"].rstrip("/") for entry in r.json()]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return
        if folder.rstrip("/") not in seen:
            raise httpx.HTTPError(f"Kavita does not see the folder {folder}")

    async def _opened(self, name):
        """The id of a library just created, once every reader account can open it."""
        self.libraries.pop(name, None)
        lib = await self.library(name)
        for user in (await self.request("GET", "/Users")).json():
            if "Admin" in (user.get("roles") or []):
                continue
            libs = sorted({entry["id"] for entry in user.get("libraries") or []} | {lib})
            await self.request("POST", "/Account/update", json={
                "userId": user["id"], "username": user["username"], "roles": user.get("roles") or ["Login"],
                "libraries": libs, "email": user.get("email"),
                "ageRestriction": user.get("ageRestriction") or {"ageRating": -1, "includeUnknowns": True}})
        return lib

    async def scan_folder(self, folder):
        """Kavita ignores a folder that is in none of its libraries: when the shelf's library stands on another path
        than Settings say, the whole library is scanned instead."""
        import readers
        sh = readers.shelf_of(self, folder)
        if sh and await self.library(self.lib_name(sh)) and readers.misplaced(self, sh):
            await self.scan_library(self.lib_name(sh))
            return
        r = await self.client.post("/Library/scan-folder", json={"apiKey": KAVITA_KEY, "folderPath": folder})
        r.raise_for_status()

    async def scan_library(self, name=KAVITA_LIBRARY):
        lib = await self.library(name)
        if lib:
            await self.request("POST", "/Library/scan", params={"libraryId": lib, "force": "false"})

    async def recent_series(self, limit=24, library_id=None, api_key=None):
        lib = library_id or await self.manga_library()
        body = {"statements": [{"comparison": 0, "field": 19, "value": str(lib)}], "combination": 1,
                "sortOptions": {"sortField": 4, "isAscending": False}, "limitTo": 0}
        r = await self.request("POST", "/Series/all-v2", api_key, json=body, params={"PageNumber": 1, "PageSize": limit})
        return r.json()

    async def skip_loose_images(self, name):
        """Stop a library from indexing loose images (Lire packs them into CBZ). True when it changed something."""
        libs = (await self.request("GET", "/Library/libraries")).json()
        lib = next((entry for entry in libs if entry["name"] == name), None)
        if not lib or 4 not in (lib.get("libraryFileTypes") or []):
            return False
        body = {k: v for k, v in lib.items() if k not in ("lastScanned", "coverImage")}
        body["fileGroupTypes"] = [t for t in lib["libraryFileTypes"] if t != 4]
        await self.request("POST", "/Library/update", json=body)
        return True

    async def volumes(self, series_id, api_key=None):
        return (await self.request("GET", "/Series/volumes", api_key, params={"seriesId": series_id})).json()

    async def save_progress(self, api_key, series_id, library_id, volume_id, chapter_id, page):
        await self.request("POST", "/Reader/progress", api_key, json={
            "volumeId": int(volume_id), "chapterId": int(chapter_id), "pageNum": page, "seriesId": int(series_id),
            "libraryId": int(library_id)})  # ids arrive as text from URLs since Komga ids are not numbers

    async def on_deck(self, api_key, libraries, limit=12):
        """Series of these libraries this reader is in the middle of, most recently read first (Kavita's On Deck).
        Asked library by library: the first ones of all could be from libraries Lire does not manage only."""
        found = await asyncio.gather(*(
            self.request("POST", "/Series/on-deck", api_key, json={},
                         params={"PageNumber": 1, "PageSize": limit, "libraryId": lib}) for lib in libraries))
        deck = [s for r in found for s in r.json()]
        return sorted(deck, key=lambda s: s.get("latestReadDate") or "", reverse=True)[:limit]

    async def metadata(self, series_id, api_key=None):
        return (await self.request("GET", "/Series/metadata", api_key, params={"seriesId": series_id})).json()

    async def series(self, series_id, api_key=None):
        return (await self.request("GET", f"/Series/{series_id}", api_key)).json()

    async def library_ids(self):
        return [lib["id"] for lib in (await self.request("GET", "/Library/libraries")).json()]

    async def create_user(self, username, password):
        email = kavita_email(username)
        invite = await self.request("POST", "/Account/invite", json={
            "email": email, "roles": ["Login"], "libraries": await self.library_ids(),
            "ageRestriction": {"ageRating": -1, "includeUnknowns": True}})
        token = httpx.URL(invite.json()["emailLink"]).params.get("token")
        r = await self.client.post("/Account/confirm-email", json={
            "email": email, "username": username, "password": password, "token": token})
        r.raise_for_status()
        return await self.login_key(username, password)

    async def set_cover_url(self, series_id, url):
        uploaded = await self.request("POST", "/Upload/upload-by-url", json={"url": url})
        file_name = uploaded.text.strip().strip('"')
        await self.request("POST", "/Upload/series", json={"id": series_id, "fileName": file_name, "lockCover": True})

    async def set_password(self, username, password):
        await self.request("POST", "/Account/reset-password", json={"userName": username, "password": password})

    async def delete_user(self, username) -> bool:
        """Remove the account Lire made for this person, known by its placeholder address. False when one of that name
        is still there: it existed before, or its address was changed since."""
        users = (await self.request("GET", "/Users")).json()
        found = next((u for u in users if (u.get("username") or "").lower() == username.lower()), None)
        if found is None:
            return True
        if (found.get("email") or "").lower() != kavita_email(username) or "Admin" in (found.get("roles") or []):
            return False
        await self.request("DELETE", "/Users/delete-user",  # the name before Kavita 0.9.2, the id since
                           params={"username": found["username"], "userId": found["id"]})
        return True

    async def cover(self, series_id):
        return await self.image("/image/series-cover", seriesId=series_id)

    async def volume_cover(self, volume_id):
        return await self.image("/image/volume-cover", volumeId=volume_id)

    async def image(self, path, **params):
        """Kavita 0.8 takes the key of a picture in the URL only, even when it takes it in a header elsewhere."""
        if not (self.legacy or self.image_key):
            try:
                r = await self.request("GET", path, params=params)
                return r.content, r.headers.get("content-type", "image/png")
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 400:
                    raise
        r = await self.request("GET", path, params={**params, "apiKey": KAVITA_KEY})
        self.image_key = True
        return r.content, r.headers.get("content-type", "image/png")

    # ---------- What the reader interface adds (readers.py): same calls on Kavita and Komga ----------

    def series_path(self, library_id, series_id):
        return f"/library/{library_id}/series/{series_id}"

    async def open_path(self, series, volume, chapter, page):
        """Reader path for a chapter; Kavita opens it at the position just saved (save_progress)."""
        segment = READER_SEGMENT.get(series.get("format"), "manga")
        return f"/library/{series['libraryId']}/series/{series['id']}/{segment}/{chapter['id']}"

    async def mark_unread(self, series_id, api_key):
        await self.request("POST", "/Reader/mark-unread", api_key, json={"seriesId": int(series_id)})

    async def key_owner(self, key):
        r = await self.client.post("/Plugin/authenticate", params={"apiKey": key, "pluginName": "lire"})
        if r.status_code in (400, 401):
            raise KeyRefused(r, key)
        r.raise_for_status()
        return (r.json().get("username") or "").lower()

    async def probe(self, url="", key=""):
        """State of Kavita with Lire's own key (or an address and key being tested): `admin`, may it scan and make
        libraries and accounts; `libraries`, the folders of each."""
        base = f"{url}/api" if url else ""
        r = await self.client.post(f"{base}/Plugin/authenticate", timeout=8,
                                   params={"apiKey": key or KAVITA_KEY, "pluginName": "lire"})
        if r.status_code in (400, 401):
            return {"state": "key_refused"}
        r.raise_for_status()
        auth = {"Authorization": f"Bearer {upstream.expect(r.json(), 'token')}"}
        users = await self.client.get(f"{base}/Users", headers=auth, timeout=8)  # for administrators only
        if users.status_code in (401, 403):
            return {"state": "ok", "admin": False}
        libs = await self.client.get(f"{base}/Library/libraries", headers=auth, timeout=8)
        libs.raise_for_status()
        return {"state": "ok", "admin": True, "libraries": self.folders(libs.json())}

    async def web_base(self):
        return await kavita_web_base()

    async def sso_url(self, return_url="/?signed=1"):
        """Path that signs the browser in to Kavita through the shared provider, or None."""
        web = await self.web_base()
        if not web.startswith("/"):
            return None
        if time.time() - _kavita_oidc["at"] >= 120:  # asked on every /api/session: Kavita is not asked each time
            r = await self.client.get("/settings/oidc", timeout=5)
            data = r.json() if r.status_code == 200 else {}
            _kavita_oidc.update(at=time.time(), on=isinstance(data, dict) and bool(data.get("enabled")))
        return f"{web}/oidc/login?{urlencode({'returnUrl': return_url})}" if _kavita_oidc["on"] else None


kavita = Kavita()
kavita.client.event_hooks = upstream.API_HOOKS


class PocketID:
    """Optional Pocket ID admin API: Lire creates sign-in accounts and one-time enrolment links there."""

    def __init__(self):
        self.base = os.environ.get("OIDC_ISSUER", "").rstrip("/")
        self.key = os.environ.get("POCKET_ID_API_KEY", "")
        self.enabled = bool(self.base and self.key)

    async def call(self, method, path, **kw):
        r = await http.request(method, f"{self.base}/api{path}", headers={"X-API-KEY": self.key}, timeout=15, **kw)
        r.raise_for_status()
        return r

    async def find(self, username):
        r = await self.call("GET", "/users", params={"search": username, "pagination[limit]": 50})
        return next((u for u in r.json().get("data", []) if u["username"].lower() == username.lower()), None)

    async def ensure_user(self, username, email):
        """The provider's user for this username, created if needed; the email is marked verified so Kavita can
        link the account (Kavita matches people by verified email)."""
        user = await self.find(username)
        body = {"username": username, "email": email, "firstName": username.capitalize(), "lastName": ""}
        if user is None:
            user = (await self.call("POST", "/users", json={**body, "isAdmin": False})).json()
        if not user.get("emailVerified"):
            await self.call("PUT", f"/users/{user['id']}", json={
                **body, "email": user.get("email") or email, "emailVerified": True, "isAdmin": user.get("isAdmin", False)})
        return user

    async def login_link(self, user_id, ttl="168h"):
        token = (await self.call("POST", f"/users/{user_id}/one-time-access-token", json={"ttl": ttl})).json()["token"]
        return f"{self.base}/lc/{token}"

    async def remove(self, username):
        user = await self.find(username)
        if user:
            await self.call("DELETE", f"/users/{user['id']}")


pocket = PocketID()


PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")
KAVITA_PUBLIC_URL = os.environ.get("KAVITA_PUBLIC_URL", "").rstrip("/") or KAVITA_URL
_kavita_web = {"at": 0.0, "base": KAVITA_PUBLIC_URL}
_kavita_oidc = {"at": 0.0, "on": False}


async def kavita_web_base():
    """'/kavita' when the reverse proxy serves Kavita under Lire's own domain, else Kavita's public URL."""
    if not PUBLIC_URL:
        return KAVITA_PUBLIC_URL
    if time.time() - _kavita_web["at"] < 120:
        return _kavita_web["base"]
    base = KAVITA_PUBLIC_URL
    try:
        async with httpx.AsyncClient(timeout=5) as probe:
            r = await probe.get(f"{PUBLIC_URL}/kavita/api/health")
            if r.status_code == 200 and r.text.strip() == "Ok":
                base = "/kavita"
    except httpx.HTTPError:
        pass
    _kavita_web.update(at=time.time(), base=base)
    return base


def folder_name(card, fr):
    name = (fr[0] if fr else None) or card.get("english") or card.get("romaji") or f"serie-{card['id']}"
    name = re.sub(r'[\\/:*?"<>|]+', " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:120] or f"serie-{card['id']}"


def slug(text):
    """The id of a comic or a magazine found by its words. It is stored: never change it, not even when parse.fold does."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:60]


TRANSLATE_PROMPT = {
    "fr": "Traduis en français naturel ce résumé de manga. Réponds uniquement par la traduction, sans guillemets ni commentaire.",
    "en": "Translate this manga synopsis into natural English. Reply with the translation only, no quotes or comments.",
} | {code: f"Translate this manga synopsis into natural {name}. Reply with the translation only, no quotes or comments."
     for code, name in (("de", "German"), ("es", "Spanish"), ("it", "Italian"), ("pt", "Brazilian Portuguese"))}


async def translate(text, lang):
    """Translate with the local LLM when one is configured; None when unavailable."""
    if not OLLAMA_URL or not text.strip() or lang not in TRANSLATE_PROMPT:
        return None
    try:
        r = await http.post(f"{OLLAMA_URL}/api/generate", timeout=300, json={
            "model": OLLAMA_MODEL, "stream": False, "options": {"temperature": 0.2},
            "prompt": f"{TRANSLATE_PROMPT[lang]}\n\n{text}"})
        r.raise_for_status()
        out = r.json().get("response", "").strip().strip('"')
        return out or None
    except (httpx.HTTPError, ValueError):
        return None
