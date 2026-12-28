"""Magazines (2.6.0): a title found by its name, its issues from the indexers or straight from a free publisher.

A magazine is one `series_monitor` row (kind 'magazine') whose volumes are its issues: the issue number ('#130'),
or the cover month as YYYYMM (202603), or the cover day as YYYYMMDD for a weekly, for a magazine without numbers
(`card.numbering`). Its hors-série issues are
a row of their own, ref '<ref>:hs', shown on the same page and kept in the same folder under their own series
name ('<Title> Hors-série #025.pdf'). The ref is a Wikidata item ('Q219293'), or 'm:<slug>' for a title Wikidata does
not know (the curated free magazines, a feed added by its address, a folder found on disk).

Following a magazine takes its new issues from now on. A free magazine (a publisher's feed, `card.feed`) takes its
whole back catalogue by default, since it costs nothing but disk space: the page says how many issues and how big.

Issue keys are not small consecutive numbers, so the shared machinery gets them through hooks: monitor.HOOKS
(refresh from the folder on disk, search, RSS), tidy.PLANNERS (file names) and monitor.IMPORTERS (folders found on
disk). Plans go through `plan()`, which renumbers the keys 1..n for plan.build_plan and back."""
import asyncio
import dataclasses
import json
import logging
import time
from datetime import date
from pathlib import PurePosixPath
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from i18n import tr
from parse import alias_tokens, fmt_volumes
from plan import build_plan
from pydantic import BaseModel, Field

import events
import feeds
import kinds
import manual_import
import monitor
import newsstand
import parse
import parse_mag
import profiles
import releases_calendar as rc
import tidy
import wikidata

router = APIRouter()
log = logging.getLogger("lire")

KIND = "magazine"
HS = ":hs"
READABLE = (".pdf", ".cbz", ".cbr", ".epub")
LOGO_HOSTS = ("commons.wikimedia.org", "upload.wikimedia.org")
FEED_RETRY = 6 * 3600  # a failed download of a feed item is tried again after this long
_feed_lock = asyncio.Lock()

# Free magazines offered on the search page (each one checked by hand at its source, December 2026).
FREE_PICKS = [
    {"ref": "m:paged-out", "title": "Paged Out!", "publisher": "Paged Out! Institute", "lang": "en",
     "website": "https://pagedout.institute/", "about": "mag.pick.pagedOut",
     "feed": {"url": "https://pagedout.institute/rss.xml", "mode": "rss"}},
    {"ref": "m:poc-gtfo", "title": "PoC||GTFO", "publisher": None, "lang": "en",
     "website": "https://www.sultanik.com/pocorgtfo/", "about": "mag.pick.poc",  # a mirror run by its editor
     "feed": {"url": "https://www.sultanik.com/pocorgtfo/", "mode": "index"}},
    {"ref": "m:phrack", "title": "Phrack", "publisher": None, "lang": "en", "website": "https://phrack.org/",
     "about": "mag.pick.phrack",  # text archives, made into EPUB here
     "feed": {"url": "https://archives.phrack.org/tgz/", "mode": "index", "convert": "phrack"}},
]


def core():
    import main
    return main


def db():
    return core().db()


def base_ref(ref: str) -> str:
    return ref[: -len(HS)] if ref.endswith(HS) else ref


def pick(ref):
    return next((p for p in FREE_PICKS if p["ref"] == ref), None)


def rows(ref=None, lang=None):
    where, params = ["kind = ?"], [KIND]
    if ref is not None:
        where.append("ref = ?")
        params.append(ref)
    if lang is not None:
        where.append("lang = ?")
        params.append(lang)
    return monitor.series_rows("WHERE " + " AND ".join(where), tuple(params))


def folder_of(title: str) -> str:
    return kinds.folder_name(KIND, title)


def series_name(card, hs=False) -> str:
    """The series name the readers show: the title as a file name, '<Title> Hors-série' for the hors-série track."""
    return kinds.clean_name(parse_mag.track_title(card["title"], hs, card.get("lang") or "fr")) or "Magazine"


def label(card, key, hs=False) -> str:
    """'#130', '03/2026' or '17/12/2026' for a dated issue, 'Hors-série 24' ('Special 24') for the hors-série track."""
    if hs:
        return f"{'Hors-série' if ((card or {}).get('lang') or 'fr') == 'fr' else 'Special'} {key}"
    info = parse_mag.issue_label((card or {}).get("numbering"), key)
    if info["kind"] == parse_mag.DAY:
        return f"{info['day']:02d}/{info['month']:02d}/{info['year']}"
    return f"{info['month']:02d}/{info['year']}" if info["kind"] == parse_mag.DATE else f"#{key}"


def number_label(n, ref, lang) -> str:
    """kinds.LABELERS hook: an issue number alone; a YYYYMM key reads as a month, a YYYYMMDD one as a day."""
    numbering = parse_mag.DATE if n >= parse_mag.MONTH_KEY else parse_mag.NUMBER
    return label({"numbering": numbering, "lang": lang}, n, ref.endswith(HS))


# ---------- Identity ----------

async def identity(ref: str, query: str = "", lang: str = "fr") -> dict:
    """The card of a magazine: its saved row, a free pick, its Wikidata item, else its title."""
    saved = rows(ref)
    if saved and saved[0]["card"]:
        return dict(saved[0]["card"])
    card = {"id": ref, "title": "", "aliases": [], "publisher": None, "issn": [], "website": None, "logo": None,
            "lang": None, "feed": None, "cadence_days": None}
    if p := pick(ref):
        card.update({k: v for k, v in p.items() if k != "ref"})
    elif wikidata.valid(ref):
        found = await wikidata.entity(ref, lang if lang in ("fr", "en") else "fr")
        if found:
            card.update({k: v for k, v in found.items() if k != "ref"})
            card["feed"] = None  # Wikidata's P1019 is a news feed, rarely the issues: never followed on its own
    if not card["title"]:
        card["title"] = query.strip() or ref.removeprefix("m:").replace("-", " ").title()
    card["id"] = ref
    return card


def aliases_of(card, query="") -> list:
    return list(dict.fromkeys(n for n in [card["title"], *(card.get("aliases") or []), query.strip()] if n))


async def siblings_of(card, ref) -> list:
    """Token lists of the other magazines whose name starts like this one ('Kernel Pratique Essentiel' next to
    'Kernel Pratique'): their releases are never ours. Wikidata's are kept in the card (`siblings`): the RSS pass
    reads them there, and they still hold when it is down."""
    try:
        found = await wikidata.search(card["title"], card.get("lang") if card.get("lang") in ("fr", "en") else "fr")
    except Exception:  # noqa: BLE001  siblings are a refinement
        found = None
    if found is not None:
        card["siblings"] = list(dict.fromkeys(n for c in found if c["ref"] != ref
                                              for n in [c["title"], *c.get("aliases", [])] if n))
    return known_siblings(card, ref)


def known_siblings(card, ref) -> list:
    """The siblings known without asking anyone: the other magazines Lire has, and those kept in the card."""
    names = [n for s in rows() if base_ref(s["ref"]) != ref for n in s["names"] or []] + (card.get("siblings") or [])
    mine = {" ".join(alias_tokens(a)) for a in aliases_of(card)}
    return [t for t in (alias_tokens(n) for n in dict.fromkeys(names)) if t and " ".join(t) not in mine]


# ---------- Indexers ----------

async def indexer_search(terms) -> list:
    """Raw releases of the magazine categories (Settings > Indexers) for each term, merged. Raises
    services.ProwlarrDown when every search failed."""
    svc = core().svc
    await newsstand.learn()

    async def one(term):
        params = [("query", term), ("type", "search"), ("limit", "100")]
        params += [("categories", str(c)) for c in sorted(parse.MAGAZINE_SEARCH)]
        r = await svc.http.get(f"{svc.PROWLARR_URL}/api/v1/search", params=params,
                               headers={"X-Api-Key": svc.PROWLARR_KEY}, timeout=90)
        r.raise_for_status()
        data = r.json()
        data = data if isinstance(data, list) else []
        return data if svc.qbit.accepts(svc.USENET) else [x for x in data if x.get("protocol") != svc.USENET]

    results = await asyncio.gather(*(one(t) for t in dict.fromkeys(terms) if t), return_exceptions=True)
    if results and all(isinstance(x, Exception) for x in results):
        raise svc.ProwlarrDown(results[0].__class__.__name__) from results[0]
    merged, seen = [], set()
    for res in results:
        for r in [] if isinstance(res, Exception) else res:
            key = (r.get("infoHash") or "").lower() or r.get("guid")
            if key not in seen:
                seen.add(key)
                merged.append(r)
    return merged


def analyse_all(raws, aliases, siblings, card):
    """(info, main releases, hors-série releases): the releases parsed twice, the second time in the numbering
    the first pass found (or the one set by hand)."""
    toks = [alias_tokens(a) for a in aliases]
    first = [parse_mag.analyse(r, toks, siblings) for r in raws]
    info = parse_mag.infer(first, card.get("cadence_days"), card.get("lang") or "fr")
    if card.get("numbering") == parse_mag.DAY and info["numbering"] == parse_mag.DATE:
        info["numbering"] = parse_mag.DAY  # a weekly stays one when a search finds a single issue a month
    info["numbering"] = card.get("numbering_set") or info["numbering"]
    if card.get("cadence_set"):
        info.update(cadence_days=card["cadence_set"], cadence_source="set")
    info["lang"] = card.get("lang_set") or info["lang"]
    known = parse_mag.known_dates(first, info["numbering"])
    info["known"] = known
    main = [parse_mag.analyse(r, toks, siblings, numbering=info["numbering"], known=known) for r in raws]
    extra = [parse_mag.analyse(r, toks, siblings, hs=True, numbering=parse_mag.NUMBER) for r in raws]
    return info, main, [r for r in extra if not r.reject]


def plan(releases, owned=frozenset(), weight=None):
    """plan.build_plan over issue keys: renumbered 1..n (in key order) for it, and back. Returns (picks
    [(release, keys)], covered keys, dead keys, size)."""
    usable = [r for r in releases if not r.reject]
    keys = sorted({v for r in usable for v in r.volumes} | set(owned))
    index = {k: i for i, k in enumerate(keys, 1)}
    back = {i: k for k, i in index.items()}
    copies, original = [], {}
    for r in usable:
        c = dataclasses.replace(r, volumes={index[v] for v in r.volumes})
        original[id(c)] = r
        copies.append(c)
    p = build_plan(copies, "Standard", owned={index[k] for k in owned},
                   weight=(lambda c: weight(original[id(c)])) if weight else None)
    picks = [(original[id(c)], {back[i] for i in vols}) for c, vols in p.picks]
    return picks, {back[i] for i in p.covered}, {back[i] for i in p.dead}, p.size


# ---------- Free magazines: their feed ----------

def feed_numbering(items) -> str:
    """'date' when most items name a month and no number, else 'number'."""
    dated = sum(1 for i in items if (x := parse_mag.issue_of(i.get("title") or "")).months and not x.numbers)
    return parse_mag.DATE if items and dated >= 0.6 * len(items) else parse_mag.NUMBER


def feed_issues(items, numbering) -> dict:
    """{issue key: item} of a feed's items (main track; the first item of a key wins)."""
    out = {}
    for item in items:
        key, hs = feeds.item_key(item, numbering)
        if key is not None and not hs and key >= 0:
            out.setdefault(key, item)
    return out


async def read_feed(card, sizes=True) -> dict:
    """{title, mode, numbering, issues {key: item}} of a magazine's feed, with the sizes of its items."""
    got = await feeds.read(card["feed"])
    items = got["items"] or []
    if sizes:
        await feeds.sizes(items)
    numbering = card.get("numbering_set") or feed_numbering(items)
    return {"title": got["title"], "mode": got["mode"], "numbering": numbering,
            "issues": feed_issues(items, numbering)}


# ---------- Entries (main.load_entry) ----------

async def load(ref: str, query: str = "", refresh: bool = False, title: str = "") -> dict:
    """The entry of a magazine (its main track; '<ref>:hs' gives the hors-série one), cached like the others."""
    m = core()
    want_hs = ref.endswith(HS)
    ref = base_ref(ref)
    key = kinds.get(KIND).cache_key(ref)
    hit = m.cache.get(key)
    if not (hit and not refresh and time.time() - hit["at"] < m.CACHE_TTL):
        card = await identity(ref, query or title)
        aliases = aliases_of(card, query)
        if card.get("feed"):
            feed = await read_feed(card)
            known = {k: parse_mag.month_of(i.get("date")) for k, i in feed["issues"].items()}
            info = {"numbering": feed["numbering"], "known": known, "lang": card.get("lang") or "en", "hs": False,
                    "cadence_days": card.get("cadence_set") or parse_mag.cadence(
                        {k: i["date"] for k, i in feed["issues"].items() if i.get("date")}, feed["numbering"]),
                    "cadence_source": "set" if card.get("cadence_set") else "issues", "feed": feed["issues"]}
            main, extra = [], []
        else:
            raws = await indexer_search(aliases[:3])
            info, main, extra = analyse_all(raws, aliases, await siblings_of(card, ref), card)
            info["feed"] = None
        card.update(numbering=info["numbering"], lang=card.get("lang") or info["lang"],
                    cadence_days=info["cadence_days"], hs=bool(extra) or bool(card.get("hs")))
        hit = entry(card, aliases, main, info)
        m.cache[key] = hit
        hs_card = {**card, "id": ref + HS, "title": parse_mag.track_title(card["title"], True, card["lang"])}
        m.cache[kinds.get(KIND).cache_key(ref + HS)] = entry(hs_card, aliases, extra, {**info, "numbering":
                                                                                        parse_mag.NUMBER})
    return m.cache[kinds.get(KIND).cache_key(ref + HS)] if want_hs else hit


def entry(card, aliases, releases, info):
    m = core()
    return {"at": time.time(), "card": card, "fr": [], "names": aliases, "queries": {card["title"]},
            "releases": releases, "by_key": {m.release_key(r.raw): r for r in releases},
            "folder": folder_of(card["title"].removesuffix(" Hors-série").removesuffix(" Special")
                                if card["id"].endswith(HS) else card["title"]),
            "kind": KIND, "tag": kinds.tag(KIND, card["id"]), "anilist_id": None, "mag": info}


# ---------- Files on disk ----------

def scan(sh, folder, card) -> dict:
    """{(hors-série, key): path} of the issues in a magazine folder: names Lire gave first, else what the name says
    once the title is taken off. A file with several issues ('N°130-131') is there under each of them, after the
    files that hold one alone."""
    base = sh["local"] / folder
    if not base.is_dir():
        return {}
    hs_name = series_name(card, True)
    toks = [alias_tokens(a) for a in aliases_of(card)]
    out = {}
    paths = [p for p in sorted(base.rglob("*")) if p.is_file() and p.suffix.lower() in READABLE
             and not any(x.startswith(".") for x in p.relative_to(base).parts)
             and p.stat().st_size]  # an empty file is a copy that failed, not an issue owned
    read = [(found, p) for p, found in zip(paths, read_names([p.stem for p in paths], card, toks, hs_name, sh["lang"]))
            if found]
    for (hs, keys), p in sorted(read, key=lambda x: len(x[0][1])):
        for key in keys:
            out.setdefault((hs, key), p)
    return out


def read_names(stems, card, toks, hs_name, lang) -> list:
    """issue_from_name of each file of a folder. Lire used to give some double issues another key ('Décembre-Janvier
    2026' was filed as 202612, it is 202512) or the first of their two numbers ('N°130 & 131' as 130), and its file
    names still say so. The release it grabbed for that key, in the history, tells which issue the file is: an owned
    issue is never taken for a missing one."""
    found = [issue_from_name(stem, card, toks, hs_name) for stem in stems]
    given = {f for stem, f in zip(stems, found) if f and len(f[1]) == 1 and parse_mag.parse_names(stem)}
    if not given or not card.get("id"):
        return found
    ref = base_ref(card["id"])
    with db() as con:
        grabs = con.execute("SELECT ref, volumes, release FROM history WHERE event = 'grabbed' AND kind = ? AND "
                            "ref IN (?, ?) AND lang = ? ORDER BY at", (KIND, ref, ref + HS, lang)).fetchall()
    said: dict = {}  # what a file was given -> the keys its releases have now, oldest first
    for track, volumes, release in grabs:
        old = (track.endswith(HS), (int(volumes),)) if str(volumes or "").isdigit() else None
        if old not in given:
            continue
        ok, _, rest = parse_mag.match_title(release or "", toks)
        issue = parse_mag.issue_of(rest) if ok else parse_mag.Issue()
        now = tuple(sorted(parse_mag.keys(issue, parse_mag.NUMBER if old[0] else card.get("numbering"), {})))
        moved = len(now) == 1 and old[1][0] >= parse_mag.MONTH_KEY
        if (now == old[1] or moved or (issue.double and old[1][0] in now)) and now not in said.setdefault(old, []):
            said[old].append(now)
    for old, reads in said.items():  # the issue was also grabbed alone: the file is what its name says
        if old[1] in reads:
            said[old] = [now for now in reads if len(now) == 1]
    have = {(f[0], key) for f in found if f for key in f[1]}
    for i, old in enumerate(found):
        if old in given and parse_mag.parse_names(stems[i]):
            left = [now for now in said.get(old, ()) if not any((old[0], k) in have for k in now if k != old[1][0])]
            if left:
                said[old] = left[1:]
                found[i] = (old[0], left[0])
    return found


def issue_from_name(stem, card, toks, hs_name):
    """(hors-série, keys) of the issue in a file, None when its name does not say: one key, or the consecutive numbers
    of a file with several issues ('N°130-131')."""
    given = parse_mag.parse_names(stem)
    if given:
        return given[0] == hs_name, given[1]
    ok, _, rest = parse_mag.match_title(stem, toks)
    if not ok:
        rest = stem
    issue = parse_mag.issue_of(rest)
    if issue.months:  # one file is one issue: 'Jan-Dec 2025' is the one of January, not a pack
        issue.years.clear()
    if not issue.numbers and not issue.months:
        issue.numbers |= parse_mag.bare_numbers(rest)
    found = tuple(sorted(parse_mag.keys(issue, parse_mag.NUMBER if issue.hs else card.get("numbering"), {})))
    return (issue.hs, found) if found and not issue.years and found[-1] - found[0] == len(found) - 1 else None


def tidy_plan(sh, folder, files, held) -> dict:
    """tidy.PLANNERS hook: every issue of a magazine folder directly in it as '<Series> #130 (2026-03).pdf'."""
    found = [r for r in rows(lang=sh["lang"]) if r["folder"] == folder and not r["ref"].endswith(HS)]
    card = (found[0]["card"] if found else None) or {"title": folder, "numbering": None, "lang": sh["lang"]}
    dates = {}
    if found:
        for s in [found[0], *rows(found[0]["ref"] + HS, sh["lang"])]:
            for v in monitor.volume_rows(s["id"]):
                dates[(s["ref"].endswith(HS), v["number"])] = v["release_date"]
    toks = [alias_tokens(a) for a in aliases_of(card)]
    hs_name = series_name(card, True)
    issues, unmapped = [], []
    rels = [rel for rel in sorted(files) if PurePosixPath(rel).suffix.lower() in READABLE
            and not any(x.startswith(".") for x in PurePosixPath(rel).parts)]
    for rel, it in zip(rels, read_names([PurePosixPath(rel).stem for rel in rels], card, toks, hs_name, sh["lang"])):
        (issues.append((rel, it)) if it else unmapped.append(rel))
    digits = {hs: parse_mag.width([k for _, (h, keys) in issues if h == hs for k in keys]) for hs in (False, True)}
    taken, given, moves, clean = set(files), set(), [], 0
    for rel, (hs, keys) in sorted(issues, key=lambda x: x[0]):
        key = keys[0]
        ext = PurePosixPath(rel).suffix.lower()
        day = dates.get((hs, key)) if card.get("numbering") != parse_mag.DATE or hs else None
        name = parse_mag.file_name(series_name(card, hs), key, digits[hs], ext, day, keys[-1])
        stem = name[: -len(ext)]
        for n in range(1, 1000):
            target = name if n == 1 else f"{stem}+{n}{ext}"
            if target == rel:
                clean += 1
                break
            if target not in taken and target not in given:
                moves.append({"from": rel, "to": target, "volume": key, "special": hs, "duplicate": n > 1,
                              "torrent": held.get(rel)})
                break
        given.add(target)
    moved = {mv["from"] for mv in moves}
    left = {str(PurePosixPath(f).parent) for f in files if f not in moved}
    dirs = sorted({str(p) for mv in moves for p in PurePosixPath(mv["from"]).parents if str(p) != "."}
                  - {str(p) for d in left for p in [PurePosixPath(d), *PurePosixPath(d).parents]},
                  key=lambda d: -d.count("/"))
    return {"folder": folder, "moves": moves, "unmapped": unmapped, "clean": clean, "dirs": dirs, "duplicates": {}}


# ---------- Rows and their issues ----------

def save_row(card, lang, *, hs=False, monitored=None, user_id=None, query=""):
    """The series_monitor row of a magazine track, made or updated; returns its id."""
    ref = card["id"] + (HS if hs else "")
    title = series_name(card, hs) if hs else card["title"]
    names = aliases_of(card, query)
    with db() as con:
        row = con.execute("SELECT id FROM series_monitor WHERE kind = ? AND ref = ? AND lang = ?",
                          (KIND, ref, lang)).fetchone()
        if row:
            sid = row[0]
            con.execute("UPDATE series_monitor SET card = ?, names = ?, title = ?, folder = COALESCE(folder, ?) "
                        "WHERE id = ?", (json.dumps(card), json.dumps(names), title, folder_of(card["title"]), sid))
        else:
            sid = con.execute("INSERT INTO series_monitor (kind, ref, lang, title, query, monitored, card, names, "
                              "folder, user_id, added_at) VALUES (?,?,?,?,?,0,?,?,?,?,?)",
                              (KIND, ref, lang, title, query or card["title"], json.dumps(card), json.dumps(names),
                               folder_of(card["title"]), user_id, time.time())).lastrowid
        if monitored is not None:
            con.execute("UPDATE series_monitor SET monitored = ?, searched_at = 0, user_id = COALESCE(user_id, ?) "
                        "WHERE id = ?", (int(monitored), user_id, sid))
    return sid


def add_issues(sid, dated: dict, monitored: bool, source=None):
    """Issue rows for {key: ISO date or None}; a known date fills an empty one (or an expected one), and corrects
    one a year late ('Décembre-Janvier 2026' used to be read as December 2026)."""
    with db() as con:
        for key, day in dated.items():
            con.execute("INSERT OR IGNORE INTO series_volumes (series_id, number, monitored, release_date, source) "
                        "VALUES (?,?,?,?,?)", (sid, key, int(monitored), day, source))
            if day:
                con.execute("UPDATE series_volumes SET release_date = ?, source = CASE WHEN source LIKE 'expected:%' "
                            "THEN ? ELSE source END WHERE series_id = ? AND number = ? AND (release_date IS NULL OR "
                            "source LIKE 'expected:%' OR release_date = ?)",
                            (day, source, sid, key, f"{int(day[:4]) + 1}{day[4:]}"))


def known_issue_dates(info) -> dict:
    """{key: ISO date or None} of the issues an entry knows (cover month, else the feed item's date)."""
    out = {k: (parse_mag.first_day(mo) if mo else None) for k, mo in (info.get("known") or {}).items()}
    for k, item in (info.get("feed") or {}).items():
        out[k] = out.get(k) or item.get("date")
    return out


def set_expected(s, cadence_days):
    """The next issue as an 'expected' row (release_date: the expected day; source 'expected:<day it turns
    missing>'). Only for the main track of a followed magazine whose cadence is known."""
    vols = monitor.volume_rows(s["id"])
    dated = {v["number"]: v["release_date"] for v in vols if v["release_date"] and not far_ahead(v)
             and not str(v["source"] or "").startswith("expected:")}
    nxt = parse_mag.next_issue(dated, (s["card"] or {}).get("numbering") or parse_mag.NUMBER, cadence_days)
    with db() as con:
        con.execute("DELETE FROM series_volumes WHERE series_id = ? AND has_file = 0 AND source LIKE 'expected:%' "
                    "AND number != ?", (s["id"], nxt["key"] if nxt else -1))
        if nxt and nxt["key"] not in {v["number"] for v in vols if not str(v["source"] or "").startswith("expected:")}:
            con.execute("INSERT OR REPLACE INTO series_volumes (series_id, number, monitored, release_date, source) "
                        "VALUES (?,?,?,?,?)", (s["id"], nxt["key"], int(s["monitor_new"]), nxt["date"],
                                               f"expected:{nxt['missing_from']}"))
    return nxt


def expected_state(v, today):
    """monitor.volume_state's rule for an expected issue: 'unreleased' until half a cadence after its date."""
    src = str(v.get("source") or "")
    return src.startswith("expected:") and not v["has_file"] and src[len("expected:"):] > today


async def refresh(s):
    """monitor.HOOKS refresh: the issues in the folder (no reader needed: Lire named them), then the expected one."""
    m = core()
    card = s["card"] or {"title": s["title"], "numbering": None, "lang": s["lang"]}
    hs = s["ref"].endswith(HS)
    sh = m.shelf(KIND, s["lang"])
    folder = s["folder"] or folder_of(card["title"])
    found = {key: p for (h, key), p in (await asyncio.to_thread(scan, sh, folder, card)).items() if h == hs}
    with db() as con:
        was = dict(con.execute("SELECT file, number FROM series_volumes WHERE series_id = ? AND has_file = 1",
                               (s["id"],)).fetchall())
        con.execute("UPDATE series_volumes SET has_file = 0, file = NULL, fmt = NULL WHERE series_id = ?", (s["id"],))
        for key, path in found.items():
            old = was.get(str(path), key)
            if old != key and old not in found:  # its name is read better now: the row follows the file
                con.execute("UPDATE OR IGNORE series_volumes SET number = ?, release_date = ? WHERE series_id = ? AND "
                            "number = ?", (key, parse_mag.first_day(key) if key >= parse_mag.MONTH_KEY else None,
                                           s["id"], old))
                con.execute("DELETE FROM series_volumes WHERE series_id = ? AND number = ?", (s["id"], old))
            con.execute("INSERT OR IGNORE INTO series_volumes (series_id, number, monitored) VALUES (?,?,1)",
                        (s["id"], key))
            con.execute("UPDATE series_volumes SET has_file = 1, file = ?, fmt = ?, source = CASE WHEN source LIKE "
                        "'expected:%' THEN NULL ELSE source END WHERE series_id = ? AND number = ?",
                        (str(path), profiles.file_format(str(path)), s["id"], key))
        con.execute("UPDATE series_monitor SET folder = ?, refreshed_at = ? WHERE id = ?", (folder, time.time(), s["id"]))
    nxt = set_expected(s, card.get("cadence_set") or card.get("cadence_days")) if not hs and s["monitored"] else None
    return {"files": len(found), "dates": 0, "expected": nxt}


# ---------- Search and RSS (indexers) ----------

def expected_keys(s) -> set:
    """The expected issue, when monitored: taken as soon as it shows up, even before it is due."""
    return {v["number"] for v in monitor.volume_rows(s["id"]) if v["monitored"] and not v["has_file"]
            and str(v["source"] or "").startswith("expected:")}


def wanted_now(s, numbers=None, downloading=frozenset()):
    today = rc.today()
    states = {v["number"]: monitor.volume_state(v, s["monitored"], downloading, today) for v in monitor.volume_rows(s["id"])}
    if numbers is None:
        return {n for n, st in states.items() if st == "missing"} | (expected_keys(s) - set(downloading)), states
    return {n for n, st in states.items() if st in ("missing", "unmonitored") and n in numbers}, states


async def search(s, numbers=None, user=None, entry_=None):
    """monitor.HOOKS search: a free magazine reads its feed; the others search the indexers for missing issues.
    Issues the indexers show after the last known one are new: monitored when the magazine takes new issues."""
    now = time.time()
    if (s["card"] or {}).get("feed"):
        got = await feed_series(s, force=True)
        result = {"at": now, "grabbed": got, "upgraded": [], "review": [], "missing": [], "requested": False,
                  "error": None}
    else:
        entry_ = entry_ or await load(s["ref"], s["query"] or "", refresh=True, title=s["title"])
        prof, rps = profiles.profile(s["profile_id"], KIND), profiles.release_profiles(True)
        ok = monitor.acceptable(s, entry_["releases"], prof, rps, "Standard")
        top = latest(monitor.volume_rows(s["id"]))
        if not s["ref"].endswith(HS) and entry_["card"].get("numbering") == parse_mag.DAY:
            to_days(s, entry_["card"])
        if s["card"] and s["card"].get("siblings") != entry_["card"].get("siblings"):  # what the RSS pass goes by
            s["card"] = {**s["card"], "siblings": entry_["card"].get("siblings")}
            with db() as con:
                con.execute("UPDATE series_monitor SET card = ? WHERE id = ?", (json.dumps(s["card"]), s["id"]))
        if s["ref"].endswith(HS):  # the hors-série row learns its own numbers, never the main track's
            seen = {k: None for r in entry_["releases"] if not r.reject for k in r.volumes}
        else:
            seen = known_issue_dates(entry_["mag"]) if entry_.get("mag") else {}
        add_issues(s["id"], {k: d for k, d in seen.items() if parse_mag.order(k) > top}, s["monitor_new"])
        add_issues(s["id"], {k: d for k, d in seen.items() if parse_mag.order(k) <= top}, False)
        for v in monitor.volume_rows(s["id"]):  # a double issue learned a year late: its real date is known now
            if far_ahead(v) and not v["has_file"] and not v["grabbed_at"] and v["number"] not in seen \
                    and v["number"] - (10_000 if v["number"] >= parse_mag.DAY_KEY else 100) in seen:
                with db() as con:
                    con.execute("DELETE FROM series_volumes WHERE series_id = ? AND number = ?", (s["id"], v["number"]))
        downloading = (await monitor.downloading_map()).get((monitor.series_key(s), s["lang"]), set())
        missing, states = wanted_now(s, numbers, downloading)
        picks, review = choose(ok, missing, set(states), forced=numbers is not None, prof=prof, rps=rps)
        started, request = await monitor.grab(s, entry_, picks, user)
        grabbed = sorted({v for r, new in picks if r.title in started for v in new})
        with db() as con:
            for r, new in picks:
                if r.title in started:
                    con.executemany("UPDATE series_volumes SET grabbed_at = ?, source = ? WHERE series_id = ? AND "
                                    "number = ?", [(now, profiles.source_of(r), s["id"], n) for n in new])
        result = {"at": now, "grabbed": grabbed, "upgraded": [], "review": [
            {"title": r.title, "volumes": sorted(new)} for r, new in review][:5], "missing": sorted(missing - set(grabbed)),
            "requested": bool(request), "error": None}
        if grabbed and user is None:
            events.tell("grabbed", s["title"], ", ".join(label(s["card"], k, s["ref"].endswith(HS)) for k in grabbed), page_link(s),
                        users=[s["user_id"]], admins=True)
    with db() as con:
        con.execute("UPDATE series_monitor SET searched_at = ?, last_result = ? WHERE id = ?",
                    (now, json.dumps(result), s["id"]))
    return result


def latest(vols) -> int:
    """Where the last issue known stands (parse_mag.order); an expected one is not known yet, and one dated far ahead
    is a misreading: it must not hide the issues before it."""
    return max((parse_mag.order(v["number"]) for v in vols if not str(v["source"] or "").startswith("expected:")
                and not far_ahead(v)), default=0)


def far_ahead(v) -> bool:
    """True for an issue dated more than six months after the day it was grabbed (or today): no cover is that early."""
    if v["number"] < parse_mag.MONTH_KEY:
        return False
    at = date.fromtimestamp(v["grabbed_at"]) if v["grabbed_at"] else date.fromisoformat(rc.today())
    return (date.fromisoformat(parse_mag.first_day(v["number"])) - at).days > 183


def to_days(s, card):
    """A weekly followed when Lire filed magazines by month (before 3.1.0) goes by day from now on: its month rows
    without a file go, the files already there stay."""
    if (s["card"] or {}).get("numbering") != parse_mag.DATE:
        return
    s["card"] = {**s["card"], "numbering": parse_mag.DAY, "cadence_days": card.get("cadence_days")}
    with db() as con:
        con.execute("UPDATE series_monitor SET card = ? WHERE id = ?", (json.dumps(s["card"]), s["id"]))
        con.execute("DELETE FROM series_volumes WHERE series_id = ? AND has_file = 0 AND number < ?",
                    (s["id"], parse_mag.DAY_KEY))


def choose(ok, wanted, everything, forced=False, prof=None, rps=None):
    """(picks, review) like monitor.choose, over issue keys."""
    if not wanted or not ok:
        return [], []
    weight = (lambda r: profiles.weight(r, prof, rps)) if prof else None
    picks, _, _, _ = plan(ok, owned=(set(everything) | wanted) - wanted, weight=weight)
    out, review = [], []
    for r, keys in picks:
        new = keys & wanted
        if new:
            (out if forced or len(new) >= monitor.PACK_RATIO * len(keys) else review).append((r, new))
    return out, review


def rss_matches(s, raws, missing, top, prof, rps):
    """monitor.HOOKS rss: the latest uploads that are missing issues of this magazine, or new ones."""
    card = s["card"] or {}
    if card.get("feed"):
        return []
    hs = s["ref"].endswith(HS)
    toks = [alias_tokens(n) for n in s["names"] if n]
    siblings = known_siblings({"title": s["title"], **card}, base_ref(s["ref"]))
    releases = [parse_mag.analyse(r, toks, siblings, hs=hs, numbering=parse_mag.NUMBER if hs else card.get("numbering"))
                for r in raws]
    ok = monitor.acceptable(s, releases, prof, rps, "Standard")
    early = expected_keys(s)
    # its own idea of the last issue: `top` counts the expected one, and a weekly may come out a day before it
    vols = monitor.volume_rows(s["id"])
    last, known = latest(vols), {v["number"] for v in vols if not str(v["source"] or "").startswith("expected:")}
    new = {v for r in ok for v in r.volumes if s["monitor_new"] and parse_mag.order(v) > last and v not in known}
    wanted = {v for r in ok for v in r.volumes if v in missing or v in early} | new
    if new:
        dates = known_issue_dates({"known": parse_mag.known_dates(ok, parse_mag.NUMBER if hs else card.get("numbering"))})
        add_issues(s["id"], {v: dates.get(v) for v in new}, True)
    return choose(ok, wanted, {v for r in ok for v in r.volumes} | missing)[0]


# ---------- Free magazines: fetching issues ----------

def record_items(s, issues: dict, monitored_new: bool):
    """feed_items rows (the URL is the key: an issue is never fetched twice) and their issue rows."""
    with db() as con:
        top = con.execute("SELECT COALESCE(MAX(number), -1) FROM series_volumes WHERE series_id = ? AND (source IS "
                          "NULL OR source NOT LIKE 'expected:%')", (s["id"],)).fetchone()[0]
        for key, item in issues.items():
            con.execute("INSERT OR IGNORE INTO feed_items (url, series_id, number, status, size) VALUES (?,?,?,?,?)",
                        (item["url"], s["id"], key, "new", item.get("size") or 0))
    add_issues(s["id"], {k: i.get("date") for k, i in issues.items() if k > top}, monitored_new, "feed")
    add_issues(s["id"], {k: i.get("date") for k, i in issues.items() if k <= top}, False, "feed")


def place(files, sh, folder, card, key, day) -> list:
    """Move fetched files into the magazine folder under their issue name; returns their paths."""
    target_dir = sh["local"] / folder
    target_dir.mkdir(parents=True, exist_ok=True)
    out = []
    digits = parse_mag.width([key, *(k for (h, k) in scan(sh, folder, card) if not h)])
    for f in files:
        ext = ".tar.gz" if f.name.endswith(".tar.gz") else f.suffix.lower()
        dest = feeds._free(target_dir / parse_mag.file_name(series_name(card), key, digits, ext, day))
        f.rename(dest)
        out.append(dest)
    return out


async def feed_series(s, force=False, limit=feeds.PER_PASS) -> list:
    """Read a free magazine's feed when due (POLL_EVERY, or now when forced) and fetch up to `limit` monitored
    issues it lacks. Returns the issue keys fetched."""
    m = core()
    card = dict(s["card"])
    feed = card["feed"]
    sh = m.shelf(KIND, s["lang"])
    now = time.time()
    if force or now - (card.get("feed_at") or 0) >= feeds.POLL_EVERY:
        card["feed_at"] = now
        try:
            got = await feeds.read(feed, card.get("feed_etag", ""), card.get("feed_modified", ""))
            card.update(feed_etag=got.get("etag", ""), feed_modified=got.get("modified", ""), feed_error=None)
            if got["items"] is not None:
                record_items(s, feed_issues(got["items"], card.get("numbering") or parse_mag.NUMBER),
                             s["monitor_new"])
        except feeds.Refused as exc:
            card["feed_error"] = exc.code
            log.warning("feed %s: %s", feeds.safe(feed["url"]), exc.code)
        with db() as con:
            con.execute("UPDATE series_monitor SET card = ? WHERE id = ?", (json.dumps(card), s["id"]))
    if not s["monitored"]:
        return []
    with db() as con:
        todo = con.execute("SELECT f.url, f.number, v.release_date FROM feed_items f JOIN series_volumes v ON "
                           "v.series_id = f.series_id AND v.number = f.number WHERE f.series_id = ? AND v.monitored = 1"
                           " AND v.has_file = 0 AND (f.status = 'new' OR (f.status = 'failed' AND f.fetched_at < ?)) "
                           "ORDER BY f.number DESC LIMIT ?", (s["id"], now - FEED_RETRY, limit)).fetchall()
    fetched = []
    folder = s["folder"] or folder_of(card["title"])
    for url, key, day in todo:
        status = "done"
        try:
            files = await feeds.fetch_issue(url, sh["local"] / ".lire-feed", feed.get("convert"), key, card["title"])
            paths = place(files, sh, folder, card, key, day) if files else []
            if not paths:
                status = "refused:empty"
        except feeds.Refused as exc:
            status = f"refused:{exc.code}"
        except (httpx.HTTPError, OSError) as exc:
            log.warning("feed issue %s #%s: %r", s["title"], key, exc)
            status = "failed"
        with db() as con:
            con.execute("UPDATE feed_items SET status = ?, fetched_at = ? WHERE url = ?", (status, time.time(), url))
            if status == "done":
                con.execute("UPDATE series_volumes SET has_file = 1, file = ?, fmt = ?, source = 'feed', grabbed_at = ? "
                            "WHERE series_id = ? AND number = ?", (str(paths[0]), profiles.file_format(str(paths[0])),
                                                                     time.time(), s["id"], key))
        if status == "done":
            fetched.append(key)
    if fetched:
        await scan_readers(sh, folder)
        events.emit("imported", series=s["title"], volumes=fmt_volumes(set(fetched)), kind=KIND, lang=s["lang"],
                    ref=s["ref"], source="feed")
        events.tell("imported", s["title"], ", ".join(label(card, k) for k in sorted(fetched)), page_link(s),
                    users=[s["user_id"]])
    return fetched


def manual_guess(stem, found, title, sh, series=()):
    """manual_import.GUESSERS hook: (issue, series) a loose file's name gives, read by the magazine parser: the
    magazine whose title starts the name (its hors-série row for a hors-série), then its issue."""
    if not found:
        for s in series:
            if s["kind"] == KIND and s["lang"] == sh["lang"] and not s["ref"].endswith(HS) and s.get("card") and \
                    parse_mag.match_title(stem, [alias_tokens(a) for a in aliases_of(s["card"])])[0]:
                found = s
                break
    card = (found or {}).get("card") or {"title": title, "numbering": None, "lang": sh["lang"]}
    got = issue_from_name(stem, card, [alias_tokens(a) for a in aliases_of(card)], series_name(card, True))
    if not got:
        return None, found
    if got[0] and found and not found["ref"].endswith(HS):  # a hors-série: its own row
        found = next((s for s in series if s["ref"] == found["ref"] + HS and s["lang"] == found["lang"]), found)
    return got[1][0], found


def manual_plan(p, choice, src, t, sh, files, taken_here, held) -> None:
    """manual_import.PLANNERS hook: a file sent to a magazine takes its issue name, '<Title> #130 (2026-03).pdf', in
    the main track or the hors-série one; the issue is the one given, else what the file name says. A file with
    several issues ('N°130-131') keeps them all when the one given is among them."""
    folder, file = t["folder"], manual_import.plain(src)
    same = [r for r in rows(lang=sh["lang"]) if r["folder"] == folder]
    main_row = next((r for r in same if not r["ref"].endswith(HS)), None)
    card = (main_row or {}).get("card") or {"title": t["title"] or folder, "numbering": None, "lang": sh["lang"]}
    target_row = next((r for r in same if r["id"] == t.get("series_id")), None)
    hs = bool(target_row and target_row["ref"].endswith(HS))
    key = choice.volume or None
    found = issue_from_name(file.stem, card, [alias_tokens(a) for a in aliases_of(card)], series_name(card, True))
    if key is None and found:
        hs, key = hs or found[0], found[1][0]
    if not key:
        p["blocked"] = "no_volume"
        return
    keys = found[1] if found and key in found[1] else (key,)
    key = keys[0]
    p.update(volume=key, special=False, label=label(card, key, hs) + (f"-{keys[-1]}" if len(keys) > 1 else ""))
    existing = scan(sh, folder, card)
    day = None
    for r in same:
        if r["ref"].endswith(HS) == hs:
            day = next((v["release_date"] for v in monitor.volume_rows(r["id"]) if v["number"] == key), None) or day
    ext = file.suffix.lower()
    name = parse_mag.file_name(series_name(card, hs), key, parse_mag.width([*keys, *(k for (h, k) in existing if h == hs)]),
                               ext, day, keys[-1])
    folder_dir = sh["local"] / folder
    here = src.relative_to(folder_dir).as_posix() if folder_dir in src.parents else None
    owned = {path for (h, k), path in existing.items() if h == hs and k in keys and path != src}
    # a file that also holds an issue this one lacks is never set aside for it
    freed = {path for path in owned if all(h == hs and k in keys for (h, k), at in existing.items() if at == path)}
    p["replace"] = bool(choice.replace and freed)
    p["owned"] = sorted(path.relative_to(folder_dir).as_posix() for path in (freed if p["replace"] else owned))
    if owned and not (p["replace"] and freed == owned):
        p["warnings"].append("owned")
    taken = (set(files) - (set(p["owned"]) if p["replace"] else set())) | taken_here
    stem, target = name[: -len(ext)], name
    for n in range(1, 1000):
        target = name if n == 1 else f"{stem}+{n}{ext}"
        if target == here:
            p["clean"] = True
            break
        if target not in taken:
            break
    if target != name and not p["clean"]:
        p["warnings"].append("duplicate")
    taken_here.add(target)
    p["to"] = f"{folder}/{target}"
    hit = held.get(src)
    if hit and not p["clean"]:
        try:
            (folder_dir / target).relative_to(hit[2])
        except ValueError:
            p["blocked"] = "torrent_elsewhere"


async def scan_readers(sh, folder):
    import readers
    try:
        await core().ensure_library(sh)  # the Magazines library is made on first use
    except httpx.HTTPError as exc:
        log.warning("magazines library: %s", exc)
    for rd in readers.configured() or [readers.index()]:
        try:
            await rd.scan_folder(f"{rd.root(sh)}/{folder}")
        except httpx.HTTPError as exc:
            log.warning("%s scan of magazines/%s: %s", rd.name, folder, exc)


async def feeds_pass():
    """The 'magazine_feeds' loop: every followed free magazine, its feed read every POLL_EVERY and a few of its
    missing issues fetched each pass (a whole back catalogue arrives over a few passes)."""
    if _feed_lock.locked():
        return
    async with _feed_lock:
        for s in rows():
            if s["monitored"] and (s["card"] or {}).get("feed") and not s["ref"].endswith(HS):
                try:
                    if await monitor.shelf_lost(KIND, s["lang"]):  # its disk is away: nothing is known to be missing
                        continue
                    await feed_series(s)
                except Exception as exc:  # one broken feed must not stop the others
                    log.warning("feed %s: %r", s["title"], exc)


def kick(sid):
    """Fetch a free magazine's issues now rather than at the next pass."""
    async def run():
        async with _feed_lock:
            for s in monitor.series_rows("WHERE id = ?", (sid,)):
                try:
                    await feed_series(s, force=True, limit=feeds.PER_PASS)
                except Exception as exc:  # noqa: BLE001
                    log.warning("feed %s: %r", s["title"], exc)
    return asyncio.get_running_loop().create_task(run())


# ---------- Folders found on disk ----------

async def import_folders():
    """monitor.IMPORTERS hook: a folder of the magazine shelves no row knows becomes an (unfollowed) magazine."""
    m = core()
    if KIND not in kinds.enabled():
        return 0
    for lang in parse.LANGS:
        sh = m.shelf(KIND, lang)
        if not sh["local"].is_dir():
            continue
        known = {s["folder"] for s in rows(lang=lang)}
        for d in sorted(p for p in sh["local"].iterdir() if p.is_dir() and not p.name.startswith(".")):
            if d.name in known:
                continue
            card = {"id": f"m:{m.svc.slug(d.name) or 'magazine'}", "title": d.name, "aliases": [], "lang": lang,
                    "feed": None, "numbering": None, "cadence_days": None}
            if rows(card["id"], lang):
                continue
            names = [parse_mag.parse_name(p.stem) for p in d.iterdir() if p.is_file()]
            dated = sum(1 for n in names if n and n[1] >= parse_mag.MONTH_KEY)
            days = sum(1 for n in names if n and n[1] >= parse_mag.DAY_KEY)
            card["numbering"] = (parse_mag.NUMBER if not names or dated <= len(names) / 2 else
                                 parse_mag.DAY if days > dated / 2 else parse_mag.DATE)
            save_row(card, lang)
    return 0


# ---------- The page ----------

def page_link(s) -> str:
    """The page of a row: the magazine's, or for the hors-série row its own page ('<ref>:hs')."""
    return f"#/magazine/{s['ref']}?rlang={s['lang']}"


def issue_view(card, key, state, day=None, size=None, hs=False):
    return {"key": key, "label": label(card, key, hs), "state": state, "date": day, "size": size}


def gaps(keys, numbering) -> list:
    """Issues missing between the first and the last one known, shown as not found so a hole reads as a hole.
    Nothing when the holes outnumber half the known issues: the numbers are then more likely misread."""
    ks = sorted(k for k in keys if isinstance(k, int))
    if len(ks) < 2:
        return []
    have = set(ks)
    if numbering == parse_mag.DAY:  # a weekly skips weeks (double issues, holidays): a gap means nothing
        return []
    if numbering == parse_mag.DATE:
        out, (y, mo) = [], divmod(ks[0], 100)
        while True:
            y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
            k = y * 100 + mo
            if k >= ks[-1]:
                break
            if k not in have:
                out.append(k)
    else:
        out = [k for k in range(ks[0], ks[-1]) if k not in have] if ks[-1] - ks[0] < 2000 else []
    return out if len(out) <= max(3, len(ks) // 2) else []


def overdue(day: str, cadence_days, today: str) -> bool:
    """True once an expected issue is more than an issue and a half late (three weeks at least)."""
    late = (date.fromisoformat(today) - date.fromisoformat(day)).days
    return late > max(1.5 * (cadence_days or 30), 21)


def by_year(card, issues):
    groups: dict = {}
    for i in issues:
        if i["key"] >= parse_mag.MONTH_KEY:
            year = parse_mag.cover_month(i["key"]) // 100
        else:
            year = int(i["date"][:4]) if i["date"] else None
        groups.setdefault(year, []).append(i)
    return [{"year": y, "issues": sorted(v, key=lambda i: parse_mag.order(i["key"]))}
            for y, v in sorted(groups.items(), key=lambda kv: (kv[0] is None, -(kv[0] or 0)))]


async def view(ref, lang, query, user, refresh=False) -> dict:
    """A magazine's page, or with '<ref>:hs' the page of its hors-série: each track has its own issues, its own
    'get back issues' (count and size) and links to the other one."""
    m = core()
    hs_page = ref.endswith(HS)
    ref = base_ref(ref)
    e = await load(ref, query, refresh)
    card, info = e["card"], e["mag"]
    lang = m.pick_lang(lang or card.get("lang") or "fr")
    sh = m.shelf(KIND, lang)
    s = next(iter(rows(ref, lang)), None)
    hs_row = next(iter(rows(ref + HS, lang)), None)
    folder = (s or {}).get("folder") or e["folder"]
    on_disk = await asyncio.to_thread(scan, sh, folder, card)
    today = rc.today()
    dl = await monitor.downloading_map()
    tracks = []
    for hs, row, ent in ((False, s, e), (True, hs_row, m.cache.get(kinds.get(KIND).cache_key(ref + HS)))):
        vols = {v["number"]: v for v in monitor.volume_rows(row["id"])} if row else {}
        owned = {k for (h, k) in on_disk if h == hs} | {k for k, v in vols.items() if v["has_file"]}
        busy = dl.get((kinds.tag(KIND, ref + (HS if hs else "")), lang), set()) - owned
        dates = {} if hs else known_issue_dates(info)
        dates.update({k: v["release_date"] for k, v in vols.items() if v["release_date"]})
        releases = [r for r in (ent or {}).get("releases", []) if lang in r.langs and r.info_hash not in m.failed_hashes()]
        picks, covered, dead, size = plan(releases, owned | busy)
        free_issues = (info.get("feed") or {}) if not hs else {}
        issues = []
        keys = set(dates) | set(vols) | owned | busy | covered | set(free_issues)
        holes = set() if hs else set(gaps(keys, card.get("numbering") or parse_mag.NUMBER))
        last_day = None
        for key in sorted(keys | holes):
            v = vols.get(key)
            day = dates.get(key) or (v or {}).get("release_date")
            if key in holes:  # a hole takes the date of the issue before it, for its year
                issues.append({**issue_view(card, key, "missing", last_day, hs=hs), "hole": True})
                continue
            last_day = day or last_day
            if key in owned:
                state = "owned"
            elif key in busy:
                state = "downloading"
            elif v and expected_state(v, today):
                state = "expected"
            elif key in covered or key in free_issues:
                state = "planned"
            elif key in dead:
                state = "dead"
            else:
                state = "missing"
            issues.append(issue_view(card, key, state, day, (free_issues.get(key) or {}).get("size"), hs))
        tracks.append({"issues": issues, "picks": picks, "size": size, "row": row})
    main_t, hs_t = tracks
    page_t, row = (hs_t, hs_row) if hs_page else (main_t, s)
    # hors-série are numbered on their own and come out when they come out
    tcard = {**card, "numbering": parse_mag.NUMBER, "cadence_days": None} if hs_page else card
    numbering = tcard.get("numbering") or parse_mag.NUMBER
    back = [i for i in page_t["issues"] if i["state"] == "planned"]  # this track only: the other has its own page
    if info.get("feed") is not None and not hs_page:
        sizes = [i["size"] for i in back if i["size"]]
        back_size = round(sum(sizes) / len(sizes) * len(back)) if sizes else 0
    else:
        back_size = page_t["size"]
    known = [i for i in page_t["issues"] if i["state"] != "expected"]
    expected = next((i for i in page_t["issues"] if i["state"] == "expected"), None)
    if not expected and card.get("cadence_days") and not hs_page:  # hors-série come out when they come out
        dated = {i["key"]: i["date"] for i in known if i["date"] and not i.get("hole")}
        nxt = parse_mag.next_issue(dated, numbering, card["cadence_days"])
        if nxt and nxt["key"] not in {i["key"] for i in known}:
            expected = issue_view(card, nxt["key"], "expected", nxt["date"])
    quiet = None
    if expected and overdue(expected["date"], card.get("cadence_days"), today):
        # long past its date: the sources have stopped, no point in promising it soon
        expected, quiet = None, max((i for i in known if not i.get("hole")), key=lambda i: parse_mag.order(i["key"]),
                                    default=None)
    states = {i["state"] for i in known}
    unshared = (info.get("feed") is None and "dead" in states and not states & {"planned", "downloading"})
    summary = parse_mag.summary({i["key"]: i["date"] for i in known if not i.get("hole")}, numbering,
                                None if hs_page else card.get("cadence_days"), card.get("lang") or lang)
    summary.update(first_label=label(card, summary["first"], hs_page) if summary["first"] is not None else None,
                   last_label=label(card, summary["last"], hs_page) if summary["last"] is not None else None)
    import readers
    rd = readers.for_user(user)
    # a magazine without a Wikidata page is known by its name alone: the language asked for says which one it is
    stand = await newsstand.lookup(aliases_of(card, query), lang if ref.startswith("m:") else card.get("lang") or lang)
    return {
        "ref": ref + HS if hs_page else ref, "kind": KIND, "lang": lang, "card": {
            **{k: tcard.get(k) for k in ("publisher", "issn", "website", "lang", "numbering", "cadence_days")},
            "title": series_name(card, True) if hs_page else card.get("title"),
            "cover": newsstand.cover_url(stand), "logo": logo_url(card, ref), "about": card.get("about")},
        "source": "free" if info.get("feed") is not None and not hs_page else "indexers",
        "feed": (card.get("feed") or {}).get("url") if user and user["role"] == "admin" and not hs_page else None,
        "feed_error": (s or {}).get("card", {}).get("feed_error") if s and s.get("card") and not hs_page else None,
        "cadence_source": None if hs_page else info.get("cadence_source"), "summary": summary,
        "years": by_year(tcard, known + ([expected] if expected else [])), "expected": expected,
        # nobody shares any issue Lire lacks; the last issue seen when the sources went quiet
        "unshared": unshared, "quiet": quiet,
        # the main page links to the hors-série page (a quiet link, not a second button), and back
        "hs_link": {"ref": ref + HS, "count": len(hs_t["issues"])} if hs_t["issues"] and not hs_page else None,
        "parent": {"ref": ref, "title": card.get("title")} if hs_page else None,
        "follow": {"id": row["id"], "monitored": row["monitored"]} if row and row["monitored"] else None,
        "series_id": row["id"] if row else None,
        "back": {"count": len(back), "size": back_size},  # this page's track only
        "found": len([r for r in e["releases"] if r.reject != "wrong_category"]),
        "can_edit": monitor.can_edit(user) if user else False, "folder": folder, "shelf": sh["library"],
        "reader": {"name": rd.name, "label": rd.label},
    }


# ---------- API ----------

def refused(exc) -> str:
    """The reason a feed was refused, in the person's language."""
    key = f"feed_{exc.code}"
    try:
        return tr("feed_refused", why=tr(key))
    except KeyError:
        return tr("feed_refused", why=tr("feed_other"))


def entry_or_409(ref):
    e = core().cache.get(kinds.get(KIND).cache_key(ref))
    if not e:
        raise HTTPException(409, tr("reload_page"))
    return e


def logo_url(card, ref) -> str | None:
    return f"/api/magazines/logo?id={quote(ref)}" if (card or {}).get("logo") else None


def title_key(title: str) -> tuple:
    return newsstand.loose(parse.tokens(title or ""))


@router.get("/api/magazines/home")
async def home(request: Request, lang: str = ""):
    """The search tab: the magazines followed, what is trending on the indexers, the free ones."""
    followed = []
    for s in rows():
        if s["monitored"] and not s["ref"].endswith(HS):
            card = s["card"] or {"title": s["title"]}
            stand = await newsstand.lookup(aliases_of(card), card.get("lang") or s["lang"])
            followed.append({"ref": s["ref"], "title": s["title"], "lang": s["lang"], "free": bool(card.get("feed")),
                             "cover": newsstand.cover_url(stand), "logo": logo_url(card, s["ref"])})
    mine, titles = {f["ref"] for f in followed}, {title_key(f["title"]) for f in followed}
    newsstand.used()
    saved = newsstand.saved_trends()
    if not saved["at"]:
        newsstand.start_build()
    trends = []
    for t in saved["items"]:
        entry = (await newsstand.index(t["id"][:2]))["entries"].get(t["id"])
        trends.append({"ref": f"m:{core().svc.slug(t['title']) or 'magazine'}", "cover": newsstand.cover_url(entry),
                       **{k: t[k] for k in ("title", "lang", "shelf", "issue")}, "followed": title_key(t["title"]) in titles})
    return {"trends": trends, "building": newsstand.building(),
            "free": [{"ref": p["ref"], "title": p["title"], "publisher": p["publisher"], "lang": p["lang"],
                      "about": p["about"], "followed": p["ref"] in mine} for p in FREE_PICKS],
            "followed": followed, "can_add_feed": request.state.user["role"] == "admin"}


def merge_found(candidates, stand) -> list:
    """Wikidata's candidates and the titles on sale, one card per title: the Wikidata item keeps its facts and takes
    the cover; those with a cover come first."""
    out, by_title = [], {}
    for e in stand:
        card = {"ref": f"m:{core().svc.slug(e['title']) or 'magazine'}", "title": e["title"], "lang": e["lang"],
                "publisher": None, "cadence_days": None, "issn": [], "cover": newsstand.cover_url(e)}
        by_title[(title_key(e["title"]), e["lang"])] = card
        out.append(card)
    for c in candidates:
        facts = {k: c.get(k) for k in ("ref", "publisher", "cadence_days", "issn")}
        same = [card for (key, lang), card in by_title.items() if key == title_key(c["title"]) and
                c.get("lang") in (None, lang) and card["ref"].startswith("m:")]
        if same:
            same[0].update(facts)
        elif (c["title"] or "").strip():  # Wikidata may know it without a name in our languages
            out.append({**facts, "title": c["title"], "lang": c.get("lang"), "cover": None})
    return out


@router.get("/api/magazines/search")
async def find(q: str, request: Request, lang: str = ""):
    """Add by name: the titles on sale and the Wikidata candidates of that name, and what the indexers hold."""
    q = q.strip()[:120]
    if len(q) < 2:
        raise HTTPException(400, tr("two_letters"))
    m = core()
    wlang = lang if lang in ("fr", "en") else "fr"
    found, raws, stand = await asyncio.gather(wikidata.search(q, wlang), indexer_search([q]), newsstand.suggest(q),
                                              return_exceptions=True)
    candidates = [] if isinstance(found, BaseException) or found is None else found
    out = {"query": q, "candidates": merge_found(candidates[:8], [] if isinstance(stand, BaseException) else stand),
           "free": [{"ref": p["ref"], "title": p["title"]} for p in FREE_PICKS
                    if parse.fold(q) in parse.fold(p["title"])],
           "wikidata_down": found is None or isinstance(found, BaseException),
           "indexers_down": isinstance(raws, BaseException), "summary": None, "slug": f"m:{m.svc.slug(q) or 'magazine'}"}
    if not isinstance(raws, BaseException):
        same = [c for c in out["candidates"] if title_key(c["title"]) == title_key(q)]
        card = {"title": q, "aliases": [], "lang": None,
                "cadence_days": next((c["cadence_days"] for c in same if c["cadence_days"]), None)}
        info, main, extra = analyse_all(raws, [q], [alias_tokens(c["title"]) for c in candidates
                                                   if " ".join(alias_tokens(c["title"])) != " ".join(alias_tokens(q))],
                                        card)
        dated = {k: parse_mag.first_day(mo) if mo else None for k, mo in info["known"].items()}
        s = parse_mag.summary(dated, info["numbering"], info["cadence_days"], info["lang"])
        # two magazines of that name: the one whose issues are found comes first
        out["candidates"].sort(key=lambda c: (c not in same, c in same and c["lang"] != s["lang"]))
        if s["count"]:
            s.update(first_label=label(info, s["first"]), last_label=label(info, s["last"]), hs=len(extra))
            out["summary"] = s
    return out


@router.get("/api/magazines/logo")
async def one_logo(id: str):  # noqa: A002  (the query parameter's name)
    return await logo(id)


@router.get("/api/magazines/{ref}")
async def magazine(ref: str, request: Request, q: str = "", rlang: str = "", refresh: bool = False):
    m = core()
    try:
        return await view(ref, rlang, q.strip()[:120], request.state.user, refresh)
    except m.svc.ProwlarrDown:
        raise
    except feeds.Refused as exc:
        raise HTTPException(502, refused(exc)) from exc
    except httpx.HTTPError as exc:
        raise m.ServiceDown("search_down", exc) from exc


class FollowIn(BaseModel):
    lang: str = Field(default="", max_length=8)
    query: str = Field(default="", max_length=120)
    back: bool | None = None  # None: the default (a free magazine's whole back catalogue, else new issues only)


@router.post("/api/magazines/{ref}/follow")
async def follow(ref: str, body: FollowIn, request: Request):
    """Follow a magazine: its new issues from now on, and for a free magazine its whole back catalogue."""
    user = request.state.user
    if not monitor.can_edit(user):
        raise HTTPException(403, tr("follow_needs_trust"))
    hs_page = ref.endswith(HS)  # followed from the hors-série page: its back issues are the hors-série ones
    ref = base_ref(ref)
    e = entry_or_409(ref)
    m = core()
    card, info = e["card"], e["mag"]
    lang = m.pick_lang(body.lang or card.get("lang") or "fr")
    free = info.get("feed") is not None
    back = free if body.back is None else body.back
    main_back, hs_back = (False, back) if hs_page else (back, False)
    if card.get("numbering") == parse_mag.DAY:
        for s in rows(ref, lang):
            to_days(s, card)
    sid = save_row(card, lang, monitored=True, user_id=user["id"], query=body.query)
    issues = known_issue_dates(info)
    add_issues(sid, issues, main_back, "feed" if free else None)
    if main_back:
        with db() as con:
            con.execute("UPDATE series_volumes SET monitored = 1 WHERE series_id = ? AND has_file = 0", (sid,))
    hs_e = m.cache.get(kinds.get(KIND).cache_key(ref + HS))
    if hs_e and hs_e["releases"]:
        hid = save_row(card, lang, hs=True, monitored=True, user_id=user["id"], query=body.query)
        add_issues(hid, {k: None for r in hs_e["releases"] for k in r.volumes}, hs_back)
        if hs_back:
            with db() as con:
                con.execute("UPDATE series_volumes SET monitored = 1 WHERE series_id = ? AND has_file = 0", (hid,))
    s = monitor.one_series(sid)
    if free:
        record_items(s, info["feed"], True)
        if main_back:
            with db() as con:
                con.execute("UPDATE series_volumes SET monitored = 1 WHERE series_id = ? AND has_file = 0", (sid,))
    await refresh(monitor.one_series(sid))
    if free:
        kick(sid)
    return {"follow": {"id": sid, "monitored": True}, "back": back}


class LangIn(BaseModel):
    lang: str = Field(default="", max_length=8)


@router.post("/api/magazines/{ref}/unfollow")
async def unfollow(ref: str, body: LangIn, request: Request):
    if not monitor.can_edit(request.state.user):
        raise HTTPException(403, tr("follow_needs_trust"))
    m = core()
    ref = base_ref(ref)
    with db() as con:
        con.execute("UPDATE series_monitor SET monitored = 0 WHERE kind = ? AND ref IN (?, ?) AND lang = ?",
                    (KIND, ref, ref + HS, m.pick_lang(body.lang)))
    return {"follow": None}


@router.post("/api/magazines/{ref}/back")
async def back_issues(ref: str, body: LangIn, request: Request):
    """'Get back issues' of one track: every known issue of the magazine ('<ref>') or of its hors-série
    ('<ref>:hs') the shelf lacks, never the other track's. A member waiting on approval asks for them instead."""
    import features
    m = core()
    user = request.state.user
    track = ref  # '<ref>' or '<ref>:hs'
    ref = base_ref(ref)
    e = entry_or_409(ref)
    lang = m.pick_lang(body.lang or e["card"].get("lang") or "fr")
    free = e["mag"].get("feed") is not None and track == ref
    if features.needs_approval(user) and user["role"] != "admin":
        if free:
            raise HTTPException(403, tr("follow_needs_trust"))
        te = entry_or_409(track)
        picks, _, _, _ = plan([r for r in te["releases"] if lang in r.langs])
        keys = {id(r): k for k, r in te["by_key"].items()}
        return features.hold(te, [keys[id(r)] for r, _ in picks if id(r) in keys], user, lang) or {"request": None}
    rows_now = rows(track, lang)
    if not rows_now or not rows_now[0]["monitored"]:
        return await follow(track, FollowIn(lang=lang, back=True), request)
    with db() as con:
        con.execute("UPDATE series_volumes SET monitored = 1 WHERE has_file = 0 AND (source IS NULL OR source NOT LIKE "
                    "'expected:%') AND series_id = ?", (rows_now[0]["id"],))
        con.execute("UPDATE series_monitor SET searched_at = 0 WHERE id = ?", (rows_now[0]["id"],))
    if free:
        kick(rows_now[0]["id"])
    else:
        asyncio.get_running_loop().create_task(_search_quietly(monitor.one_series(rows_now[0]["id"])))
    return {"back": True}


async def _search_quietly(s):
    try:
        await search(s)
    except Exception as exc:  # noqa: BLE001  the Wanted loop tries again
        log.warning("magazine search %s: %r", s["title"], exc)


class Corrections(BaseModel):
    lang: str = Field(default="", max_length=8)
    numbering: str | None = Field(default=None, pattern="^(number|date|day)$")
    cadence_days: int | None = Field(default=None, ge=0, le=400)
    magazine_lang: str | None = Field(default=None, max_length=8)


@router.post("/api/magazines/{ref}/corrections")
async def corrections(ref: str, body: Corrections, request: Request):
    """Advanced: what Lire inferred, corrected by hand (numbering, cadence, language). 0 or null clears it."""
    if not monitor.can_edit(request.state.user):
        raise HTTPException(403, tr("follow_needs_trust"))
    ref = base_ref(ref)
    e = entry_or_409(ref)
    card = dict(e["card"])
    for key, value in (("numbering_set", body.numbering), ("cadence_set", body.cadence_days),
                       ("lang_set", body.magazine_lang)):
        if value is not None:
            card[key] = value or None
    m = core()
    for s in rows(ref) + rows(ref + HS):
        with db() as con:
            con.execute("UPDATE series_monitor SET card = ? WHERE id = ?",
                        (json.dumps({**card, "id": s["ref"]} if s["ref"].endswith(HS) else card), s["id"]))
    m.cache.pop(kinds.get(KIND).cache_key(ref), None)
    return {"ok": True}


class FeedIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    title: str = Field(default="", max_length=120)
    lang: str = Field(default="", max_length=8)


@router.post("/api/admin/magazines/feed/preview")
async def feed_preview(body: FeedIn):
    """'Add a free magazine by its feed address': what the address gives, before anything is saved."""
    try:
        got = await read_feed({"feed": {"url": body.url.strip(), "mode": "auto"}})
    except feeds.Refused as exc:
        raise HTTPException(400, refused(exc)) from exc
    issues = got["issues"]
    sizes = [i["size"] for i in issues.values() if i.get("size")]
    return {"title": got["title"], "mode": got["mode"], "count": len(issues), "numbering": got["numbering"],
            "first": min(issues, default=None), "last": max(issues, default=None),
            "size": round(sum(sizes) / len(sizes) * len(issues)) if sizes else 0}


@router.post("/api/admin/magazines/feed")
async def feed_add(body: FeedIn, request: Request):
    """Save a free magazine from its feed address and follow it (its whole back catalogue)."""
    m = core()
    url = body.url.strip()
    try:
        got = await read_feed({"feed": {"url": url, "mode": "auto"}}, sizes=False)
    except feeds.Refused as exc:
        raise HTTPException(400, refused(exc)) from exc
    title = (body.title.strip() or got["title"] or feeds.safe(url).split("/")[2])[:120]
    ref = f"m:{m.svc.slug(title) or 'magazine'}"
    lang = m.pick_lang(body.lang or "en")
    card = {"id": ref, "title": title, "aliases": [], "publisher": None, "issn": [], "website": None, "logo": None,
            "lang": lang, "feed": {"url": url, "mode": got["mode"]}, "numbering": got["numbering"],
            "cadence_days": None}
    save_row(card, lang)
    m.cache.pop(kinds.get(KIND).cache_key(ref), None)
    await load(ref, title, refresh=True)
    await follow(ref, FollowIn(lang=lang, back=True), request)
    return {"ref": ref, "lang": lang}


@router.get("/api/magazines/{ref}/logo")  # its address before 3.1.0
async def logo(ref: str):
    """A magazine's Wikimedia Commons logo, cached as WebP (only the logo its card names: never an open proxy)."""
    m = core()
    ref = base_ref(ref)
    card = next((s["card"] for s in rows(ref) if s["card"]), None)
    if not card:
        hit = m.cache.get(kinds.get(KIND).cache_key(ref))
        card = hit["card"] if hit else None
    url = (card or {}).get("logo") or ""
    if not url or (PurePosixPath(url.split("://", 1)[-1]).parts or [""])[0] not in LOGO_HOSTS:
        raise HTTPException(404)
    path = m.COVER_DIR / f"mag-{m.svc.slug(ref)}.webp"
    if not path.exists():
        try:
            data = await feeds.fetch_picture(url, LOGO_HOSTS)
            thumb = await asyncio.to_thread(m.make_thumbnail, data)
        except (feeds.Refused, httpx.HTTPError, OSError, ValueError) as exc:
            raise HTTPException(404) from exc
        m.COVER_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(thumb)
        tmp.replace(path)
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "public, max-age=2592000"})


# ---------- Wiring ----------

def calendar_label(s, v) -> dict:
    """releases_calendar.LABELS hook: how an issue reads in the calendar, and whether it is only expected."""
    return {"label": label(s["card"], v["number"], s["ref"].endswith(HS)), "expected": str(v["source"] or "").startswith("expected:")}


LOOP_PLAN = {"magazine_feeds": (feeds_pass, 600, 7200, 120)}
monitor.HOOKS[KIND] = {"refresh": refresh, "search": search, "rss": rss_matches}
monitor.IMPORTERS.append(import_folders)
tidy.PLANNERS[KIND] = tidy_plan
rc.LABELS[KIND] = calendar_label
kinds.LABELERS[KIND] = number_label
manual_import.PLANNERS[KIND] = manual_plan
manual_import.GUESSERS[KIND] = manual_guess
