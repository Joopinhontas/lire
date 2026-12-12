"""Google Books for books: descriptions, ISBNs, publication dates (a pre-order's date feeds the calendar) and an
author's newest books.

It uses the key of Settings > Lists (`lists.google_books_key`, the one release dates already use): without one
Google often answers with a quota of zero, which only means no data. The key is sent with each request and never
cached, logged or returned. Volumes are normalised by `volume()`:
{"id", "title", "subtitle", "authors", "published", "description", "isbn13", "isbn10", "lang", "pages", "cover"}."""
import re

import meta
from releases_calendar import GOOGLE_BOOKS

TTL = 3 * meta.DAY
FULL_DATE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")


def key_params() -> dict:
    import settings as conf
    key = conf.get("lists.google_books_key")
    return {"key": key} if key else {}


def volume(item: dict) -> dict:
    info = item.get("volumeInfo") or {}
    ids = {i.get("type"): i.get("identifier") for i in info.get("industryIdentifiers") or []}
    images = info.get("imageLinks") or {}
    cover = images.get("thumbnail") or images.get("smallThumbnail")
    published = info.get("publishedDate") or ""
    return {"id": item.get("id"), "title": info.get("title") or "", "subtitle": info.get("subtitle") or "",
            "authors": list(info.get("authors") or []), "published": published if FULL_DATE.match(published) else None,
            "description": info.get("description") or "", "isbn13": ids.get("ISBN_13"), "isbn10": ids.get("ISBN_10"),
            "lang": info.get("language"), "pages": info.get("pageCount"),
            "cover": cover.replace("http://", "https://", 1) if cover else None}


def quoted(words: str) -> str:
    return '"' + " ".join(words.replace('"', " ").split()) + '"'


async def volumes(q: str, lang: str | None = None, newest: bool = False, limit: int = 20) -> list | None:
    """Volumes matching a Google Books query ('intitle:"..." inauthor:"..."', 'isbn:...'); None when unavailable."""
    params = {"q": q, "maxResults": min(40, limit), "printType": "books"}
    if lang:
        params["langRestrict"] = lang
    if newest:
        params["orderBy"] = "newest"

    async def fetch():
        data = await meta.get_json(GOOGLE_BOOKS, params, secret_params=key_params()) or {}
        return [volume(i) for i in data.get("items") or []]
    return await meta.remember(meta.cache_key("gb", "/volumes", params), TTL, fetch)


async def by_isbn(isbn: str) -> dict | None:
    digits = re.sub(r"[^0-9Xx]", "", isbn or "")
    if len(digits) not in (10, 13):
        return None
    found = await volumes(f"isbn:{digits}", limit=1)
    return found[0] if found else None


async def describe(title: str, author: str = "", lang: str | None = None) -> dict | None:
    """The best volume for a work in a language: title words, and the author's surname when known."""
    surname = author.split()[-1] if author.split() else ""
    q = f"intitle:{quoted(title)}" + (f" inauthor:{quoted(surname)}" if surname else "")
    found = await volumes(q, lang=lang, limit=10)
    return next((v for v in found or [] if v["description"]), (found or [None])[0])


async def newest_by_author(name: str, lang: str | None = None, limit: int = 20) -> list | None:
    """An author's books, newest first (dated ones only): Google lists pre-orders, Open Library rarely does."""
    found = await volumes(f"inauthor:{quoted(name)}", lang=lang, newest=True, limit=limit)
    if found is None:
        return None
    return sorted((v for v in found if v["published"]), key=lambda v: v["published"], reverse=True)
