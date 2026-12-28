"""Bring your own list: what a reader kept in another tool (a CSV, an XML or JSON export, or plain titles) becomes
series Lire can follow and books it can look for.

Reading the file is pure and instant (parse_list). Naming each line then takes a while, the catalogues are asked at
their own pace: the list is kept in the `list_imports` table and a supervised loop works through it, so the reader
may leave the page, and a restart goes on where it stopped. Nothing is followed until the reader says so.

A list says what someone HAS as often as what they want. A manga is followed from the volume after the last one they
own (monitor.monitor_series's baseline), never downloaded again from the start. Members who need approval make
requests instead, a few at a time."""
import asyncio
import csv
import gzip
import io
import json
import logging
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
import zlib

import httpx
from fastapi import APIRouter, HTTPException, Request
from i18n import tr
from parse import alias_tokens, fold, match_series, tokens
from pydantic import BaseModel, Field

import monitor

log = logging.getLogger("lire")
router = APIRouter()
FILE_MAX = 5 * 1024 * 1024
TEXT_MAX = 25 * 1024 * 1024  # once unzipped
ITEMS_MAX = 3000
OWNED_MAX = 999  # the highest volume a line may say; a bigger number is brought down to it, never refused
PACE = 0.8  # seconds between two AniList searches: it allows 90 requests a minute, pages need some too
WELL_KNOWN = 5000  # AniList readers above which a bare title means the manga
TRIES = 4
MEMBER_MAX = 20  # requests a member can send an admin in one go
_jobs: dict[int, dict] = {}
_library: dict[int, tuple[float, set]] = {}


def core():
    import main
    return main


# ---------- Reading the file (pure) ----------

COLUMNS = {
    "title": ("title", "titre", "book title", "series title", "titre de la serie", "nom", "name", "serie", "series",
              "manga", "oeuvre", "titel", "titulo", "titolo"),
    "author": ("author", "authors", "auteur", "auteurs", "auteur s", "primary author", "author s", "autor",
               "autores", "autore", "autori", "autoren"),
    "isbn": ("isbn13", "isbn 13", "isbn", "isbn uid", "isbns", "ean", "ean13", "isbn ean"),
    "volume": ("volume", "tome", "numero", "volume number", "numero de tome", "vol", "n", "band", "tomo"),
    "volumes owned": ("owned volumes", "volumes owned", "tomes possedes", "volumes possedes"),
    "volumes": ("read volumes", "volumes read", "tomes lus", "volumes", "tomes", "bande", "tomos", "volumi"),
    "status": ("exclusive shelf", "status", "statut", "read status", "reading status", "shelf", "etat", "estado",
               "stato"),
    "kind": ("type", "kind", "genre", "format", "categorie", "category", "media"),
    "owned": ("owned", "owned copies", "possede"),
}
WISH = {"to read", "want to read", "plan to read", "planning", "a lire", "wishlist", "wish list", "wanted", "envie",
        "envies", "pense bete", "souhait", "souhaits", "wish", "zu lesen", "will ich lesen", "por leer", "quiero leer", "da leggere", "voglio leggere",
        "para ler", "quero ler"}
DROPPED = {"dropped", "abandonne", "did not finish", "dnf", "abandoned"}
SERIAL = re.compile(r"(?i)^(.+?)[\s,:;\-(]*\b(?:t|tomes?|vols?\.?|volumes?|v)\s*\.?\s*(\d{1,3})\b")
# what may follow the number of SERIAL: '-T12', ' à 12', ', T03', ' v2'
MORE = re.compile(r"(?i)\s*+(->|[-\u2013>~,&+/]|\b(?:to|au|a|\u00e0|et|and)\b)?\s*+"  # '*+': a cell full of blanks is read once
                  r"(\b(?:t|tomes?|vols?\.?|volumes?|v)\s*+\.?\s*+)?(\d{1,3})\b")
SHELF_NOTE = re.compile(r"\s*\([^()]*#\s*[\d.]+[^()]*\)\s*$")  # Goodreads: 'Dune (Dune, #1)'


class Unreadable(Exception):
    """Not a list Lire can read; the message is an i18n key."""


def words(text) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", fold(str(text or ""))))


def other_alphabet(text) -> bool:
    """True when `words` would drop letters of it."""
    return any(c.isalpha() and not fold(c) for c in text)


def name_key(text) -> str:
    """What tells two names apart: their words, or the name itself in another alphabet, where only the digits would
    be left ('\u30cf\u30ca 1' is not '\u30af\u30e2 1')."""
    text = str(text or "")
    if other_alphabet(text):
        return " ".join(unicodedata.normalize("NFKC", text).casefold().split())
    return words(text) or text


def volumes_after(title, serial) -> list[int]:
    """The volumes a title names from its first marker on: 'T01-T12' is 1 to 12, 'T01, T03' 1 and 3. A number without
    a marker only counts when nothing but numbers follows: 'Tome 2 - 48 heures' is volume 2."""
    last, at = int(serial.group(2)), serial.end()
    out, unsure = [last], []
    while (m := MORE.match(title, at)) and (m.group(1) or m.group(2)):
        n = int(m.group(3))
        one_by_one = not m.group(1) or re.fullmatch(r"(?i)[,&+/]|et|and", m.group(1))
        unsure += [n] if one_by_one or n <= last else range(last + 1, n + 1)
        if m.group(2):
            out, unsure = out + unsure, []
        last, at = n, m.end()
    return out + unsure if re.match(r"\s*(?:$|[\[(:;])", title[at:]) else out


def unzipped(data: bytes) -> bytes:
    if data[:2] != b"\x1f\x8b":
        return data
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
            out = f.read(TEXT_MAX + 1)
    except (OSError, EOFError, zlib.error) as exc:
        raise Unreadable("li_unreadable") from exc
    if len(out) > TEXT_MAX:
        raise Unreadable("li_too_big")
    return out


def decoded(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")  # spreadsheets on Windows
    if "\x00" in text:
        raise Unreadable("li_unreadable")
    return text


def volume_set(text) -> list[int]:
    """'1-5, 7' as numbers; a lone number is a count: '12' volumes are 1 to 12."""
    text = str(text or "").strip()
    if re.fullmatch(r"\d{1,3}(?:\.0)?", text):
        return list(range(1, int(float(text)) + 1))
    out = set()
    for a, b in re.findall(r"(\d{1,3})(?:\s*(?:-|\u2013|to|à)\s*(\d{1,3}))?", text):
        first, last = int(a), int(b or a)
        if 0 < first <= last:
            out |= set(range(first, last + 1))
    return sorted(out)


def isbn_of(value) -> str:
    digits = re.sub(r"[^0-9Xx]", "", str(value or "")).upper()
    return digits if len(digits) in (10, 13) else ""


def kind_of(value) -> str | None:
    toks = set(tokens(str(value or "")))
    if toks & {"manga", "mangas", "manhwa", "manhua", "shonen", "seinen", "shojo", "josei"}:
        return "manga"
    if toks & {"bd", "comic", "comics", "dessinee", "bandes"} or "graphic novel" in words(value):
        return "comics"
    return "book" if toks & {"book", "books", "livre", "livres", "roman", "romans", "novel", "essai"} else None


def status_of(value) -> str | None:
    text = words(value)
    return "wish" if text in WISH else "dropped" if text in DROPPED else "have" if text else None


def from_mal(root) -> list[dict]:
    """A MyAnimeList manga export (the format several reading apps write)."""
    rows = []
    for e in root.iter("manga"):
        def get(tag, e=e):
            return (e.findtext(tag) or "").strip()

        def count(tag, get=get):
            return int(get(tag)) if get(tag).isdigit() else 0
        if not get("manga_title"):
            continue
        status = status_of(get("my_status"))
        read = count("my_read_volumes") or (count("manga_volumes") if words(get("my_status")) == "completed" else 0)
        rows.append({"title": get("manga_title"), "kind": "manga", "mal": count("manga_mangadb_id") or None,
                     "status": status, "have": list(range(1, min(read, OWNED_MAX) + 1))})
    return rows


def from_records(records) -> list[dict]:
    """Rows of a table whose columns are named in French or English, whatever the tool."""
    out = []
    for rec in records:
        named = {words(k): v for k, v in rec.items() if k and not isinstance(v, (dict,))}

        def get(field, named=named):
            value = next((named[c] for c in COLUMNS[field] if named.get(c) not in (None, "", [])), "")
            return ", ".join(map(str, value)) if isinstance(value, list) else str(value).strip()
        if not get("title"):
            continue
        owned_volumes = get("volumes owned")  # next to the length of the series, what the reader has is what counts
        volumes = volume_set(owned_volumes or get("volumes"))
        one = get("volume")
        if re.fullmatch(r"\d{1,3}(?:\.0)?", one):
            volumes = [int(float(one))]
        owned = words(get("owned"))
        status = status_of(get("status"))
        if owned in ("yes", "oui", "true", "x") or (owned.isdigit() and int(owned)):
            status = "have"
        elif status is None and re.fullmatch(r"0+(?:\.0)?", owned_volumes):
            status = "wish"  # none owned: without this it would mean the whole series
        out.append({"title": get("title"), "author": get("author").split(";")[0].strip()[:200],
                    "isbn": isbn_of(get("isbn")), "kind": kind_of(get("kind")), "status": status, "have": volumes})
    return out


def json_records(value) -> list[dict]:
    if isinstance(value, dict):
        value = next((v for v in value.values() if isinstance(v, list) and v), [value])
    return [v if isinstance(v, dict) else {"title": v} for v in value if isinstance(v, (dict, str))]


def from_table(text) -> list[dict] | None:
    """Rows of a CSV with a header Lire understands, None when there is none (then each line is a title)."""
    first = next((line for line in text.splitlines() if line.strip()), "")
    known = {c for names in COLUMNS.values() for c in names}
    for sep in sorted(",;\t|", key=lambda c: -first.count(c)):
        header = next(csv.reader([first], delimiter=sep), [])
        named = [words(h) for h in header]
        if set(named) & set(COLUMNS["title"]) and (len(header) > 1 or words(first) in known):
            csv.field_size_limit(1024 * 1024)
            try:
                return from_records(csv.DictReader(io.StringIO(text.strip("\ufeff\r\n ")), delimiter=sep))
            except csv.Error as exc:
                raise Unreadable("li_unreadable") from exc
    return None


def from_lines(text) -> list[dict]:
    rows = []
    for line in text.splitlines():
        line = re.sub(r"^\s*(?:[-*\u2022]|\d{1,4}[.)])\s+", "", line).strip().strip('"')
        line = line[:300]  # a pasted paragraph: shown as not found, like any title nobody knows
        if len(line) < 2 and not line.isalpha():
            continue
        title, _, author = line.partition("\t") if "\t" in line else line.partition(";")
        rows.append({"title": title.strip(), "author": author.strip()})
    return [r for r in rows if r["title"]]


def parse_list(data: bytes) -> list[dict]:
    text = re.sub(r'\A\s*"?sep=.?"?[ \t]*(?:\r\n|\r|\n)', "", decoded(unzipped(data)))  # Excel's own first line
    start = text.lstrip()[:1]
    if start == "<":
        if "<!ENTITY" in text:
            raise Unreadable("li_unreadable")
        try:
            rows = from_mal(ET.fromstring(text.strip()))
        except ET.ParseError as exc:
            raise Unreadable("li_unreadable") from exc
    elif start in ("[", "{"):
        try:
            rows = from_records(json_records(json.loads(text)))
        except ValueError as exc:
            raise Unreadable("li_unreadable") from exc
    else:
        rows = from_table(text)
        rows = from_lines(text) if rows is None else rows
    if not rows:
        raise Unreadable("li_empty")
    return rows


def grouped(rows, kind="", wish=False, left=None) -> list[dict]:
    """The rows as works: one entry per series ('Hana Saga, Tome 1', 'Tome 2'... are one), one per book. `kind` is
    the reader's own word for the whole list, `wish` what a row without a status means. `left` (a list) receives the
    titles beyond ITEMS_MAX."""
    out, by_key = [], {}
    for r in rows:
        title = re.sub(r"\s+", " ", SHELF_NOTE.sub("", r["title"])).strip()
        status = r.get("status") or ("wish" if wish else "have")
        what = kind or r.get("kind")
        have = list(r.get("have") or [])
        serial = SERIAL.match(title) if what != "book" else None
        if serial:
            name, have = serial.group(1).strip(" ,:;-("), have or volumes_after(title, serial)
        else:
            name = title
        series = bool(serial) or bool(have) or what in ("manga", "comics")
        key = (what if what in ("manga", "comics") else "series" if series else "book", name_key(name),
               "" if series else name_key(r.get("author")))
        item = by_key.get(key)
        if item is None:
            if len(out) >= ITEMS_MAX:
                if left is not None:
                    left.append(title)
                continue
            item = by_key[key] = {"title": name[:200], "author": (r.get("author") or "")[:200], "isbn": r.get("isbn") or "",
                                  "mal": r.get("mal"), "want": what if what in ("manga", "comics", "book") else None,
                                  "series": series, "have": set(), "status": status, "books": []}
            out.append(item)
        if status == "have":
            item["status"] = "have"
            item["have"] |= set(have)
        if serial and not what:  # may turn out to be novels: 'Une saga, tome 1' is not on AniList
            item["books"].append({"title": title[:200], "author": item["author"], "isbn": r.get("isbn") or "",
                                  "status": status})
    for item in out:
        item["have"] = max(item["have"], default=0)
    return out


# ---------- Naming each line ----------

def same_name(name, titles) -> bool:
    if other_alphabet(name):
        return name_key(name) in {name_key(t) for t in titles if t}
    want = alias_tokens(name)
    return bool(want) and any(want == alias_tokens(t) for t in titles if t)


def titles_of(card) -> list:
    return [card.get("title"), card.get("romaji"), card.get("english"), *(card.get("synonyms") or [])]


def take_manga(item, card, sure):
    item.update(kind="manga", ref=str(card["id"]), name=card.get("title") or item["title"], romaji=card.get("romaji"),
                cover=card.get("cover"), author=(card.get("authors") or [""])[0], year=card.get("year"),
                total=card.get("volumes"), found="sure" if sure else "maybe", readers=card.get("popularity") or 0)


async def match_manga(item) -> bool:
    """AniList's series for a title: sure when one of its titles is that name, maybe when it only starts alike."""
    m = core()
    cards = (await m.svc.search_series(item["title"]))[:5]
    for card in cards:
        if same_name(item["title"], titles_of(card)):
            take_manga(item, card, True)
            return True
    if cards and same_name(item["title"], (await m.svc.french_titles(cards[0]))[0]):
        take_manga(item, cards[0], True)
        return True
    for card in cards:
        if match_series(item["title"], [a for a in map(alias_tokens, filter(None, titles_of(card))) if a])[0]:
            take_manga(item, card, False)
            return True
    return False


async def match_book(item, lang) -> bool:
    import books
    work = await books.find_work(item["title"], item["author"], lang, isbn=item["isbn"])
    if not work:
        return False
    names = [a["name"] for a in work["authors"]]
    local = work["edition_title"] if lang in work.get("edition_langs", []) else None
    item.update(kind="book", ref=work["ref"], name=local or work["title"], cover=books.cover_path(work["cover"]),
                author=names[0] if names else item["author"], year=work["year"], found="sure")
    return True


MAL_QUERY = "query ($ids: [Int]) { Page(perPage: 50) { media(idMal_in: $ids, type: MANGA, isAdult: false) { idMal "


async def match_mal(items):
    """MyAnimeList numbers are on AniList's records: fifty series named by one request, no guessing."""
    svc = core().svc
    data = await svc.anilist(MAL_QUERY + svc.ANILIST_FIELDS + " } } }", {"ids": [i["mal"] for i in items]})
    cards = {x["idMal"]: svc.anilist_card(x) for x in data["Page"]["media"]}
    for item in items:
        if item["mal"] in cards:
            take_manga(item, cards[item["mal"]], True)
        item["mal"] = None  # unknown there: left to the search by title


async def identify(item, lang, job):
    """One line named, or left as 'none'. A numbered series AniList does not know may be novels: its volumes are
    then looked up as books, one line each."""
    if item["want"] == "comics":  # named by its own words, like everywhere in Lire
        ref = core().comics_slug(item["title"])
        item.update(kind="comics", ref=ref, name=item["title"], found="sure") if ref else item.update(found="none")
        return
    if item["want"] == "manga" or (item["series"] and item["want"] != "book"):
        if await match_manga(item) or item["want"] == "manga":
            item.setdefault("found", "none")
            await asyncio.sleep(PACE)
            return
        await asyncio.sleep(PACE)
        if len(item["books"]) > 1:
            for b in item["books"][1:]:
                add_item(job, {**b, "mal": None, "want": "book", "series": False, "have": 0, "books": []})
        if item["books"]:
            item.update(item["books"][0], series=False, want="book", have=0)
    if not (item["want"] or item["author"] or item["isbn"]):
        await match_bare(item, lang)
    elif not await match_book(item, lang):
        item["found"] = "none"


async def match_bare(item, lang):
    """A title and nothing else ('Vagabond', 'Dune'): both catalogues may know one. The manga when many read it, else
    the book of that very name, else whichever is close, for the reader to check."""
    manga, book = dict(item), dict(item)
    known = await match_manga(manga)
    await asyncio.sleep(PACE)
    if known and manga["found"] == "sure" and manga["readers"] >= WELL_KNOWN:
        item.update(manga)
        return
    if await match_book(book, lang):
        if same_name(item["title"], [book["name"]]):
            item.update(book)
            return
        book["found"] = "maybe"
    if known and (manga["found"] == "sure" or not book.get("found")):
        item.update(manga)
    elif book.get("found"):
        item.update(book)
    else:
        item["found"] = "none"


# ---------- The stored import ----------

def add_item(job, item):
    job["last"] += 1
    job["items"].append({**item, "id": job["last"]})


def touch(job, item=None):
    job["rev"] += 1
    if item is not None:
        item["rev"] = job["rev"]


def job_of(uid) -> dict | None:
    if uid not in _jobs:
        with core().db() as con:
            row = con.execute("SELECT data FROM list_imports WHERE user_id = ?", (uid,)).fetchone()
        if not row:
            return None
        _jobs[uid] = json.loads(row[0])
    return _jobs[uid]


def save(uid, job):
    job["saved"] = time.time()
    with core().db() as con:
        con.execute("INSERT OR REPLACE INTO list_imports (user_id, data, updated_at) VALUES (?,?,?)",
                    (uid, json.dumps(job), time.time()))


def wake():
    loop = core().LOOPS.get("lists") or {}
    if loop.get("wake"):
        loop["wake"].set()


async def patiently(step):
    """Run one catalogue call; a refusal or an outage is waited out a few times, then given up (False)."""
    for attempt in range(1, TRIES + 1):
        try:
            await step()
            return True
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            if attempt == TRIES:
                log.warning("list import: %r", exc)
                return False
            after = exc.response.headers.get("retry-after", "") if isinstance(exc, httpx.HTTPStatusError) else ""
            await asyncio.sleep(min(int(after), 90) if after.isdigit() else 3 * attempt)


async def work_through(uid, job):
    """Name what is not named yet, then do what the reader asked for. Stops when another list replaced this one."""
    def current():
        return _jobs.get(uid) is job
    todo = [i for i in job["items"] if "found" not in i and i.get("mal")]
    for at in range(0, len(todo), 50):
        batch = todo[at:at + 50]
        await patiently(lambda batch=batch: match_mal(batch))
        for item in batch:
            item["mal"] = None
            touch(job, item)
        await asyncio.sleep(PACE)
        if not current():
            return
    for item in job["items"]:  # identify() may add lines at the end: the loop reaches them
        if any(i.get("todo") is not None for i in job["items"]):
            await carry_out(uid, job, current)
        if not current():
            return
        if "found" not in item:
            if not await patiently(lambda item=item: identify(item, job["lang"], job)):
                item["found"] = "down"
            touch(job, item)
            if time.time() - job.get("saved", 0) > 5 and current():
                save(uid, job)
    await carry_out(uid, job, current)
    if current():
        save(uid, job)


async def carry_out(uid, job, current):
    user = core().get_user_by_id(uid)
    for item in [i for i in job["items"] if i.get("todo") is not None]:
        if not current() or not user:
            return
        try:  # `todo` stays until it is done: the page follows the import as long as something is left
            item["done"] = await act(user, item, item["todo"], job["lang"])
        except Exception as exc:  # noqa: BLE001  one line that fails never stops the others
            log.warning("list import, %s: %r", item.get("name"), exc)
            item["done"] = "failed"
        item.pop("todo", None)
        touch(job, item)
        save(uid, job)


async def act(user, item, upto, lang) -> str:
    """Follow a series after the volumes already owned, or want a book; a request where approval is needed."""
    import features
    m = core()
    held = features.needs_approval(user)
    if item["kind"] == "book":
        import books
        if not m.mounted("book"):
            return "no_folder"
        card = await books.card_for(item["ref"], lang)
        if not card:
            return "failed"
        entry = {"card": card, "names": [card["title"], *card["editions"].values()], "folders": {}, "kind": "book"}
        if held:
            books.request_book(entry, user, lang)
            return "requested"
        books.ensure_row(entry, lang, monitored=True, user_id=user["id"])
        return "followed"
    if held:
        if item["kind"] != "manga":
            return "needs_trust"
        import anilist
        return "requested" if await anilist.request_series(user, int(item["ref"]), lang, upto) else "nothing"
    monitor.monitor_series(item["kind"], item["ref"], lang, title=item["name"], cover=item.get("cover"),
                           query=item["title"] if item["kind"] == "comics" else "", user_id=user["id"], baseline=upto)
    return "followed"


async def lists_pass():
    """Supervised loop: every import with something left to do, one after the other."""
    with core().db() as con:
        con.execute("DELETE FROM list_imports WHERE user_id NOT IN (SELECT id FROM users)")
        uids = [r[0] for r in con.execute("SELECT user_id FROM list_imports ORDER BY updated_at")]
    for uid in uids:
        job = job_of(uid)
        if job and any("found" not in i or i.get("todo") is not None for i in job["items"]):
            await work_through(uid, job)


LOOP_PLAN = {"lists": (lists_pass, 300, 4 * 3600, 20)}


# ---------- What the page shows ----------

async def library_of(user) -> set:
    import anilist
    hit = _library.get(user["id"])
    if not hit or time.time() - hit[0] > 60:
        hit = _library[user["id"]] = (time.time(), await anilist.library_names(user))
    return hit[1]


async def states(user, items, lang) -> dict:
    """{item id: what Lire already knows of it}: library, followed, requested or missing."""
    import anilist
    import books
    out = {}
    manga = [{"id": int(i["ref"]), "title": i["name"], "romaji": i.get("romaji")} for i in items if i.get("kind") == "manga"]
    marks = anilist.states(user, [e["id"] for e in manga], await library_of(user), {"all": manga}) if manga else {}
    refs = [i["ref"] for i in items if i.get("kind") == "book"]
    rows = {}
    for at in range(0, len(refs), 500):
        rows.update(books.rows_by_ref(refs[at:at + 500], lang))
    with core().db() as con:
        comics = {r[0]: r[1] for r in con.execute("SELECT ref, monitored FROM series_monitor WHERE kind = 'comics' AND "
                                                  "lang = ?", (lang,))}
        asked = {(r[0], r[1]) for r in con.execute("SELECT kind, ref FROM requests WHERE status = 'pending' AND user_id = ?",
                                                   (user["id"],))}
    for i in items:
        kind, ref = i.get("kind"), i.get("ref")
        if kind == "manga":
            out[i["id"]] = marks.get(int(ref), "missing")
        elif kind == "book":
            state = books.list_state(rows.get(ref))
            out[i["id"]] = "library" if state == "owned" else "followed" if state else "missing"
        elif kind == "comics" and ref in comics:
            out[i["id"]] = "followed" if comics[ref] else "library"
        elif kind:
            out[i["id"]] = "missing"
        if out.get(i["id"]) == "missing" and (kind, ref) in asked:
            out[i["id"]] = "requested"
    return out


def shown(item, state) -> dict:
    """One line for the page. `upto`: the last volume the reader has, what following starts after."""
    upto = item["have"] or (item.get("total") or 0 if item["status"] == "have" and item.get("kind") == "manga" else 0)
    return {"id": item["id"], "asked": item["title"], "kind": item.get("kind") or item["want"], "ref": item.get("ref"),
            "title": item.get("name") or item["title"], "author": item.get("author") or "", "cover": item.get("cover"),
            "year": item.get("year"), "total": item.get("total"), "found": item.get("found"), "status": item["status"],
            "upto": upto, "state": state, "todo": item.get("todo") is not None, "done": item.get("done")}


async def view(user, job, since=0) -> dict:
    import features
    m = core()
    items = job["items"]
    fresh = [i for i in items if i.get("rev", 0) > since] if since else items
    marks = await states(user, [i for i in fresh if i.get("found") in ("sure", "maybe")], job["lang"])
    named = sum(1 for i in items if "found" in i)
    return {"list": True, "id": job["id"], "name": job["name"], "lang": job["lang"], "rev": job["rev"], "total": len(items),
            "left": job.get("left", 0), "named": named, "running": named < len(items) or any(i.get("todo") is not None for i in items),
            "approval": features.needs_approval(user), "member_max": MEMBER_MAX, "books_ready": m.mounted("book"),
            "items": [shown(i, marks.get(i["id"])) for i in fresh]}


@router.post("/api/list-import")
async def bring(request: Request, name: str = "", kind: str = "", wish: bool = False, lang: str = ""):
    """The raw bytes of a list (or typed titles). Replaces the reader's previous list."""
    if int(request.headers.get("content-length") or 0) > FILE_MAX:
        raise HTTPException(413, tr("li_too_big"))
    data = bytearray()
    async for piece in request.stream():
        data += piece
        if len(data) > FILE_MAX:
            raise HTTPException(413, tr("li_too_big"))
    kind = kind if kind in ("manga", "comics", "book") else ""

    left = []

    def read():
        return grouped(parse_list(bytes(data)), kind, wish, left)
    try:
        items = await asyncio.to_thread(read)
    except Unreadable as exc:
        raise HTTPException(422, tr(str(exc))) from exc
    user = request.state.user
    job = {"id": int(time.time() * 1000), "name": name.strip()[:120], "lang": core().pick_lang(lang), "rev": 1, "last": 0,
           "left": len(left), "items": []}
    for item in items:
        add_item(job, item)
    _jobs[user["id"]] = job
    save(user["id"], job)
    wake()
    log.info("list import by %s: %s entries", user["username"], len(items))
    return await view(user, job)


@router.get("/api/list-import")
async def current(request: Request, since: int = 0):
    """The reader's list; with `since` (the last `rev` seen) only the lines that changed."""
    job = job_of(request.state.user["id"])
    return await view(request.state.user, job, since) if job else {"list": False}


class Pick(BaseModel):
    id: int
    upto: float = 0  # brought within 0..OWNED_MAX: one odd line never blocks the others


class Apply(BaseModel):
    list_id: int
    items: list[Pick] = Field(min_length=1, max_length=10 * ITEMS_MAX)  # a list grows when its series are novels


@router.post("/api/list-import/apply")
async def apply(body: Apply, request: Request):
    """Follow (or request) the lines the reader kept. The loop does it, so a long list never holds the page."""
    import features
    user = request.state.user
    job = job_of(user["id"])
    if not job or job["id"] != body.list_id:
        raise HTTPException(409, tr("li_replaced"))
    if features.needs_approval(user) and len(body.items) > MEMBER_MAX:
        raise HTTPException(400, tr("li_member_max", n=MEMBER_MAX))
    by_id = {i["id"]: i for i in job["items"]}
    n = 0
    for pick in body.items:
        item = by_id.get(pick.id)
        if item and item.get("found") in ("sure", "maybe") and item.get("done") not in ("followed", "requested"):
            item["todo"] = int(max(0, min(OWNED_MAX, pick.upto)))
            touch(job, item)
            n += 1
    save(user["id"], job)
    wake()
    return {"queued": n}


@router.delete("/api/list-import")
async def forget(request: Request):
    """Drop the list. What was followed or requested from it stays."""
    uid = request.state.user["id"]
    _jobs.pop(uid, None)
    with core().db() as con:
        con.execute("DELETE FROM list_imports WHERE user_id = ?", (uid,))
    return {"list": False}
