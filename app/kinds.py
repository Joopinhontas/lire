"""The kinds of book Lire handles, and what differs between them.

Everything else is shared: monitoring, Wanted, Calendar, Activity, requests, history, notifications and tidy all
work on `series_monitor` rows whose `kind` column names an entry below. Code asks this registry what a kind does
instead of comparing kind names, so a new kind is a new entry (plus, for a new metadata source, its loader in
main.py and the branches that read that source). The interface has the same registry in static/kinds.js.

The shelf folders and library names of each kind stay in main.KINDS: they are settings (Settings > Media), keyed
by the same names."""
from dataclasses import dataclass

import parse

ANILIST, QUERY = "anilist", "query"


@dataclass(frozen=True)
class Kind:
    name: str  # the value of every `kind` column (series_monitor, requests, history, import_rules, tidy_restore)
    source: str  # who names a series: ANILIST (ref is an AniList id; card, French titles and volume counts come
    # from AniList) or QUERY (no metadata source: the series is its search words, ref is their slug)
    loader: str  # main.py function building a series entry: loader(ref, query, refresh, title)
    tag: str  # download-client tag prefix: tag + ref names the series of a download ("lire-30002", "lire-c-asterix")
    cache: str  # main.cache key prefix of its entries; "" keeps the AniList id itself (an int) as the key
    categories: set  # indexer categories searched and accepted (the parse set, edited in place by Settings)
    category: str  # default download-client category (Settings > Download clients)
    route: str  # in-app series page: "#/serie/{ref}", or "#/bd" when the search words go in its query string
    folder: str  # series folder name: "localized" (French title on the French shelf, English or romaji
    # elsewhere) or "title" (the series' own title)
    albums: bool = False  # books without a volume marker count under their album number (services.volume_files)
    max_volume: int = 400  # highest volume number a series of this kind can hold (monitor.add_volumes)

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
        """The words a series page opens by: a QUERY kind falls back on its title, an AniList one needs none."""
        return (query or title or "") if self.source == QUERY else (query or "")


KINDS = {k.name: k for k in (
    Kind(name="manga", source=ANILIST, loader="load_manga", tag="lire-", cache="",
         categories=parse.MANGA_CATEGORIES, category="manga", route="#/serie/{ref}", folder="localized"),
    Kind(name="comics", source=QUERY, loader="load_comics_entry", tag="lire-c-", cache="c:",
         categories=parse.COMICS_CATEGORIES, category="comics", route="#/bd", folder="title", albums=True),
)}
NAMES = tuple(KINDS)
DEFAULT = "manga"  # what an unknown or missing kind stands for
PATTERN = f"^({'|'.join(NAMES)})$"  # request bodies naming a kind


def get(name) -> Kind:
    """The kind of this name, the default one when unknown."""
    return KINDS.get(name) or KINDS[DEFAULT]


def pick(name) -> str:
    return name if name in KINDS else DEFAULT


def by_source(source) -> tuple:
    return tuple(k.name for k in KINDS.values() if k.source == source)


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
    """The ref a series entry is stored under (series_monitor, requests)."""
    k = get(entry["kind"])
    return str(entry["anilist_id"]) if k.source == ANILIST else str(entry["card"]["id"])


def entry_query(entry) -> str:
    """The search words that reopen a series entry's page."""
    k = get(entry["kind"])
    return next(iter(sorted(entry["queries"])), "") if k.source == ANILIST else entry["card"]["title"]
