"""LibriVox: public domain audiobooks read by volunteers, for the free audiobooks row. The API answers JSON with
every number as a string and the language as an English name ("French"); each book has one zip of its MP3 files
(on archive.org). No key; paced and cached by meta.py.

A recording's tracks (by_id) are one MP3 per section on archive.org: Lire downloads those one by one through
direct.py rather than the zip, which archive.org builds on the fly and cannot size beforehand.

Searches: `title` (a leading '^' anchors it at the start of the title) or `author` (a last name)."""
import re

import meta

API = "https://librivox.org/api/feed/audiobooks/"
TTL = 7 * meta.DAY
LANGUAGES = {"French": "fr", "English": "en", "Japanese": "ja", "Spanish": "es", "Italian": "it", "German": "de"}


def number(value) -> int | None:
    return int(value) if str(value or "").isdigit() else None


def identifier(zip_url: str) -> str | None:
    """The archive.org item of a recording, read from its zip address ('archive.org/compress/<id>/...')."""
    found = re.search(r"archive\.org/(?:compress|download|details)/([A-Za-z0-9][A-Za-z0-9._-]{2,99})", zip_url or "")
    return found.group(1) if found else None


def audiobook(b: dict) -> dict | None:
    """A free audiobook, None without a zip to download."""
    if not b.get("url_zip_file"):
        return None
    ia = identifier(b["url_zip_file"])
    return {"id": number(b.get("id")), "title": " ".join((b.get("title") or "").split()), "ia": ia,
            "cover": f"https://archive.org/services/img/{ia}" if ia else None,
            "authors": [" ".join(filter(None, [a.get("first_name"), a.get("last_name")])) for a in b.get("authors") or []],
            "lang": LANGUAGES.get(b.get("language")), "zip": b["url_zip_file"], "rss": b.get("url_rss") or None,
            "page": b.get("url_librivox") or None, "seconds": number(b.get("totaltimesecs")),
            "year": number(b.get("copyright_year")), "sections": number(b.get("num_sections"))}


async def search(title: str = "", author: str = "", lang: str | None = None, limit: int = 20) -> list | None:
    """Free audiobooks by title (anchored at its start) or author's last name, in `lang` when given; None when
    LibriVox is unavailable."""
    params = {"format": "json", "limit": limit}
    if title.strip():
        params["title"] = "^" + " ".join(title.split())
    if author.strip():
        params["author"] = author.split()[-1]
    if "title" not in params and "author" not in params:
        return []

    async def fetch():
        data = await meta.get_json(API, params) or {}
        books = data.get("books") if isinstance(data, dict) else None  # "no results" comes as an error object
        return [x for x in (audiobook(b) for b in books or []) if x]
    found = await meta.remember(meta.cache_key("librivox", "/audiobooks", params), TTL, fetch)
    return found if found is None or not lang else [x for x in found if x["lang"] == lang]


async def by_id(lid: int) -> dict | None:
    """One recording with its tracks (title, MP3 address, seconds) and its readers; None when unknown or when
    LibriVox is unavailable."""
    params = {"format": "json", "id": int(lid), "extended": 1}

    async def fetch():
        data = await meta.get_json(API, params) or {}
        books = data.get("books") if isinstance(data, dict) else None
        if not books:
            return None
        b = books[0]
        found = audiobook(b)
        if not found:
            return None
        tracks = []
        for x in b.get("sections") or []:
            if str(x.get("listen_url") or "").startswith("https://"):
                tracks.append({"n": number(x.get("section_number")) or len(tracks) + 1,
                               "title": " ".join((x.get("title") or "").split()), "url": x["listen_url"],
                               "seconds": number(x.get("playtime"))})
        readers = list(dict.fromkeys(r.get("display_name") for x in b.get("sections") or []
                                     for r in x.get("readers") or [] if r.get("display_name")))
        return {**found, "tracks": tracks, "readers": readers}
    return await meta.remember(meta.cache_key("librivox", "/audiobooks", params), TTL, fetch)
