"""Release dates of upcoming volumes and the calendar built on them.

Dates come from the Google Books API (French editions when the shelf is French). Google answers keyless requests
with a quota of zero on some networks, so GOOGLE_BOOKS_API_KEY is honoured when set; without it the lookups may
all fail, which only means no dates: nothing waits on this. MangaUpdates gives the volume count of finished series.
Everything is cached in the `release_dates` table and fetched by the background refresh, never by a page.

The calendar lists dated volumes of monitored series; each reader can get a private iCal feed URL
(/api/calendar.ics?token=...), revocable at any time."""
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from datetime import date, datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from parse import match_series, parse_volumes
from pydantic import BaseModel, Field

router = APIRouter()
log = logging.getLogger("lire")

DATES_TTL = 3 * 86400
FAILED_TTL = 86400
TOTAL_TTL = 7 * 86400
FULL_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MU_VOLUMES = re.compile(r"(\d{1,3})\s+Volumes?\b", re.I)


def db():
    import main
    return main.db()


def today() -> str:
    return date.today().isoformat()


def _cached(key, ttl):
    with db() as con:
        row = con.execute("SELECT data, fetched_at FROM release_dates WHERE key = ?", (key,)).fetchone()
    if not row:
        return None
    data = json.loads(row[0]) if row[0] else None
    fresh = time.time() - row[1] < (ttl if data is not None else FAILED_TTL)
    return {"data": data} if fresh else None


def _store(key, data):
    with db() as con:
        con.execute("INSERT OR REPLACE INTO release_dates (key, data, fetched_at) VALUES (?,?,?)",
                    (key, None if data is None else json.dumps(data), time.time()))


def dates_from_items(items, aliases, variant="Standard"):
    """{volume number: 'YYYY-MM-DD'} from Google Books items whose title is this series (same edition)."""
    out = {}
    for item in items:
        info = item.get("volumeInfo") or {}
        title = " ".join(filter(None, [info.get("title"), info.get("subtitle")]))
        published = info.get("publishedDate") or ""
        if not FULL_DATE.match(published):
            continue
        ok, found_variant, _, _ = match_series(title, aliases)
        if not ok or found_variant != variant:
            continue
        numbers, _, _ = parse_volumes(title)
        if len(numbers) != 1:
            continue
        n = next(iter(numbers))
        if n >= 1 and (n not in out or published < out[n]):
            out[n] = published
    return out


async def google_books(title, aliases, lang="fr", variant="Standard"):
    """Dated volumes of a series on Google Books (cached); {} when unknown or unavailable."""
    import services as svc
    import settings as conf
    key = f"gb:{lang}:{variant}:{title.lower()}"
    hit = _cached(key, DATES_TTL)
    if hit:
        return {int(k): v for k, v in (hit["data"] or {}).items()}
    params = {"q": f'intitle:"{title}"', "orderBy": "newest", "maxResults": 40, "printType": "books",
              "langRestrict": lang}
    if conf.get("lists.google_books_key"):
        params["key"] = conf.get("lists.google_books_key")
    try:
        r = await svc.http.get(GOOGLE_BOOKS, params=params, timeout=20)
        r.raise_for_status()
        dates = dates_from_items(r.json().get("items") or [], aliases, variant)
    except (httpx.HTTPError, ValueError) as exc:  # never log the URL: it may carry the key
        log.info("release dates for %s unavailable (%s)", title, exc.__class__.__name__)
        _store(key, None)
        return {}
    _store(key, dates)
    return dates


GOOGLE_BOOKS = "https://www.googleapis.com/books/v1/volumes"
# Google's error reasons (error.details[].reason, else error.errors[].reason) and what the page says about them.
KEY_REFUSALS = {"API_KEY_INVALID": "key_invalid", "keyInvalid": "key_invalid", "SERVICE_DISABLED": "api_disabled",
                "accessNotConfigured": "api_disabled", "API_KEY_SERVICE_BLOCKED": "key_restricted",
                "API_KEY_HTTP_REFERRER_BLOCKED": "key_restricted", "API_KEY_IP_ADDRESS_BLOCKED": "key_restricted",
                "API_KEY_ANDROID_APP_BLOCKED": "key_restricted", "API_KEY_IOS_APP_BLOCKED": "key_restricted",
                "RATE_LIMIT_EXCEEDED": "quota", "rateLimitExceeded": "quota", "dailyLimitExceeded": "quota",
                "userRateLimitExceeded": "quota"}


def google_refusal(r, key: str) -> dict:
    """What Google's error answer says, the key itself never repeated (it is cut out of the message)."""
    try:
        err = r.json().get("error") or {}
    except ValueError:
        err = {}
    reasons = [d.get("reason") for d in err.get("details") or [] if isinstance(d, dict) and d.get("reason")]
    reasons += [e.get("reason") for e in err.get("errors") or [] if isinstance(e, dict) and e.get("reason")]
    reason = next((x for x in reasons if x in KEY_REFUSALS), reasons[0] if reasons else None)
    detail = KEY_REFUSALS.get(reason) or ("quota" if r.status_code == 429 else "refused")
    if detail == "quota" and not key:
        detail = "no_key"
    message = str(err.get("message") or "")[:300]
    if key:
        message = message.replace(key, "…")
    return {"ok": False, "detail": detail, "status": r.status_code, "reason": reason, "message": message}


async def test_books_key(key: str) -> dict:
    """One real Google Books request with this key (or none): accepted, or Google's exact refusal."""
    import services as svc
    params = {"q": 'intitle:"One Piece"', "maxResults": 1, "printType": "books", "langRestrict": "fr"}
    if key:
        params["key"] = key
    try:
        r = await svc.http.get(GOOGLE_BOOKS, params=params, timeout=15)
    except httpx.HTTPError as exc:  # never the URL: it carries the key
        return {"ok": False, "detail": "unreachable", "error": exc.__class__.__name__}
    if r.status_code == 200:
        try:
            found = int(r.json().get("totalItems") or 0)
        except (ValueError, AttributeError):
            found = 0
        return {"ok": True, "detail": "accepted" if key else "keyless", "found": found}
    return google_refusal(r, key)


def key_changed():
    """A Google Books key was saved or removed: the lookups that failed are forgotten and every monitored series
    gets its release dates read again by the next refresh passes, not hours later."""
    with db() as con:
        con.execute("DELETE FROM release_dates WHERE key LIKE 'gb:%' AND (data IS NULL OR data = '{}')")
        n = con.execute("UPDATE series_monitor SET refreshed_at = 0 WHERE monitored = 1").rowcount
    log.info("google books key changed: release dates of %d series refreshed soon", n)
    return n


class KeyProbe(BaseModel):
    key: str = Field(default="", max_length=300)


@router.post("/api/admin/books/test")
async def books_test(body: KeyProbe):
    """Test the key typed in the form, else the saved one, else none (Google then usually answers with quota 0)."""
    import settings as conf
    return await test_books_key(body.key.strip() or conf.get("lists.google_books_key"))


async def mangaupdates_total(title, year=None):
    """(volume count, finished) of the original edition on MangaUpdates (cached), or (None, None). Only an exact
    title counts, and when the year is known a work started in another year is a homonym."""
    import services as svc
    from parse import tokens
    key = f"mu:{title.lower()}:{year or ''}"
    hit = _cached(key, TOTAL_TTL)
    if hit:
        return tuple(hit["data"] or (None, None))
    wanted = " ".join(tokens(title))
    try:
        r = await svc.http.post("https://api.mangaupdates.com/v1/series/search", json={"search": title, "perpage": 5},
                                timeout=20)
        r.raise_for_status()
        match = next((x["record"] for x in r.json().get("results", [])
                      if " ".join(tokens(x["record"].get("title") or "")) == wanted
                      and (not year or not str(x["record"].get("year") or "").isdigit()
                           or abs(int(x["record"]["year"]) - year) <= 1)), None)
        found = (None, None)
        if match:
            detail = await svc.http.get(f"https://api.mangaupdates.com/v1/series/{int(match['series_id'])}", timeout=20)
            detail.raise_for_status()
            info = detail.json()
            m = MU_VOLUMES.search(info.get("status") or "")
            found = (int(m.group(1)) if m else None, bool(info.get("completed")))
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        log.info("volume count for %s unavailable (%s)", title, exc.__class__.__name__)
        _store(key, None)
        return None, None
    _store(key, list(found))
    return found


# ---------- Calendar ----------

LABELS: dict = {}  # kind -> (series, volume) -> {"label", "expected"}: how its issues read (magazines.calendar_label)


def events(start: str, end: str, unmonitored=False):
    """Dated volumes between two ISO dates (included), with their state."""
    import monitor
    out = []
    for s in monitor.series_rows():
        if not s["monitored"] and not unmonitored:
            continue
        for v in monitor.volume_rows(s["id"]):
            d = v["release_date"]
            if not d or not start <= d <= end or (not v["monitored"] and not unmonitored):
                continue
            out.append({"series_id": s["id"], "title": s["title"], "kind": s["kind"], "lang": s["lang"],
                        "cover": monitor.cover_of(s), "number": v["number"], "date": d,
                        "state": monitor.volume_state(v, s["monitored"], set(), today()),
                        **(LABELS[s["kind"]](s, v) if s["kind"] in LABELS else {})})
    out.sort(key=lambda e: (e["date"], e["title"].lower(), e["number"]))
    return out


def _iso(value, fallback):
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        return fallback


@router.get("/api/calendar")
async def calendar(start: str = "", end: str = "", unmonitored: bool = False):
    first = date.fromisoformat(today()).replace(day=1)
    start = _iso(start, first.isoformat())
    end = _iso(end, (first + timedelta(days=62)).replace(day=1).isoformat())
    if (date.fromisoformat(end) - date.fromisoformat(start)).days > 400:
        raise HTTPException(400)
    import settings as conf
    return {"start": start, "end": end, "today": today(), "events": events(start, end, unmonitored),
            "release_dates": bool(conf.get("lists.google_books_key"))}


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def feed_url(request: Request, token):
    import services as svc
    base = svc.PUBLIC_URL or str(request.base_url).rstrip("/")
    return f"{base}/api/calendar.ics?token={token}"


@router.get("/api/me/ical")
async def ical_status(request: Request):
    with db() as con:
        row = con.execute("SELECT created_at FROM ical_tokens WHERE user_id = ?", (request.state.user["id"],)).fetchone()
    return {"active": bool(row), "created_at": row[0] if row else None}


@router.post("/api/me/ical")
async def ical_new(request: Request):
    """A new private feed URL; any previous one stops working. Shown once: only its hash is kept."""
    token = secrets.token_urlsafe(32)
    with db() as con:
        con.execute("INSERT OR REPLACE INTO ical_tokens (user_id, token_hash, created_at) VALUES (?,?,?)",
                    (request.state.user["id"], _hash(token), time.time()))
    return {"url": feed_url(request, token)}


@router.delete("/api/me/ical")
async def ical_revoke(request: Request):
    with db() as con:
        con.execute("DELETE FROM ical_tokens WHERE user_id = ?", (request.state.user["id"],))
    return {"ok": True}


def ics_text(text):
    return re.sub(r"([\\;,])", r"\\\1", str(text)).replace("\n", "\\n")


def ics_fold(line):
    """RFC 5545 lines are at most 75 octets; longer ones continue on lines starting with a space."""
    raw, out = line.encode(), []
    while len(raw) > 75:
        cut = 75 if not out else 74
        while (raw[cut] & 0xC0) == 0x80:  # never split a UTF-8 character
            cut -= 1
        out.append(raw[:cut].decode())
        raw = raw[cut:]
    out.append(raw.decode())
    return "\r\n ".join(out)


def ics(evts, label="Lire"):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Lire//Calendar//EN", "CALSCALE:GREGORIAN",
             f"X-WR-CALNAME:{ics_text(label)}"]
    for e in evts:
        day = date.fromisoformat(e["date"])
        lines += ["BEGIN:VEVENT", f"UID:lire-{e['series_id']}-{e['number']}@lire", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{day.strftime('%Y%m%d')}",
                  f"DTEND;VALUE=DATE:{(day + timedelta(days=1)).strftime('%Y%m%d')}",
                  f"SUMMARY:{ics_text(e['title'])} {e.get('label') or 'T' + str(e['number'])}", "TRANSP:TRANSPARENT", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(ics_fold(x) for x in lines) + "\r\n"


@router.get("/api/calendar.ics")
async def calendar_feed(token: str = ""):
    """Public by URL token (main.py lets this path through without a session)."""
    if not token or len(token) > 100:
        raise HTTPException(404)
    digest = _hash(token)
    with db() as con:
        rows = con.execute("SELECT token_hash FROM ical_tokens").fetchall()
    if not any(hmac.compare_digest(digest, r[0]) for r in rows):
        raise HTTPException(404)
    base = date.fromisoformat(today())
    start, end = (base - timedelta(days=60)).isoformat(), (base + timedelta(days=365)).isoformat()
    return Response(ics(events(start, end)), media_type="text/calendar; charset=utf-8",
                    headers={"Cache-Control": "private, max-age=900"})
