"""Wikidata: the identity of magazines. Free and keyless, through the MediaWiki API (wbsearchentities to find,
wbgetentities to read), cached and paced by meta.py.

`magazine()` turns an item into what a magazine row keeps in its card:
{"ref": "Q219293", "title", "aliases", "issn": [...], "publisher", "cadence_days", "website", "feed", "lang",
 "logo"}. Properties read: ISSN (P236), publisher (P123, its label), publication interval (P2896, a quantity with
a time unit), official website (P856), web feed URL (P1019), language of work (P407), logo (P154, else image P18).
Only items that are periodicals (P31) count as magazines: a name search also finds numbers, people and songs."""
import re
from urllib.parse import quote

import meta

API = "https://www.wikidata.org/w/api.php"
QID_RE = re.compile(r"^Q\d{1,12}$")
TTL = 7 * meta.DAY
# instance of (P31): magazine, periodical (two items), newspaper, daily and online newspaper, academic and
# scientific journal, fanzine
PERIODICALS = {"Q41298", "Q1002697", "Q1092563", "Q11032", "Q1110794", "Q1153191", "Q737498", "Q5633421", "Q19544"}
LANG_ITEMS = {"Q150": "fr", "Q1860": "en", "Q5287": "ja", "Q1321": "es", "Q652": "it", "Q188": "de"}
UNIT_DAYS = {"Q573": 1, "Q23387": 7, "Q5151": 30.44, "Q577": 365.25}  # day, week, month, year


def valid(ref) -> bool:
    return bool(QID_RE.match(str(ref or "")))


def values(entity: dict, prop: str) -> list:
    """The values of a property, preferred-rank ones when there are any, deprecated ones never."""
    claims = [c for c in (entity.get("claims") or {}).get(prop) or [] if c.get("rank") != "deprecated"]
    preferred = [c for c in claims if c.get("rank") == "preferred"]
    out = []
    for c in preferred or claims:
        snak = c.get("mainsnak") or {}
        if snak.get("snaktype", "value") == "value" and "datavalue" in snak:
            out.append(snak["datavalue"].get("value"))
    return out


def item_ids(entity: dict, prop: str) -> list:
    return [v.get("id") for v in values(entity, prop) if isinstance(v, dict) and v.get("id")]


def label(entity: dict, lang: str = "en") -> str:
    labels = entity.get("labels") or {}
    for code in (lang, "en", "fr", *labels):
        if code in labels:
            return labels[code].get("value") or ""
    return ""


def cadence_days(entity: dict) -> int | None:
    """Days between two issues from P2896 ('3 months' -> 91), None when unknown."""
    for v in values(entity, "P2896"):
        if not isinstance(v, dict):
            continue
        unit = str(v.get("unit") or "").rsplit("/", 1)[-1]
        try:
            amount = float(v.get("amount"))
        except (TypeError, ValueError):
            continue
        if unit in UNIT_DAYS and amount > 0:
            return round(amount * UNIT_DAYS[unit])
    return None


def commons_url(file_name: str, width: int = 300) -> str:
    return f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(file_name.replace(' ', '_'))}?width={width}"


def is_periodical(entity: dict) -> bool:
    return bool(set(item_ids(entity, "P31")) & PERIODICALS)


def magazine(entity: dict, lang: str = "fr", labels: dict | None = None) -> dict:
    """The card fields of a magazine item; `labels` gives the publishers' names ({qid: name})."""
    labels = labels or {}
    aliases = [a.get("value") for code in (lang, "en") for a in (entity.get("aliases") or {}).get(code) or []]
    publishers = [labels[q] for q in item_ids(entity, "P123") if labels.get(q)]
    langs = [LANG_ITEMS[q] for q in item_ids(entity, "P407") if q in LANG_ITEMS]
    logo = next(iter(values(entity, "P154") or values(entity, "P18")), None)
    return {"ref": entity.get("id"), "title": label(entity, lang), "aliases": list(dict.fromkeys(a for a in aliases if a)),
            "issn": [v for v in values(entity, "P236") if isinstance(v, str)],
            "publisher": publishers[0] if publishers else None, "cadence_days": cadence_days(entity),
            "website": next((v for v in values(entity, "P856") if isinstance(v, str)), None),
            "feed": next((v for v in values(entity, "P1019") if isinstance(v, str)), None),
            "lang": langs[0] if langs else None, "logo": commons_url(logo) if isinstance(logo, str) else None}


# ---------- Requests (cached) ----------

async def _entities(ids: list, props: str, lang: str) -> dict:
    data = await meta.get_json(API, {"action": "wbgetentities", "ids": "|".join(ids[:50]), "props": props,
                                     "languages": f"{lang}|en", "format": "json"}) or {}
    return {k: v for k, v in (data.get("entities") or {}).items() if "missing" not in v}


async def _publisher_labels(entities: list, lang: str) -> dict:
    wanted = list(dict.fromkeys(q for e in entities for q in item_ids(e, "P123")))
    if not wanted:
        return {}
    return {q: label(e, lang) for q, e in (await _entities(wanted, "labels", lang)).items()}


async def search(name: str, lang: str = "fr", limit: int = 10) -> list | None:
    """Magazines whose name or alias matches, best match first; None when Wikidata cannot be reached."""
    params = {"action": "wbsearchentities", "search": name.strip(), "language": lang, "uselang": lang,
              "type": "item", "format": "json", "limit": limit}

    async def fetch():
        found = await meta.get_json(API, params) or {}
        ids = [x["id"] for x in found.get("search") or [] if valid(x.get("id"))]
        if not ids:
            return []
        entities = await _entities(ids, "labels|aliases|claims", lang)
        mags = [entities[i] for i in ids if i in entities and is_periodical(entities[i])]
        labels = await _publisher_labels(mags, lang)
        return [magazine(e, lang, labels) for e in mags]
    return await meta.remember(meta.cache_key("wd", "/search", params), meta.DAY, fetch)


async def entity(ref: str, lang: str = "fr") -> dict | None:
    """One magazine, None when unknown, not a periodical or unavailable."""
    if not valid(ref):
        return None

    async def fetch():
        entities = await _entities([ref], "labels|aliases|claims", lang)
        e = entities.get(ref)
        if not e or not is_periodical(e):
            return None
        return magazine(e, lang, await _publisher_labels([e], lang))
    return await meta.remember(meta.cache_key("wd", f"/entity/{ref}", {"lang": lang}), TTL, fetch)
