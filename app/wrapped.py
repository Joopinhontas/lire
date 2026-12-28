"""A reader's year in review, from their own progress in Kavita or Komga: pages, volumes and series, genres, the busiest month,
the first and last read. Computed on demand for the current or the previous year and kept a few hours."""
import asyncio
import time
from collections import Counter

import features
import httpx
from fastapi import APIRouter, HTTPException, Request
from i18n import tr

router = APIRouter()

WRAPPED_TTL = 3 * 3600
LOOSE = -100000  # Kavita's volume number for chapters that belong to no volume
SPECIAL = 100000  # and for specials
_cache: dict[tuple[int, int, str], tuple[float, dict]] = {}


def years(now=None):
    """Years a reader can look back on: this one and the previous one. January defaults to the year just ended."""
    t = time.gmtime(now)
    return {"default": t.tm_year - 1 if t.tm_mon == 1 else t.tm_year, "allowed": [t.tm_year, t.tm_year - 1]}


def stamp_in(stamp, year):
    return len(stamp) >= 7 and stamp[:4] == str(year) and stamp[4] == "-"


def numbered(v):
    number = v.get("minNumber") or 0
    return number if 0 < number < SPECIAL else None


def wrap(year, items):
    """items: (series, volumes, genres) for each series the reader touched, volumes as Kavita returns them.

    shortcut: Kavita keeps one progress date per chapter (the last one), so a chapter counts in the year it was last
    read and a reread moves it; Kavita's reading history would be exact but needs the reader's Kavita user id."""
    pages, months = 0, [0] * 12
    volumes_done = chapters_done = started = finished = 0
    read_series, events = [], []
    for s, vols, genres in items:
        stamps, series_pages, series_volumes = [], 0, 0
        for v in vols:
            loose = (v.get("minNumber") or 0) <= LOOSE
            chapters = v.get("chapters") or []
            last = ""
            for c in chapters:
                read, when = c.get("pagesRead") or 0, c.get("lastReadingProgressUtc") or ""
                if not read:
                    continue
                stamps.append(when)
                last = max(last, when)
                if not stamp_in(when, year):
                    continue
                pages += read
                series_pages += read
                months[int(when[5:7]) - 1] += read
                events.append((when, s, v))
                if loose and read >= (c.get("pages") or 0) > 0:
                    chapters_done += 1
            done = bool(chapters) and all(0 < (c.get("pages") or 0) <= (c.get("pagesRead") or 0) for c in chapters)
            if not loose and done and stamp_in(last, year):
                volumes_done += 1
                series_volumes += 1
        if not series_pages:
            continue
        started += stamp_in(min(stamps), year)  # nothing in this series was read before this year
        finished += bool(s.get("pages")) and (s.get("pagesRead") or 0) >= s["pages"] and stamp_in(max(stamps), year)
        read_series.append({"s": s, "pages": series_pages, "volumes": series_volumes, "genres": genres,
                            "owned": sum(1 for v in vols if numbered(v))})
    if not pages:
        return {"year": year, "empty": True}

    def series_view(r):
        return {"id": r["s"]["id"], "name": r["s"]["name"], "cover": features.cover_url(r["s"]), "pages": r["pages"],
                "volumes": r["volumes"], "owned": r["owned"]}

    def moment(event):
        when, s, v = event
        return {"id": s["id"], "name": s["name"], "cover": features.cover_url(s), "date": when[:10], "volume": numbered(v)}

    top = max(read_series, key=lambda r: (r["pages"], r["volumes"]))
    longest = max(read_series, key=lambda r: (r["owned"], r["pages"]))
    weights = Counter()
    for r in read_series:
        for g in dict.fromkeys(r["genres"]):
            weights[g] += r["pages"]
    total = sum(weights.values())
    busiest = max(range(12), key=lambda i: months[i])
    events.sort(key=lambda e: e[0])
    return {"year": year, "empty": False, "pages": pages, "volumes": volumes_done, "chapters": chapters_done,
            "series": len(read_series), "started": started, "finished": finished,
            "top": series_view(top), "longest": series_view(longest) if longest is not top else None,
            "genres": [{"name": g, "share": round(100 * n / total)} for g, n in weights.most_common(3)],
            "months": months, "busiest": {"month": busiest + 1, "pages": months[busiest]},
            "first": moment(events[0]), "last": moment(events[-1])}


async def genres_of(series, user):
    """Genres of each series in its reader; none when it has none or refuses (the genres card is skipped then)."""
    import readers
    gate = asyncio.Semaphore(6)

    async def one(s):
        async with gate:
            rd = readers.get(s.get("reader"))
            try:
                meta = await rd.metadata(s["id"], readers.key_of(user, rd))
            except httpx.HTTPError:
                return []
            return [g["title"] for g in meta.get("genres") or [] if g.get("title")]

    return await asyncio.gather(*(one(s) for s in series))


@router.get("/api/wrapped")
async def wrapped(request: Request, year: int = 0):
    user, span = request.state.user, years()
    year = year or span["default"]
    if year not in span["allowed"]:
        raise HTTPException(400, tr("wrapped_year"))
    rd = features.reader_of(user)
    if not features.linked(user):
        return {"available": False, "reason": f"no_{rd.name}", "years": span}
    who = (user["id"], year, rd.name, features.reader_of(user, "book").name)
    hit = _cache.get(who)
    if hit and time.time() - hit[0] < WRAPPED_TTL:
        return {"available": True, "years": span, **hit[1]}
    try:
        data = await features.overview(user)
        touched = [(s, st["volumes"]) for s, _, _, st in data["touched"]
                   if any(stamp_in(c.get("lastReadingProgressUtc") or "", year)
                          for v in st["volumes"] for c in v.get("chapters") or [])]
        genres = await genres_of([s for s, _ in touched], user)
    except httpx.HTTPError as exc:
        rd = exc.reader
        unlinked = await features.core().forget_refused_key(user, rd, exc)
        return {"available": False, "reason": f"no_{rd.name}" if unlinked else f"{rd.name}_down", "years": span}
    result = wrap(year, [(s, vols, g) for (s, vols), g in zip(touched, genres)])
    _cache[who] = (time.time(), result)
    return {"available": True, "years": span, **result}
