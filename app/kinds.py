"""The kinds of book Lire handles, and what differs between them.

Everything else is shared: monitoring, Wanted, Calendar, Activity, requests, history, notifications and tidy all
work on `series_monitor` rows whose `kind` column names an entry below. Code asks this registry what a kind does
instead of comparing kind names, so a new kind is a new entry (plus, for a new metadata source, its loader in
main.py and the branches that read that source). The interface has the same registry in static/kinds.js.

A kind that is still being built stays `enabled=False`, here and in static/kinds.js: its tables, settings fields,
download client columns and quality profile exist, but no page, route, shelf, category or request body knows it,
so a release can ship with it. Its milestone flips the flag in both files (tests/test_kinds.py checks they agree).

The shelf folders and library names of each kind stay in main.KINDS: they are settings (Settings > Media), keyed
by the same names."""
import re
from dataclasses import dataclass

import parse

# Who names a series of a kind (its `source`):
ANILIST = "anilist"  # ref is an AniList id; card, French titles and volume counts come from AniList
QUERY = "query"  # no metadata source: the series is its search words, ref is their slug
OPENLIBRARY = "openlibrary"  # ref is an Open Library work id ('OL27482W'), or 'gb:<id>' when only Google Books has it
WIKIDATA = "wikidata"  # ref is a Wikidata item ('Q219293'), or 'm:<slug>' for a title Wikidata does not know

# How the series folder inside a shelf is named (`folder`):
LOCALIZED = "localized"  # French title on the French shelf, English or romaji elsewhere
TITLE = "title"  # the series' own title
AUTHOR_TITLE = "author/title"  # '<Author>/<Title>': one folder per work under its first author (books)

# How the readers' library of a shelf comes to exist (`library`):
TEMPLATE = "template"  # the admin makes the default-language one; other languages copy its settings
BOOK, COMIC = "book", "comic"  # Lire creates it, default language included, as a Kavita Book or Comic library
NO_LIBRARY = ""  # no Kavita or Komga library (audiobooks live in Audiobookshelf)

MANGA_FORMATS = ("cbz", "cbr", "cb7", "pdf", "epub")


@dataclass(frozen=True)
class Kind:
    name: str  # the value of every `kind` column (series_monitor, requests, history, import_rules, tidy_restore)
    source: str  # who names a series: ANILIST, QUERY, OPENLIBRARY or WIKIDATA (see above)
    loader: str  # main.py function building a series entry: loader(ref, query, refresh, title); "" while the kind
    # has none yet (load_entry then answers 404)
    tag: str  # download-client tag prefix: tag + ref names the series of a download ("lire-30002", "lire-c-asterix")
    cache: str  # main.cache key prefix of its entries; "" keeps the AniList id itself (an int) as the key
    categories: set  # indexer categories accepted (the parse set, edited in place by Settings)
    category: str  # default download-client category (Settings > Download clients)
    route: str  # in-app series page: "#/serie/{ref}", or "#/bd" when the search words go in its query string
    folder: str  # series folder naming: LOCALIZED, TITLE or AUTHOR_TITLE
    albums: bool = False  # books without a volume marker count under their album number (services.volume_files)
    max_volume: int = 400  # highest volume number a series of this kind can hold (monitor.add_volumes); 1 makes
    # every series one volume: the work itself (books, audiobooks)
    enabled: bool = True  # False while the kind is being built: invisible everywhere (see the module docstring)
    search: set | None = None  # indexer categories searched (parse set edited by Settings); None: the shared
    # Settings > Indexers search categories
    formats: tuple = MANGA_FORMATS  # file formats its quality profiles choose from (profiles.FORMATS order)
    profile: str = ""  # quality profile Lire creates for it (db.migrate, profiles.KIND_PROFILES); "" none
    library: str = TEMPLATE  # how its readers' libraries come to exist: TEMPLATE, BOOK, COMIC or NO_LIBRARY
    shares: str = ""  # kind whose folders it uses ("" its own): audiobooks sit in the books folder, next to ebooks
    dir: str = ""  # name of its folders in the defaults: /data/<dir>, /<dir> in the readers, /library/<dir> here
    required: bool = True  # a missing folder is a health error; False: optional, its library is made once mounted
    flatten: bool = False  # a release's files are lifted into the work folder (audiobooks: one folder per work, the
    # way Audiobookshelf reads it): qBittorrent drops the release folder at grab time, book_tidy lifts it on import
    service: str = ""  # module whose `client` must be configured before the kind is offered (shown()): "abs" for
    # audiobooks, nobody could listen to them without Audiobookshelf

    def named(self, ref) -> bool:
        """True when the series can be looked up: an AniList kind needs a matched id ('k12' is a library series
        AniList did not match: listed, never searched)."""
        return self.source != ANILIST or str(ref).isdigit()

    def cache_key(self, ref):
        """Key of a series entry in main.cache, None when the ref cannot be one."""
        if self.source == ANILIST:
            return int(ref) if str(ref).isdigit() else None
        return f"{self.cache}{ref}"

    def page(self, ref) -> str:
        """In-app route of a series page, before its '?...' part."""
        return self.route.format(ref=ref)

    def search_words(self, query, title) -> str:
        """The words a series page opens by: a QUERY kind falls back on its title; the others open by their ref."""
        return (query or title or "") if self.source == QUERY else (query or "")

    @property
    def home(self) -> str:
        """The kind whose folders and libraries this one uses (itself unless it shares another's)."""
        return self.shares or self.name

    @property
    def depth(self) -> int:
        """Path segments a series folder takes inside its shelf ('Author/Title' is two)."""
        return 2 if self.folder == AUTHOR_TITLE else 1


KINDS = {k.name: k for k in (
    Kind(name="manga", source=ANILIST, loader="load_manga", tag="lire-", cache="",
         categories=parse.MANGA_CATEGORIES, category="manga", route="#/serie/{ref}", folder=LOCALIZED, dir="manga"),
    Kind(name="comics", source=QUERY, loader="load_comics_entry", tag="lire-c-", cache="c:",
         categories=parse.COMICS_CATEGORIES, category="comics", route="#/bd", folder=TITLE, albums=True, dir="comics"),
    Kind(name="book", source=OPENLIBRARY, loader="load_book", tag="lire-b-", cache="b:",
         categories=parse.BOOK_CATEGORIES, search=parse.BOOK_SEARCH, category="books", route="#/livre/{ref}",
         folder=AUTHOR_TITLE, max_volume=1, formats=("epub", "azw3", "mobi", "pdf"), profile="Ebook", library=BOOK,
         dir="books", required=False),
    Kind(name="audiobook", source=OPENLIBRARY, loader="load_audiobook", tag="lire-a-", cache="a:",
         categories=parse.AUDIOBOOK_CATEGORIES, search=parse.AUDIOBOOK_SEARCH, category="audiobooks",
         route="#/livre/{ref}", folder=AUTHOR_TITLE, max_volume=1, formats=("m4b", "mp3", "flac", "opus"),
         profile="Audiobook", library=NO_LIBRARY, shares="book", dir="books", required=False, flatten=True,
         service="abs"),
    Kind(name="magazine", source=WIKIDATA, loader="load_magazine", tag="lire-m-", cache="m:",
         categories=parse.MAGAZINE_CATEGORIES, search=parse.MAGAZINE_SEARCH, category="magazines",
         route="#/magazine/{ref}", folder=TITLE, max_volume=99_999_999, formats=("pdf", "cbz", "epub"),
         profile="Magazine", library=COMIC, dir="magazines", required=False),
)}
NAMES = tuple(KINDS)  # every kind, enabled or not: database columns, settings fields, tag parsing
DEFAULT = "manga"  # what an unknown or missing kind stands for


def enabled() -> tuple:
    """The kinds in use: pages, routes, shelves, categories and request bodies only know these."""
    return tuple(k.name for k in KINDS.values() if k.enabled)


def shown() -> tuple:
    """The enabled kinds whose service is set up: what pages, profiles and follow choices offer. A kind waiting for
    its service (audiobooks without Audiobookshelf) still works underneath, it is just not offered."""
    import importlib
    return tuple(k.name for k in KINDS.values()
                 if k.enabled and (not k.service or importlib.import_module(k.service).client.configured))


def homes() -> tuple:
    """The enabled kinds that own their folders (one shelf per language each); a kind sharing another's folders
    lives in that kind's shelves."""
    return tuple(k.name for k in KINDS.values() if k.enabled and not k.shares)


PATTERN = f"^({'|'.join(enabled())})$"  # request bodies naming a kind


def get(name) -> Kind:
    """The kind of this name, the default one when unknown."""
    return KINDS.get(name) or KINDS[DEFAULT]


def pick(name) -> str:
    """An enabled kind from a query string, the default one otherwise."""
    return name if name in enabled() else DEFAULT


def by_source(source) -> tuple:
    return tuple(k.name for k in KINDS.values() if k.source == source)


LABELERS: dict = {}  # kind -> fn(number, ref, lang) -> str, for kinds whose volumes are not "T12" (magazines.py)


def volumes_text(kind, vols, ref="", lang="fr") -> str:
    """Volumes as people read them: '1-3, 5' for a manga, '#130, #132' or '03/2026' for a magazine. `vols` is a set
    of numbers or the stored '1-3, 5' text (history and grabs keep that form, it is parsed back)."""
    text = vols if isinstance(vols, str) else parse.fmt_volumes(set(vols or ()))
    fn = LABELERS.get(kind)
    if not fn or not text:
        return text or ""
    return re.sub(r"\d+", lambda m: fn(int(m.group()), str(ref or ""), lang or "fr"), text)


def tag(kind, ref) -> str:
    """The tag naming a series on its downloads."""
    return f"{get(kind).tag}{ref}"


def parse_tag(tag) -> tuple | None:
    """(kind, ref) of a series tag, None for Lire's other tags ('lire-lang-fr', 'lire-scanned', ...). The longest
    prefix is tried first: 'lire-c-x' is a comics tag, not a manga one; an AniList ref is a number."""
    for k in sorted(KINDS.values(), key=lambda k: -len(k.tag)):
        if tag.startswith(k.tag):
            ref = tag[len(k.tag):]
            if k.source != ANILIST or ref.isdigit():
                return k.name, ref
    return None


def entry_ref(entry) -> str:
    """The ref a series entry is stored under (series_monitor, requests): the AniList id, else the card's id
    (slug, Open Library work, Wikidata item)."""
    k = get(entry["kind"])
    return str(entry["anilist_id"]) if k.source == ANILIST else str(entry["card"]["id"])


def entry_query(entry) -> str:
    """The search words that reopen a series entry's page: the words AniList was searched by, else the title."""
    k = get(entry["kind"])
    return next(iter(sorted(entry["queries"])), "") if k.source == ANILIST else entry["card"]["title"]


def clean_name(text: str, limit: int = 120) -> str:
    """One folder or file name from a title: ':' becomes ' -', characters no file system takes are dropped."""
    text = re.sub(r"\s*:\s*", " - ", text or "")
    text = re.sub(r'[\\/*?"<>|\x00-\x1f]+', " ", text)
    return re.sub(r"\s+", " ", text).strip(" .-")[:limit].strip(" .")


def folder_name(kind, title, authors=()) -> str:
    """Series folder of a title in a kind's naming style: '<Author>/<Title>' for AUTHOR_TITLE (the first author, or
    'Unknown' without one), the cleaned title otherwise. LOCALIZED titles are picked by the caller."""
    name = clean_name(title) or "Untitled"
    if get(kind).folder != AUTHOR_TITLE:
        return name
    author = next((clean_name(a, 80) for a in authors if clean_name(a, 80)), "") or "Unknown"
    return f"{author}/{name}"
