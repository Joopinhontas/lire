"""What stands next to a series: its universe (prequel, sequel, spin-off...) and what its readers recommend, both from
AniList, with what Lire already has of each.

The links hardly ever change: they are kept a week in memory and asked once for everyone. What Lire has of them is
looked up at each visit. The series page asks when the reader comes near the end of it, and does without on error."""
import asyncio
import time

import httpx
from fastapi import APIRouter, Request

import anilist
import upstream

router = APIRouter()

KEPT = 7 * 86400
KEEP = 500  # series whose links are kept
PAUSE = 60  # seconds without a question to AniList after it failed, unless it says how long itself
UNIVERSE_MAX, SIMILAR_MAX = 12, 12
# The links worth a place, in the order somebody reads them. AniList has others: a shared character, an adaptation...
UNIVERSE = ("PREQUEL", "PARENT", "SEQUEL", "SIDE_STORY", "SPIN_OFF", "ALTERNATIVE")
FORMATS = ("MANGA", "ONE_SHOT")

ENTRY = "id type format status volumes isAdult synonyms title { romaji english } startDate { year } coverImage { extraLarge large color }"
QUERY = f"""query ($id: Int) {{ Media(id: $id, type: MANGA) {{
  relations {{ edges {{ relationType(version: 2) node {{ {ENTRY} }} }} }}
  recommendations(sort: RATING_DESC, perPage: 25) {{ nodes {{ rating mediaRecommendation {{ {ENTRY} }} }} }} }} }}"""

_links: dict[int, tuple[float, dict]] = {}
_asking: dict[int, asyncio.Future] = {}
_pause = 0.0  # no question to AniList before this time


def core():
    import main
    return main


def shown(m):
    return bool(m) and m.get("type") == "MANGA" and m.get("format") in FORMATS and not m.get("isAdult")


def entry(m, **extra):
    card = core().svc.anilist_card(m)
    card["title"] = " ".join((card["title"] or "").split())  # some come with a line break
    return {**{k: card[k] for k in ("id", "title", "romaji", "synonyms", "format", "status", "volumes", "year", "cover")}, **extra}


def cut(universe):
    """A long universe without its single chapters first: nobody sells them on their own. The order stays."""
    kept = sorted(universe, key=lambda e: e["format"] == "ONE_SHOT")[:UNIVERSE_MAX]
    return [e for e in universe if e in kept]


def sort_out(anilist_id, media):
    """{universe, similar} from AniList's answer: manga only, nothing twice, never the series itself."""
    seen, universe, similar = {anilist_id}, [], []
    edges = [e for e in (media.get("relations") or {}).get("edges") or []
             if e and e.get("relationType") in UNIVERSE and shown(e.get("node"))]
    edges.sort(key=lambda e: (UNIVERSE.index(e["relationType"]), (e["node"].get("startDate") or {}).get("year") or 9999))
    for e in edges:
        if e["node"]["id"] not in seen:
            seen.add(e["node"]["id"])
            universe.append(entry(e["node"], relation=e["relationType"]))
    for r in (media.get("recommendations") or {}).get("nodes") or []:
        m = (r or {}).get("mediaRecommendation")
        if shown(m) and (r.get("rating") or 0) > 0 and m["id"] not in seen:
            seen.add(m["id"])
            similar.append(entry(m))
    return {"universe": cut(universe), "similar": similar[:SIMILAR_MAX]}


def keep(anilist_id, found):
    _links.pop(anilist_id, None)
    _links[anilist_id] = (time.time(), found)
    while len(_links) > KEEP:
        _links.pop(next(iter(_links)))
    return found


async def fetch(anilist_id):
    global _pause
    try:
        media = (await core().svc.anilist(QUERY, {"id": anilist_id})).get("Media") or {}
    except httpx.HTTPError as exc:
        answer = exc.response if isinstance(exc, httpx.HTTPStatusError) else None
        if answer is not None and answer.status_code == 404:  # no such series
            return keep(anilist_id, sort_out(anilist_id, {}))
        _pause = time.time() + max(PAUSE, answer is not None and upstream.retry_after(answer) or 0)
        raise
    return keep(anilist_id, sort_out(anilist_id, media))


async def links(anilist_id):
    """The links of a series, asked to AniList at most once at a time. Older ones when it does not answer."""
    at, found = _links.get(anilist_id, (0.0, None))
    if found and time.time() - at < KEPT:
        return found
    try:
        if time.time() < _pause:
            raise core().ServiceDown("anilist_down")
        asking = _asking.get(anilist_id)
        if not asking:
            asking = _asking[anilist_id] = asyncio.ensure_future(fetch(anilist_id))
            asking.add_done_callback(lambda _: _asking.pop(anilist_id, None))
        return await asyncio.shield(asking)  # a page left does not take the answer from the others
    except (httpx.HTTPError, core().ServiceDown) as exc:
        if found:
            return found
        raise exc if isinstance(exc, core().ServiceDown) else core().ServiceDown("anilist_down", exc) from exc


@router.get("/api/series/{anilist_id}/related")
async def related(anilist_id: int, request: Request):
    user, found = request.state.user, await links(anilist_id)
    entries = [e for part in found.values() for e in part]
    if not entries:
        return found
    marks = anilist.states(user, [e["id"] for e in entries], await anilist.library_names(user), found)
    return {part: [{**{k: v for k, v in e.items() if k != "synonyms"}, "state": marks[e["id"]]} for e in some]
            for part, some in found.items()}
