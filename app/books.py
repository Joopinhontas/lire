"""Books (ebooks and audiobooks): the book and author pages, getting a book, following an author, the free books
and free audiobooks rows, listening in Audiobookshelf, and the scan of books already on disk.

A book is a `series_monitor` row of kind 'book' (ref: the Open Library work 'OL...W', or 'gb:<id>' for a book only
Google Books announces) with one volume, the work itself. Everything else is the shared machinery: the wanted search
grabs it (monitor.search_series), the import pipeline files it (book_tidy), Wanted, Calendar, Activity, requests and
history list it. What is owned is read from the disk, not from a reader: the work's folder holds a book file or not.

Folders: '<Author>/<Title>/<Title>.epub', or '<Author>/<Series>/<NN> - <Title>/' for a numbered book of a series
(kinds.folder_name, folder_for). The title is the edition title of the shelf's language when one is known.

Members who need approval get requests instead of downloads: the Get button asks for the book (a request without a
release, approved through approve()), and an author they follow turns each new book into such a request.

The audiobook of a work is a second row (kind 'audiobook', same ref and language) in the same work folder: the
book page shows one tile per format, and Audiobookshelf shows both formats as one item. Everything audio appears
only once Audiobookshelf is set up (audio_ready): without it nobody could listen to what Lire fetches."""
import asyncio
import json
import logging
import re
import time
from collections import Counter
from datetime import date
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

import abs as audiobookshelf
import book_packs
import book_tidy
import direct
import disk
import events
import googlebooks as gb
import gutendex
import i18n
import kinds
import librivox
import meta
import monitor
import openlibrary as ol
import owned
import parse_book as pb
import profiles
import releases_calendar as rc
from i18n import tr
from parse import LANGS, tokens

router = APIRouter()
log = logging.getLogger("lire")
KIND = "book"
AUDIO = "audiobook"  # the same work, listened to: its own row, its tile next to the ebook's
CHECK_EVERY = 24 * 3600  # an author followed is looked at once a day
AUTHORS_MAX = 5  # authors looked at per pass
SCAN_MAX = 10  # book folders matched to Open Library per pass
SCAN_RETRY = 86400  # a folder Open Library did not recognise is tried again a day later
NO_EDITION_GAP = 7 * 86400  # a book without an edition in the shelf language is searched once a week only
RECENT_YEARS = 5  # a new work of a followed author counts when first published this close to the follow date
FREE_TTL = 7 * 86400
BOOK_EXTS = tuple(f".{x}" for x in pb.EBOOK_FORMATS)
AUDIO_EXTS = tuple(f".{x}" for x in pb.AUDIO_FORMATS)
EXTS = {KIND: BOOK_EXTS, AUDIO: AUDIO_EXTS}
PART_DIR = re.compile(r"^(?:part|partie|chapter|chapitre|book|livre|section|side)[\s._-]*"
                      r"(?:\d+|[ivx]+|one|two|three|four|five|un|deux|trois|quatre|cinq)\b", re.I)  # of an audiobook
SKIPPED_SUFFIXES = (".part", ".!qb", ".replaced", ".extra")
AUDIBLE_TTL = 7 * 86400  # narrator and length of a work's audiobook (Audible, through Audiobookshelf)
FREE_AUDIO_MAX = 2 * 2**30  # a whole free audiobook (LibriVox: 64 kbps MP3, rarely above 500 MB)
FREE_AUDIO_TRACKS = 400
MATCH_TRIES, MATCH_GAP = 12, 10.0  # after an import, the new item is looked for this many times, seconds apart
COVER_SOURCES = {  # the only images the cover proxy fetches: built here from an id, never from a client URL
    "ol": ("https://covers.openlibrary.org/b/id/{id}-M.jpg", r"\d{1,12}"),
    "ola": ("https://covers.openlibrary.org/a/id/{id}-M.jpg", r"\d{1,12}"),
    "gb": ("https://books.google.com/books/content?id={id}&printsec=frontcover&img=1&zoom=1", r"[A-Za-z0-9_-]{6,20}"),
    "pg": ("https://www.gutenberg.org/cache/epub/{id}/pg{id}.cover.medium.jpg", r"\d{1,7}"),
    "ia": ("https://archive.org/services/img/{id}", r"[A-Za-z0-9][A-Za-z0-9._-]{2,99}"),  # a LibriVox recording
}
_scan_tried: dict[str, float] = {}
_free = {"task": None}
_audio_jobs: dict[int, dict] = {}  # LibriVox downloads under way (or failed), by LibriVox id
_tasks: set = set()  # background tasks kept alive until they end

i18n.MESSAGES.update({
    "book_unknown": {"fr": "Livre introuvable sur Open Library.", "en": "Book not found on Open Library."},
    "author_unknown": {"fr": "Auteur introuvable sur Open Library.", "en": "Author not found on Open Library."},
    "books_down": {"fr": "Open Library ne répond pas pour l'instant, réessaie dans un moment.",
                   "en": "Open Library is not answering right now, try again in a moment."},
    "free_failed": {"fr": "Ce livre gratuit n'a pas pu être téléchargé ({err}).",
                    "en": "This free book could not be downloaded ({err})."},
    "free_owned": {"fr": "Ce livre est déjà dans la bibliothèque.", "en": "This book is already in the library."},
    "no_books_folder": {"fr": "Le dossier des livres n'est pas monté : ajoute-le dans Réglages > Médias.",
                        "en": "The books folder is not mounted: add it in Settings > Media."},
    "no_abs": {"fr": "Les livres audio passent par Audiobookshelf : ajoute-le dans Réglages > Médias.",
               "en": "Audiobooks go through Audiobookshelf: add it in Settings > Media."},
    "free_audio_owned": {"fr": "Ce livre audio est déjà dans la bibliothèque.",
                         "en": "This audiobook is already in the library."},
    "free_audio_unknown": {"fr": "Livre audio introuvable sur LibriVox.", "en": "Audiobook not found on LibriVox."},
})


def audio_ready() -> bool:
    """Audiobooks show only once Audiobookshelf is set up: it is where they are listened to."""
    return AUDIO in kinds.shown()


def medium_of(kind) -> str:
    return pb.AUDIO if kind == AUDIO else pb.EBOOK


def core():
    import main
    return main


def db():
    return core().db()


def today() -> str:
    return rc.today()


# ---------- Covers ----------

def cover_path(url) -> str | None:
    """Lire's own address of a known cover (the page's CSP only allows Lire's images), None for anything else."""
    if not url:
        return None
    if url.startswith("/api/books/cover/"):  # already Lire's (before 3.0.2, the id was in the path)
        return re.sub(r"^(/api/books/cover/[a-z]+)/([^/?]+)$", r"\1?id=\2", url)
    for source, rx in (("ol", r"covers\.openlibrary\.org/b/id/(\d+)-"), ("ola", r"covers\.openlibrary\.org/a/id/(\d+)-"),
                       ("gb", r"books\.google\.com/books/(?:content|publisher/content)\?(?:[^#]*&)?id=([A-Za-z0-9_-]+)"),
                       ("pg", r"gutenberg\.org/cache/epub/(\d+)/"),
                       ("ia", r"archive\.org/(?:compress|services/img|details|download)/([A-Za-z0-9][A-Za-z0-9._-]{2,99})")):
        m = re.search(rx, url)
        if m:
            return f"/api/books/cover/{source}?id={m.group(1)}"  # the id in the query: see art.py
    return None


@router.get("/api/books/cover/{source}")
async def one_book_cover(source: str, id: str):
    return await book_cover(source, id)


@router.get("/api/books/cover/{source}/{cover_id}")  # its address before 3.0.2, kept for the ones already stored
async def book_cover(source: str, cover_id: str):
    """A cover of Open Library, Google Books, Project Gutenberg or archive.org (LibriVox), fetched once and kept as a
    WebP thumbnail (make_thumbnail), sent as such."""
    m = core()
    if source not in COVER_SOURCES or not re.fullmatch(COVER_SOURCES[source][1], cover_id):
        raise HTTPException(404)
    path = m.COVER_DIR / "books" / f"{source}-{cover_id}.jpg"
    if not path.is_file():
        try:
            r = await m.svc.http.get(COVER_SOURCES[source][0].format(id=cover_id), follow_redirects=True, timeout=30)
            r.raise_for_status()
            thumb = m.make_thumbnail(r.content)
        except (httpx.HTTPError, OSError, ValueError) as exc:
            log.info("book cover %s/%s: %r", source, cover_id, exc)
            raise HTTPException(404) from exc
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_bytes(thumb)
        part.replace(path)
    return Response(path.read_bytes(), media_type="image/webp", headers={"Cache-Control": "public, max-age=604800"})


# ---------- The card of a work ----------

def year_of(value) -> int | None:
    m = re.match(r"^(\d{4})", str(value or ""))
    return int(m.group(1)) if m else None


def title_in(card, lang) -> str:
    return ((card or {}).get("editions") or {}).get(lang) or (card or {}).get("title") or ""


def stored_card(ref):
    """The card a row keeps (books only Google Books announces have no other source)."""
    with db() as con:
        row = con.execute("SELECT card FROM series_monitor WHERE kind IN (?, ?) AND ref = ? AND card IS NOT NULL "
                          "ORDER BY id DESC", (KIND, AUDIO, ref)).fetchone()
    return json.loads(row[0]) if row else None


async def card_for(ref, lang="fr") -> dict | None:
    """Everything the pages show about one work: titles of each language's editions, authors with their refs,
    series and position, year, cover, description, ISBNs. None when the work is unknown."""
    if ref.startswith("gb:"):
        return stored_card(ref)
    if not ol.valid_work(ref):
        return None
    work, eds, summary = await asyncio.gather(ol.work(ref), ol.editions(ref), ol.work_summary(ref, lang))
    if not work and not summary:
        return None
    work, summary, eds = work or {}, summary or {}, eds or {}
    langs = (eds.get("langs") or {})
    editions = {lg: v["title"] for lg, v in langs.items() if lg in LANGS and v.get("title")}
    if summary.get("edition_title") and lang not in editions and lang in summary.get("edition_langs", []):
        editions[lang] = summary["edition_title"]
    authors = summary.get("authors") or []
    if not authors and work.get("authors"):
        found = await asyncio.gather(*(ol.author(a) for a in work["authors"][:3]))
        authors = [{"ref": a["ref"], "name": a["name"]} for a in found if a]
    series = summary.get("series")
    title = work.get("title") or summary.get("title") or ref
    cover = cover_path(work.get("cover") or summary.get("cover"))
    card = {"id": ref, "title": title, "english": editions.get("en"), "romaji": None, "synonyms": [],
            "editions": editions, "isbn": {lg: v.get("isbn13") or [] for lg, v in langs.items() if lg in LANGS},
            "authors": [a["name"] for a in authors], "author_refs": [a["ref"] for a in authors],
            "series": series, "position": (series or {}).get("position"),
            "year": summary.get("year") or work.get("year"), "cover": cover,
            "description": work.get("description") or "", "subjects": work.get("subjects") or [],
            "languages": summary.get("languages") or [], "published": {}, "format": "BOOK", "status": "FINISHED",
            "volumes": 1, "chapters": None, "color": None, "country": None}
    card["other_names"] = await other_names(authors)
    card["others"] = await other_titles(card, lang)  # kept with the row: the latest uploads are read without a request
    return card


async def other_names(authors) -> list:
    """The names in Latin letters of the authors a catalogue writes in another alphabet: releases use those."""
    out = []
    for a in authors:
        if a.get("ref") and not pb.author_tokens([a["name"]]):
            out += [n for n in ((await ol.author(a["ref"])) or {}).get("alternate_names") or [] if pb.author_tokens([n])]
    return out


async def published_date(card, lang) -> str | None:
    """The publication date of the edition in `lang` (Google Books), 'YYYY-MM-DD' or 'YYYY-MM' or 'YYYY'."""
    title = title_in(card, lang)
    if not title:
        return None
    try:
        found = await gb.describe(title, (card.get("authors") or [""])[0], lang)
    except httpx.HTTPError:
        return None
    if not found or not found.get("published"):
        return None
    words = set(tokens(found.get("title") or ""))
    if not set(tokens(title)) & words:  # another book of the author
        return None
    return found["published"]


def full_date(value) -> str | None:
    """A date the calendar can use: 'YYYY-MM-DD' only."""
    return value if value and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else None


def work_of(card) -> pb.Work:
    titles = [(card.get("title") or "", None)] + [(t, lg) for lg, t in (card.get("editions") or {}).items()]
    work = pb.Work(titles=titles, authors=[*(card.get("authors") or []), *(card.get("other_names") or [])],
                   position=card.get("position"), series=(card.get("series") or {}).get("name") or "")
    work.others = tuple(o for o in card.get("others") or () if o and not pb.same_work(o, work))
    return work


def search_terms(card) -> list:
    """Indexer searches for a work: each distinct title, with the author's surname when the title is short."""
    surname = next(iter(pb.surnames([*(card.get("authors") or []), *(card.get("other_names") or [])])), "")
    out = []
    for text in [card.get("title"), *(card.get("editions") or {}).values()]:
        if not text:
            continue
        alias = tuple(tokens(re.split(r"\s*[:(]", text)[0]) or tokens(text))
        term = f"{text} {surname}".strip() if pb.is_short(alias) else re.split(r"\s*[:(]", text)[0].strip() or text
        if " ".join(tokens(term)) not in {" ".join(tokens(t)) for t in out}:
            out.append(term)
    return out[:3]


def folder_for(card, lang) -> str:
    """'<Author>/<Title>', or '<Author>/<Series>/<NN> - <Title>' for a numbered book of a series."""
    title = title_in(card, lang)
    base = kinds.folder_name(KIND, title, card.get("authors") or ())
    series, position = card.get("series"), card.get("position")
    if series and position and str(position).isdigit() and int(position) < 1000:
        author = base.split("/")[0]
        return f"{author}/{kinds.clean_name(series['name'], 80) or 'Series'}/{int(position):02d} - " \
               f"{kinds.clean_name(title) or 'Untitled'}"
    return base


async def other_titles(card, lang="fr") -> list:
    """Titles of the author's other works and of the other books of the series: a release naming one of them is not
    this book. The series is asked for too: only a part of a long bibliography is read."""
    refs, series = card.get("author_refs") or [], card.get("series") or {}
    works = (await ol.author_works(refs[0], 100) or []) if refs else []
    for lg in dict.fromkeys((lang, core().DEFAULT_LANG)) if series.get("key") else ():
        works = works + (await ol.series_works(series["key"], lg) or [])
    return list(dict.fromkeys(t for w in works if w["ref"] != card["id"]
                              for t in (w["title"], w.get("edition_title")) if t))


async def load_book(ref, query="", refresh=False, title="", kind=KIND):
    """The loader of the book and audiobook kinds (kinds.py): one work and the indexer releases that name it, read
    as ebooks or as audiobooks. The audiobook entry reuses the card the ebook entry fetched."""
    m = core()
    k = kinds.get(kind)
    key = k.cache_key(ref)
    hit = m.cache.get(key)
    if hit and not refresh and time.time() - hit["at"] < m.CACHE_TTL:
        return hit
    card = (hit or {}).get("card") if hit and not refresh else None
    if not card and kind != KIND and not refresh:
        card = (m.cache.get(kinds.get(KIND).cache_key(ref)) or {}).get("card")
    card = card or await card_for(ref)
    if not card:
        raise HTTPException(404, tr("book_unknown"))
    if "others" not in card:  # a book only Google Books announces
        card["others"] = await other_titles(card)
    work = work_of(card)
    raws, failed = await m.svc.prowlarr_many(search_terms(card), k.search)
    releases = [pb.analyse(r, work, categories=k.categories, lang=None, medium=medium_of(kind)) for r in raws]
    folders = {lang: folder_for(card, lang) for lang in LANGS}
    entry = {"at": time.time(), "card": card, "fr": [card["editions"]["fr"]] if card.get("editions", {}).get("fr") else [],
             "names": list(dict.fromkeys(t for t, _ in work.titles if t)), "queries": {query} if query else set(),
             "releases": releases, "by_key": {m.release_key(r.raw): r for r in releases},
             "folder": folders[m.DEFAULT_LANG], "folders": folders, "kind": kind, "tag": kinds.tag(kind, ref),
             "anilist_id": None, "partial": failed > 0, "cut": getattr(raws, "cut", False)}
    m.cache[key] = entry
    return entry


# ---------- What is owned, wanted, on its way ----------

def book_files(folder: Path, kind=KIND, links=True) -> list[Path]:
    """The ebook files (or, for the audiobook kind, the audio files) of a work folder, disc folders included. `links`:
    linked folders too, not for a caller that renames what it finds."""
    exts = EXTS[kind]  # hidden folders hold downloads under way (free audiobooks): not owned yet
    return sorted(p for p in (folder / rel for rel in disk.walk(folder, links)) if p.suffix.lower() in exts
                  and not p.name.lower().endswith(SKIPPED_SUFFIXES) and owned.whole_file(p))


def disk_file(lang, folder, kind=KIND, book: owned.Wanted | None = None) -> Path | None:
    """The book file of a work folder on a shelf: in the best format there, the one named most like the work (a pack
    leaves other books there too); None when there is none. For an audiobook: its first audio file of the best format.
    `book`: a file that clearly is another volume does not count (owned.says_another)."""
    if not folder:
        return None
    root = core().shelf(kind, lang)["local"]
    files = book_files(root / folder, kind)
    if book:
        files = [p for p in files if not owned.says_another(p.relative_to(root / folder).as_posix(), book, kind)]
    if not files:
        return None
    best = pb.best_format([p.name for p in files], pb.AUDIO_ORDER if kind == AUDIO else pb.EBOOK_ORDER)
    first = next((p for p in files if p.name == best), files[0])
    if kind == AUDIO:
        return first
    wanted = set(tokens(re.sub(r"^\d{1,3} - ", "", folder.split("/")[-1])))
    wanted = wanted - pb.STOP or wanted

    def likeness(p):
        words = set(tokens(p.stem))
        return (len(words & wanted), -len(words - wanted)) if words & wanted else (0, 0)
    fmt = profiles.file_format(first.name)
    return max([first, *(p for p in files if profiles.file_format(p.name) == fmt)], key=likeness)


def row_of(ref, lang, kind=KIND):
    rows = monitor.series_rows("WHERE kind = ? AND ref = ? AND lang = ?", (kind, ref, lang))
    return rows[0] if rows else None


def row_at(folder, lang, kind=KIND):
    """The row of a work folder on a shelf."""
    rows = monitor.series_rows("WHERE kind = ? AND folder = ? AND lang = ?", (kind, folder, lang))
    return rows[0] if rows else None


def rows_by_ref(refs, lang, kind=KIND) -> dict:
    refs = [r for r in refs if r]
    if not refs:
        return {}
    marks = ",".join("?" * len(refs))
    rows = monitor.series_rows(f"WHERE kind = ? AND lang = ? AND ref IN ({marks})", (kind, lang, *refs))
    return {s["ref"]: s for s in rows}


def volume_of(s):
    vols = monitor.volume_rows(s["id"]) if s else []
    return vols[0] if vols else None


async def downloading_refs(lang, kind=KIND) -> set:
    """Refs of books (or audiobooks) whose download is under way on this shelf."""
    out = set()
    for (tag, tlang), vols in (await monitor.downloading_map()).items():
        parsed = kinds.parse_tag(tag)
        if parsed and parsed[0] == kind and tlang == lang and vols:
            out.add(parsed[1])
    return out


def pending_request(user, ref, lang, kind=KIND):
    with db() as con:
        row = con.execute("SELECT id FROM requests WHERE user_id = ? AND kind = ? AND ref = ? AND lang = ? "
                          "AND status = 'pending'", (user["id"], kind, ref, lang)).fetchone()
    return row[0] if row else None


def state_of(s, owned, downloading, requested, date_value, ready):
    """One word for a format tile: owned, downloading, requested, unreleased, wanted, ready or none."""
    if owned:
        return "owned"
    if downloading:
        return "downloading"
    if requested:
        return "requested"
    if date_value and full_date(date_value) and date_value > today():
        return "unreleased"
    if s and s["monitored"]:
        return "wanted"
    return "ready" if ready else "none"


def list_state(s, downloading=frozenset()) -> str | None:
    """The state a list shows for a work (search results, author page, series strip), from its row alone."""
    if not s:
        return None
    v = volume_of(s)
    if v and v["has_file"]:
        return "owned"
    if s["ref"] in downloading:
        return "downloading"
    if v and v["release_date"] and v["release_date"] > today():
        return "unreleased"
    return "wanted" if s["monitored"] else None


def acceptable(entry, lang, prof):
    """Releases an automatic grab may take on this shelf, best first."""
    rps = profiles.release_profiles(True)
    dead = core().failed_hashes()
    ok = [r for r in core().in_lang(entry["releases"], lang) if not r.reject and not r.by_hand
          and r.info_hash not in dead and profiles.rejection(r, prof, rps) is None]
    return sorted(ok, key=lambda r: -profiles.weight(r, prof, rps))


def release_view(m, key, r, by_hash):
    t = by_hash.get(r.info_hash or "")
    return {"key": key, "title": r.title, "seeders": r.seeders, "size": r.size, "format": r.fmt,
            "formats": sorted(r.formats), "official": r.official, "collection": r.collection, "doubt": r.doubt,
            "state": m.release_state(t),
            "progress": round(t.get("progress", 0), 3) if t else None}


async def format_view(entry, lang, user, by_hash, released=None):
    """One format tile of the book page (ebook or audiobook): its state in one word, the file owned, the best
    release, and the other releases of the shelf."""
    m = core()
    kind, ref = entry["kind"], entry["card"]["id"]
    s = row_of(ref, lang, kind)
    folder = (s or {}).get("folder") or entry["folders"].get(lang) or entry["folder"]
    asking = {"kind": kind, "ref": ref, "lang": lang, "folder": folder, "title": (s or {}).get("title")}
    found = disk_file(lang, folder, kind, owned.wanted(asking, entry["card"]))
    v = volume_of(s)
    if not found and not (v and v["has_file"]):  # on the shelf under another name, as far as Lire read it already
        hit = await owned.find(asking, entry["card"], now=False)
        found = hit and hit.file
    have = bool(found) or bool(v and v["has_file"])
    downloading = ref in await downloading_refs(lang, kind)
    prof = profiles.profile(s["profile_id"] if s else None, kind)
    ok = acceptable(entry, lang, prof)
    keys = {id(r): k for k, r in entry["by_key"].items()}
    asked = pending_request(user, ref, lang, kind)
    released = (v or {}).get("release_date") or released
    in_shelf = m.in_lang(entry["releases"], lang)
    others = [release_view(m, keys[id(r)], r, by_hash) for r in in_shelf if not r.reject]
    others.sort(key=lambda x: (x["collection"], x["doubt"], x["state"] != "available", -x["seeders"]))
    under_way = {x["state"] for x in others} & {"downloading", "awaiting"}
    tile = {"state": state_of(s, have, downloading, asked, released, bool(ok)), "date": released,
            "awaiting": under_way == {"awaiting"},  # downloaded, its files not there yet
            "file": found.name if found else Path((v or {}).get("file") or "").name or None,
            "best": release_view(m, keys[id(ok[0])], ok[0], by_hash) if ok else None,
            "monitored": bool(s and s["monitored"]), "series_id": s["id"] if s else None, "request": asked}
    return tile, others, in_shelf, folder


async def audio_tile(entry, lang, user, by_hash, released):
    """The audiobook tile: the ebook tile's fields, plus the narrator and length Audible gives, how many audio
    files (tracks) are owned and in which formats, and the Audiobookshelf page to listen when the work is there."""
    m = core()
    tile, others, in_shelf, folder = await format_view(entry, lang, user, by_hash, released)
    files = book_files(m.shelf(AUDIO, lang)["local"] / folder, AUDIO) if folder else []
    listen = None
    if tile["state"] == "owned":
        try:
            item = await audiobookshelf.item_of(m.shelf(AUDIO, lang), folder)
        except httpx.HTTPError as exc:
            log.info("audiobookshelf item of %s: %r", folder, exc)
            item = None
        listen = audiobookshelf.client.item_url(item["id"]) if item else None
    heard = await audible_of(entry["card"], lang)
    tile.update(files=len(files), formats=sorted({p.suffix.lstrip(".").upper() for p in files}), listen=listen, narrator=(heard or {}).get("narrator") or None,
                minutes=(heard or {}).get("minutes") or None,
                releases=others, found=len([r for r in in_shelf if r.reject != "wrong_category"]))
    return tile


async def book_view(entry, lang, user, audio=None):
    """The book page: the work, one tile per format (the audiobook tile only once Audiobookshelf is set up)."""
    m = core()
    card, ref = entry["card"], entry["card"]["id"]
    by_hash = {t["hash"].lower(): t for t in await m.svc.qbit.torrents()}
    s = row_of(ref, lang)
    v = volume_of(s)
    released = (v or {}).get("release_date") or card.get("published", {}).get(lang)
    if released is None and not disk_file(lang, (s or {}).get("folder") or entry["folders"].get(lang) or entry["folder"]):
        released = await published_date(card, lang)
        if released:
            card.setdefault("published", {})[lang] = released
    ebook, others, in_shelf, folder = await format_view(entry, lang, user, by_hash, released)
    asked = ebook.pop("request")
    audiobook = None
    if audio is not None and audio_ready():
        audiobook = await audio_tile(audio, lang, user, by_hash, None)
    rejected = Counter(r.reject for r in in_shelf if r.reject and r.reject != "wrong_category")
    languages = [{"code": lg, "edition": bool((card.get("editions") or {}).get(lg)),
                  "releases": len([r for r in m.in_lang(entry["releases"], lg) if not r.reject])} for lg in LANGS]
    title = title_in(card, lang)
    import features
    return {
        "card": {k: v for k, v in card.items() if k not in ("others", "other_names")},
        "ref": ref, "lang": lang, "title": title, "original": card["title"] if title != card["title"] else None,
        "languages": [x for x in languages if x["edition"] or x["releases"] or x["code"] == lang],
        "no_edition": not (card.get("editions") or {}).get(lang) and not [r for r in in_shelf if not r.reject],
        "ebook": ebook, "audiobook": audiobook,
        "can_get": not features.needs_approval(user), "request": asked,
        "releases": others, "rejected": rejected.most_common(6),
        "found": len([r for r in in_shelf if r.reject != "wrong_category"]), "partial": entry.get("partial", False),
        "cut": entry.get("cut", False),
        "folder": folder, "mounted": m.mounted(KIND),
        "authors": [{"ref": r, "name": n} for r, n in zip(card.get("author_refs") or [], card.get("authors") or [])],
        "series": card.get("series"),
        "synopsis": card.get("description") or "",
    }


# ---------- Rows ----------

def ensure_row(entry, lang, *, monitored, user_id=None, author_ref=None) -> dict:
    """The book's row on a shelf (or its audiobook's, by the entry's kind), made or updated: one volume, its
    release date, the file on disk. Both rows of a work share its folder."""
    card, kind = entry["card"], entry.get("kind") or KIND
    ref, title = card["id"], title_in(card, lang)
    existing = row_of(ref, lang, kind)
    twin = None if existing else row_of(ref, lang, AUDIO if kind == KIND else KIND)
    folder = ((existing or {}).get("folder") or (twin or {}).get("folder") or entry.get("folders", {}).get(lang)
              or folder_for(card, lang))
    if monitored:
        sid, _ = monitor.monitor_series(kind, ref, lang, title=title, cover=card.get("cover"), query=title,
                                        user_id=user_id)
    elif existing:
        sid = existing["id"]
    else:
        with db() as con:
            sid = con.execute("INSERT INTO series_monitor (kind, ref, lang, title, cover, query, monitored, user_id, "
                              "added_at) VALUES (?,?,?,?,?,?,0,?,?)", (kind, ref, lang, title, card.get("cover"), title,
                                                                       user_id, time.time())).lastrowid
    names = entry.get("names") or [title]
    with db() as con:
        con.execute("UPDATE series_monitor SET card = ?, names = ?, folder = ?, title = ?, status = 'FINISHED', "
                    "total = 1, monitor_new = 0, author_ref = COALESCE(author_ref, ?), "
                    "refreshed_at = MAX(refreshed_at, ?) WHERE id = ?",
                    (json.dumps(card), json.dumps(names), folder, title, author_ref, time.time(), sid))
        con.execute("INSERT OR IGNORE INTO series_volumes (series_id, number, monitored) VALUES (?, 1, 1)", (sid,))
        if monitored:
            con.execute("UPDATE series_volumes SET monitored = 1 WHERE series_id = ?", (sid,))
        released = full_date((card.get("published") or {}).get(lang)) if kind == KIND else None
        if released:
            con.execute("UPDATE series_volumes SET release_date = ? WHERE series_id = ?", (released, sid))
    found = disk_file(lang, folder, kind, owned.wanted({"lang": lang, "folder": folder, "title": title}, card))
    if found:
        with db() as con:
            con.execute("UPDATE series_volumes SET has_file = 1, file = ?, fmt = ? WHERE series_id = ?",
                        (str(found), profiles.file_format(found.name), sid))
    return monitor.one_series(sid)


async def refresh(s):
    """monitor.refresh_series for books and audiobooks: the file on disk, the card, the publication date of the
    edition (ebooks only: an audiobook's date is not known)."""
    card, kind = s["card"], s["kind"]
    if not card or time.time() - (s["refreshed_at"] or 0) > 7 * 86400 or not card.get("editions"):
        card = await card_for(s["ref"], s["lang"]) or card
    if not card:
        with db() as con:
            con.execute("UPDATE series_monitor SET refreshed_at = ? WHERE id = ?", (time.time(), s["id"]))
        return {"files": 0, "dates": 0}
    date_value = full_date(await published_date(card, s["lang"])) if kind == KIND else None
    if date_value:
        card.setdefault("published", {})[s["lang"]] = date_value
    s["folder"] = folder = s["folder"] or folder_for(card, s["lang"])
    v = volume_of(s) or {"file": None, "has_file": 0, "fmt": None}
    found = await asyncio.to_thread(disk_file, s["lang"], folder, kind, owned.wanted(s, card)) or kept_file(s, v)
    found = found or await book_packs.elsewhere(s, card)
    if not found and (hit := await owned.find(s, card)):
        found, folder = hit.file, hit.folder or folder
    have, file, fmt = bool(found), found and str(found), found and profiles.file_format(found.name)
    if not found and v["has_file"] and (await monitor.shelf_lost(kind, s["lang"])
                                        or disk.maybe_there(v["file"] or "", owned.shelf_root(s["lang"]))):
        have, file, fmt = True, v["file"], v["fmt"]  # its disk is not there: what was known still stands
    with db() as con:
        con.execute("INSERT OR IGNORE INTO series_volumes (series_id, number, monitored) VALUES (?, 1, ?)",
                    (s["id"], int(s["monitored"])))
        con.execute("UPDATE series_volumes SET has_file = ?, file = ?, fmt = ? WHERE series_id = ?",
                    (int(have), file, fmt, s["id"]))
        if date_value:
            con.execute("UPDATE series_volumes SET release_date = ? WHERE series_id = ?", (date_value, s["id"]))
        con.execute("UPDATE series_monitor SET card = ?, folder = ?, title = ?, status = 'FINISHED', total = 1, "
                    "cover = COALESCE(cover, ?), refreshed_at = ? WHERE id = ?",
                    (json.dumps(card), folder, s["title"] or title_in(card, s["lang"]), card.get("cover"),
                     time.time(), s["id"]))
    return {"files": int(have), "dates": int(bool(date_value))}


def kept_file(s, v) -> Path | None:
    """The file a refresh found outside the book's own folder (owned.py, book_packs.elsewhere), while it is there."""
    path = Path(v["file"]) if v["has_file"] and v["file"] else None
    ours = path and owned.shelf_root(s["lang"]) in path.parents and path.suffix.lower() in EXTS[s["kind"]]
    return path if ours and not owned.in_own_folder(s, path) and owned.whole_file(path) else None


async def landed_file(s) -> Path | None:
    """The file in the book's own folder once a download of Lire's went through: another program may bring it there
    hours after the last refresh. What a download set aside left there is not the book."""
    with db() as con:
        failed = [r[0] for r in con.execute("SELECT f.info_hash IS NOT NULL FROM grabs g LEFT JOIN failed f ON "
                                            "f.info_hash = g.info_hash WHERE g.folder = ?", (s["folder"],))]
    found = (disk_file(s["lang"], s["folder"], s["kind"], owned.wanted(s, s["card"]))
             if failed and not any(failed) else None)
    try:
        return found if found and found not in await owned.arriving(owned.shelf_root(s["lang"])) else None
    except (httpx.HTTPError, RuntimeError):
        return None


async def note_pack(s) -> bool:
    """Mark a book as owned when its file came since the last refresh: through a pack, or under another folder name.
    True when it did."""
    v = volume_of(s)
    if not v or v["has_file"]:
        return False
    found = await landed_file(s) or await book_packs.elsewhere(s, s["card"])
    hit = owned.Hit(found, None) if found else await owned.find(s, s["card"])
    if hit:
        owned.keep((s, hit))
    return bool(hit)


def due_later(s) -> bool:
    """True when a monitored book is left out of this search run: no edition in its language is known, and it was
    searched less than a week ago (the translation may never come; the indexers are not asked every day)."""
    card = s.get("card") or {}
    if (card.get("editions") or {}).get(s["lang"]) or s["kind"] not in (KIND, AUDIO):
        return False
    return time.time() - (s["searched_at"] or 0) < NO_EDITION_GAP


def rss_releases(s, raws):
    """monitor.rss_matches for books and audiobooks: the latest uploads read against the work's titles and
    authors, as the row's medium."""
    card = s["card"] or {"title": s["title"], "authors": []}
    work = work_of(card)
    return [pb.analyse(raw, work, categories=kinds.get(s["kind"]).categories, lang=None, medium=medium_of(s["kind"]))
            for raw in raws]


# ---------- Getting a book ----------

def request_book(entry, user, lang):
    """A member's request for a book, with no release chosen: the admin's approval makes Lire look for it."""
    card, kind = entry["card"], entry.get("kind") or KIND
    ref, title = card["id"], title_in(card, lang)
    rid = pending_request(user, ref, lang, kind)
    if rid:
        return rid
    with db() as con:
        rid = con.execute("INSERT INTO requests (user_id, kind, ref, query, lang, title, cover, keys, volumes, size, "
                          "created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (user["id"], kind, ref, title, lang, title, card.get("cover"), "[]", "[1]", 0,
                           time.time())).lastrowid
    events.tell("request_created", title, user["username"], "#/approbations", admins=True)
    return rid


async def get_book(entry, lang, user, key=None):
    """The Get button: a chosen release now, else the book is wanted and searched at once (a book not out yet is
    kept for its release day). Members who need approval get a request instead."""
    m = core()
    import features
    if features.needs_approval(user):
        if key:
            features.hold(entry, [key], user, lang)
        else:
            request_book(entry, user, lang)
        return
    if not m.mounted(entry.get("kind") or KIND):
        raise HTTPException(409, tr("no_books_folder"))
    s = ensure_row(entry, lang, monitored=True, user_id=user["id"])
    if key:
        res = await m.grab_entry(entry, [key], user["id"], lang)
        if res["added"] or res["skipped"]:
            with db() as con:
                con.execute("UPDATE series_volumes SET grabbed_at = ? WHERE series_id = ?", (time.time(), s["id"]))
        elif res["errors"]:
            raise HTTPException(409, res["errors"][0]["error"])
        return
    v = volume_of(s)
    if v and (v["has_file"] or (v["release_date"] and v["release_date"] > today())):
        return
    await monitor.search_series(s, numbers={1}, user=user, entry=entry)


async def approve(r, approver):
    """An approved request without a release: the book (or its audiobook) becomes wanted for the member and is
    searched now."""
    entry = await load_book(r["ref"], r["query"] or "", False, title=r["title"] or "",
                            kind=AUDIO if r["kind"] == AUDIO else KIND)
    s = ensure_row(entry, r["lang"], monitored=True, user_id=r["user_id"])
    with db() as con:  # approved from now on: this search and the later ones grab for the member, who is told
        con.execute("UPDATE requests SET status = 'approved', decided_at = ?, decided_by = ? WHERE id = ?",
                    (time.time(), approver["id"], r["id"]))
    try:
        result = await monitor.search_series(s, numbers={1}, entry=entry)
    except (httpx.HTTPError, HTTPException, core().ServiceDown) as exc:
        log.warning("approved book %s: search failed (%r), left to the wanted search", r["title"], exc)
        result = {"grabbed": []}
    titles = [r["title"]] if result.get("grabbed") else []
    return {"added": titles, "skipped": [], "moved": 0, "errors": [], "folder": s["folder"], "wanted": not titles}


class BookAction(BaseModel):
    lang: str = Field(default="", max_length=8)
    key: str = Field(default="", max_length=40)
    format: str = Field(default="ebook", pattern="^(ebook|audiobook)$")


def kind_of(body) -> str:
    """The kind a format tile acts on; the audiobook tile only once Audiobookshelf is set up."""
    if body.format != "audiobook":
        return KIND
    if not audio_ready():
        raise HTTPException(409, tr("no_abs"))
    return AUDIO


async def entry_or_down(ref, refresh=False, query="", kind=KIND):
    m = core()
    if not (ol.valid_work(ref) or re.fullmatch(r"gb:[A-Za-z0-9_-]{6,20}", ref)):
        raise HTTPException(404, tr("book_unknown"))
    try:
        return await load_book(ref, query, refresh, kind=kind)
    except m.svc.ProwlarrDown:
        raise
    except httpx.HTTPError as exc:
        raise m.ServiceDown("search_down", exc) from exc


@router.get("/api/books/search")
async def search(q: str, lang: str = ""):
    """Works for a title or an author's name, with an 'Authors' row; each work says whether it is owned or wanted."""
    m = core()
    q, lang = q.strip()[:120], m.pick_lang(lang)
    if len(q) < 2:
        return {"works": [], "authors": []}
    works, authors = await asyncio.gather(ol.search_works(q, lang, 24), ol.search_authors(q, 6))
    if works is None and authors is None:
        raise HTTPException(503, tr("books_down"))
    works = [w for w in works or [] if not pb.is_side_book(w["title"])]
    rows = rows_by_ref([w["ref"] for w in works], lang)
    busy = await downloading_refs(lang)
    words = set(tokens(q))
    shown_authors = [a for a in authors or [] if a["works"] and set(tokens(a["name"])) & words][:4]
    return {"lang": lang, "works": [{
        "ref": w["ref"], "title": (w["edition_title"] if lang in w.get("edition_langs", []) else None) or w["title"],
        "original": w["title"], "authors": [a["name"] if isinstance(a, dict) else a for a in w["authors"]],
        "year": w["year"], "cover": cover_path(w["cover"]),
        "series": w.get("series"), "in_lang": lang in (w.get("languages") or []),
        "state": list_state(rows.get(w["ref"]), busy)} for w in works],
        "authors": [{"ref": a["ref"], "name": a["name"], "works": a["works"], "top": a.get("top_work"),
                     "photo": None} for a in shown_authors]}


@router.get("/api/books/free")
async def free(lang: str = ""):
    """The free books row: Project Gutenberg's most read public domain books in the shelf's language (Gutendex is
    slow: the first visit starts the fetch and answers 'loading', the row fills on a later visit)."""
    m = core()
    lang = m.pick_lang(lang)
    key = f"free:{lang}"
    import meta
    hit = meta.cached(meta.cache_key("lire", "/free-books", {"lang": lang}), FREE_TTL)
    if hit is not None:
        found = hit[0] if isinstance(hit, tuple) else hit
        return {"lang": lang, "books": [free_view(b) for b in found or []][:24], "loading": False}
    task = _free.get(key)
    if task is None or task.done():
        _free[key] = asyncio.create_task(fetch_free(lang))
    return {"lang": lang, "books": [], "loading": True}


async def fetch_free(lang):
    import meta

    async def produce():
        found = await gutendex.popular(lang)
        return found
    try:
        await meta.remember(meta.cache_key("lire", "/free-books", {"lang": lang}), FREE_TTL, produce)
    except Exception as exc:  # noqa: BLE001  the row stays empty for a while
        log.info("free books %s: %r", lang, exc)


def free_view(b):
    authors = b.get("authors") or []
    folder = kinds.folder_name(KIND, b["title"], authors)
    return {"id": b["id"], "title": b["title"], "authors": authors, "cover": cover_path(b.get("cover")),
            "owned": any(book_files(core().shelf(KIND, lg)["local"] / folder) for lg in (b.get("langs") or [])[:1])}


class FreeGet(BaseModel):
    lang: str = Field(default="", max_length=8)


@router.post("/api/books/free/{gid}/get")
async def get_free(gid: int, body: FreeGet, request: Request):
    """Download a free book straight into the library: '<Author>/<Title>/<Title>.epub', then each reader scans it."""
    m = core()
    lang = m.pick_lang(body.lang)
    if not m.mounted(KIND):
        raise HTTPException(409, tr("no_books_folder"))
    found = await gutendex.by_ids([gid])
    if not found:
        raise HTTPException(404, tr("book_unknown"))
    b = found[0]
    lang = next((lg for lg in b.get("langs") or [] if lg in LANGS), lang)
    sh = m.shelf(KIND, lang)
    folder = kinds.folder_name(KIND, b["title"], b.get("authors") or ())
    dest = sh["local"] / folder / f"{folder.split('/')[-1]}.epub"
    if book_files(dest.parent):
        raise HTTPException(409, tr("free_owned"))
    try:
        await direct.download(b["epub"], dest)
    except direct.Refused as exc:
        raise HTTPException(502, tr("free_failed", err=exc.code)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, tr("free_failed", err=exc.__class__.__name__)) from exc
    await m.ensure_library(sh)
    import readers
    for rd in readers.configured():
        try:
            await rd.scan_folder(f"{rd.root(sh)}/{folder}")
        except httpx.HTTPError as exc:
            log.warning("%s scan of %s: %s", rd.name, folder, exc)
    events.emit("imported", series=b["title"], release=f"Project Gutenberg #{gid}", kind=KIND, lang=lang,
                user_id=request.state.user["id"], users=[request.state.user["id"]], link="#/?type=livres",
                free=True)
    return {"ok": True, "folder": folder, "file": dest.name}


@router.get("/api/books/author/{ref}")
async def author_page(ref: str, request: Request, lang: str = ""):
    """An author's bibliography, newest first, with owned states; the works without an edition in the shelf's
    language come last, said so."""
    m = core()
    lang = m.pick_lang(lang)
    if not ol.valid_author(ref):
        raise HTTPException(404, tr("author_unknown"))
    person, newest, works = await asyncio.gather(ol.author(ref), ol.author_newest(ref, lang, 60), ol.author_works(ref, 100))
    if person is None and newest is None:
        raise HTTPException(503 if works is None else 404, tr("books_down" if works is None else "author_unknown"))
    in_lang = {w["ref"]: w for w in newest or [] if not pb.is_side_book(w["title"])}
    rest = [w for w in works or [] if w["ref"] not in in_lang and not pb.is_side_book(w["title"])]
    rows = rows_by_ref([*in_lang, *(w["ref"] for w in rest)], lang)
    busy = await downloading_refs(lang)
    items = [{"ref": w["ref"], "title": (w["edition_title"] if lang in w.get("edition_langs", []) else None) or w["title"],
              "original": w["title"], "year": w["year"], "cover": cover_path(w["cover"]), "series": w.get("series"),
              "in_lang": True, "state": list_state(rows.get(w["ref"]), busy)} for w in in_lang.values()]
    items.sort(key=lambda x: -(x["year"] or 0))
    items += [{"ref": w["ref"], "title": w["title"], "original": w["title"], "year": w["year"],
               "cover": cover_path(w["cover"]), "series": None, "in_lang": False,
               "state": list_state(rows.get(w["ref"]), busy)} for w in sorted(rest, key=lambda w: -(w["year"] or 0))]
    person = person or {"ref": ref, "name": "", "bio": "", "photo": None}
    import features
    return {"author": {**person, "photo": cover_path(person.get("photo"))}, "lang": lang, "works": items,
            "follow": follow_view(follow_of(ref, lang), request.state.user),
            "audiobooks": audio_ready(), "can_get": not features.needs_approval(request.state.user)}


class AuthorFollow(BaseModel):
    lang: str = Field(default="", max_length=8)
    ebook: bool = True
    audiobook: bool = False
    edit: bool = False  # the page showed the follow it changes: without it, someone else's is left as it is


def may_edit(follow, user) -> bool:
    """Changing or ending a follow: whoever made it, or someone trusted with the followed series (monitor.can_edit)."""
    return follow["user_id"] == user["id"] or monitor.can_edit(user)


def follow_of(ref, lang) -> dict | None:
    return next(iter(follow_rows("WHERE ref = ? AND lang = ?", (ref, lang))), None)


def follow_view(f, user):
    return {"id": f["id"], "ebook": bool(f["ebook"]), "audiobook": bool(f["audiobook"]), "since": f["since"],
            "can_edit": may_edit(f, user)} if f else None


@router.post("/api/books/author/{ref}/follow")
async def follow_author(ref: str, body: AuthorFollow, request: Request):
    """Follow an author: their books from today on are fetched (members: requested). What is out today is the
    baseline and is never fetched by the follow. An author is followed once per language, like a series: following one
    somebody else follows already changes nothing for them."""
    m, user = core(), request.state.user
    lang = m.pick_lang(body.lang)
    now = follow_of(ref, lang)
    if now and now["user_id"] != user["id"] and not (body.edit and may_edit(now, user)):
        return {"follow": follow_view(now, user)}
    if not ol.valid_author(ref):
        raise HTTPException(404, tr("author_unknown"))
    person, newest = await asyncio.gather(ol.author(ref), ol.author_newest(ref, lang, 100))
    if person is None and newest is None:
        raise HTTPException(503, tr("books_down"))
    known = [w["ref"] for w in newest or []]
    audiobook = body.audiobook and audio_ready()
    with db() as con:
        con.execute("INSERT INTO author_follows (ref, name, photo, lang, ebook, audiobook, since, user_id, created_at, "
                    "last_check, last_result) VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(ref, lang) DO UPDATE SET "
                    "ebook = excluded.ebook, audiobook = excluded.audiobook",
                    (ref, (person or {}).get("name"), cover_path((person or {}).get("photo")), lang, int(body.ebook),
                     int(audiobook), today(), user["id"], time.time(), time.time(),
                     json.dumps({"known": known, "at": time.time(), "new": []})))
    return {"follow": {"ebook": body.ebook, "audiobook": audiobook, "since": today()}}


@router.delete("/api/books/author/{ref}/follow")
async def unfollow_author(ref: str, request: Request, lang: str = ""):
    now = follow_of(ref, core().pick_lang(lang))
    if now and not may_edit(now, request.state.user):
        raise HTTPException(403, tr("author_followed_by_other"))
    if now:
        with db() as con:
            con.execute("DELETE FROM author_follows WHERE id = ?", (now["id"],))
    return {"follow": None}


async def page_of(ref, lang, user, refresh=False):
    """Both entries of a book page, searched together; the audiobook's failure only hides its tile."""
    if not audio_ready():
        return await book_view(await entry_or_down(ref, refresh), lang, user)
    entry, audio = await asyncio.gather(entry_or_down(ref, refresh), entry_or_down(ref, refresh, kind=AUDIO),
                                        return_exceptions=True)
    if isinstance(entry, BaseException):
        raise entry
    if isinstance(audio, BaseException):
        log.info("audiobook releases of %s: %r", ref, audio)
        audio = None
    return await book_view(entry, lang, user, audio)


@router.get("/api/books/{ref}")
async def book_page(ref: str, request: Request, lang: str = "", refresh: bool = False):
    m = core()
    return await page_of(ref, m.pick_lang(lang), request.state.user, refresh)


@router.post("/api/books/{ref}/get")
async def get(ref: str, body: BookAction, request: Request):
    m = core()
    lang, kind = m.pick_lang(body.lang), kind_of(body)
    entry = await entry_or_down(ref, kind=kind)
    if body.key and body.key not in entry["by_key"]:
        raise HTTPException(409, tr("reload_page"))
    await get_book(entry, lang, request.state.user, body.key or None)
    return await page_of(ref, lang, request.state.user)


@router.post("/api/books/{ref}/stop")
async def stop(ref: str, body: BookAction, request: Request):
    m = core()
    lang, kind = m.pick_lang(body.lang), kind_of(body)
    if not monitor.can_edit(request.state.user):
        raise HTTPException(403, tr("follow_needs_trust"))
    with db() as con:
        con.execute("UPDATE series_monitor SET monitored = 0 WHERE kind = ? AND ref = ? AND lang = ?", (kind, ref, lang))
    return await page_of(ref, lang, request.state.user)


@router.get("/api/books/{ref}/series")
async def series_strip(ref: str, lang: str = ""):
    """The other books of the work's series, in order, with their states."""
    m = core()
    lang = m.pick_lang(lang)
    entry = await entry_or_down(ref)
    series = entry["card"].get("series")
    if not series:
        return {"series": None, "books": []}
    found = await ol.series_works(series["key"], lang, 100) or []

    def position(w):
        p = (w.get("series") or {}).get("position")
        try:
            return float(p)
        except (TypeError, ValueError):
            return 9999.0
    found = sorted((w for w in found if not pb.is_side_book(w["title"])), key=lambda w: (position(w), w["year"] or 0))
    rows = rows_by_ref([w["ref"] for w in found], lang)
    busy = await downloading_refs(lang)
    books = [{"ref": w["ref"], "title": (w["edition_title"] if lang in w.get("edition_langs", []) else None) or w["title"],
              "position": (w.get("series") or {}).get("position"), "year": w["year"], "cover": cover_path(w["cover"]),
              "in_lang": lang in (w.get("languages") or []), "state": list_state(rows.get(w["ref"]), busy),
              "current": w["ref"] == ref} for w in found]
    return {"series": series, "books": books,
            "missing": [b["ref"] for b in books if b["in_lang"] and b["state"] is None]}


@router.post("/api/books/{ref}/series/get")
async def series_get(ref: str, body: BookAction, request: Request):
    """'Get the missing ones': every book of the series with an edition in the shelf's language and no state yet
    becomes wanted (members: requested). The wanted search fetches them one after the other."""
    m = core()
    lang = m.pick_lang(body.lang)
    strip = await series_strip(ref, lang)
    import features
    user, done = request.state.user, []
    gate = asyncio.Semaphore(4)

    async def card_of(other):
        async with gate:
            try:
                return await card_for(other, lang)  # its card alone: the indexers are asked by the search that follows
            except httpx.HTTPError as exc:
                log.info("series get %s: %r", other, exc)

    missing = strip.get("missing", [])
    for other, card in zip(missing, await asyncio.gather(*(card_of(r) for r in missing))):
        if not card:
            continue
        entry = {"card": card, "names": list(dict.fromkeys([card["title"], *card["editions"].values()])), "folders": {}}
        if features.needs_approval(user):
            request_book(entry, user, lang)
        else:
            ensure_row(entry, lang, monitored=True, user_id=user["id"])
        done.append(other)
    if done and not features.needs_approval(user):
        wake = m.LOOPS.get("monitor_search", {}).get("wake")
        if wake:
            wake.set()
    return {"wanted": done}


# ---------- Following authors ----------

def follow_rows(where="", params=()):
    cols = ("id", "ref", "name", "photo", "lang", "ebook", "audiobook", "since", "user_id", "created_at", "last_check",
            "last_result")
    with db() as con:
        rows = con.execute(f"SELECT {', '.join(cols)} FROM author_follows {where}", params).fetchall()
    out = []
    for row in rows:
        f = dict(zip(cols, row))
        f["last_result"] = json.loads(f["last_result"]) if f["last_result"] else {}
        out.append(f)
    return out


def same_title(a, b) -> bool:
    return " ".join(tokens(a or "")) == " ".join(tokens(b or ""))


async def new_books(f) -> list | None:
    """Books of a followed author that are new since the follow: works that got an edition in the follow's language
    after it (a translation that was not out yet included), and dated books Google Books announces. Summaries, box
    sets and collections are left out. None when Open Library cannot be reached."""
    known = set((f["last_result"] or {}).get("known") or [])
    works = await ol.author_newest(f["ref"], f["lang"], 40)
    if works is None:
        return None
    since_year = year_of(f["since"]) or date.today().year
    found = [{"ref": w["ref"], "title": (w["edition_title"] if f["lang"] in w.get("edition_langs", []) else None)
              or w["title"], "year": w["year"], "cover": w["cover"], "source": "ol"}
             for w in works if w["ref"] not in known and not pb.is_side_book(w["title"])
             and (w["year"] is None or w["year"] >= since_year - RECENT_YEARS)]
    titles = [w["title"] for w in works] + [w["edition_title"] for w in works if w.get("edition_title")]
    try:
        announced = await gb.newest_by_author(f["name"] or "", f["lang"]) if f["name"] else []
    except httpx.HTTPError:
        announced = []
    for v in announced or []:
        ref = f"gb:{v['id']}"
        if ref in known or not v["published"] or v["published"] < f["since"] or pb.is_side_book(v["title"]):
            continue
        if not any(same_title(v["title"], t) for t in titles) and not any(same_title(v["title"], x["title"]) for x in found):
            if any(pb.surnames([f["name"]]) & set(tokens(a)) for a in v["authors"] or []):
                found.append({"ref": ref, "title": v["title"], "year": year_of(v["published"]), "cover": v["cover"],
                              "source": "gb", "published": v["published"], "authors": v["authors"],
                              "isbn": v.get("isbn13"), "description": v.get("description") or ""})
    return found


def gb_card(item, f) -> dict:
    return {"id": item["ref"], "title": item["title"], "english": None, "romaji": None, "synonyms": [],
            "editions": {f["lang"]: item["title"]}, "isbn": {f["lang"]: [item["isbn"]] if item.get("isbn") else []},
            "authors": item.get("authors") or [f["name"]], "author_refs": [f["ref"]], "series": None, "position": None,
            "year": item.get("year"), "cover": cover_path(item.get("cover")), "description": item.get("description", ""),
            "subjects": [], "languages": [f["lang"]], "published": {f["lang"]: item.get("published")},
            "format": "BOOK", "status": "FINISHED", "volumes": 1, "chapters": None, "color": None, "country": None}


async def announce(f, item, user):
    """One new book of a followed author: wanted (or requested, for a member who needs approval), and told."""
    import features
    if item["source"] == "gb":
        card = gb_card(item, f)
        entry = {"card": card, "names": [card["title"]], "folders": {f["lang"]: folder_for(card, f["lang"])}}
    else:
        card = await card_for(item["ref"], f["lang"])
        if not card:
            return False
        entry = {"card": card, "names": list(dict.fromkeys([card["title"], *card["editions"].values()])),
                 "folders": {f["lang"]: folder_for(card, f["lang"])}}
        date_value = await published_date(card, f["lang"])
        if date_value:
            card.setdefault("published", {})[f["lang"]] = date_value
    title = title_in(card, f["lang"])
    link = kinds.get(KIND).page(card["id"])
    wanted = ([KIND] if f["ebook"] else []) + ([AUDIO] if f["audiobook"] and audio_ready() else [])
    for kind in wanted:
        if user and features.needs_approval(user):
            request_book({**entry, "kind": kind}, user, f["lang"])
        else:
            ensure_row({**entry, "kind": kind}, f["lang"], monitored=True, user_id=f["user_id"], author_ref=f["ref"])
    events.emit("book_announced", series=title, kind=KIND, ref=card["id"], lang=f["lang"], link=link,
                users=[f["user_id"]], author=f["name"])
    return True


async def check_author(f):
    m = core()
    user = m.get_user_by_id(f["user_id"]) if f["user_id"] else None
    if f["user_id"] and not user:  # a member deleted before 3.4: their follow must not download without approval
        with db() as con:
            con.execute("DELETE FROM author_follows WHERE id = ?", (f["id"],))
        return None
    found = await new_books(f)
    if found is None:
        return None
    told = []
    for item in found:
        try:
            if await announce(f, item, user):
                told.append(item["title"])
        except (HTTPException, httpx.HTTPError) as exc:
            log.info("author %s: %s not added (%r)", f["name"], item["title"], exc)
    known = list(dict.fromkeys([*((f["last_result"] or {}).get("known") or []), *(i["ref"] for i in found)]))
    with db() as con:
        con.execute("UPDATE author_follows SET last_check = ?, last_result = ? WHERE id = ?",
                    (time.time(), json.dumps({"known": known[-2000:], "at": time.time(), "new": told}), f["id"]))
    if told:
        log.info("author %s: %d new book(s): %s", f["name"], len(told), ", ".join(told))
    return told


async def authors_pass():
    """Supervised loop: each followed author once a day, a few per pass."""
    if not kinds.KINDS[KIND].enabled:
        return
    for f in follow_rows("WHERE last_check < ? ORDER BY last_check LIMIT ?", (time.time() - CHECK_EVERY, AUTHORS_MAX)):
        try:
            await check_author(f)
        except Exception as exc:  # noqa: BLE001  one author must not stop the others
            log.warning("author %s: %r", f["name"], exc)
            with db() as con:
                con.execute("UPDATE author_follows SET last_check = ? WHERE id = ?", (time.time(), f["id"]))


LOOP_PLAN = {"authors": (authors_pass, 3600, 3 * 86400, 900)}


# ---------- Books already on disk ----------

def work_folders(root: Path, works=None) -> list[str]:
    """Work folders of a books shelf: '<Author>/<Title>', '<Author>/<Series>/<NN> - <Title>' inside a series, and
    '<Author>/<Series>/<Title>' when a folder without a book of its own holds several, each under its title. A folder
    of `works` (by default those Lire's rows name) is a book, not a series: what else it holds came with a release."""
    out = []
    if works is None:
        with db() as con:
            works = {r[0] for r in con.execute("SELECT folder FROM series_monitor WHERE kind IN (?, ?)", (KIND, AUDIO))}
    for author in disk.folders(root):
        for title in disk.folders(root / author):
            here = f"{author}/{title}"
            inside = [] if holds_book(root / here) else disk.folders(root / here)
            found = [p for p in inside if re.match(r"^\d{1,3} - ", p)]
            if here not in works:
                named = [p for p in inside if p not in found and holds_book(root / here / p)]
                titles = {own_words(p, author, title) for p in named} - {frozenset()}
                if len(found) + len(titles) > 1:
                    found += named
            out += [f"{here}/{p}" for p in sorted(found)] or [here]
    return out


def holds_book(folder: Path) -> bool:
    """A book file lies directly in this folder."""
    return any(e.name.lower().endswith(BOOK_EXTS + AUDIO_EXTS) for e in disk.listing(folder))


def own_words(name, author, title) -> frozenset:
    """What a folder's name says beyond the folder above and the author: nothing for a release of the same book, a disc
    ('CD1'), a part or a format, so those never pass for books of a series."""
    words = set(pb.words_of(name))
    if book_tidy.DISC_DIR.match(name) or PART_DIR.match(name) or words & (set(pb.EBOOK_FORMATS) | set(pb.AUDIO_FORMATS)):
        return frozenset()
    return frozenset(w for w in words - set(tokens(author)) - set(tokens(title)) - pb.NOISE - pb.STOP if not w.isdigit())


async def find_work(title, author, lang, isbn="") -> dict | None:
    """The Open Library work of a book: its ISBN's, else the one whose title and author's name agree (pick_work)."""
    if isbn:
        found = await ol.search_works(f"isbn:{isbn}", lang, 1)
        if found:
            return found[0]
    found = await ol.search_works(f"{title} {author}".strip(), lang, 5)
    if found is None:
        raise httpx.ConnectError("Open Library")
    works = [(w, pb.Work(titles=[(w["title"], None), *([(w["edition_title"], lang)] if w.get("edition_title") else [])],
                         authors=[a["name"] for a in w["authors"]], position=(w.get("series") or {}).get("position"),
                         series=(w.get("series") or {}).get("name") or "")) for w in found]
    works = [(w, work) for w, work in works
             if not author or set(tokens(author)) & {t for a in w["authors"] for t in tokens(a["name"])}]
    if best := pb.pick_work(title, [work for _, work in works]):
        return next(w for w, work in works if work is best)
    return None


async def match_folder(folder, lang) -> str | None:
    """The Open Library work of a book folder, when one of its titles and its author's surname agree. Another number
    than the work's own ('Glass 2' for 'Glass') is another book; a year or Calibre's number in brackets is neither."""
    parts = folder.split("/")
    author, title = parts[0], re.sub(r"^\d{1,3} - ", "", parts[-1])
    title = re.sub(r"\s*\(\d{1,6}\)$", "", title) or title
    work = await find_work(title, "" if author == "Unknown" else author, lang)
    if not work:
        return None
    known = set(tokens(f"{work['title']} {work.get('edition_title') or ''}"))
    numbers = {int(x) for x in set(tokens(title)) - known if x.isdigit() and len(x) < 4}
    return work["ref"] if numbers <= {pb._number((work.get("series") or {}).get("position"))} else None


async def scan_library(limit=SCAN_MAX) -> int:
    """Book folders on disk that no row knows become rows (unmonitored, owned), once Open Library names them: an
    ebook row for the ebook files, an audiobook row for the audio files (once Audiobookshelf is set up). Returns
    how many are left for a later pass."""
    m = core()
    if not kinds.KINDS[KIND].enabled:
        return 0
    left, resolved = 0, 0
    scanned = (KIND, AUDIO) if audio_ready() else (KIND,)
    for lang in LANGS:
        root = m.shelf(KIND, lang)["local"]
        if not disk.is_dir(Path(root)):
            continue
        await owned.attach_all(lang)  # the books already asked for first: no need to ask Open Library who they are
        shelf = await owned.shelf_index(root)
        with db() as con:
            known = {k: {r[0] for r in con.execute("SELECT folder FROM series_monitor WHERE kind = ? AND lang = ? AND "
                                                   "folder IS NOT NULL", (k, lang))} for k in scanned}
        for folder in await asyncio.to_thread(work_folders, Path(root), ()):
            here = [k for k in scanned if folder not in known[k] and folder in shelf.inside[k]]
            if not here:
                continue
            if time.time() - _scan_tried.get(f"{lang}:{folder}", 0) < SCAN_RETRY:
                continue
            if resolved >= limit:
                left += 1
                continue
            resolved += 1
            _scan_tried[f"{lang}:{folder}"] = time.time()
            try:
                ref = await match_folder(folder, lang)
            except httpx.HTTPError:
                left += 1
                continue
            here = [k for k in here if ref and not row_of(ref, lang, k)]
            card = await card_for(ref, lang) if here else None
            for k in here if card else ():
                ensure_row({"card": card, "names": [card["title"], *card["editions"].values()], "folders": {lang: folder},
                            "kind": k}, lang, monitored=False)
    return left


async def discover(kind):
    """The books tab's own rows: the free books (loaded apart, Gutendex is slow) and what is new in the library."""
    with db() as con:
        rows = con.execute("SELECT s.ref, s.title, s.cover, s.lang FROM series_monitor s JOIN series_volumes v ON "
                           "v.series_id = s.id WHERE s.kind = ? AND v.has_file = 1 ORDER BY s.id DESC LIMIT 20",
                           (kind,)).fetchall()
    return {"books": True, "recent": [{"ref": r[0], "title": r[1], "cover": r[2], "lang": r[3]} for r in rows]}


# ---------- Listening (Audiobookshelf) ----------

def keep(coro):
    """Run `coro` in the background, kept alive until it ends."""
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


def close_titles(a, b) -> bool:
    """Two titles of one work: every word of the shorter one is in the longer one."""
    x, y = set(tokens(a or "")), set(tokens(b or ""))
    return bool(x and y) and (x <= y or y <= x)


async def audible_of(card, lang) -> dict | None:
    """Narrator, length in minutes and ASIN of the work's audiobook on Audible (through Audiobookshelf's search),
    cached a week; None when Audible has none or Audiobookshelf is not set up."""
    title, author = title_in(card, lang), (card.get("authors") or [""])[0]
    if not audio_ready() or not title:
        return None

    async def produce():
        try:
            found = await audiobookshelf.client.search_audible(title, author, lang)
        except httpx.HTTPError as exc:
            raise meta.Unavailable(exc.__class__.__name__) from exc
        same = [x for x in found if close_titles(x["title"], title)]
        same.sort(key=lambda x: (x["abridged"], not x["narrator"]))
        x = same[0] if same else None
        return {"narrator": x["narrator"], "minutes": x["minutes"], "asin": x["asin"]} if x else {}
    return await meta.remember(meta.cache_key("audible", "/work", {"ref": card["id"], "lang": lang}), AUDIBLE_TTL,
                               produce) or None


async def audio_imported(sh, folder):
    """An audiobook landed in a work folder: Audiobookshelf scans the shelf, then its item is matched on Audible
    (narrator, chapters, cover) once the scan has found it. Audiobookshelf down never stops the import."""
    if not audiobookshelf.client.configured:
        return
    try:
        lib = await audiobookshelf.scan_shelf(sh)
    except httpx.HTTPError as exc:
        log.warning("audiobookshelf scan of %s: %r", folder, exc)
        return
    if lib:
        keep(match_later(sh, lib, folder))


async def match_later(sh, lib, folder):
    """Wait for the scan to list the new item, then match it by the ASIN Lire knows, else by title and author."""
    with db() as con:
        row = con.execute("SELECT card FROM series_monitor WHERE kind = ? AND lang = ? AND folder = ? ORDER BY id DESC",
                          (AUDIO, sh["lang"], folder)).fetchone()
    card = json.loads(row[0]) if row and row[0] else None
    for _ in range(MATCH_TRIES):
        await asyncio.sleep(MATCH_GAP)
        try:
            audiobookshelf.client.forget_items(lib)
            item = await audiobookshelf.client.item_for(lib, folder)
            if not item:
                continue
            title = title_in(card, sh["lang"]) if card else item["title"]
            author = (card.get("authors") or [""])[0] if card else item["author"]
            heard = await audible_of(card, sh["lang"]) if card else None
            await audiobookshelf.client.match(item["id"], sh["lang"], title, author, (heard or {}).get("asin"))
            log.info("audiobookshelf: %s matched", folder)
            return item["id"]
        except httpx.HTTPError as exc:
            log.info("audiobookshelf match of %s: %r", folder, exc)
            return None
    log.info("audiobookshelf: %s not listed after the scan", folder)
    return None


async def listening_cards(user) -> list:
    """The audiobooks this person is listening to, as Continue cards: the time left, the Audiobookshelf page."""
    if not audio_ready():
        return []
    out = []
    for p in await audiobookshelf.listening(user, 8):
        if not audiobookshelf.safe_id(p["item"]):
            continue
        left = max(0, round(p["duration"] - p["time"])) if p["duration"] else None
        out.append({"id": p["item"], "name": p["title"], "kind": AUDIO, "listen": True,
                    "cover": f"/api/books/listen/cover?id={p['item']}", "url": audiobookshelf.client.item_url(p["item"]),
                    "seconds_left": left, "ratio": round(min(1.0, p["progress"] or 0), 3), "at": p["at"] / 1000})
    return out


def moment(value) -> float:
    """Seconds since the epoch of a reader's date ('2026-11-02T20:14:03.12Z' or a number), 0 when unknown."""
    if isinstance(value, (int, float)):
        return float(value) / (1000 if value > 1e11 else 1)
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def mix_deck(reading, heard) -> list:
    """Continue: what is being read and what is being listened to, most recent first (a card without a date keeps
    its place after the dated ones)."""
    if not heard:
        return reading
    cards = [*reading, *heard]
    return sorted(cards, key=lambda x: -moment(x.get("at")))


async def listen_link(series, rd) -> dict | None:
    """The Audiobookshelf page of a book the reader lists, when its audiobook is there too (same work folder)."""
    if not audio_ready():
        return None
    name = series.get("name") or ""
    folder = str(series.get("folderPath") or series.get("url") or "").rstrip("/")
    try:
        for sh in audiobookshelf.audio_shelves():
            lib = await audiobookshelf.client.library(audiobookshelf.lib_name(sh))
            for it in await audiobookshelf.client.items(lib) if lib else []:
                if (folder and folder.endswith("/" + it["folder"].strip("/"))) or close_titles(it["title"], name) \
                        and set(tokens(it["title"])) == set(tokens(name)):
                    return {"url": audiobookshelf.client.item_url(it["id"]), "minutes": round(it["seconds"] / 60) or None}
    except httpx.HTTPError as exc:
        log.info("audiobookshelf items: %r", exc)
    return None


@router.get("/api/books/listen/cover")
async def one_listen_cover(id: str):
    return await listen_cover(id)


@router.get("/api/books/listen/cover/{item_id}")
async def listen_cover(item_id: str):
    """The cover of an Audiobookshelf item (Continue cards), fetched with Lire's key and kept as a thumbnail."""
    m = core()
    if not audiobookshelf.safe_id(item_id) or not audiobookshelf.client.configured:
        raise HTTPException(404)
    path = m.COVER_DIR / "abs" / f"{item_id}.jpg"
    if not path.is_file() or time.time() - path.stat().st_mtime > 7 * 86400:
        try:
            raw = await audiobookshelf.client.cover(item_id)
            thumb = m.make_thumbnail(raw) if raw else None
        except (httpx.HTTPError, OSError, ValueError) as exc:
            log.info("audiobookshelf cover %s: %r", item_id, exc)
            thumb = None
        if not thumb:
            raise HTTPException(404)
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_bytes(thumb)
        part.replace(path)
    return Response(path.read_bytes(), media_type="image/webp", headers={"Cache-Control": "private, max-age=86400"})


# ---------- Free audiobooks (LibriVox) ----------

@router.get("/api/books/free/audio")
async def free_audio(lang: str = ""):
    """The free audiobooks row: LibriVox recordings in the shelf's language of the authors Project Gutenberg's
    readers read most. Shown only once Audiobookshelf is set up; loads in the background like the free books."""
    m = core()
    lang = m.pick_lang(lang)
    if not audio_ready():
        return {"lang": lang, "books": [], "loading": False, "shown": False}
    hit = meta.cached(meta.cache_key("lire", "/free-audio", {"lang": lang}), FREE_TTL)
    if hit is not None:
        return {"lang": lang, "books": [free_audio_view(b, lang) for b in hit[0] or []][:24], "loading": False,
                "shown": True}
    key = f"audio:{lang}"
    task = _free.get(key)
    if task is None or task.done():
        _free[key] = asyncio.create_task(fetch_free_audio(lang))
    return {"lang": lang, "books": [], "loading": True, "shown": True}


async def fetch_free_audio(lang):
    async def produce():
        top = await gutendex.popular(lang)
        if top is None:
            raise meta.Unavailable("gutendex")
        names = list(dict.fromkeys(a for b in top for a in b.get("authors") or [] if a))[:8]
        out, seen = [], set()
        for name in names:
            found = await librivox.search(author=name, lang=lang, limit=20) or []
            for x in found:
                if x["id"] and x["id"] not in seen and x["sections"]:
                    seen.add(x["id"])
                    out.append(x)
        return out[:32]
    try:
        await meta.remember(meta.cache_key("lire", "/free-audio", {"lang": lang}), FREE_TTL, produce)
    except Exception as exc:  # noqa: BLE001  the row stays empty for a while
        log.info("free audiobooks %s: %r", lang, exc)


def free_audio_folder(b) -> str:
    return kinds.folder_name(KIND, b["title"], b.get("authors") or ())


def free_audio_view(b, lang):
    folder = free_audio_folder(b)
    job = _audio_jobs.get(b["id"]) or {}
    owned = bool(book_files(core().shelf(AUDIO, lang)["local"] / folder, AUDIO))
    return {"id": b["id"], "title": b["title"], "authors": b.get("authors") or [], "cover": cover_path(b.get("cover")),
            "minutes": round(b["seconds"] / 60) if b.get("seconds") else None, "owned": owned,
            "state": "owned" if owned else job.get("state")}


class FreeAudioGet(BaseModel):
    lang: str = Field(default="", max_length=8)


@router.post("/api/books/free/audio/{lid}/get")
async def get_free_audio(lid: int, body: FreeAudioGet, request: Request):
    """Download a free audiobook into the library, one track at a time in the background: '<Author>/<Title>/
    NN - <Section>.mp3', then Audiobookshelf scans it."""
    m = core()
    if not audio_ready():
        raise HTTPException(409, tr("no_abs"))
    if not m.mounted(AUDIO):
        raise HTTPException(409, tr("no_books_folder"))
    if (_audio_jobs.get(lid) or {}).get("state") == "downloading":
        return {"ok": True, "state": "downloading"}
    b = await librivox.by_id(lid)
    if not b or not b["tracks"]:
        raise HTTPException(404, tr("free_audio_unknown"))
    lang = b["lang"] if b.get("lang") in LANGS else m.pick_lang(body.lang)
    sh = m.shelf(AUDIO, lang)
    folder = free_audio_folder(b)
    if book_files(sh["local"] / folder, AUDIO):
        raise HTTPException(409, tr("free_audio_owned"))
    user = request.state.user
    _audio_jobs[lid] = {"state": "downloading", "done": 0, "total": len(b["tracks"][:FREE_AUDIO_TRACKS])}
    keep(download_free_audio(b, sh, folder, user))
    return {"ok": True, "state": "downloading", "folder": folder}


def track_name(t) -> str:
    title = re.sub(r"^\s*\d{1,3}\s*[-.:)]\s*", "", t["title"] or "")
    return f"{t['n']:02d} - {kinds.clean_name(title, 80) or 'Track'}.mp3"


async def download_free_audio(b, sh, folder, user):
    """The tracks go to a hidden folder inside the work folder, then move up once all are there: a half fetched
    audiobook never shows in Audiobookshelf. On a failure only this download's own files are removed."""
    work = sh["local"] / folder
    staging = work / f".lire-librivox-{b['id']}"
    job, total = _audio_jobs[b["id"]], 0
    done = []
    try:
        for t in b["tracks"][:FREE_AUDIO_TRACKS]:
            path = await direct.download(t["url"], staging / track_name(t), exts=(".mp3",),
                                         max_bytes=direct.MAX_AUDIO_BYTES)
            done.append(path)
            total += path.stat().st_size
            if total > FREE_AUDIO_MAX:
                raise direct.Refused("too_big")
            job["done"] = len(done)
        for path in done:
            target = work / path.name
            if target.exists():
                raise direct.Refused("exists")
        for path in done:
            path.replace(work / path.name)
        staging.rmdir()
    except (direct.Refused, httpx.HTTPError, OSError) as exc:
        code = exc.code if isinstance(exc, direct.Refused) else exc.__class__.__name__
        log.warning("free audiobook %s: %s", b["title"], code)
        for path in done:
            path.unlink(missing_ok=True)
        for leftover in staging.glob("*.part") if staging.is_dir() else ():
            leftover.unlink(missing_ok=True)
        if staging.is_dir():
            try:
                staging.rmdir()
            except OSError:
                pass
        if work.is_dir() and not any(work.iterdir()):
            work.rmdir()
            if not any(work.parent.iterdir()):
                work.parent.rmdir()
        job.update(state="failed", error=code)
        events.emit("failed", series=b["title"], release=f"LibriVox #{b['id']}", kind=AUDIO, lang=sh["lang"],
                    reason=tr("free_failed", err=code), users=[user["id"]])
        return False
    job.update(state="done")
    log.info("free audiobook %s: %d track(s) in %s", b["title"], len(done), folder)
    await audio_imported(sh, folder)
    events.emit("imported", series=b["title"], release=f"LibriVox #{b['id']}", kind=AUDIO, lang=sh["lang"],
                user_id=user["id"], users=[user["id"]], link="#/?type=livres", free=True)
    return True


ROUTERS = [router]
