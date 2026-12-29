"""Volumes people own on paper: a personal mark on the volumes of a series, never a file.

The library is shared, the marks are not: what one person has at home decides nothing for the others. Unless they ask
for the files too (`digital`), Lire does not look for those volumes on their behalf: the plan of a series page leaves
them out for them, and the searches of a series leave them out when they are the one who follows it. Nothing is written
on the volumes of the series (monitor.py): the marks are read when a decision is made, so removing one is enough."""
import time
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import kinds
import releases_calendar as rc

router = APIRouter()
KINDS = kinds.by_source(kinds.ANILIST) + kinds.by_source(kinds.QUERY)  # the kinds of the shared series page
KEY = "user_id = ? AND kind = ? AND ref = ? AND lang = ?"


def core():
    """main.py, looked up at call time: it imports this module, and tests reload it between runs."""
    import main
    return main


def db():
    return core().db()


def marks(user, kind, ref, lang) -> tuple[set, bool]:
    """(numbers this person has on paper, True when they want the files as well)."""
    if not user or kind not in KINDS:
        return set(), False
    key = (user["id"], kind, str(ref), lang)
    with db() as con:
        numbers = {n for (n,) in con.execute(f"SELECT number FROM paper_volumes WHERE {KEY}", key)}
        row = con.execute(f"SELECT digital FROM paper_series WHERE {KEY}", key).fetchone() if numbers else None
    return numbers, bool(row and row[0])


def skipped(user, kind, ref, lang) -> set:
    """The volumes not to download for this person."""
    numbers, digital = marks(user, kind, ref, lang)
    return set() if digital else numbers


def forget(con, uid):
    """The account is deleted: its marks go with it."""
    con.execute("DELETE FROM paper_volumes WHERE user_id = ?", (uid,))
    con.execute("DELETE FROM paper_series WHERE user_id = ?", (uid,))


def note_length(user, page, exact=True):
    """Remember how many volumes the series page knows, for the collection. `exact`: False while some may be missing
    from the page (a search under way): the count then only grows."""
    if not (page.get("paper") or {}).get("numbers"):
        return
    with db() as con:
        con.execute(f"UPDATE paper_series SET known = {'?' if exact else 'MAX(known, ?)'} WHERE {KEY} AND variant = ?",
                    (page["counts"]["horizon"], user["id"], page["kind"], str(page["card"]["id"]), page["lang"],
                     page["variant"]))


class PaperIn(BaseModel):
    numbers: list[int] = Field(max_length=2000)
    digital: bool = False
    lang: str = Field(default="", max_length=8)
    variant: str = Field(default="", max_length=80)
    query: str = Field(default="", max_length=120)


@router.put("/api/paper/{kind}/{ref}")
async def save(kind: str, ref: str, body: PaperIn, request: Request):
    """The volumes of a series this person has on paper, all of them at once. Answers the series page again."""
    import live
    if kind not in KINDS:
        raise HTTPException(404)
    job, entry = live.find(kind, ref)
    m, user, card = core(), request.state.user, entry["card"]
    lang = m.pick_lang(body.lang)
    numbers = {n for n in body.numbers if 1 <= n <= kinds.get(kind).max_volume}
    key = (user["id"], kind, str(card["id"]), lang)
    before = skipped(user, kind, card["id"], lang)
    title = entry["fr"][0] if entry["fr"] and lang == "fr" else card["title"]
    variant = body.variant or m.default_variant(m.in_lang(entry["releases"], lang))
    with db() as con:
        con.execute(f"DELETE FROM paper_volumes WHERE {KEY}", key)
        con.executemany("INSERT INTO paper_volumes (user_id, kind, ref, lang, number) VALUES (?,?,?,?,?)",
                        [(*key, n) for n in numbers])
        if numbers:
            con.execute("INSERT INTO paper_series (user_id, kind, ref, lang, title, cover, query, variant, digital, updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO UPDATE SET title = excluded.title, "
                        "cover = excluded.cover, query = excluded.query, variant = excluded.variant, "
                        "digital = excluded.digital, updated_at = excluded.updated_at",
                        (*key, title, card.get("cover"), body.query, variant, int(body.digital), time.time()))
        else:
            con.execute(f"DELETE FROM paper_series WHERE {KEY}", key)
        if before - (set() if body.digital else numbers):  # wanted again: do not wait for the next daily search
            con.execute(f"UPDATE series_monitor SET searched_at = 0 WHERE {KEY} AND monitored = 1", key)
    page = await live.view(job, entry, body.variant, lang, user)
    note_length(user, page, exact=False)
    return page


@router.get("/api/paper")
async def collection(request: Request):
    """This person's paper collection: for each series, how many volumes they own of those that are out, and the
    numbers they do not have. The length proven for the edition counts first, else the volumes Lire has seen."""
    uid, today, out = request.state.user["id"], rc.today(), []
    with db() as con:
        owned: dict = {}
        for *key, n in con.execute("SELECT kind, ref, lang, number FROM paper_volumes WHERE user_id = ?", (uid,)):
            owned.setdefault(tuple(key), set()).add(n)
        rows = con.execute("SELECT kind, ref, lang, title, cover, query, variant, known, digital FROM paper_series "
                           "WHERE user_id = ? ORDER BY title COLLATE NOCASE", (uid,)).fetchall()
        for kind, ref, lang, title, cover, query, variant, known, digital in rows:
            mine = owned.get((kind, ref, lang))
            if not mine:
                continue
            series = con.execute("SELECT id, total FROM series_monitor WHERE kind = ? AND ref = ? AND lang = ?",
                                 (kind, ref, lang)).fetchone() or (None, None)
            dates = dict(con.execute("SELECT number, release_date FROM series_volumes WHERE series_id = ?", series[:1]).fetchall())
            last = max(series[1] or max([known, *dates]), *mine)
            missing = [n for n in range(1, last + 1) if n not in mine and not (dates.get(n) or "") > today]
            k = kinds.get(kind)
            edition = f"&edition={quote(variant)}" if variant and variant != "Standard" else ""
            out.append({"kind": kind, "ref": ref, "lang": lang, "title": title or ref, "cover": cover,
                        "owned": len(mine), "total": len(mine) + len(missing), "missing": missing, "digital": bool(digital),
                        "link": f"{k.page(ref)}?q={quote(k.search_words(query, title))}&rlang={lang}{edition}"})
    return {"series": out}
