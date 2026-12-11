"""Complete the collection: series of the whole library with missing volumes (holes between owned volumes, and the
latest ones when AniList or MangaUpdates knows the count), and a search for exactly those volumes through the usual
plan. The grab itself goes through the normal grab routes, so member approval applies unchanged."""
import asyncio
import time

import features
import httpx
from fastapi import APIRouter, HTTPException, Request
from i18n import tr
from plan import build_plan, default_variant
from pydantic import BaseModel

router = APIRouter()

COLLECTION_TTL = 600
MAX_VOLUME = 400  # same bound as services.owned_numbers
_cache: dict[str, tuple[float, list]] = {}


def db():
    con = features.core().db()
    con.execute("CREATE TABLE IF NOT EXISTS collection_ignored (user_id INTEGER NOT NULL, series_id INTEGER NOT NULL, "
                "PRIMARY KEY (user_id, series_id))")
    return con


def gaps(owned, total=None):
    """Missing volume numbers: holes between the owned ones, then the tail up to a known total. Nothing owned with a
    number (specials, loose chapters only) means nothing to judge."""
    if not owned:
        return []
    return sorted(set(range(1, max(max(owned), total or 0) + 1)) - set(owned))


async def known_total(m, s, kind):
    """Volume count and status: AniList first, MangaUpdates when AniList has no count. Comics have neither."""
    if kind != "manga":
        return {"volumes": None, "status": None, "source": None, "anilist_id": None, "title": s["name"]}
    info = await m.series_details(s)
    out = {"volumes": info.get("volumes"), "status": info.get("status"), "source": "anilist" if info.get("volumes") else None,
           "anilist_id": info.get("anilist_id"), "title": info.get("title") or s["name"]}
    if not out["volumes"]:
        found = await m.svc.mangaupdates_total([s["name"], info.get("title")])
        if found:
            out.update(volumes=found["volumes"], status=found["status"], source="mangaupdates")
    return out


async def scan():
    """Every series of every shelf with its owned volumes and what is missing. Kavita's admin view: what the
    server holds is the same for every reader. Kept ten minutes."""
    hit = _cache.get("all")
    if hit and time.time() - hit[0] < COLLECTION_TTL:
        return hit[1]
    m = features.core()
    found = []
    for sh in m.shelves():
        lib = await m.svc.kavita.library(sh["library"])
        if lib:
            found += [(s, sh, lib) for s in await m.svc.kavita.recent_series(limit=1000, library_id=lib)]
    gate = asyncio.Semaphore(4)

    async def one(s, sh, lib):
        async with gate:
            owned = m.svc.owned_numbers(await m.svc.kavita.volumes(s["id"]))
            if not owned:
                return None
            total = await known_total(m, s, sh["kind"])
        missing = gaps(owned, total["volumes"])
        if not missing:
            return None
        return {"id": s["id"], "name": s["name"], "kind": sh["kind"], "lib": lib, "rlang": sh["lang"],
                "lang": None if sh["lang"] == m.DEFAULT_LANG else sh["lang"], "cover": features.cover_url(s),
                "owned": len(owned), "last": max(owned), "missing": missing, "label": m.fmt_volumes(set(missing)),
                "total": total["volumes"], "source": total["source"], "status": total["status"],
                "anilist_id": total["anilist_id"], "title": total["title"]}

    items = [it for it in await asyncio.gather(*(one(*f) for f in found)) if it]
    items.sort(key=lambda it: it["name"].lower())
    _cache["all"] = (time.time(), items)
    return items


@router.get("/api/collection")
async def collection(request: Request):
    m = features.core()
    try:
        items = await scan()
    except httpx.HTTPError as exc:
        raise m.ServiceDown("kavita_down", exc) from exc
    with db() as con:
        ignored = {row[0] for row in con.execute("SELECT series_id FROM collection_ignored WHERE user_id = ?",
                                                 (request.state.user["id"],))}
    return {"approval_required": features.needs_approval(request.state.user),
            "series": [{**it, "ignored": it["id"] in ignored} for it in items]}


class Ignore(BaseModel):
    ignored: bool


@router.post("/api/collection/{series_id}/ignore")
async def ignore(series_id: int, body: Ignore, request: Request):
    with db() as con:
        if body.ignored:
            con.execute("INSERT OR IGNORE INTO collection_ignored (user_id, series_id) VALUES (?, ?)",
                        (request.state.user["id"], series_id))
        else:
            con.execute("DELETE FROM collection_ignored WHERE user_id = ? AND series_id = ?",
                        (request.state.user["id"], series_id))
    return {"id": series_id, "ignored": body.ignored}


@router.post("/api/collection/{series_id}/plan")
async def plan_missing(series_id: int, request: Request):
    """Search the series and plan releases for its missing volumes only. Nothing starts here: the page shows the
    plan, then sends its keys to the series' grab route (a request for members who need approval)."""
    m = features.core()
    try:
        item = next((it for it in await scan() if it["id"] == series_id), None)
    except httpx.HTTPError as exc:
        raise m.ServiceDown("kavita_down", exc) from exc
    if item is None:
        raise HTTPException(404, tr("collection_complete"))
    if item["kind"] == "manga" and not item["anilist_id"]:
        raise HTTPException(409, tr("collection_unknown"))
    try:
        if item["kind"] == "manga":
            entry = await m.load_series(item["anilist_id"], item["name"], False)
            ref = str(item["anilist_id"])
        else:
            ref = m.comics_slug(item["name"])
            entry = await m.load_comics(ref, item["name"], False)
    except m.svc.ProwlarrDown:
        raise
    except httpx.HTTPError as exc:
        raise m.ServiceDown("search_down", exc) from exc
    dead = m.failed_hashes()
    pool = [r for r in m.in_lang(entry["releases"], item["rlang"]) if r.info_hash not in dead]
    missing = set(item["missing"])
    # everything but the missing volumes counts as owned, so the plan targets exactly them
    plan = build_plan(pool, default_variant(pool), owned=set(range(1, MAX_VOLUME)) - missing,
                      known_volumes=item["total"], status=item["status"])
    keys = {id(r): k for k, r in entry["by_key"].items()}
    covered = plan.covered & missing
    return {"kind": item["kind"], "ref": ref, "lang": item["rlang"], "name": item["name"],
            "keys": [keys[id(r)] for r, _ in plan.picks], "releases": len(plan.picks), "size": plan.size,
            "covered": sorted(covered), "uncovered": sorted(missing - covered),
            "approval_required": features.needs_approval(request.state.user)}
