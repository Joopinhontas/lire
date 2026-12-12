"""Gutendex (gutendex.com): the Project Gutenberg catalogue as JSON, for the free books row. Public domain works
only, each with a direct EPUB address (gutenberg.org redirects it to the file); no key.

Gutendex is slow (answers above a minute were seen) and sometimes sends a proxy's 503 page instead: requests get a
long timeout, are paced and cached, and a failure only empties the row for a while."""
import re

import meta

API = "https://gutendex.com/books/"
TIMEOUT = 90.0
TTL = 7 * meta.DAY
LANGS = ("fr", "en", "ja", "es", "it", "de")


def person(name: str) -> str:
    """'Dumas, Alexandre' -> 'Alexandre Dumas'."""
    last, _, first = (name or "").partition(", ")
    return f"{first} {last}".strip() if first else (name or "").strip()


def title(raw) -> str:
    """The title without the catalogue's subfield marks: 'Lucifer : $b roman moderne' -> 'Lucifer : roman moderne'."""
    return " ".join(re.sub(r"(?:^|\s)\$[a-z](?=\s)", " ", raw or "").split())


def book(b: dict) -> dict | None:
    """A free book, None when it has no EPUB or is not in the public domain."""
    formats = b.get("formats") or {}
    epub = formats.get("application/epub+zip")
    if not epub or b.get("copyright") is not False:
        return None
    return {"id": b.get("id"), "title": title(b.get("title")),
            "authors": [person(a.get("name")) for a in b.get("authors") or [] if a.get("name")],
            "langs": [x for x in b.get("languages") or [] if x in LANGS], "epub": epub,
            "cover": formats.get("image/jpeg"), "downloads": b.get("download_count") or 0}


async def search(words: str, lang: str | None = None) -> list | None:
    """Free books whose title or author matches, most downloaded first; None when Gutendex is unavailable."""
    params = {"search": " ".join(words.split())}
    if lang:
        params["languages"] = lang

    async def fetch():
        data = await meta.get_json(API, params, timeout=TIMEOUT) or {}
        found = [x for x in (book(b) for b in data.get("results") or []) if x]
        return sorted(found, key=lambda x: -x["downloads"])
    return await meta.remember(meta.cache_key("gutendex", "/books", params), TTL, fetch)


async def by_ids(ids: list) -> list | None:
    ids = [int(i) for i in ids if str(i).isdigit()][:32]
    if not ids:
        return []
    params = {"ids": ",".join(map(str, ids))}

    async def fetch():
        data = await meta.get_json(API, params, timeout=TIMEOUT) or {}
        return [x for x in (book(b) for b in data.get("results") or []) if x]
    return await meta.remember(meta.cache_key("gutendex", "/books", params), TTL, fetch)


async def popular(lang: str) -> list | None:
    """The most read free books in one language (Gutendex sorts by downloads by default): the free books row."""
    if lang not in LANGS:
        return []
    params = {"languages": lang, "mime_type": "application/epub"}

    async def fetch():
        data = await meta.get_json(API, params, timeout=TIMEOUT) or {}
        return [x for x in (book(b) for b in data.get("results") or []) if x][:32]
    return await meta.remember(meta.cache_key("gutendex", "/books", params), TTL, fetch)
