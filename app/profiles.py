"""Quality and release profiles, Sonarr style, for volumes instead of episodes.

A quality profile ranks file formats (best first), names a cutoff format and says whether owned volumes below the
cutoff are upgraded. It also carries the source preference (digital release or scan), the minimum seeders and the
size limits per volume. Release profiles are global term filters: a release must contain one of the required terms
(when there are any), must contain none of the ignored ones, and preferred terms add to its score.
Everything here is pure logic plus a small CRUD router; monitor.py applies it when it searches."""
import json
import math

from fastapi import APIRouter, HTTPException
from i18n import tr
from parse import fold
from pydantic import BaseModel, Field

router = APIRouter()

FORMATS = ("cbz", "cbr", "cb7", "pdf", "epub")
SOURCES = ("any", "digital", "scan", "digital_only")
DEFAULT_PROFILE = {"name": "Standard", "formats": ["cbz", "cbr", "pdf", "epub"], "cutoff": "epub", "upgrades": False,
                   "source": "digital", "min_seeders": 1, "min_mb": 0.0, "max_mb": 0.0}
PROFILE_COLS = ("id", "name", "formats", "cutoff", "upgrades", "source", "min_seeders", "min_mb", "max_mb")
RP_COLS = ("id", "name", "required", "ignored", "preferred", "enabled")


def create_tables(con):
    con.execute("""CREATE TABLE IF NOT EXISTS quality_profiles (
        id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, formats TEXT NOT NULL, cutoff TEXT NOT NULL,
        upgrades INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT 'digital',
        min_seeders INTEGER NOT NULL DEFAULT 1, min_mb REAL NOT NULL DEFAULT 0, max_mb REAL NOT NULL DEFAULT 0)""")
    con.execute("""CREATE TABLE IF NOT EXISTS release_profiles (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, required TEXT NOT NULL DEFAULT '[]',
        ignored TEXT NOT NULL DEFAULT '[]', preferred TEXT NOT NULL DEFAULT '[]', enabled INTEGER NOT NULL DEFAULT 1)""")
    if not con.execute("SELECT 1 FROM quality_profiles").fetchone():
        p = DEFAULT_PROFILE
        con.execute("INSERT INTO quality_profiles (name, formats, cutoff, upgrades, source, min_seeders, min_mb, max_mb) "
                    "VALUES (?,?,?,?,?,?,?,?)", (p["name"], json.dumps(p["formats"]), p["cutoff"], int(p["upgrades"]),
                                                 p["source"], p["min_seeders"], p["min_mb"], p["max_mb"]))


def db():
    import monitor  # owns the connection and every servarr table
    return monitor.db()


def _profile(row):
    p = dict(zip(PROFILE_COLS, row))
    p["formats"], p["upgrades"] = json.loads(p["formats"]), bool(p["upgrades"])
    return p


def profiles():
    with db() as con:
        return [_profile(r) for r in con.execute(f"SELECT {', '.join(PROFILE_COLS)} FROM quality_profiles ORDER BY id")]


def profile(pid):
    """The profile with this id, or the first one (every series has a profile, even an unset or deleted one)."""
    every = profiles()
    return next((p for p in every if p["id"] == pid), every[0])


def release_profiles(enabled_only=False):
    with db() as con:
        rows = con.execute(f"SELECT {', '.join(RP_COLS)} FROM release_profiles ORDER BY id").fetchall()
    out = []
    for row in rows:
        rp = dict(zip(RP_COLS, row))
        for k in ("required", "ignored", "preferred"):
            rp[k] = json.loads(rp[k])
        rp["enabled"] = bool(rp["enabled"])
        if rp["enabled"] or not enabled_only:
            out.append(rp)
    return out


# ---------- Rules ----------

def format_rank(fmt, prof):
    """0 for the best format of the profile; unknown formats come right after the last allowed one."""
    return prof["formats"].index(fmt) if fmt in prof["formats"] else len(prof["formats"])


def file_format(path):
    """Format of an owned file from its extension (None when it is not a book format Lire knows)."""
    ext = (path or "").rsplit(".", 1)[-1].lower() if "." in (path or "") else ""
    return ext if ext in FORMATS else None


def meets_cutoff(fmt, prof):
    """True when an owned volume in `fmt` needs no upgrade. A file of unknown format is left alone."""
    if fmt is None:
        return True
    return format_rank(fmt, prof) <= format_rank(prof["cutoff"], prof)


def source_of(r):
    return "digital" if r.official else "scan" if r.unofficial else "unknown"


def _has(title, term):
    return fold(term).strip() in title if term.strip() else False


def term_score(r, rps):
    title = fold(r.title)
    return sum(int(score) for rp in rps for term, score in rp["preferred"] if _has(title, term))


def rejection(r, prof, rps):
    """Why a release is refused by the profile and the release profiles, or None when it is acceptable."""
    title = fold(r.title)
    if r.fmt is not None and r.fmt not in prof["formats"]:
        return "format"
    if prof["source"] == "digital_only" and not r.official:
        return "source"
    if r.seeders < max(0, prof["min_seeders"]):
        return "seeders"
    per_volume = r.size / max(1, len([v for v in r.volumes if v >= 1])) / 2**20
    if prof["max_mb"] and per_volume > prof["max_mb"]:
        return "too_big"
    if prof["min_mb"] and r.size and per_volume < prof["min_mb"]:
        return "too_small"
    for rp in rps:
        if rp["required"] and not any(_has(title, t) for t in rp["required"]):
            return "required"
        if any(_has(title, t) for t in rp["ignored"]):
            return "ignored"
    return None


def weight(r, prof, rps):
    """Score used to choose between releases (plan.build_plan `weight`): seeders, the profile's format order and
    source preference, plus preferred terms (each 10 points is 10 %)."""
    seed = min(1.0, 0.35 + 0.2 * math.log2(1 + max(r.seeders, 0)))
    fmt = max(0.5, 1.0 - 0.06 * format_rank(r.fmt, prof))
    src = source_of(r)
    origin = {"digital": {"digital": 1.0, "unknown": 0.9, "scan": 0.72},
              "scan": {"scan": 1.0, "unknown": 0.9, "digital": 0.85}}.get(prof["source"], {"digital": 1.0, "unknown": 0.9,
                                                                                         "scan": 0.8})[src]
    bonus = 1 + max(-50, min(50, term_score(r, rps))) / 100
    return seed * fmt * origin * bonus


def better(r, owned_fmt, prof):
    """True when a release would be an upgrade over an owned file of format `owned_fmt`."""
    return r.fmt is not None and format_rank(r.fmt, prof) < format_rank(owned_fmt, prof)


# ---------- API (admin) ----------

class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    formats: list[str] = Field(min_length=1, max_length=len(FORMATS))
    cutoff: str = Field(max_length=8)
    upgrades: bool = False
    source: str = Field(default="digital", max_length=16)
    min_seeders: int = Field(default=1, ge=0, le=1000)
    min_mb: float = Field(default=0, ge=0, le=100000)
    max_mb: float = Field(default=0, ge=0, le=100000)


class ReleaseProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    required: list[str] = Field(default=[], max_length=30)
    ignored: list[str] = Field(default=[], max_length=30)
    preferred: list[tuple[str, int]] = Field(default=[], max_length=30)
    enabled: bool = True


def _clean_terms(terms):
    return [t.strip()[:60] for t in terms if t.strip()]


def _check(body: ProfileIn):
    formats = list(dict.fromkeys(f.lower() for f in body.formats))
    if any(f not in FORMATS for f in formats) or body.cutoff not in formats or body.source not in SOURCES:
        raise HTTPException(400, tr("bad_profile"))
    if body.max_mb and body.min_mb > body.max_mb:
        raise HTTPException(400, tr("bad_profile"))
    return (body.name.strip(), json.dumps(formats), body.cutoff, int(body.upgrades), body.source, body.min_seeders,
            body.min_mb, body.max_mb)


@router.get("/api/profiles")
async def list_profiles():
    return {"profiles": profiles(), "release_profiles": release_profiles(), "formats": FORMATS, "sources": SOURCES}


@router.post("/api/admin/profiles")
async def add_profile(body: ProfileIn):
    values = _check(body)
    try:
        with db() as con:
            pid = con.execute("INSERT INTO quality_profiles (name, formats, cutoff, upgrades, source, min_seeders, "
                              "min_mb, max_mb) VALUES (?,?,?,?,?,?,?,?)", values).lastrowid
    except Exception as exc:  # unique name
        raise HTTPException(409, tr("profile_exists")) from exc
    return {"profile": profile(pid)}


@router.put("/api/admin/profiles/{pid}")
async def edit_profile(pid: int, body: ProfileIn):
    values = _check(body)
    with db() as con:
        if not con.execute("SELECT 1 FROM quality_profiles WHERE id = ?", (pid,)).fetchone():
            raise HTTPException(404)
        con.execute("UPDATE quality_profiles SET name = ?, formats = ?, cutoff = ?, upgrades = ?, source = ?, "
                    "min_seeders = ?, min_mb = ?, max_mb = ? WHERE id = ?", (*values, pid))
    return {"profile": profile(pid)}


@router.delete("/api/admin/profiles/{pid}")
async def delete_profile(pid: int):
    with db() as con:
        if con.execute("SELECT COUNT(*) FROM quality_profiles").fetchone()[0] <= 1:
            raise HTTPException(409, tr("profile_last"))
        con.execute("DELETE FROM quality_profiles WHERE id = ?", (pid,))
        con.execute("UPDATE series_monitor SET profile_id = NULL WHERE profile_id = ?", (pid,))
    return {"ok": True}


def _rp_values(body: ReleaseProfileIn):
    preferred = [(t.strip()[:60], max(-100, min(100, s))) for t, s in body.preferred if t.strip()]
    return (body.name.strip(), json.dumps(_clean_terms(body.required)), json.dumps(_clean_terms(body.ignored)),
            json.dumps(preferred), int(body.enabled))


@router.post("/api/admin/release-profiles")
async def add_release_profile(body: ReleaseProfileIn):
    with db() as con:
        rid = con.execute("INSERT INTO release_profiles (name, required, ignored, preferred, enabled) VALUES (?,?,?,?,?)",
                          _rp_values(body)).lastrowid
    return {"release_profile": next(rp for rp in release_profiles() if rp["id"] == rid)}


@router.put("/api/admin/release-profiles/{rid}")
async def edit_release_profile(rid: int, body: ReleaseProfileIn):
    with db() as con:
        if not con.execute("SELECT 1 FROM release_profiles WHERE id = ?", (rid,)).fetchone():
            raise HTTPException(404)
        con.execute("UPDATE release_profiles SET name = ?, required = ?, ignored = ?, preferred = ?, enabled = ? "
                    "WHERE id = ?", (*_rp_values(body), rid))
    return {"release_profile": next(rp for rp in release_profiles() if rp["id"] == rid)}


@router.delete("/api/admin/release-profiles/{rid}")
async def delete_release_profile(rid: int):
    with db() as con:
        con.execute("DELETE FROM release_profiles WHERE id = ?", (rid,))
    return {"ok": True}
