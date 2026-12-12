// The kinds of book Lire handles, as the interface sees them (app/kinds.py is the server side). Pages ask this
// registry instead of comparing kind names: a new kind is a new entry with its search tab, series route and labels.
//   source: "anilist" (ref is an AniList id, type-ahead on AniList) or "query" (no catalogue: the series is its
//           search words, curated picks and the latest uploads on the search page)
//   type:   its value of ?type= on the search and library pages ("" for the default kind)
//   route:  first part of its series page hash; api: its /api/<api> series endpoints
//   tag:    download-client tag prefix, tagRef what follows it (Settings > Tags)

export const KINDS = {
  manga: {
    name: "manga", source: "anilist", type: "", route: "serie", api: "series", tag: "lire-", tagRef: "<id>",
    label: "home.mangas", shelf: "feat.tidy.manga",
    home: { title: "home.mangaTitle", label: "home.mangaLabel", placeholder: "home.mangaPlaceholder", hint: "home.mangaHint" },
  },
  comics: {
    name: "comics", source: "query", type: "bd", route: "bd", api: "comics", tag: "lire-c-", tagRef: "<bd>",
    label: "home.comics", shelf: "feat.tidy.comics",
    home: { title: "home.bdTitle", label: "home.bdLabel", placeholder: "home.bdPlaceholder", hint: "home.bdHint" },
  },
};
export const DEFAULT = "manga";
export const LIST = Object.values(KINDS);
export const NAMES = Object.keys(KINDS);

/** The kind of this name, the default one when unknown or missing. */
export const kindOf = (name) => (NAMES.includes(name) ? name : DEFAULT);
export const get = (name) => KINDS[kindOf(name)];
/** True for a kind named by its search words (no catalogue, no id in its routes). */
export const byQuery = (name) => get(name).source === "query";
export const isAniList = (name) => NAMES.includes(name) && KINDS[name].source === "anilist";
/** The kind a ?type= value stands for. */
export const fromType = (type) => LIST.find((k) => k.type && k.type === type)?.name || DEFAULT;
/** The kind whose series page a hash route is, or null. */
export const fromRoute = (route) => LIST.find((k) => k.route === route)?.name || null;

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
