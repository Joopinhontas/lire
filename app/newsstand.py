"""The newsstand (3.1.0): magazine covers, a list of the titles on sale, and what is trending on the indexers.

- Titles and covers come from two newsagents' public sitemaps: journaux.fr for the French press (one file lists
  every title with the picture and the date of its latest issue) and newsstand.co.uk for the English-language one
  (its sitemap lists the titles, the page of a title shows its latest covers; only the titles somebody looks at are
  read). An entry is 'fr-<id>' or 'en-<id>': the only thing the cover route takes, so it is never an open proxy.
- Trending: the latest press releases of the indexers, matched to those titles. So everything shown can really be
  downloaded, with its cover. Built when somebody opens the Magazines search tab, then every TRENDS_EVERY while it
  is in use. Dailies, adult titles and puzzle books are left out.
- Press categories: the ones each indexer declares in Prowlarr, added to the default ones (`learn`). Categories set
  by hand in Settings > Indexers win.

A newsagent that is down only means no cover: nothing waits on it."""
import asyncio
import html
import logging
import re
import secrets
import time
from datetime import date, timedelta
from urllib.parse import unquote

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

import feeds
import meta
import parse
import parse_mag
from parse import ARTICLES, NOISE, tokens

router = APIRouter()
log = logging.getLogger("lire")

SITEMAPS = {"fr": "https://www.journaux.fr/sitemap-presse.xml", "en": "https://www.newsstand.co.uk/sitemap.xml"}
SITEMAP_TTL = {"fr": 12 * 3600, "en": 7 * 86400}
SITEMAP_MAX = 12 * 1024 * 1024
PAGE_TTL = 2 * 86400  # a title's page at newsstand.co.uk
PICTURE_HOSTS = ("images.journaux.fr", "www.newsstand.co.uk")
TRENDS_EVERY = 12 * 3600
IN_USE = 7 * 86400  # trends are only kept fresh while somebody opened the tab this recently
TRENDS_MAX = 150
RECENT_DAYS = 45
DAILY = "daily"
HIDDEN = (DAILY, "puzzles")  # never suggested
meta.PACE.update({"www.journaux.fr": 1.0, "www.newsstand.co.uk": 0.5, "images.journaux.fr": 0.1})

# Shelves: the newsagents' own sections grouped into the few the page filters by.
SHELVES = ("tech", "science", "news", "culture", "auto", "sport", "home", "style", "kids", "other")
FR_SHELVES = {"informatique": "tech", "sciences": "science", "nature": "science", "actualite": "news",
              "art": "culture", "auto": "auto", "sport": "sport", "maison": "home", "gastronomie": "home",
              "feminin": "style", "enfant": "kids", "jeunes": "kids", "loisirs-creatifs": "home",
              "quotidiens": DAILY, "mots-croises": "puzzles"}
FR_LEFT_OUT = ("adultes", "produits", "le-coin")  # adult titles, toys and collections: not magazines
EN_SHELVES = (("tech", r"linux|pc|comput|tech|gadget|gaming|games|apple|mac|electronic"),
              ("science", r"scien|space|astronom|nature|wildlife|histor|archaeolog"),
              ("news", r"news|politic|business|current|econom|financ"), ("auto", r"cars?|motor|bikes?|vehicle|classic"),
              ("sport", r"sports?|football|golf|cycl|rugby|running|fitness|martial|surf|skat|fishing"),
              ("kids", r"child|kids?|teen|comics?|preschool"), ("style", r"fashion|womens?|style|beauty|hair|wedding"),
              ("home", r"home|garden|cook|food|craft|knit|sewing|interiors?|diy"),
              ("culture", r"music|arts?|culture|film|photo|literar|book|design|tv|theatre"))
ADULT = re.compile(r"adult|erotic|glamour")
EXTRA_ISSUE = re.compile(r"\bhors[\s-]*serie|\bhs\b|\bspecials?\b|\boffre\b|\bpack\b|\+", re.I)  # not a title of its own


def core():
    import main
    return main


# ---------- Titles ----------

_loading: dict = {}  # lang -> the task reading its titles
_index: dict = {}  # lang -> {"at", "entries": {id: entry}, "exact": {tokens: id}, "loose": {tokens: id}}


def shelf_of(lang: str, section: str) -> str | None:
    """The shelf of a newsagent's section, None for what is not a magazine."""
    name = "-".join(tokens(section))
    if lang == "fr":
        if name.startswith(FR_LEFT_OUT):
            return None
        return next((shelf for start, shelf in FR_SHELVES.items() if name.startswith(start)), "other")
    if ADULT.search(name):
        return None
    return next((shelf for shelf, words in EN_SHELVES if re.search(rf"(?:^|-)(?:{words})", name)), "other")


def parse_fr(xml: str) -> list:
    """The titles of journaux.fr's press sitemap: {id, title, shelf, day, img}."""
    out = []
    for block in re.findall(r"<url>(.*?)</url>", xml, re.S):
        loc = re.search(r"<loc>\s*https://www\.journaux\.fr/produits/presse/(.+?)-\d+/[^<]+?-(\d+)/\s*</loc>", block)
        img = re.search(r"<image:loc>\s*https://images\.journaux\.fr/articles/1000x1000/([A-Za-z0-9_-]{2,24})\.jpg", block)
        named = re.search(r"<image:title>(.*?)</image:title>", block, re.S)
        name = named and re.match(r"Couverture du magazine\s+(.+?)\s+du\s+(\d{4}-\d\d-\d\d)", html.unescape(named.group(1)).strip())
        if not (loc and img and name):
            continue
        shelf = shelf_of("fr", unquote(loc.group(1)))
        if shelf:
            out.append({"id": f"fr-{loc.group(2)}", "title": name.group(1)[:120], "shelf": shelf, "day": name.group(2),
                        "img": img.group(1)})
    return out


UPPER = {"usa", "uk", "us", "pc", "bbc", "tv", "diy", "dj", "ps", "gq", "nme", "mac"}


FOREIGN = {"french": "fr", "german": "de", "italian": "it", "spanish": "es"}  # its shelves of imported titles


def parse_en(xml: str) -> list:
    """The titles of newsstand.co.uk's sitemap: {id, title, shelf, path}; their covers are on their own page."""
    out = []
    for path, section, number, slug in re.findall(
            r"<loc>\s*https://www\.newsstand\.co\.uk/((\d+-[a-z0-9-]+)/(\d+)-subscribe-to-([a-z0-9-]+?)-magazine-subscription\.aspx)", xml):
        shelf = shelf_of("en", section.split("-", 1)[1].removesuffix("-magazines"))
        if shelf:
            words = slug.split("-")
            title = " ".join(w.upper() if w in UPPER else w.capitalize() for w in words if w)
            foreign = FOREIGN.get(section.split("-")[1])
            out.append({"id": f"en-{number}", "title": title[:120], "shelf": shelf, "day": None, "path": path,
                        **({"lang": foreign} if foreign else {})})
    return out


def loose(toks) -> tuple:
    """A title without 'Magazine', 'Revue' and a leading article: 'Le Kernel Magazine' is 'Kernel'."""
    toks = [t for t in toks if t not in parse_mag.EXTRA_NOISE] or list(toks)
    while len(toks) > 1 and toks[0] in ARTICLES:
        toks = toks[1:]
    return tuple(toks)


def build_index(entries: list) -> dict:
    """Entries by id, and by the words of their title. Several entries of one title: the latest issue wins, a
    hors-série or a bundle never."""
    out = {"at": time.time(), "entries": {e["id"]: e for e in entries}, "exact": {}, "loose": {}}
    for e in sorted(entries, key=lambda e: e["day"] or "", reverse=True):
        if EXTRA_ISSUE.search(parse.fold(e["title"])):
            continue
        toks = tuple(tokens(e["title"]))
        if toks:
            out["exact"].setdefault(toks, e["id"])
            out["loose"].setdefault(loose(toks), e["id"])
    return out


async def fetch_text(url: str, limit: int) -> str:
    """The text of a public page, at most `limit` bytes; meta.Unavailable otherwise."""
    await meta.turn(httpx.URL(url).host)
    try:
        async with meta.client.stream("GET", url, headers={"Accept": "*/*"}) as r:
            if r.status_code != 200:
                raise meta.Unavailable(f"HTTP {r.status_code}")
            body = bytearray()
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) > limit:
                    raise meta.Unavailable("too big")
    except httpx.HTTPError as exc:
        raise meta.Unavailable(exc.__class__.__name__) from exc
    return body.decode("utf-8", "replace")


async def index(lang: str, patience: float = 4) -> dict:
    """The titles of one newsagent, read again when due. A page waits `patience` seconds for a first read, then does
    without covers while it goes on; a later one is read behind its back, the list it had goes on serving."""
    hit = _index.get(lang)
    if hit and time.time() - hit["at"] < SITEMAP_TTL[lang]:
        return hit
    task = _loading.get(lang)
    if not task or task.done() or task.get_loop() is not asyncio.get_running_loop():
        task = _loading[lang] = asyncio.get_running_loop().create_task(read_index(lang))
    if not hit:
        await asyncio.wait({task}, timeout=patience)
    return _index.get(lang) or build_index([])


async def read_index(lang: str):
    hit = _index.get(lang)

    async def produce():
        xml = await fetch_text(SITEMAPS[lang], SITEMAP_MAX)
        found = await asyncio.to_thread(parse_fr if lang == "fr" else parse_en, xml)
        if not found:  # the page changed: a list of nothing would hide it
            raise meta.Unavailable("no title found")
        return found
    entries = await meta.remember(f"newsstand:{lang}", SITEMAP_TTL[lang], produce)
    if entries or not hit:
        _index[lang] = build_index(entries or [])
    if not entries:
        _index[lang]["at"] = time.time() - SITEMAP_TTL[lang] + meta.FAILED_TTL


def langs_from(lang: str | None) -> tuple:
    return ("en", "fr") if lang == "en" else ("fr", "en")


async def lookup(names, lang: str | None = None) -> dict | None:
    """The newsstand entry of a magazine known under these names, its own language first."""
    names = [t for t in (tuple(tokens(n)) for n in names if n) if t]
    for where in langs_from(lang):
        idx = await index(where)
        for toks in names:
            found = idx["exact"].get(toks) or idx["loose"].get(loose(toks))
            if found:
                return {"lang": where, **idx["entries"][found]}
    return None


async def suggest(q: str, limit: int = 12) -> list:
    """Titles on sale whose name holds the words typed (the last one may be unfinished), best first. Two magazines
    of the same name in two languages are two magazines."""
    words = tokens(q)
    if not words:
        return []
    oldest = (date.today() - timedelta(days=540)).isoformat()
    found = {}
    for where in ("fr", "en"):
        idx = await index(where)
        for toks, eid in idx["exact"].items():
            e = idx["entries"][eid]
            if e["shelf"] in HIDDEN or (e["day"] and e["day"] < oldest):
                continue
            if all(w in toks for w in words[:-1]) and any(t.startswith(words[-1]) for t in toks):
                key = (loose(toks), e.get("lang", where))
                rank = (key[0] != loose(words), toks[: len(words)] != tuple(words), len(toks), where == "en")
                if key not in found or rank < found[key][0]:
                    found[key] = (rank, {"lang": where, **e})
    return [e for _, e in sorted(found.values(), key=lambda x: (x[0], x[1]["title"]))[:limit]]


# ---------- Covers ----------

_failed: dict[str, float] = {}  # entry id -> when its picture last failed


def cover_url(entry: dict | None) -> str | None:
    """The address of an entry's cover here: its id in the query (never in the path, see 3.0.2), and the picture's
    own name so a new issue is a new address."""
    if not entry:
        return None
    return f"/api/magazines/cover?id={entry['id']}" + (f"&v={entry['img']}" if entry.get("img") else "")


def parse_page(text: str) -> str | None:
    """The latest cover on a newsstand.co.uk title page: '<title> Issue <issue>' pictures, the highest number is the
    latest. The pictures of other titles say 'Order Online'."""
    ids = [int(n) for n, alt in re.findall(r'issueimages/\d+x\d+/(\d{3,12})\.jpg"[^>]*?alt="([^"]*)"', text)
           if " issue " in f" {alt.lower()} " and "order online" not in alt.lower()]
    return str(max(ids)) if ids else None


async def picture(entry: dict) -> tuple[str, list] | None:
    """(name, addresses to try) of an entry's latest cover."""
    if entry["id"].startswith("fr-"):
        return entry["img"], [f"https://images.journaux.fr/articles/1000x1000/{entry['img']}.jpg"]

    async def produce():
        return parse_page(await fetch_text(f"https://www.newsstand.co.uk/{entry['path']}", 2 * 1024 * 1024))
    img = await meta.remember(f"newsstand:{entry['id']}", PAGE_TTL, produce)
    base = "https://www.newsstand.co.uk/issueimages"
    return (img, [f"{base}/original/{img}.jpg", f"{base}/230x320/{img}.jpg"]) if img else None


async def cover_file(eid: str):
    """The cached WebP of an entry's latest cover, fetched when missing; None when there is none to show."""
    m = core()
    entry = (await index(eid[:2]))["entries"].get(eid) if eid[:3] in ("fr-", "en-") else None
    found = await picture(entry) if entry else None
    if not found:
        return None
    name, urls = found
    path = m.COVER_DIR / f"press-{eid}-{name}.webp"
    if path.exists():
        return path
    if time.time() - _failed.get(eid, 0) < meta.FAILED_TTL:
        return None
    for url in urls:
        try:
            await meta.turn(httpx.URL(url).host)
            thumb = await asyncio.to_thread(m.make_thumbnail, await feeds.fetch_picture(url, PICTURE_HOSTS))
        except (feeds.Refused, httpx.HTTPError, OSError, ValueError) as exc:
            log.info("cover %s: %r", eid, exc)
            continue
        m.COVER_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.stem}.{secrets.token_hex(4)}.tmp")
        tmp.write_bytes(thumb)
        tmp.replace(path)
        for old in m.COVER_DIR.glob(f"press-{eid}-*.webp"):  # the cover of an earlier issue
            if old != path:
                old.unlink(missing_ok=True)
        return path
    _failed[eid] = time.time()
    return None


@router.get("/api/magazines/cover")
async def cover(id: str, v: str = ""):  # noqa: A002  (the query parameter's name)
    """The latest cover of a title on sale, cached as WebP."""
    path = await cover_file(id[:20])
    if not path:
        raise HTTPException(404)
    keep = 2592000 if v and path.stem.endswith(f"-{v}") else 86400
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": f"public, max-age={keep}"})


# ---------- Press categories ----------

PRESS = re.compile(r"\b(?:mags?|magazines?|press[e]?|journaux|newspapers?|periodicals?|revues?|kiosque)\b", re.I)
BOOKS = re.compile(r"^(?:e-?books?|livres?|books?|others?|autres?)$", re.I)
NOT_PRESS = re.compile(r"xxx|porn|adult|\b3x\b|hentai", re.I)
_learned: dict = {"at": 0.0, "tried": 0.0, "ids": set()}


def press_categories(indexers) -> set:
    """The categories where the indexers keep their magazines: those named after the press; for an indexer without
    one, its own general book and 'other' ones, which is where its magazines are."""
    out = set()
    for ix in indexers:
        if not ix.get("enable", True):
            continue
        named = []
        for c in (ix.get("capabilities") or {}).get("categories") or []:
            for x in [c, *(c.get("subCategories") or [])]:
                if x.get("name") and not NOT_PRESS.search(x["name"]) and not 6000 <= x["id"] < 7000:
                    named.append((int(x["id"]), x["name"].strip()))
        press = {i for i, name in named if PRESS.search(name)}
        # custom ids only: 7000 or 8000 would ask every other indexer for all of its books
        out |= press or {i for i, name in named if i >= 100000 and BOOKS.match(name)} | {
            i for i, _ in named if i == 7020}
    return out


def widen(by_hand: set):
    """settings.apply hook: add what was learned to the categories accepted and searched, unless set by hand."""
    if not _learned["ids"]:
        hit = meta.cached("press:categories", 3650 * 86400)
        _learned["ids"] = set(hit[0] or ()) if hit else set()
    for target, key in ((parse.MAGAZINE_CATEGORIES, "indexers.magazine_categories"),
                        (parse.MAGAZINE_SEARCH, "indexers.magazine_search_categories")):
        if key not in by_hand:
            target.update(_learned["ids"])


async def learn():
    """Read the press categories of the indexers from Prowlarr once a day; what was known stays when it is down."""
    now = time.time()
    if now - _learned["at"] < 86400 or now - _learned["tried"] < 600:
        return
    _learned["tried"] = now
    svc = core().svc
    try:
        r = await svc.http.get(f"{svc.PROWLARR_URL}/api/v1/indexer", headers={"X-Api-Key": svc.PROWLARR_KEY}, timeout=15)
        r.raise_for_status()
        ids = press_categories(r.json())
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as exc:
        log.warning("press categories: %s", exc.__class__.__name__)
        return
    _learned.update(at=now, ids=ids)
    meta.store("press:categories", sorted(ids))
    core().conf.apply()


# ---------- Trending ----------

FR_MONTHS = ("Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août", "Septembre", "Octobre",
             "Novembre", "Décembre")
EN_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
             "November", "December")
_build = {"running": False}


def trend_terms(today: date) -> list:
    """What to ask the indexers: their latest uploads, the issues of last month, this one and the next, then the
    subjects whose releases rarely name a month."""
    first = today.replace(day=1)
    months = (first - timedelta(days=1), first, first + timedelta(days=32))
    return ["", *(f"{names[d.month - 1]} {d.year}" for d in months for names in (FR_MONTHS, EN_MONTHS)),
            *(f"{word} {today.year}" for word in ("magazine", "informatique", "PC", "Linux", "jeux video")),
            f"{today.year} PDF"]


def title_in(toks, indexes) -> tuple | None:
    """(entry, tokens of its title) of the newsstand title a release name starts with, the longest one first."""
    for i in range(min(len(toks), 4)):
        if i and not (toks[i - 1] in NOISE or toks[i - 1] in ARTICLES or toks[i - 1] in parse_mag.EXTRA_NOISE):
            return None
        for n in range(8, 0, -1):
            words = tuple(toks[i:i + n])
            if len(words) < n:
                continue
            for lang, idx in indexes:
                eid = idx["exact"].get(words)
                if eid:
                    return {"lang": lang, **idx["entries"][eid]}, words
    return None


def recent(issue, published: str, today: date) -> bool:
    """True for an issue on sale about now: its day or month says so, or, without a date, its upload does."""
    if issue.days:
        return -3 <= (today - date.fromisoformat(parse_mag.first_day(issue.days[0]))).days <= RECENT_DAYS
    if issue.months:
        return abs(parse_mag.months_between(issue.months[0], today.year * 100 + today.month)) <= 2
    return bool(issue.numbers) and (published or "")[:10] >= (today - timedelta(days=RECENT_DAYS)).isoformat()


def trends_of(raws, fr: dict, en: dict, today: date) -> list:
    """The magazines of these releases, most shared first: {id, title, lang, shelf, issue {n, date}, seeders}. A title
    counts when it is on the newsstand, its issue is a recent one and somebody shares it."""
    found: dict = {}
    for raw in raws:
        seeders = int(raw.get("seeders") or 0)
        if not seeders and raw.get("protocol") != "usenet":
            continue
        toks = tokens(parse_mag._clean(raw.get("title") or ""))
        said = set(toks)
        speaks = parse_mag.said_langs(toks)
        # nothing said: an untagged release is an English one more often than not
        order = (("fr", fr),) if speaks == {"fr"} else (("en", en), ("fr", fr))
        hit = title_in(toks, order)
        if not hit or hit[0]["shelf"] in HIDDEN:
            continue
        entry, words = hit
        if len("".join(words)) < 3 and re.match(r"\D*?\b" + words[0] + r"\W+\d+\W+[a-z]", " ".join(toks)):
            continue  # 'My 35 Books - December 2026' is not the magazine 'My'
        ok, _, rest = parse_mag.match_title(raw["title"], [list(words)])
        if not ok:
            continue
        issue = parse_mag.issue_of(rest)
        if issue.hs or issue.pack or (said & {"epub", "mobi", "azw3"} and not said & {"pdf"}):
            continue
        if not issue.numbers and not issue.months and (n := parse_mag.bare_number(rest)) is not None:
            issue.numbers.add(n)
        if not recent(issue, raw.get("publishDate") or "", today):
            continue
        at = (issue.days or issue.months or [None])[0]
        t = found.setdefault(entry["id"], {"entry": entry, "seeders": 0, "days": set(), "n": None, "date": None})
        t["seeders"] = max(t["seeders"], seeders)
        t["days"].update(issue.days[:1])
        number = max(issue.numbers, default=None)
        if (parse_mag.order(at or 0), number or 0) > (parse_mag.order(t["date"] or 0), t["n"] or 0):
            t.update(date=at, n=number)
    out = []
    for t in found.values():
        ds = sorted(date.fromisoformat(parse_mag.first_day(d)) for d in t["days"])
        if any((b - a).days == 1 for a, b in zip(ds, ds[1:])) and any((c - a).days <= 3 for a, c in zip(ds, ds[2:])):
            continue  # a daily: three issues within four days
        e = t["entry"]
        out.append({"id": e["id"], "title": e["title"], "lang": e["lang"], "shelf": e["shelf"],
                    "issue": {"n": t["n"], "date": t["date"]}, "seeders": t["seeders"]})
    return sorted(out, key=lambda t: (-t["seeders"], t["title"]))[:TRENDS_MAX]


def saved_trends() -> dict:
    """{'at', 'items'} of the last build ({'at': 0} before the first one)."""
    hit = meta.cached("press:trends", 60 * 86400)
    return hit[0] if hit and hit[0] else {"at": 0, "items": []}


async def build_trends():
    """Ask the indexers, keep what is on the newsstand, fetch the covers ahead."""
    if _build["running"]:
        return
    _build["running"] = True
    try:
        svc = core().svc
        await learn()
        today = date.today()
        raws, seen = [], set()
        for term in trend_terms(today):  # one at a time: nobody waits, and the indexers get no burst
            try:
                got = await svc.prowlarr_search(term, parse.MAGAZINE_SEARCH)
            except httpx.HTTPError as exc:
                log.info("trends %r: %s", term, exc.__class__.__name__)
                continue
            for r in got or []:
                key = (r.get("infoHash") or "").lower() or r.get("guid") or r.get("title")
                if key not in seen:
                    seen.add(key)
                    raws.append(r)
        if not raws:  # the indexers are down: the last list stays, tried again at the next pass
            return
        items = await asyncio.to_thread(trends_of, raws, await index("fr", 60), await index("en", 60), today)
        meta.store("press:trends", {"at": time.time(), "items": items})
        log.info("magazine trends: %d titles from %d releases", len(items), len(raws))
        for t in items:
            await cover_file(t["id"])
    finally:
        _build["running"] = False


_tasks: set = set()


def building() -> bool:
    """Under way, or just asked for: a task only starts once the reply that asked for it has gone."""
    return _build["running"] or bool(_tasks)


def start_build():
    """Build the first trends now, in the background: the page asks again until they are there."""
    if not building():
        task = asyncio.get_running_loop().create_task(build_quietly())
        _tasks.add(task)  # the loop only keeps a weak reference
        task.add_done_callback(_tasks.discard)


async def build_quietly():
    try:
        await build_trends()
    except Exception as exc:  # noqa: BLE001  the loop tries again
        log.warning("magazine trends: %r", exc)


def used():
    """Somebody opened the tab: keep its trends fresh for a while."""
    meta.store("press:used", time.time())


async def trends_pass():
    """The 'magazine_trends' loop."""
    last = meta.cached("press:used", IN_USE)
    if last and time.time() - saved_trends()["at"] >= TRENDS_EVERY:
        await build_trends()


LOOP_PLAN = {"magazine_trends": (trends_pass, 900, 7200, 180)}
