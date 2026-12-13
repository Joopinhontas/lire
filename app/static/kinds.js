// The kinds of book Lire handles, as the interface sees them (app/kinds.py is the server side). Pages ask this
// registry instead of comparing kind names: a new kind is a new entry with its search tab, series route and labels.
//   source: "anilist" (ref is an AniList id, type-ahead on AniList), "query" (no catalogue: the series is its
//           search words, curated picks and the latest uploads on the search page), "openlibrary" (ref is an
//           Open Library work, "OL27482W") or "wikidata" (ref is a Wikidata item, "Q219293"): refs are strings
//   type:   its value of ?type= on the search and library pages ("" for the default kind)
//   route:  first part of its series page hash; api: its /api/<api> series endpoints
//   tag:    download-client tag prefix, tagRef what follows it (Settings > Tags)
//   enabled: false while the kind is being built (kinds.py has the same flag): no tab, route, shelf or setting
//           shows it; its milestone flips both. tab: false for a kind that lives on another's pages (audiobooks
//           are a format tile of the book page) and has no search or library tab of its own; shares: the kind
//           whose folders it uses (Settings fields of that kind); single: one volume per work (books), the i18n key
//           lists show instead of "Volume 1" ("Ebook", "Audiobook")
//   lib:    the library page's words for this kind (count, hint, empty...), each falling back to the shared one

export const KINDS = {
  manga: {
    name: "manga", source: "anilist", type: "", route: "serie", api: "series", tag: "lire-", tagRef: "<id>",
    label: "home.mangas", shelf: "feat.tidy.manga",
    home: { title: "home.mangaTitle", label: "home.mangaLabel", placeholder: "home.mangaPlaceholder", placeholderShort: "home.mangaPlaceholderShort", hint: "home.mangaHint" },
  },
  comics: {
    name: "comics", source: "query", type: "bd", route: "bd", api: "comics", tag: "lire-c-", tagRef: "<bd>",
    label: "home.comics", shelf: "feat.tidy.comics",
    home: { title: "home.bdTitle", label: "home.bdLabel", placeholder: "home.bdPlaceholder", placeholderShort: "home.bdPlaceholderShort", hint: "home.bdHint" },
  },
  book: {
    name: "book", source: "openlibrary", type: "livres", route: "livre", api: "books", tag: "lire-b-", tagRef: "<OL…W>",
    label: "home.books", shelf: "feat.tidy.book", single: "bk.ebook",
    lib: { count: "bk.nWorks", hint: "bk.lib.hint", manageHint: "bk.lib.manageHint", empty: "bk.lib.empty",
      emptyHint: "bk.lib.emptyHint", importing: "bk.lib.importing", deleteBody: "bk.lib.deleteBody",
      volumeMonth: "bk.lib.volumeMonth", seriesDone: "bk.lib.done", topPct: "bk.lib.topPct" },
    home: { title: "home.bookTitle", label: "home.bookLabel", placeholder: "home.bookPlaceholder", placeholderShort: "home.bookPlaceholderShort", hint: "home.bookHint" },
  },
  audiobook: {
    name: "audiobook", source: "openlibrary", type: "", route: "livre", api: "books", tag: "lire-a-", tagRef: "<OL…W>",
    label: "home.audiobooks", shelf: "feat.tidy.audiobook", tab: false, shares: "book", single: "bk.audiobook",
    home: { title: "home.bookTitle", label: "home.bookLabel", placeholder: "home.bookPlaceholder", placeholderShort: "home.bookPlaceholderShort", hint: "home.bookHint" },
  },
  magazine: {
    name: "magazine", source: "wikidata", type: "magazines", route: "magazine", api: "magazines", tag: "lire-m-", tagRef: "<Q…>",
    label: "home.magazines", shelf: "feat.tidy.magazine",
    lib: { count: "mag.n.magazine", hint: "mag.lib.hint", manageHint: "mag.lib.manageHint", empty: "mag.lib.empty",
      emptyHint: "mag.lib.emptyHint", importing: "mag.lib.importing", deleteBody: "mag.lib.deleteBody",
      volumeMonth: "mag.lib.issueMonth", seriesDone: "mag.lib.done", topPct: "mag.lib.topPct" },
    home: { title: "home.magTitle", label: "home.magLabel", placeholder: "home.magPlaceholder", placeholderShort: "home.magPlaceholderShort", hint: "home.magHint" },
  },
};
export const DEFAULT = "manga";
/** Every kind, enabled or not (settings fields of a disabled kind are hidden by their key). */
export const ALL = Object.values(KINDS);
/** The kinds in use: everything below only knows these. */
export const LIST = ALL.filter((k) => k.enabled !== false);
export const NAMES = LIST.map((k) => k.name);
/** Kinds with a search tab and a library tab. */
export const TABS = LIST.filter((k) => k.tab !== false);
/** True for a settings key of a kind that is not enabled ("media.book_save_root" while books are off). */
export const hiddenKey = (key) => ALL.some((k) => k.enabled === false && (key.split(".")[1] || "").startsWith(`${k.name}_`));

const LIB = { count: "n.series", hint: "lib.hint", manageHint: "lib.manageHint", empty: "lib.empty",
  emptyHint: "lib.emptyHint", importing: "lib.importing", deleteBody: "lib.deleteBody",
  volumeMonth: "feat.n.volumeMonth", seriesDone: "feat.n.seriesDone", topPct: "feat.stats.topPct" };
/** The i18n key of one library page text for a kind: its own ("bk.lib.hint"), else the shared one ("lib.hint"). */
export const libKey = (name, key) => get(name).lib?.[key] || LIB[key];
/** True for a kind of one volume per work (a book): lists say "Ebook" instead of "Volume 1". */
export const isSingle = (name) => Boolean(KINDS[name]?.single);
/** The i18n key lists show for the one volume of such a kind: "bk.ebook", "bk.audiobook". */
export const singleLabel = (name) => KINDS[name]?.single || "bk.ebook";
/** kind -> fn(number, ref) -> label, for kinds whose volumes are not "T12": magazines.js adds "#130", "03/2026". */
export const LABELERS = {};
/** One volume as people read it in this kind, or null when the kind uses the usual "T12" / "Tome 12". */
export const volumeLabel = (kind, n, ref = "") => (LABELERS[kind] ? LABELERS[kind](Number(n), String(ref || "")) : null);
/** A stored "1-3, 5" volumes text relabelled for this kind ("#130-#132"), or null for the usual kinds. */
export const volumesLabel = (kind, text, ref = "") => (LABELERS[kind] && text != null && text !== ""
  ? String(text).replace(/\d+/g, (n) => LABELERS[kind](Number(n), String(ref || ""))) : null);

/** The kind of this name, the default one when unknown or missing. */
export const kindOf = (name) => (NAMES.includes(name) ? name : DEFAULT);
export const get = (name) => KINDS[kindOf(name)];
/** True for a kind named by its search words (no catalogue, no id in its routes). */
export const byQuery = (name) => get(name).source === "query";
export const isAniList = (name) => NAMES.includes(name) && KINDS[name].source === "anilist";
/** The kind a ?type= value stands for. */
export const fromType = (type) => TABS.find((k) => k.type && k.type === type)?.name || DEFAULT;
/** The kind whose series page a hash route is, or null. */
export const fromRoute = (route) => LIST.find((k) => k.route === route)?.name || null;
/** The ref of a series page route part: a number for AniList kinds, the decoded text for the others. */
export const refFromRoute = (name, part) => (isAniList(name) ? Number(part) : decodeURIComponent(part || ""));

/** Route of a series page, before its "?...": "#/serie/<ref>", or "#/bd" (the words go in ?q=). */
export const seriesRoute = (name, ref) => (byQuery(name) ? `#/${get(name).route}` : `#/${get(name).route}/${ref}`);

/** Link to a series page. A kind named by its search words opens by `name` when params.q is empty. */
export function seriesHref(name, ref, params, fallback) {
  const qs = byQuery(name) ? { ...params, q: params.q || fallback } : params;
  return `${seriesRoute(name, ref)}?${new URLSearchParams(qs)}`;
}

/** Series endpoint: "/api/series/<ref>", or "/api/comics" (the words go in the query string). */
export const seriesApi = (name, ref) => (byQuery(name) ? `/api/${get(name).api}` : `/api/${get(name).api}/${ref}`);
/** Grab endpoint of a series: its ref, or its slug for a kind named by its search words. */
export const grabApi = (name, ref) => `/api/${get(name).api}/${ref}/grab`;
