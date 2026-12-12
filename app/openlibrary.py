"""Open Library: the identity of books (works), their edition titles per language, and author bibliographies.

Free and keyless; Lire identifies itself and keeps its pace (meta.py). Everything returned is normalised and cached:
- search_works(q, lang): type-ahead on works, with the best edition title in the shelf language;
- search_authors(q);
- work(ref): title, authors, description, cover, first publication year, subjects;
- editions(ref): the title and ISBNs of each language's editions (audio editions left out);
- author(ref), author_works(ref): the bibliography; author_newest(ref, lang): works with an edition in that
  language, newest work first (Open Library sorts by the work's first publication, not by the edition's date);
- cover_url(id) and photo_url(id): image addresses (cover ids are not rate limited, unlike ISBN or OLID covers).

Refs are bare ids: 'OL27482W' for a work, 'OL26320A' for an author."""
import re
from collections import Counter

import meta

BASE = "https://openlibrary.org"
COVERS = "https://covers.openlibrary.org"
WORK_RE = re.compile(r"^OL\d{1,10}W$")
AUTHOR_RE = re.compile(r"^OL\d{1,10}A$")
# Lire's languages (parse.LANGS) as Open Library's MARC codes
MARC = {"fr": "fre", "en": "eng", "ja": "jpn", "es": "spa", "it": "ita", "de": "ger"}
AUDIO = re.compile(r"\b(audio|cd|mp3|livre audio|h.rbuch|audiolibro)\b", re.I)  # physical formats of recordings
TTL = 7 * meta.DAY
SEARCH_TTL = meta.DAY
WORK_FIELDS = ("key,title,author_name,author_key,first_publish_year,cover_i,edition_count,language,"
               "series_key,series_name,series_position,"
               "editions,editions.key,editions.title,editions.language,editions.publish_date")


def bare(key) -> str:
    """'OL27482W' from '/works/OL27482W' (or the id itself)."""
    return str(key or "").rstrip("/").rsplit("/", 1)[-1]


def valid_work(ref) -> bool:
    return bool(WORK_RE.match(str(ref or "")))


def valid_author(ref) -> bool:
    return bool(AUTHOR_RE.match(str(ref or "")))


def cover_url(cover_id, size="L") -> str | None:
    return f"{COVERS}/b/id/{cover_id}-{size}.jpg" if isinstance(cover_id, int) and cover_id > 0 else None


def photo_url(photo_id, size="M") -> str | None:
    return f"{COVERS}/a/id/{photo_id}-{size}.jpg" if isinstance(photo_id, int) and photo_id > 0 else None


def lang_of(marc) -> str | None:
    code = bare(marc)
    return next((k for k, v in MARC.items() if v == code), None)


# ---------- Normalisers (pure, tested on recorded answers) ----------

def search_doc(doc: dict) -> dict:
    """One work of search.json; `edition_title` is the best edition in the language asked (Open Library's pick)."""
    editions = ((doc.get("editions") or {}).get("docs") or [])
    best = editions[0] if editions else {}
    names, keys = doc.get("author_name") or [], doc.get("author_key") or []
    return {"ref": bare(doc.get("key")), "title": doc.get("title") or "",
            "edition_title": best.get("title") or None, "edition_langs": [lang_of(x) for x in best.get("language") or []
                                                                          if lang_of(x)],
            "authors": [{"ref": k, "name": n} for k, n in zip(keys, names)],
            "year": doc.get("first_publish_year"), "cover": cover_url(doc.get("cover_i")),
            "editions": doc.get("edition_count") or 0, "languages": [x for x in (lang_of(m) for m in doc.get("language") or []) if x],
            "series": series_of(doc)}


def series_of(doc: dict) -> dict | None:
    """{"key", "name", "position"} of the first series Open Library files a work under (search.json fields
    series_key, series_name, series_position), None for a standalone work. The position stays text ('1.5')."""
    keys, names = doc.get("series_key") or [], doc.get("series_name") or []
    if not keys or not names:
        return None
    position = (doc.get("series_position") or [None])[0]
    return {"key": keys[0], "name": names[0], "position": str(position).strip() if position not in (None, "") else None}


def author_doc(doc: dict) -> dict:
    return {"ref": bare(doc.get("key")), "name": doc.get("name") or "", "birth": doc.get("birth_date"),
            "death": doc.get("death_date"), "top_work": doc.get("top_work"), "works": doc.get("work_count") or 0}


def work_doc(doc: dict) -> dict:
    covers = [c for c in doc.get("covers") or [] if isinstance(c, int) and c > 0]
    return {"ref": bare(doc.get("key")), "title": doc.get("title") or "",
            "authors": [bare((a.get("author") or {}).get("key")) for a in doc.get("authors") or [] if a.get("author")],
            "description": meta.text(doc.get("description")), "cover": cover_url(covers[0]) if covers else None,
            "year": meta.year(doc.get("first_publish_date")), "subjects": list(doc.get("subjects") or [])[:12]}


def audio_edition(e: dict) -> bool:
    return bool(AUDIO.search(" ".join(filter(None, [e.get("physical_format"), e.get("title")]))))


def edition_titles(entries: list) -> dict:
    """{lang: {"title", "isbn13", "count"}} from editions: the most common title among the printed and digital
    editions of each language (ties go to the earliest listed, Open Library lists newest first); recordings and
    editions of unknown language are left out."""
    by_lang: dict[str, list] = {}
    for e in entries:
        if audio_edition(e):
            continue
        for marc in e.get("languages") or []:
            lang = lang_of(marc.get("key") if isinstance(marc, dict) else marc)
            if lang:
                by_lang.setdefault(lang, []).append(e)
    out = {}
    for lang, eds in by_lang.items():
        spelled = [" ".join((e.get("title") or "").split()) for e in eds if e.get("title")]
        if not spelled:
            continue
        groups = Counter(t.casefold() for t in spelled)  # 'Bilbo Le Hobbit' and 'Bilbo le Hobbit' are one title
        top = max(groups.values())
        folded = next(t.casefold() for t in spelled if groups[t.casefold()] == top)
        casings = Counter(t for t in spelled if t.casefold() == folded)  # its usual spelling, fewer capitals first
        title = max(casings, key=lambda t: (casings[t], -sum(c.isupper() for c in t)))
        isbn = [i for e in eds for i in e.get("isbn_13") or []]
        out[lang] = {"title": title, "isbn13": list(dict.fromkeys(isbn))[:5], "count": len(eds)}
    return out


def author_page(doc: dict) -> dict:
    photos = [p for p in doc.get("photos") or [] if isinstance(p, int) and p > 0]
    return {"ref": bare(doc.get("key")), "name": doc.get("name") or doc.get("personal_name") or "",
            "bio": meta.text(doc.get("bio")), "photo": photo_url(photos[0]) if photos else None,
            "birth": doc.get("birth_date"), "death": doc.get("death_date"),
            "alternate_names": list(doc.get("alternate_names") or [])[:10],
            "wikidata": (doc.get("remote_ids") or {}).get("wikidata")}


def bibliography_entry(e: dict) -> dict:
    covers = [c for c in e.get("covers") or [] if isinstance(c, int) and c > 0]
    return {"ref": bare(e.get("key")), "title": e.get("title") or "", "cover": cover_url(covers[0]) if covers else None,
            "year": meta.year(e.get("first_publish_date"))}


# ---------- Requests (cached) ----------

async def _get(path, params=None):
    return await meta.get_json(f"{BASE}{path}", params)


async def search_works(q: str, lang: str = "fr", limit: int = 20) -> list | None:
    """Works matching a title or an author's name, the best edition title in `lang` with each. None when Open
    Library cannot be reached."""
    params = {"q": q.strip(), "fields": WORK_FIELDS, "lang": lang, "limit": limit}

    async def fetch():
        data = await _get("/search.json", params) or {}
        return [search_doc(d) for d in data.get("docs") or [] if valid_work(bare(d.get("key")))]
    return await meta.remember(meta.cache_key("ol", "/search.json", params), SEARCH_TTL, fetch)


async def search_authors(q: str, limit: int = 10) -> list | None:
    params = {"q": q.strip(), "limit": limit}

    async def fetch():
        data = await _get("/search/authors.json", params) or {}
        return [author_doc(d) for d in data.get("docs") or [] if valid_author(bare(d.get("key")))]
    return await meta.remember(meta.cache_key("ol", "/search/authors.json", params), SEARCH_TTL, fetch)


async def work(ref: str) -> dict | None:
    """A work, None when unknown or unavailable."""
    if not valid_work(ref):
        return None

    async def fetch():
        data = await _get(f"/works/{ref}.json")
        return work_doc(data) if data else None
    return await meta.remember(meta.cache_key("ol", f"/works/{ref}"), TTL, fetch)


async def editions(ref: str, limit: int = 100) -> dict | None:
    """Edition titles and ISBNs per language (edition_titles) of a work's first `limit` editions, with "total"."""
    if not valid_work(ref):
        return None

    async def fetch():
        data = await _get(f"/works/{ref}/editions.json", {"limit": limit}) or {}
        return {"total": data.get("size") or 0, "langs": edition_titles(data.get("entries") or [])}
    return await meta.remember(meta.cache_key("ol", f"/works/{ref}/editions"), TTL, fetch)


async def author(ref: str) -> dict | None:
    if not valid_author(ref):
        return None

    async def fetch():
        data = await _get(f"/authors/{ref}.json")
        return author_page(data) if data else None
    return await meta.remember(meta.cache_key("ol", f"/authors/{ref}"), TTL, fetch)


async def author_works(ref: str, limit: int = 100) -> list | None:
    """An author's works as Open Library lists them (newest added first, every language)."""
    if not valid_author(ref):
        return None

    async def fetch():
        data = await _get(f"/authors/{ref}/works.json", {"limit": limit}) or {}
        return [bibliography_entry(e) for e in data.get("entries") or [] if valid_work(bare(e.get("key")))]
    return await meta.remember(meta.cache_key("ol", f"/authors/{ref}/works", {"limit": limit}), meta.DAY, fetch)


async def work_summary(ref: str, lang: str = "fr") -> dict | None:
    """One work as search.json describes it (search_doc): the best edition in `lang`, its series and authors. None
    when unknown or unavailable."""
    if not valid_work(ref):
        return None
    params = {"q": f"key:/works/{ref}", "fields": WORK_FIELDS, "lang": lang, "limit": 1}

    async def fetch():
        data = await _get("/search.json", params) or {}
        docs = [search_doc(d) for d in data.get("docs") or [] if bare(d.get("key")) == ref]
        return docs[0] if docs else None
    return await meta.remember(meta.cache_key("ol", "/search.json", params), meta.DAY, fetch)


async def series_works(key: str, lang: str = "fr", limit: int = 40) -> list | None:
    """The works of one Open Library series (search.json `series_key:`), in their series order when given."""
    if not re.match(r"^OL\d{1,10}L$", str(key or "")):
        return None
    params = {"q": f"series_key:{key}", "fields": WORK_FIELDS, "lang": lang, "limit": limit}

    async def fetch():
        data = await _get("/search.json", params) or {}
        return [search_doc(d) for d in data.get("docs") or [] if valid_work(bare(d.get("key")))]
    return await meta.remember(meta.cache_key("ol", "/search.json", params), meta.DAY, fetch)


async def author_newest(ref: str, lang: str = "fr", limit: int = 20) -> list | None:
    """An author's works that have an edition in `lang`, newest work first, each with that edition's title (the
    authors_pass of books reads this). The `language` filter is what restricts the list; `lang` only picks which
    edition is shown."""
    if not valid_author(ref) or lang not in MARC:
        return None
    params = {"author_key": ref, "language": MARC[lang], "sort": "new", "fields": WORK_FIELDS, "lang": lang,
              "limit": limit}

    async def fetch():
        data = await _get("/search.json", params) or {}
        return [search_doc(d) for d in data.get("docs") or [] if valid_work(bare(d.get("key")))]
    return await meta.remember(meta.cache_key("ol", "/search.json", params), meta.DAY / 2, fetch)
