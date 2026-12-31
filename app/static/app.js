import { LANGUAGES, date, lang, num, percent, refusal, setLang, setReader, t, tn, translateDom } from "./i18n.js?v=40";
import * as features from "./features.js?v=40"; // reader features (features.js)
import * as paper from "./paper.js?v=40";
import * as servarr from "./servarr.js?v=40"; // monitored series, wanted, calendar, profiles (servarr.js)
import * as ops from "./ops.js?v=40"; // admin operations: activity, settings, system (ops.js)
import * as nav from "./nav.js?v=40"; // the navigation, one list for every role and screen (nav.js)
import * as update from "./update.js?v=40"; // the notice of a new version, for admins (update.js)
import { activityTabs, activityTitle } from "./activity-tabs.js?v=40";
import { settingsPage } from "./settings-frame.js?v=40";
import * as kinds from "./kinds.js?v=40"; // what differs between manga, comics, ... (kinds.js)
import * as books from "./books.js?v=40"; // book and author pages, the Books search tab (books.js)
import * as magazines from "./magazines.js?v=40"; // magazines: their search tab and page (magazines.js)
import * as shelf from "./shelf.js?v=40"; // books in volume: Continue, a series of the library, a series page (shelf.js)
import { sync as syncCards } from "./dl-card.js?v=40"; // downloads as covers that fill (dl-card.js)
import { menu as popMenu } from "./pop.js?v=40";
import { light } from "./rayon.js?v=40"; // the cover on show lights the page

const main = document.getElementById("main");
const topbar = document.getElementById("topbar");
const tabbar = document.getElementById("tabbar");
const toasts = document.getElementById("toasts");
const live = document.getElementById("live");
const menu = document.getElementById("menu");

const svg = (body, width = 1.8) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
const ICON = {
  search: svg('<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/>'),
  back: svg('<path d="M15 5l-7 7 7 7"/>'),
  check: svg('<path d="m5 12.5 4.5 4.5L19 7.5"/>', 2.6),
  down: svg('<path d="M12 4v11m0 0 4.5-4.5M12 15l-4.5-4.5M5 19h14"/>'),
  chevron: svg('<path d="m6 9 6 6 6-6"/>'),
  arrow: svg('<path d="M5 12h14m0 0-5-5m5 5-5 5"/>'),
  book: svg('<path d="M4 5.5A1.5 1.5 0 0 1 5.5 4H11v16H5.5A1.5 1.5 0 0 1 4 18.5zM20 5.5A1.5 1.5 0 0 0 18.5 4H13v16h5.5a1.5 1.5 0 0 0 1.5-1.5z"/>'),
  books: svg('<path d="M5 4h3v16H5zM10 4h3v16h-3zM15.2 4.8l2.9-.8 3.4 15.5-2.9.7z"/>'),
  open: svg('<path d="M14 5h5v5M19 5l-8 8M18 14v4a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h4"/>'),
  trash: svg('<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-12M9 7V4h6v3"/>'),
  bell: svg('<path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 20a2 2 0 0 0 4 0"/>'),
  key: svg('<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9M17 6l3 3M14 9l2 2"/>'),
  refresh: svg('<path d="M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6"/>'),
  x: svg('<path d="M6 6l12 12M18 6 6 18"/>', 2),
  plus: svg('<path d="M12 5v14M5 12h14"/>', 2),
  minus: svg('<path d="M5 12h14"/>', 2),
  alert: svg('<path d="M12 3.5 2.5 20h19z"/><path d="M12 10v4.5M12 17.2v.1"/>', 2),
  clock: svg('<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>'),
  pause: svg('<path d="M9 5v14M15 5v14"/>', 2.4),
  queue: svg('<path d="M4 6h16M4 12h16M4 18h10"/>'),
  folder: svg('<path d="M3.5 6.5a1 1 0 0 1 1-1H9l2 2h8.5a1 1 0 0 1 1 1V18a1 1 0 0 1-1 1h-15a1 1 0 0 1-1-1z"/>'),
  fileX: svg('<path d="M14 3.5H6.5a1 1 0 0 0-1 1v15a1 1 0 0 0 1 1h11a1 1 0 0 0 1-1V8z"/><path d="M14 3.5V8h4.5M10 12l4 4m0-4-4 4"/>'),
  user: svg('<circle cx="12" cy="8.5" r="3.5"/><path d="M5 19.5c.9-3.3 3.6-5 7-5s6.1 1.7 7 5"/>'),
  headphones: svg('<path d="M4 15v-3a8 8 0 0 1 16 0v3"/><rect x="3.5" y="14" width="4" height="6" rx="1.2"/><rect x="16.5" y="14" width="4" height="6" rx="1.2"/>'),
};

class AuthError extends Error {}
class ApiError extends Error {
  /** answered: the service did answer, so "is not answering" would be wrong: the server's sentence says it all. */
  constructor(message, status, code = null, answered = false) { super(message); Object.assign(this, { status, code, answered }); }
}

const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[c]));

const statusLabel = (status) => (status ? t(`status.${status}`) : "");
const spinner = '<span class="spinner" aria-hidden="true"></span>';
const loadingLine = () => `<p class="loading-line">${spinner}${esc(t("common.loading"))}</p>`;
const has = (key) => t(key) !== key;

function variantName(name) {
  return has(`variant.${name}`) ? t(`variant.${name}`) : name;
}

function fmtSize(bytes) {
  if (!bytes) return `0 ${t("unit.MB")}`;
  const gb = bytes / 1e9;
  if (gb >= 1) return `${num(gb, { maximumFractionDigits: gb >= 10 ? 0 : 1 })} ${t("unit.GB")}`;
  return `${num(Math.max(1, Math.round(bytes / 1e6)))} ${t("unit.MB")}`;
}

function fmtSpeed(bps) {
  if (!bps) return "";
  const mb = bps / 1e6;
  return mb >= 1 ? `${num(mb, { maximumFractionDigits: 1 })} ${t("unit.MBs")}` : `${Math.round(bps / 1e3)} ${t("unit.kBs")}`;
}

function fmtEta(seconds) {
  if (!seconds) return "";
  if (seconds < 60) return t("dl.lessThanMinute");
  const min = Math.round(seconds / 60);
  if (min < 60) return t("dl.minutesLeft", { min });
  return t("dl.hoursLeft", { h: Math.floor(min / 60), min: String(min % 60).padStart(2, "0") });
}

function runs(nums) {
  const sorted = [...new Set(nums)].sort((a, b) => a - b);
  const out = [];
  for (const n of sorted) {
    const last = out[out.length - 1];
    if (last && n === last[1] + 1) last[1] = n;
    else out.push([n, n]);
  }
  return out;
}

function humanVolumes(nums, withWord = true, kind = "", ref = "") {
  const list = [...new Set(nums.filter((n) => n >= 0))];
  if (!list.length) return "";
  if (kinds.LABELERS[kind]) return list.sort((a, b) => a - b).map((n) => kinds.volumeLabel(kind, n, ref)).join(", "); // "#130, #132"
  const and = t("common.and");
  const parts = runs(list).map(([a, b]) => (a === b ? `${a}` : b === a + 1 ? `${a} ${and} ${b}` : `${a} ${t("common.to")} ${b}`));
  const text = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} ${and} ${parts[parts.length - 1]}` : parts[0];
  return withWord ? `${tn(list.length, "n.Volume", false)} ${text}` : text;
}

/* A connection that hangs (changed network, address blocked by a firewall) fails after minutes in a browser. Some
   answers are slow for good reasons (indexers), so no fixed limit: after 10 s of silence the server is asked for a
   sign of life, and only its silence ends the request. */
const SILENCE = 10000;
const SIGN_OF_LIFE = 8000;
let asking = null;

/** Does the server answer at all? One question at a time, shared by everyone waiting. */
function alive() {
  asking ??= (async () => {
    const gate = new AbortController();
    const timer = setTimeout(() => gate.abort(), SIGN_OF_LIFE);
    try {
      await fetch("/healthz", { cache: "no-store", credentials: "omit", signal: gate.signal });
      return true; // whatever it says
    } catch {
      return false;
    } finally {
      clearTimeout(timer);
      asking = null;
    }
  })();
  return asking;
}

/** Follow a request: `signal` ends it when the caller gives up or when the server is gone (`lost`). */
function follow(signal) {
  const gate = new AbortController();
  const watch = { signal: gate.signal, lost: false, stop };
  const giveUp = () => gate.abort(signal.reason);
  let timer = setTimeout(check, SILENCE);
  async function check() {
    const up = await alive();
    if (!timer) return;
    if (up) timer = setTimeout(check, SILENCE);
    else {
      watch.lost = true;
      gate.abort();
    }
  }
  function stop() {
    clearTimeout(timer);
    timer = null;
    signal?.removeEventListener("abort", giveUp);
  }
  if (signal?.aborted) giveUp();
  else signal?.addEventListener("abort", giveUp);
  return watch;
}

/** JSON API call. Errors carry the HTTP status and, when the server sends one, a machine code (kavita_down...). */
async function api(path, { method = "GET", body, signal } = {}) {
  const watch = follow(signal);
  try {
    return await request(path, { method, body, signal, watch });
  } finally {
    watch.stop();
  }
}

async function request(path, { method, body, signal, watch }) {
  const headers = { "X-Lire-Lang": lang };
  if (method !== "GET") headers["X-Lire"] = "1";
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), credentials: "same-origin", signal: watch.signal });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new ApiError(t("err.offline"), 0, "offline");
  }
  if (response.status === 401 && path !== "/api/login") {
    renderLogin();
    throw new AuthError();
  }
  let data = null;
  try { data = await response.json(); } catch (err) {
    if (signal?.aborted) throw err;
    if (watch.lost) throw new ApiError(t("err.offline"), 0, "offline");
    data = null;
  }
  if (!response.ok) {
    // Server contract: {"detail": readable message, "error": stable code} (code only for services that are down).
    throw new ApiError(refusal(data), response.status, typeof data?.error === "string" ? data.error : null, Boolean(data?.answered));
  }
  return data;
}

/** Human title and explanation for any failure, in the interface language. */
function errorInfo(err) {
  const code = err?.code;
  if (err?.answered && err.message) return { title: t("err.title"), body: err.message };
  if (code && code !== "offline" && code !== "timeout" && has(`err.${code}`)) return { title: t(`err.${code}`), body: t(`err.${code}.body`) };
  if (code === "offline" || err?.status === 0) return { title: t("err.offlineTitle"), body: t("err.offline") };
  if (code === "timeout") return { title: t("err.timeout"), body: t("err.timeout.body") };
  if (!err?.message && err?.status >= 500) return { title: t("err.server"), body: t("err.server.body") };
  return { title: t("err.title"), body: err?.message || t("err.status", { status: err?.status ?? "?" }) };
}

/** Banner for answers that came back incomplete: `partial` (some source searches failed), `cut` (an indexer gave only
 * its first results), `reader_unknown` (a sentence: what is owned is not known) or `news_error` (a code). */
function partialBanner(data) {
  const texts = [data?.reader_unknown, data?.news_error ? t("err.partialNews", { what: has(`err.${data.news_error}`) ? t(`err.${data.news_error}`) : t("err.server") })
    : data?.partial ? t("err.partialSources") : data?.cut ? t("err.cutSources") : ""];
  return texts.filter(Boolean).map(warnBanner).join("");
}

const warnBanner = (text) => `<div class="banner banner-warn" role="status">${ICON.alert}<p>${esc(text)}</p></div>`;

function stateHtml({ error = false, icon = "", title, body = "", actions = "", compact = false }) {
  return `<div class="state${error ? " state-error" : ""}${compact ? " state-compact" : ""}"${error ? ' role="alert"' : ""}>
    <span class="state-icon" aria-hidden="true">${icon || (error ? ICON.alert : ICON.books)}</span>
    <strong>${esc(title)}</strong>${body ? `<p>${esc(body)}</p>` : ""}${actions ? `<div class="state-actions">${actions}</div>` : ""}</div>`;
}

function errorState(err, { retry = true, compact = false, extra = "" } = {}) {
  const info = errorInfo(err);
  const lost = retry && err?.code === "offline";
  const again = retry ? `<button class="btn btn-secondary" type="button" data-retry${lost ? " data-lost" : ""}>${ICON.refresh} ${esc(t("err.retry"))}</button>` : "";
  if (lost) comeBack();
  return stateHtml({ error: true, title: info.title, body: lost ? t("err.offlineWait") : info.body, compact, actions: again + extra });
}

/** The server went silent: ask it again now and then, and press "Retry" for the person once it answers. */
let back = 0; // the timer of the next question
let tries = 0; // questions since the last time a page came back for good
function comeBack(delay = Math.min(60000, 5000 * 2 ** tries)) {
  clearTimeout(back);
  back = setTimeout(async () => {
    const waiting = () => document.querySelectorAll("[data-lost]");
    if (!waiting().length) { tries = 0; return; }
    tries++;
    if (document.hidden || !(await alive())) return comeBack();
    waiting().forEach((button) => button.click()); // still failing: the new error block calls comeBack() again
    comeBack();
  }, delay);
}

/** Put an error block in a container, with a working "Réessayer". */
function showError(box, err, retry, opts) {
  box.innerHTML = errorState(err, opts);
  box.querySelector("[data-retry]")?.addEventListener("click", retry);
}

function toast(message, bad = false) {
  const el = document.createElement("div");
  el.className = `toast${bad ? " bad" : ""}`;
  if (bad) el.setAttribute("role", "alert");
  el.innerHTML = `${bad ? ICON.alert : ICON.check}<span></span>`;
  el.querySelector("span").textContent = message;
  toasts.append(el);
  if (!bad) live.textContent = message;
  setTimeout(() => {
    el.classList.add("out");
    setTimeout(() => el.remove(), 400);
  }, bad ? 7000 : 4500);
}

function storageGet(store, key) {
  try { return store.getItem(key) || ""; } catch { return ""; }
}

function storageSet(store, key, value) {
  try { store.setItem(key, value); } catch { /* private mode: nothing to remember */ }
}

const me = { username: "", role: "", oidc: null, kavitaLinked: true, ssoLinked: false, reader: null, bookReader: null };

async function loadSession() {
  const s = await api("/api/session");
  me.username = s.user?.username || "";
  me.role = s.user?.role || "";
  me.oidc = s.oidc || null;
  me.kavitaLinked = Boolean(s.kavita_linked);
  me.ssoLinked = Boolean(s.sso_linked);
  useReader(s.reader, s.book_reader);
  nav.build(me.role);
  document.getElementById("me-name").textContent = me.username;
  document.getElementById("sso-link").hidden = !(s.auth && s.oidc && !s.sso_linked);
  document.getElementById("menu-name").textContent = me.username;
  document.getElementById("menu-role").textContent = t(me.role === "admin" ? "acc.admin" : "acc.member");
  const initial = (me.username[0] || "?").toUpperCase();
  document.getElementById("me-avatar").textContent = initial;
  document.getElementById("menu-avatar").textContent = initial;
  return s.auth;
}

let renderToken = 0;
let pollTimer = null;
let inflight = null;
let lastNav = "library";
let depth = 0;
let booted = false;

function setView(html, { nav: section = null, focus = true } = {}) {
  main.innerHTML = html;
  main.firstElementChild?.classList.add("view-enter");
  document.body.classList.remove("has-actionbar");
  topbar.hidden = false;
  tabbar.hidden = false;
  if (section && section !== "series") lastNav = section;
  nav.mark(section === "series" ? lastNav : section); // a series page keeps the section it was opened from
  if (focus) main.focus({ preventScroll: true });
}

function stopPolling() {
  clearTimeout(pollTimer);
  pollTimer = null;
}

/** Refresh while the view stays the same. fn returns the delay before its next run, or null to stop. */
function poll(token, delay, fn) {
  stopPolling();
  const tick = async () => {
    if (token !== renderToken) return;
    let next = delay;
    if (!document.hidden) {
      try { next = await fn(); } catch { next = Math.max(delay, 15000); }
    }
    if (token === renderToken && next) pollTimer = setTimeout(tick, next);
  };
  pollTimer = setTimeout(tick, delay);
}

function parseRoute() {
  const hash = location.hash.replace(/^#/, "") || "/";
  const [path, qs] = hash.split("?");
  return { parts: path.split("/").filter(Boolean), params: new URLSearchParams(qs || "") };
}

/* Where the library was left, by depth in the history: coming back finds the same covers at the same height. Kept in
   the tab's storage, because reading a book leaves Lire altogether. */
const PLACES = "lire:places";
let cardsShown = null; // the library on screen: how many covers are drawn (null on another page)
const places = () => { try { return JSON.parse(storageGet(sessionStorage, PLACES)) || {}; } catch { return {}; } };

function keepPlace() {
  if (cardsShown === null) return;
  storageSet(sessionStorage, PLACES, JSON.stringify({ ...places(), [depth]: { y: Math.round(window.scrollY), cards: cardsShown() } }));
}

function forgetPlace() {
  const kept = places();
  delete kept[depth];
  storageSet(sessionStorage, PLACES, JSON.stringify(kept));
}

/** How deep inside Lire this history entry is: "Retour" uses history.back() only when it stays in the app. */
function trackDepth() {
  const s = history.state;
  if (s && typeof s.lireDepth === "number") depth = s.lireDepth;
  else {
    depth = booted ? depth + 1 : 0;
    history.replaceState({ ...(s || {}), lireDepth: depth }, "");
    forgetPlace(); // a page opened anew starts at the top
  }
  booted = true;
}

let lastKind = kinds.DEFAULT; // the kind of the last library or search page: links to search stay on it
function keepKind(kind) {
  lastKind = kind;
  nav.keepKind(kinds.get(kind).type);
}

function backLink(fallback = homeHash(lastKind, "")) {
  return `<a class="back" href="${esc(fallback)}" data-back>${ICON.back}${esc(t("common.back"))}</a>`;
}

document.addEventListener("click", (event) => {
  const back = event.target.closest("[data-back]");
  if (back && depth > 0) {
    event.preventDefault();
    history.back();
  }
});

async function route() {
  stopPolling();
  inflight?.abort("nav");
  inflight = null;
  keepPlace();
  cardsShown = null;
  trackDepth();
  const token = ++renderToken;
  const { parts, params } = parseRoute();
  shelf.leave();
  light(""); // the page about to open turns the light on again when it has a cover to show
  window.scrollTo({ top: 0 });
  features.routed(); // hook: approvals count, install hint
  try {
    if (ops.owns(parts[0])) return await ops.render(token, parts, params); // hook: activity, settings, system
    if (parts[0] === "approbations" && me.role === "admin") return await features.renderApprovals(token); // hook
    if (parts[0] === "ranger" && me.role === "admin") return await features.renderTidy(token); // hook
    if (parts[0] === "bilan") return await features.renderWrapped(token, params); // hook: year in review
    if (parts[0] === "collection") return location.replace("#/manquants"); // 2.3 link: Wanted lists missing volumes
    if (parts[0] === "anilist") return await features.renderAniList(token); // hook
    if (parts[0] === "papier") return await paper.render(token); // hook: volumes owned on paper
    if (servarr.ROUTES.includes(parts[0])) return await servarr.render(token, parts, params); // hook
    if (books.owns(parts[0])) return await books.render(token, parts, params); // hook: #/livre, #/auteur
    if (parts[0] === "magazine" && parts[1] && kinds.NAMES.includes("magazine")) return await magazines.renderMagazine(token, decodeURIComponent(parts[1]), params); // hook
    const seriesKind = kinds.fromRoute(parts[0]); // a series page: "#/serie/<id>", "#/bd?q=..."
    if (seriesKind && (kinds.byQuery(seriesKind) || parts[1])) {
      return await renderSeries(token, { kind: seriesKind, ref: kinds.byQuery(seriesKind) ? null : kinds.refFromRoute(seriesKind, parts[1]) }, params);
    }
    if (parts[0] === "etagere" && parts[1]) return await shelf.render(token, decodeURIComponent(parts[1]), params);
    if (parts[0] === "telechargements") return me.role === "admin" ? location.replace("#/activite") : await renderDownloads(token);
    if (parts[0] === "chercher") return await renderHome(token, params);
    if (parts[0] === "comptes" && me.role === "admin") return await renderAccounts(token);
    return await renderLibrary(token, { kind: kinds.fromType(params.get("type")) });
  } catch (err) {
    if (err instanceof AuthError || token !== renderToken) return;
    const series = Boolean(kinds.fromRoute(parts[0]));
    setView(`<div class="page">${series ? backLink() : ""}${errorState(err)}</div>`, { nav: series ? "series" : lastNav });
    main.querySelector("[data-retry]")?.addEventListener("click", route);
  }
}

/* ---------- Language ---------- */

/** The languages, each under its own name: whoever landed in the wrong one still finds theirs. */
const langOptions = () => Object.entries(LANGUAGES)
  .map(([code, l]) => `<option value="${code}" lang="${code}"${code === lang ? " selected" : ""}>${esc(l.name)}</option>`).join("");

async function chooseLang(event) {
  if (!(await setLang(event.target.value))) {
    event.target.value = lang;
    toast(t("err.offline"), "err");
    return;
  }
  translateDom();
  syncLangButton();
  nav.build(me.role);
  if (menu.matches(":popover-open")) menu.hidePopover();
  if (topbar.hidden) renderLogin();
  else {
    document.getElementById("menu-role").textContent = t(me.role === "admin" ? "acc.admin" : "acc.member");
    route();
  }
}

function syncLangButton() {
  document.getElementById("lang").innerHTML = langOptions();
}

/* ---------- Login ---------- */

/** Error code sent back by the single sign-on callback (?login_error=...), shown once then dropped from the URL. */
function ssoError() {
  const params = new URLSearchParams(location.search);
  const code = params.get("login_error");
  if (!code) return "";
  history.replaceState(history.state, "", location.pathname + location.hash);
  const key = `login.error.${code}`;
  return has(key) ? t(key) : t("login.error.sso_down");
}

/* ---------- Reader: Kavita or Komga ---------- */

/** The reader this person reads in (session): names it in every string, and draws the account menu switch.
 * `bookReader`: the one of the books when Settings gives them their own. */
function useReader(reader, bookReader) {
  me.reader = reader || null;
  me.bookReader = bookReader || null;
  const available = reader?.available || [];
  setReader(reader?.label || "Kavita", available.map((r) => r.label));
  const box = document.getElementById("menu-reader");
  box.hidden = available.length < 2; // the switch only exists when both readers are set up
  const note = document.getElementById("menu-book-reader");
  note.hidden = !bookReader;
  note.textContent = bookReader ? t("reader.books", { reader: bookReader.label }) : "";
  box.querySelector(".reader-switch").innerHTML = available.map((r) => {
    const on = r.name === reader.name;
    return `<button type="button" data-reader="${esc(r.name)}" aria-pressed="${on}">${on ? ICON.check : ICON.book}<span>${esc(r.label)}</span></button>`;
  }).join("");
}

/** The reader a kind opens in, and the one a page belongs to. */
const readerOf = (kind) => (kind === "book" && me.bookReader) || me.reader;
const inReader = (kind) => (readerOf(kind) ? { reader: readerOf(kind).label } : {}); // for the strings that name it
const readerAt = (url) => [me.reader, me.bookReader].find((r) => r?.web?.startsWith("/") && url.startsWith(`${r.web}/`)) || me.reader;

async function chooseReader(name) {
  if (name === me.reader?.name) return;
  try {
    const res = await api("/api/me/reader", { method: "PUT", body: { reader: name } });
    useReader(res.reader, res.book_reader);
    shelf.forget();
    menu.hidePopover();
    toast(t("reader.switched", { reader: res.reader.label }));
    await linkKomgaFromSession();
    route();
  } catch (err) {
    if (!(err instanceof AuthError)) toast(errText(err), true);
  }
}

const KOMGA_HEAD = { "X-Requested-With": "XMLHttpRequest" }; // no browser sign-in popup on a 401

/** Komga served under Lire's domain (/komga): is its session open in this browser? */
async function komgaSession() {
  try {
    const r = await fetch("/komga/api/v2/users/me", { credentials: "same-origin", headers: KOMGA_HEAD });
    return r.ok && (r.headers.get("content-type") || "").includes("json");
  } catch { return false; }
}

/** Kavita served under Lire's domain (/kavita): has its single sign-on session ended? Only a plain "false" says so;
 * an error or any other answer opens the page as it is. */
async function kavitaSignedOut(web) {
  try {
    const r = await fetch(`${web}/api/account/oidc-authenticated`, { credentials: "same-origin", signal: AbortSignal.timeout?.(5000) });
    return r.ok && (await r.text()).trim() === "false";
  } catch { return false; }
}

/** Open a reader page. A reader's session ends on its own: sign in again through the provider first, silently, and
 * land on the page asked for. Komga always lands on its home page, where the script the proxy injects reads lire_next;
 * Kavita goes back to returnUrl. People who sign in to Kavita with a password are never sent to the provider. */
async function goReader(url) {
  const rd = readerAt(url);
  if (rd?.sso && rd.name === "komga" && url.startsWith("/komga/") && !(await komgaSession())) {
    const secure = location.protocol === "https:" ? "; secure" : "";
    document.cookie = `lire_next=${encodeURIComponent(url)}; path=/; max-age=300; samesite=lax${secure}`;
    location.href = rd.sso;
    return;
  }
  if (rd?.sso && rd.name === "kavita" && me.ssoLinked && rd.web.startsWith("/") && url.startsWith(`${rd.web}/`) && (await kavitaSignedOut(rd.web))) {
    const sso = new URL(rd.sso, location.origin);
    sso.searchParams.set("returnUrl", url);
    location.href = `${sso.pathname}${sso.search}`;
    return;
  }
  location.href = url;
}

/** Same domain as Komga and signed in there (single sign-on): mint this person's own Komga key for Lire, once. */
async function linkKomgaFromSession() {
  if (!me.reader || me.reader.komga_linked || !me.reader.available.some((r) => r.name === "komga")) return;
  try {
    if (!(await komgaSession())) return;
    const r = await fetch("/komga/api/v2/users/me/api-keys", { method: "POST", credentials: "same-origin",
      headers: { ...KOMGA_HEAD, "Content-Type": "application/json" }, body: JSON.stringify({ comment: `Lire ${new Date().toISOString()}` }) });
    if (!r.ok) return;
    const { key } = await r.json();
    if (!key) return;
    await api("/api/me/komga-key", { method: "POST", body: { key } });
    me.reader.komga_linked = true;
    for (const r of [me.reader, me.bookReader]) if (r?.name === "komga") r.linked = true;
  } catch { /* no Komga session yet: the library offers to open Komga once */ }
}

/** Same domain as Kavita: when its session is open in this browser, hand the reader's own key to Lire once. */
async function linkKavitaFromSession() {
  if (me.kavitaLinked || (me.reader && !me.reader.available.some((r) => r.name === "kavita"))) return;
  try {
    const r = await fetch("/kavita/api/Account/auth-keys", { credentials: "same-origin" });
    if (!r.ok) return;
    const keys = await r.json();
    const key = (keys.find((k) => k.name === "opds") || keys[0])?.key;
    if (!key) return;
    await api("/api/me/kavita-key", { method: "POST", body: { key } });
    me.kavitaLinked = true;
  } catch { /* no Kavita session yet: the library offers to open Kavita once */ }
}

function renderLogin() {
  stopPolling();
  renderToken++;
  shelf.leave();
  shelf.forget();
  light("");
  topbar.hidden = true;
  tabbar.hidden = true;
  if (menu.matches(":popover-open")) menu.hidePopover();
  const spines = Array.from({ length: 8 }, (_, i) => `<i data-i="${i}"></i>`).join("");
  main.innerHTML = `
    <div class="login view-enter">
      <div class="login-box">
        <div class="login-shelf" aria-hidden="true">${spines}</div>
        <div class="login-mark" aria-hidden="true">Lire<span>.</span></div>
        <h1 class="visually-hidden">${esc(t("login.title"))}</h1>
        <p class="login-tagline">${esc(t("app.tagline"))}</p>
        <form class="login-form" novalidate>
          ${me.oidc ? `<a class="btn btn-primary btn-sso" href="/api/auth/oidc/start">${ICON.key} ${esc(t("login.sso", { name: me.oidc.name }))}</a>
            <p class="login-or">${esc(t("login.or"))}</p>` : ""}
          <p class="form-error" id="sso-error" aria-live="assertive">${esc(ssoError())}</p>
          <div class="field">
            <label for="user">${esc(t("login.user"))}</label>
            <input class="input" id="user" name="username" type="text" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" required value="${esc(storageGet(localStorage, "lire:user"))}">
          </div>
          <div class="field">
            <label for="pw">${esc(t("login.password"))}</label>
            <input class="input" id="pw" name="password" type="password" autocomplete="current-password" autocapitalize="none" autocorrect="off" spellcheck="false" required>
          </div>
          <p class="form-error" id="pw-error" aria-live="assertive"></p>
          <button class="btn ${me.oidc ? "btn-secondary" : "btn-primary"}" type="submit">${esc(t("login.submit"))}</button>
        </form>
        <div class="login-foot"><select class="lang-select" id="login-lang" aria-label="${esc(t("lang.label"))}">${langOptions()}</select></div>
      </div>
    </div>`;
  applyStagger(main);
  const form = main.querySelector("form");
  const userInput = form.querySelector("#user");
  const input = form.querySelector("#pw");
  const error = form.querySelector("#pw-error");
  const button = form.querySelector('button[type="submit"]');
  main.querySelector("#login-lang").addEventListener("change", chooseLang);
  (userInput.value ? input : userInput).focus();
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const username = userInput.value.trim().toLowerCase();
    if (!username || !input.value) { error.textContent = t("login.missing"); return; }
    error.textContent = "";
    button.disabled = true;
    button.innerHTML = `${spinner} ${esc(t("login.busy"))}`;
    try {
      await api("/api/login", { method: "POST", body: { username, password: input.value } });
      storageSet(localStorage, "lire:user", username);
      await loadSession();
      route();
      refreshBadge();
      update.look();
    } catch (err) {
      error.textContent = err.message || errorInfo(err).title;
      button.disabled = false;
      button.textContent = t("login.submit");
      input.select();
    }
  });
}

/* ---------- Covers ---------- */

/** AniList artwork: the 230 px file for cards, the 460 px one only when the screen needs it. */
function coverHtml(src, title, sizes = "(max-width: 699px) 42vw, 180px") {
  if (!src) return `<span class="cover-fallback">${esc(title)}</span>`;
  const small = src.includes("/cover/large/") ? src.replace("/cover/large/", "/cover/medium/") : "";
  const set = small ? ` srcset="${esc(small)} 230w, ${esc(src)} 460w" sizes="${sizes}"` : "";
  return `<img src="${esc(small || src)}"${set} alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">`;
}

/** A series as a cover. link: what it is to the series on the page, instead of its year and volumes. state: what Lire has of it, an icon and words. */
function resultCard(card, query, { link = "", state = "" } = {}) {
  const meta = link || [card.year, card.volumes ? tn(card.volumes, "n.volume") : null, statusLabel(card.status),
    card.format === "ONE_SHOT" ? t("home.oneShot") : null].filter(Boolean).join(" · ");
  return `
    <a class="cover-link" href="#/serie/${card.id}?q=${encodeURIComponent(query)}">
      <div class="cover">${coverHtml(card.cover, card.title)}</div>
      <div class="cover-title">${esc(card.title)}</div>
      <div class="cover-meta">${esc(meta)}</div>
      ${state && `<div class="cover-meta">${state}</div>`}
    </a>`;
}

/* ---------- Home / search: mode and query live in the URL only (#/chercher?type=bd&q=...) ---------- */

const queryHash = (kind, q) => `${kinds.seriesRoute(kind)}?${new URLSearchParams({ q })}`; // a kind named by its words
const fold = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

function homeHash(kind, q) {
  const qs = new URLSearchParams();
  if (kinds.get(kind).type) qs.set("type", kinds.get(kind).type);
  if (q) qs.set("q", q);
  const s = qs.toString();
  return `#/chercher${s ? `?${s}` : ""}`;
}

/** Same breakpoint as the phone layout of app.css. */
const phone = () => Boolean(window.matchMedia?.("(max-width: 699px)").matches);

/** A segmented control wider than the screen scrolls (many kinds on a phone): the current choice in view, a fade on
 * each side where more choices are hidden. */
function segScroll(seg) {
  if (!seg) return;
  seg.querySelector("[aria-current]")?.scrollIntoView({ block: "nearest", inline: "nearest" });
  const mark = () => { // 8px: the switch's own padding is not a hidden choice
    seg.classList.toggle("seg-before", seg.scrollLeft > 8);
    seg.classList.toggle("seg-more", seg.scrollLeft + seg.clientWidth < seg.scrollWidth - 8);
  };
  mark();
  seg.addEventListener("scroll", mark, { passive: true });
}

async function renderHome(token, params) {
  const kind = kinds.fromType(params.get("type"));
  keepKind(kind);
  const words = kinds.get(kind).home; // the strings of this kind's search page
  const initial = params.get("q") || "";
  setView(`
    <div class="page">
      <section class="search-hero" aria-labelledby="home-title">
        <h1 class="page-title" id="home-title">${esc(t(words.title))}</h1>
        <nav class="seg" aria-label="${esc(t("home.kind"))}">
          ${kinds.TABS.map((k) => `<a href="${homeHash(k.name, "")}"${k.name === kind ? ' aria-current="page"' : ""}>${esc(t(k.label))}</a>`).join("\n          ")}
        </nav>
        <form class="search-box" role="search">
          ${ICON.search}
          <label class="visually-hidden" for="q">${esc(t(words.label))}</label>
          <input class="input" id="q" type="search" placeholder="${esc(t(phone() && words.placeholderShort ? words.placeholderShort : words.placeholder))}" autocomplete="off" autocorrect="off" spellcheck="false" enterkeyhint="search" value="${esc(initial)}">
          <span class="spinner" id="q-spin" hidden aria-hidden="true"></span>
          <button class="btn btn-icon btn-quiet clear" type="button" id="q-clear" aria-label="${esc(t("home.clear"))}" ${initial ? "" : "hidden"}>${ICON.x}</button>
        </form>
        <p class="hint">${esc(t(words.hint))}</p>
      </section>
      <div id="results" aria-live="polite"></div>
      <div id="home-extra"></div>
    </div>`, { nav: "home", focus: false });

  segScroll(main.querySelector(".search-hero .seg"));
  const input = main.querySelector("#q");
  const spin = main.querySelector("#q-spin");
  const clear = main.querySelector("#q-clear");
  const results = main.querySelector("#results");
  const extra = main.querySelector("#home-extra");
  const keepQuery = (q) => history.replaceState(history.state, "", homeHash(kind, q.trim()));
  let picks = [];

  clear.addEventListener("click", () => {
    input.value = "";
    input.dispatchEvent(new Event("input"));
    input.focus();
  });
  if (kinds.get(kind).source === "openlibrary") return books.home(token, { input, spin, clear, results, extra, keepQuery }); // hook

  if (kinds.get(kind).source === "wikidata") { // hook: magazines fill their tab themselves
    return magazines.wireHome(token, { input, spin, clear, results, extra, keepQuery, initial });
  }
  if (kinds.byQuery(kind)) {
    /* Comics have no catalogue to type-ahead against: suggest from the curated picks, the indexers run on Enter. */
    const suggest = () => {
      const q = input.value.trim();
      clear.hidden = !q;
      keepQuery(q);
      if (q.length < 2) { results.innerHTML = ""; return; }
      const f = fold(q);
      const hits = picks.filter((p) => fold(p.title).includes(f) || fold(p.authors).includes(f)).slice(0, 4);
      results.innerHTML = `<div class="suggest">
        <a href="${esc(queryHash(kind, q))}"><span class="go">${ICON.search}</span><span><strong>${esc(t("home.suggestGo", { q }))}</strong></span></a>
        ${hits.map((p) => `<a href="${esc(queryHash(kind, p.query))}"><img src="${esc(p.cover)}" alt="" loading="lazy"><span><strong>${esc(p.title)}</strong><small>${esc(p.authors)}</small></span></a>`).join("")}
      </div>`;
    };
    input.addEventListener("input", suggest);
    main.querySelector("form").addEventListener("submit", (event) => {
      event.preventDefault();
      const q = input.value.trim();
      if (q.length >= 2) location.hash = queryHash(kind, q);
    });
    picks = await loadHomeExtra(token, extra, kind);
    if (token === renderToken && input.value.trim()) suggest();
    return;
  }

  let timer = null;
  let searchToken = 0;
  let shownIds = "";
  const draw = (data, q) => {
    data.results.forEach((c) => seen.set(String(c.id), c));
    extra.hidden = true;
    const ids = data.results.map((c) => c.id).join();
    if (ids && ids === shownIds) { // one more letter, same series: nothing moves
      results.querySelectorAll("a.cover-link").forEach((a, i) => { a.href = `#/serie/${data.results[i].id}?q=${encodeURIComponent(q)}`; });
      return;
    }
    shownIds = ids;
    results.innerHTML = partialBanner(data) + (data.results.length
      ? `<section class="section" aria-label="${esc(t("home.results"))}"><div class="covers stagger">${data.results.map((c, i) => resultCard(c, q).replace('class="cover-link"', `class="cover-link" data-i="${Math.min(i, 20)}"`)).join("")}</div></section>`
      : `<div class="section">${stateHtml({ icon: ICON.search, title: t("home.noResult", { q }), body: t("home.noResultHint") })}</div>`);
    applyStagger(results);
  };

  async function runSearch(q) {
    keepQuery(q);
    clear.hidden = !q;
    const mine = ++searchToken;
    if (q.trim().length < 2) {
      results.innerHTML = shownIds = "";
      extra.hidden = false;
      spin.hidden = true;
      return;
    }
    const known = answers.get(fold(q.trim()));
    if (known) {
      spin.hidden = true;
      return draw(known, q.trim());
    }
    spin.hidden = false;
    clear.hidden = true;
    try {
      const data = await api(`/api/search?q=${encodeURIComponent(q.trim())}`);
      if (mine !== searchToken || token !== renderToken) return;
      if (answers.size > 200) answers.clear();
      answers.set(fold(q.trim()), data);
      draw(data, q.trim());
    } catch (err) {
      if (err instanceof AuthError || mine !== searchToken) return;
      shownIds = "";
      results.innerHTML = '<div class="section"></div>';
      showError(results.firstElementChild, err, () => runSearch(input.value));
    } finally {
      if (mine === searchToken) {
        spin.hidden = true;
        clear.hidden = !input.value;
      }
    }
  }

  input.addEventListener("input", () => {
    clearTimeout(timer);
    clear.hidden = !input.value;
    timer = setTimeout(() => runSearch(input.value), answers.has(fold(input.value.trim())) ? 0 : 260);
  });
  main.querySelector("form").addEventListener("submit", (event) => {
    event.preventDefault();
    clearTimeout(timer);
    input.blur();
    runSearch(input.value);
  });

  if (initial.trim().length >= 2) runSearch(initial);
  loadHomeExtra(token, extra, kind);
}

const answers = new Map(); // searches of this session: going back or deleting a letter shows them at once
const isActive = (g) => g.status !== "done";

function pickCard(p, kind) {
  return `
    <a class="cover-link" href="${esc(queryHash(kind, p.query))}">
      <div class="cover"><img src="${esc(p.cover)}" alt="" loading="lazy" decoding="async"></div>
      <div class="cover-title">${esc(p.title)}</div>
      <div class="cover-meta">${esc(p.authors)}</div>
    </a>`;
}

function newsRow(n, kind) {
  const when = n.date ? relTime(Date.parse(n.date) / 1000) : "";
  return `
    <a class="row row-go" href="${esc(queryHash(kind, n.title))}">
      <span class="row-lead" aria-hidden="true">${ICON.book}</span>
      <div class="row-main">
        <div class="row-title">${esc(n.title)}</div>
        <div class="row-meta">${esc([when, tn(n.seeders, "n.source"), fmtSize(n.size)].filter(Boolean).join(" · "))}</div>
      </div>
      <div class="row-side">${ICON.arrow}</div>
    </a>`;
}

/** Downloads on the way and discovery rails. Returns the comics picks (for the type-ahead). */
async function loadHomeExtra(token, container, kind = kinds.DEFAULT) {
  container.innerHTML = `<div class="section">${loadingLine()}</div>`;
  const byQuery = kinds.byQuery(kind); // curated picks and latest uploads, else the AniList rails
  const [downloads, found] = await Promise.allSettled([api("/api/downloads"), api(`/api/discover?kind=${kind}`)]);
  if (token !== renderToken) return [];
  let html = "";
  const active = downloads.status === "fulfilled" ? downloads.value.groups.filter(isActive) : [];
  if (active.length) {
    html += `<section class="section" aria-labelledby="h-active">
      <div class="section-head"><h2 id="h-active">${esc(t("home.active"))}</h2><a href="${me.role === "admin" ? "#/activite" : "#/telechargements"}">${esc(t("common.seeAll"))}${ICON.arrow.replace("<svg", '<svg width="18" height="18"')}</a></div>
      <ul class="dls" id="home-dl"></ul></section>`;
  }
  if (found.status === "rejected") {
    if (found.reason instanceof AuthError) return [];
    html += `<section class="section" id="home-disc-error"></section>`;
  } else if (byQuery) {
    const { picks, news } = found.value;
    html += partialBanner(found.value);
    html += `<section class="section" aria-labelledby="h-picks">
      <div class="section-head"><h2 id="h-picks">${esc(t("disc.picks"))}</h2></div>
      <div class="rail">${picks.map((p) => pickCard(p, kind)).join("")}</div></section>`;
    if (news.length) {
      html += `<section class="section" aria-labelledby="h-news">
        <div class="section-head"><h2 id="h-news">${esc(t("disc.news"))}</h2></div>
        <div class="list">${news.slice(0, 6).map((n) => newsRow(n, kind)).join("")}</div></section>`;
    }
  } else if (kinds.isAniList(kind)) { // books and magazines bring their own rows (2.6.0)
    html += partialBanner(found.value);
    for (const [key, cards] of [["disc.trending", found.value.trending], ["disc.popular", found.value.popular]]) {
      if (!cards.length) continue;
      html += `<section class="section" aria-label="${esc(t(key))}">
        <div class="section-head"><h2>${esc(t(key))}</h2></div>
        <div class="rail">${cards.map((c) => resultCard(c, c.title)).join("")}</div></section>`;
    }
  }
  if (!html) html = `<section class="section">${stateHtml({ title: t("home.empty"), body: t("home.emptyHint"), actions: `<a class="btn btn-secondary" href="#/importer">${esc(t("imp.nav"))}</a>` })}</section>`;
  container.innerHTML = html;
  const errBox = container.querySelector("#home-disc-error");
  if (errBox) {
    showError(errBox, found.reason.code ? found.reason : Object.assign(found.reason, { code: "discover" }),
      () => loadHomeExtra(token, container, kind), { compact: true });
  }
  const list = container.querySelector("#home-dl");
  if (list) {
    syncCards(list, active.slice(0, 6).map(dlCard));
    poll(token, nextDelay(active), async () => {
      const data = await api("/api/downloads");
      const now = data.groups.filter(isActive);
      syncCards(list, now.slice(0, 6).map(dlCard));
      setBadge(now.length);
      return now.length ? nextDelay(now) : null;
    });
  }
  applyStagger(container);
  return found.status === "fulfilled" && byQuery ? found.value.picks : [];
}

/* ---------- Series ---------- */

function releaseRow(r, { checked = false, disabled = false } = {}) {
  const kind = r.volumes.length > 1 ? t("release.pack") : t("release.single");
  const origin = r.official ? `<span class="tag good">${esc(t("release.official"))}</span>` : r.unofficial ? `<span class="tag">${esc(t("release.unofficial"))}</span>` : "";
  const fmt = r.format ? `<span class="tag">${esc(r.format.toUpperCase())}</span>` : "";
  const pct = r.progress != null ? ` ${percent(Math.floor(r.progress * 100))}` : "";
  const state = r.state === "downloading" ? `<span class="tag state">${ICON.down}${esc(t("release.downloading"))}${pct}</span>`
    : r.state === "awaiting" ? `<span class="tag state">${STATUS.awaiting.icon}${esc(t("dl.status.awaiting"))}</span>`
      : r.state === "done" ? `<span class="tag state">${ICON.check}${esc(t("release.done"))}</span>` : "";
  const vols = r.volumes.length ? humanVolumes(r.volumes, false) : "?";
  return `
    <label class="release"${disabled ? ' aria-disabled="true"' : ""}>
      <input type="checkbox" name="rel" value="${esc(r.key)}" data-size="${Number(r.size) || 0}" data-vols="${r.volumes.map(Number).join(",")}"${checked ? " checked" : ""}${disabled ? " disabled" : ""}>
      <span class="check" aria-hidden="true">${ICON.check}</span>
      <span class="rel-vols">${esc(vols)}<small>${esc(kind)}</small></span>
      <span class="rel-main">
        <span class="rel-desc">${origin}${fmt}${state}<span>${esc(tn(r.seeders, "n.source"))}</span></span>
        <span class="rel-raw" title="${esc(r.title)}">${esc(r.title)}</span>
      </span>
      <span class="rel-size">${esc(fmtSize(r.size))}</span>
    </label>`;
}

let awaited = new Set(); // the volumes of the series page downloaded, but whose files are not there yet

/** Progress per volume from the releases being downloaded (0 to 1). */
function volumeProgress(data) {
  const out = new Map(), releases = [...data.plan.picks, ...data.others];
  const of = (state) => releases.filter((r) => r.state === state).flatMap((r) => r.volumes);
  awaited = new Set(of("awaiting"));
  of("downloading").forEach((v) => awaited.delete(v));
  for (const r of releases) {
    if (r.state !== "downloading" && r.state !== "awaiting") continue;
    for (const v of r.volumes) out.set(v, r.progress ?? 0);
  }
  return out;
}

function spineLabel(n, state, p) {
  if (state === "downloading" && awaited.has(n)) return t("series.spine", { n, state: t("dl.status.awaiting") });
  return state === "downloading" && p != null ? t("series.spineLive", { n, pct: percent(Math.floor(p * 100)) }) : t("series.spine", { n, state: t(`shelf.${state}`) });
}

function verdict(data) {
  const c = data.counts;
  const picks = data.plan.picks;
  const complete = c.horizon && c.have >= c.horizon; // files, and the volumes kept on paper
  if (data.search?.running && !picks.length && !complete) return [t("verdict.searching"), t("verdict.searchingSub")];
  if (data.search?.error && !data.found) return [t("err.search_down"), data.search.why || t("err.search_down.body")];
  if (!data.found && !(complete && c.paper)) return [t("verdict.nothing"), t("verdict.nothingSub")];
  if (data.reader_unknown) return [t("verdict.unknown"), t("verdict.unknownSub")];
  if (picks.length) {
    const vols = picks.flatMap((p) => p.volumes).filter((n) => n >= 1);
    return [t("verdict.toGet", { vols: humanVolumes(vols) }),
      t("verdict.toGetSub", { torrents: tn(picks.length, "n.torrent"), size: fmtSize(data.plan.size), folder: data.folder })];
  }
  if (complete) return [t("verdict.complete"), t(c.owned >= c.horizon ? "verdict.completeSub" : "pap.completeSub")];
  if (c.downloading) return [t("verdict.coming"), t("verdict.comingSub")];
  return [t("verdict.dead"), t("verdict.deadSub")];
}

/** CSP forbids inline style attributes: custom properties are set from data-* through the CSSOM. */
function applyStagger(root) {
  root.querySelectorAll("[data-i]").forEach((el) => el.style.setProperty("--i", el.dataset.i));
  root.querySelectorAll("[data-p]").forEach((el) => el.style.setProperty("--p", el.dataset.p));
}

/** sp, a series page: { kind, ref }, ref null for a kind named by its search words (they are in ?q=). */
function seriesUrl(sp, qs) {
  return `${kinds.seriesApi(sp.kind, sp.ref)}?${qs}`;
}

const SERIES_TIMEOUT = 90000;
const seen = new Map(); // cards of the last searches: a series page shows its cover and title before the server answers

async function renderSeries(token, sp, params) {
  const query = params.get("q") || "";
  const variant = params.get("edition") || "";
  const rlang = params.get("rlang") || storageGet(localStorage, "lire:rlang");
  const card = sp.ref == null ? { title: query } : seen.get(String(sp.ref));
  setView(`
    <div class="page series-page">
      ${backLink()}
      <form id="grab-form">
        <header class="serie-head" id="sr-head"><div>
          ${card?.title ? `<h1 class="series-title">${esc(card.title)}</h1>` : '<div class="skel skel-title"></div>'}
          ${card?.authors?.length ? `<p class="facts"><span>${esc(card.authors.join(", "))}</span>${card.year ? `<span>${esc(card.year)}</span>` : ""}</p>` : '<div class="skel skel-sub"></div>'}
        </div></header>
        <div class="serie-ray" id="sr-ray" role="group" aria-label="${esc(t("sh.shelfOf", { name: card?.title || "" }))}"></div>
        <div id="sr-body"><p class="loading-line">${spinner}${esc(t("series.opening"))}</p></div>
      </form>
    </div>`, { nav: "series" });
  // The shelf is up at once, its volumes still blank: they take their place when the server answers.
  const rack = new shelf.SeriesShelf(token, main.querySelector("#sr-ray"), { cover: card?.cover, title: card?.title, count: card?.volumes, label: spineLabel, awaits: (n) => awaited.has(n) });

  const controller = new AbortController();
  inflight = controller;
  const timeout = setTimeout(() => controller.abort("timeout"), SERIES_TIMEOUT);
  let data;
  try {
    const qs = new URLSearchParams({ q: query, progressive: "true" });
    if (variant) qs.set("variant", variant);
    if (params.get("refresh") === "1") qs.set("refresh", "true");
    if (rlang) qs.set("rlang", rlang);
    data = await api(seriesUrl(sp, qs), { signal: controller.signal });
  } catch (err) {
    if (controller.signal.aborted) {
      if (controller.signal.reason === "timeout") throw new ApiError("", 0, "timeout");
      return;
    }
    throw err;
  } finally {
    clearTimeout(timeout);
    if (inflight === controller) inflight = null;
  }
  if (token !== renderToken) return;
  drawSeries(token, sp, query, data, rack);
}

function seriesHash(sp) {
  return kinds.seriesRoute(sp.kind, sp.ref);
}

function synopsisHtml(text, textLang, translating) {
  if (!text) return "";
  return `<p class="synopsis" data-clamped="true" lang="${esc(textLang)}">${esc(text)}</p>
    <p class="translating hint" ${translating ? "" : "hidden"}>${spinner}${esc(t("series.translating"))}</p>
    <button class="link-more" type="button" data-more hidden>${esc(t("series.more"))}</button>`;
}

function wireSynopsis(root) {
  const synopsis = root.querySelector(".synopsis");
  const more = root.querySelector("[data-more]");
  if (!synopsis || !more) return;
  more.hidden = synopsis.scrollHeight <= synopsis.clientHeight + 4 && synopsis.dataset.clamped === "true";
  more.onclick = () => {
    const clamped = synopsis.dataset.clamped === "true";
    synopsis.dataset.clamped = clamped ? "false" : "true";
    more.textContent = t(clamped ? "series.less" : "series.more");
  };
}

/** The local LLM translates in the background: swap the text in when it lands (about a minute at most). */
function followTranslation(token, root, fetcher) {
  let tries = 0;
  const timer = setInterval(async () => {
    if (token !== renderToken || ++tries > 12) return clearInterval(timer);
    if (document.hidden) return;
    try {
      const fresh = await fetcher();
      if (fresh.translating || token !== renderToken) return;
      clearInterval(timer);
      const synopsis = root.querySelector(".synopsis");
      if (synopsis) {
        synopsis.textContent = fresh.synopsis;
        synopsis.lang = fresh.synopsis_lang;
      }
      root.querySelector(".translating")?.setAttribute("hidden", "");
      wireSynopsis(root);
    } catch { clearInterval(timer); }
  }, 6000);
}

const squash = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, "");

/** Real progress on the shelf while tomes are on the way; the page updates from the server once they land. */
function watchSeriesDownloads(token, page) {
  const { data } = page;
  const coming = (d) => [...d.plan.picks, ...d.others].filter((r) => r.state === "downloading" || r.state === "awaiting");
  let releases = coming(data), told = false;
  if (!data.counts.downloading && !releases.length) return;
  const box = main.querySelector("#live-progress");
  const tick = async () => {
    const dl = await api("/api/downloads");
    if (token !== renderToken) return null;
    setBadge(dl.groups.filter(isActive).length);
    const g = dl.groups.find((x) => x.folder === data.folder && x.lang === data.lang && x.kind === data.kind);
    if (g?.status === "awaiting" || (g?.status === "importing" && releases.some((r) => r.state === "awaiting"))) {
      if (!told && releases.some((r) => r.state === "downloading")) { // it finished with the page open: the shelf says so too
        told = true;
        const fresh = await page.fetch();
        if (token !== renderToken) return null;
        page.apply(fresh);
        releases = coming(fresh);
      }
      box.hidden = false; // finished on the client, not in the library: nothing new to fetch yet
      box.innerHTML = `<p>${statusHtml(groupState(g))}</p>`;
      return g.status === "awaiting" ? 30000 : 5000;
    }
    if (!g || g.progress >= 1) {
      box.hidden = false;
      box.innerHTML = `<p class="status" data-tone="live">${spinner}${esc(t("series.liveDone"))}</p>`;
      const fresh = await page.fetch();
      if (token !== renderToken) return null;
      box.hidden = true;
      page.apply(fresh);
      releases = coming(fresh);
      return g?.status === "importing" && releases.some((r) => r.state === "awaiting") ? 5000 : null; // files still to come
    }
    const byName = new Map(g.items.map((i) => [squash(i.name), i.progress]));
    const perVol = new Map();
    for (const r of releases) {
      const p = byName.get(squash(r.title));
      for (const v of r.volumes) perVol.set(v, p ?? g.progress);
    }
    page.rack.progress((n) => perVol.get(n) ?? g.progress);
    const pct = Math.floor(g.progress * 100);
    const state = groupState(g);
    const detail = state === "downloading" ? [fmtSpeed(g.speed), fmtEta(g.eta)].filter(Boolean).join(" · ") : "";
    box.hidden = false;
    box.innerHTML = `<div class="row-meta">${state === "downloading" ? "" : statusHtml(state)}<strong class="tnum">${esc(t("series.live", { pct: percent(pct) }))}</strong>${detail ? `<span>${esc(detail)}</span>` : ""}</div>
      <div class="bar" role="progressbar" aria-label="${esc(data.folder)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}" data-tone="${STATUS[state].tone}"><span data-p="${g.progress}"></span></div>`;
    applyStagger(box);
    return state === "downloading" || state === "moving" ? 2000 : 15000;
  };
  tick().then((next) => { if (next && token === renderToken) poll(token, next, tick); }).catch(() => poll(token, 15000, tick));
}

/** What a grab answered, in one message. */
function grabToast(res) {
  features.grabbed(res); // hook: request held for approval
  const bits = [];
  if (res.added.length) bits.push(tn(res.added.length, "n.started"));
  if (res.skipped.length) bits.push(tn(res.skipped.length, "n.present"));
  if (res.moved) bits.push(t("grab.moved", { torrents: tn(res.moved, "n.torrentFiled"), folder: res.folder }));
  if (bits.length) toast(`${bits.join(", ")}.`);
  for (const e of res.errors) toast(t("grab.error", { title: e.title || t("grab.unknown"), error: e.error }), true);
  refreshBadge();
}

/** The parts of a series page that change while the indexers answer: name -> html. The rest is drawn once. */
function seriesParts(data, chosen) {
  const row = (r, picked) => releaseRow(r, { checked: r.state === "available" && (chosen.get(r.key) ?? picked), disabled: !picked && r.state !== "available" });
  const editions = data.variants.length > 1
    ? `<div class="block"><h2 class="block-title">${esc(t("series.edition"))}</h2><div class="seg" role="group" aria-label="${esc(t("series.edition"))}">${data.variants.map((v) =>
      `<button type="button" data-edition="${esc(v.name)}" aria-pressed="${v.active}">${esc(variantName(v.name))}<small>${v.volumes}</small></button>`).join("")}</div></div>`
    : "";
  const languages = data.languages.length > 1 || data.languages.some((l) => l.code !== lang) // the only one is this person's own: nothing to say
    ? `<div class="block"><h2 class="block-title">${esc(t("series.languages"))}</h2><div class="seg" role="group" aria-label="${esc(t("series.languages"))}">${data.languages.map((l) =>
      `<button type="button" data-rlang="${esc(l.code)}" aria-pressed="${l.code === data.lang}" aria-label="${esc(t(`lang.${l.code}`))}, ${esc(tn(l.volumes, "n.volume"))}">${esc(l.code === "ja" ? "JP" : l.code.toUpperCase())}<small>${l.volumes}</small></button>`).join("")}</div></div>`
    : "";
  const [headline, sub] = verdict(data);
  const dead = data.shelf.filter((s) => s.state === "dead").map((s) => s.n);
  const deadNote = dead.length && !data.search?.running ? t("series.deadNote", { vols: humanVolumes(dead) }) : "";
  const others = data.others.filter((r) => r.volumes.length);
  const rejected = data.rejected.map(([reason, n]) => `${t(`reject.${reason}`)} (${n})`).join(", ");
  const down = data.search?.error;
  return {
    banner: down && data.found ? warnBanner(`${data.search.why || t("err.search_down")} ${t("series.stale")}`) + partialBanner({ reader_unknown: data.reader_unknown }) : partialBanner(data),
    choices: languages || editions ? `<div class="choices">${languages}${editions}</div>` : "",
    verdict: `<div class="verdict-box"><p class="verdict">${esc(headline)}</p><p class="verdict-sub">${esc(sub + deadNote)}</p>${down && !data.found ? `<p><button class="btn btn-secondary" type="button" data-refresh>${ICON.refresh} ${esc(t("err.retry"))}</button></p>` : ""}</div>`,
    plan: data.plan.picks.length ? `
      <details class="more">
        <summary><span>${esc(t("series.picks"))} <span class="hint">(${data.plan.picks.length}, ${esc(t("series.picksHint"))})</span></span>${ICON.chevron}</summary>
        <div class="releases">${data.plan.picks.map((r) => row(r, true)).join("")}</div>
      </details>` : "",
    others: others.length ? `
      <details class="more">
        <summary><span>${esc(t("series.others"))} <span class="hint">(${esc(data.others_total > others.length ? t("feat.filter.count", { shown: num(others.length), total: num(data.others_total) }) : others.length)})</span></span>${ICON.chevron}</summary>
        <p class="note">${esc(t("series.othersHint"))}${rejected ? ` ${esc(t("series.rejected", { list: rejected }))}` : ""}</p>
        <div class="releases">${others.map((r) => row(r, false)).join("")}</div>
      </details>` : "",
  };
}

/** Follow a running search: the server answers as soon as an indexer brought something. */
async function followSearch(token, page) {
  let failures = 0;
  let wanted = false;
  while (page.data.search?.running || page.data.search?.wanted) {
    wanted ||= page.data.search.wanted;
    const controller = new AbortController();
    inflight = controller; // leaving the page ends the wait
    try {
      const qs = page.qs({ since: page.data.search.rev });
      page.apply(await api(`/api/live/${page.data.kind}/${encodeURIComponent(page.data.slug ?? page.data.card.id)}?${qs}`, { signal: controller.signal }), token);
      failures = 0;
    } catch (err) {
      if (token !== renderToken || err instanceof AuthError || controller.signal.aborted) return;
      if (err.status === 409) { // the server restarted meanwhile: open the page again
        if (page.data.search?.sending) toast(t("series.sendingLost"), true);
        return route();
      }
      if (++failures > 5) return showError(main.querySelector("#search-state"), err, () => followSearch(token, page), { compact: true });
      await new Promise((done) => setTimeout(done, 1000 * failures));
    } finally {
      if (inflight === controller) inflight = null;
    }
    if (token !== renderToken) return;
    wanted ||= page.data.search?.wanted;
  }
  if (wanted && page.data.search?.result) {
    grabToast(page.data.search.result);
    try { page.apply(await page.fetch(), token); } catch { /* the next visit shows it */ }
  }
  if (token === renderToken) watchSeriesDownloads(token, page);
}

function drawSeries(token, sp, query, first, rack) {
  const card = first.card;
  const title = first.fr[0] || card.title;
  const subtitle = [card.romaji, card.english].filter((x) => x && x !== title)[0] || "";
  const facts = [card.authors.join(", "), card.year, statusLabel(card.status),
    card.volumes ? t("series.publishedJp", { n: tn(card.volumes, "n.volumePublished") }) : null].filter(Boolean);
  const chosen = new Map(); // what the reader ticked or unticked, kept while results keep coming
  const shown = seriesParts(first, chosen);
  const part = (name) => `<div class="part" data-part="${name}">${shown[name]}</div>`;
  const kavita = first.kavita[0];
  let shelved = -1; // volumes owned when their covers were last asked to the reader

  /** The shelf after new results: only the books that changed move, so the reader keeps their place. */
  function drawShelf(data) {
    rack.update(data.shelf, volumeProgress(data), data.search?.running);
    main.querySelector("#h-shelf small").textContent = data.counts.horizon ? tn(data.counts.horizon, "n.volume") : "";
    if (!data.kavita[0] || data.counts.owned === shelved) return;
    shelved = data.counts.owned;
    rack.fromLibrary(data.kavita[0].id);
  }

  const page = {
    data: first,
    rack,
    qs(extra = {}) {
      const qs = new URLSearchParams({ q: query, rlang: page.data.lang, ...extra });
      if (page.data.variant !== "Standard") qs.set("variant", page.data.variant);
      return qs;
    },
    fetch: () => api(seriesUrl(sp, page.qs({ progressive: "true" }))),
    apply(data) {
      if (token !== renderToken) return;
      page.data = data;
      const parts = seriesParts(data, chosen);
      for (const [name, html] of Object.entries(parts)) {
        if (html === shown[name]) continue;
        shown[name] = html;
        const box = main.querySelector(`[data-part="${name}"]`);
        const at = box.contains(document.activeElement) ? document.activeElement : null;
        const open = box.querySelector("details")?.open;
        box.innerHTML = html;
        if (open) box.querySelector("details")?.setAttribute("open", "");
        if (at?.name === "rel") box.querySelector(`input[value="${CSS.escape(at.value)}"]`)?.focus({ preventScroll: true });
        else if (at?.dataset.edition != null || at?.dataset.rlang != null) box.querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
      }
      drawShelf(data);
      drawState();
      updateBar();
    },
  };

  main.querySelector("#sr-head").innerHTML = `<div>
      <h1 class="series-title">${esc(title)}</h1>
      ${subtitle ? `<p class="series-sub">${esc(subtitle)}</p>` : ""}
      <p class="facts">${facts.map((f) => `<span>${esc(f)}</span>`).join("")}</p>
    </div>`;
  main.querySelector("#sr-ray").setAttribute("aria-label", t("sh.shelfOf", { name: title }));
  main.querySelector("#sr-body").innerHTML = `
    ${part("banner")}
    <section aria-labelledby="h-shelf">
      <h2 class="visually-hidden" id="h-shelf">${esc(t("series.shelf"))} <small></small></h2>
      <div class="tome"><div class="tome-text" id="sr-tome"></div>
        <div class="tome-acts">
          <button class="btn btn-primary" type="submit" id="ab-go" hidden></button>
          <button class="btn btn-secondary btn-follow" type="button" data-follow aria-pressed="${Boolean(first.follow)}">${first.follow ? ICON.check : ICON.bell} <span>${esc(t(first.follow ? "follow.on" : "follow.off"))}</span></button>
          <button class="btn btn-icon round" type="button" id="sr-more" aria-haspopup="menu" aria-label="${esc(t("sh.more"))}">${shelf.ICON.more}</button>
        </div></div>
      <ul class="legend-books" id="sr-legend" aria-label="${esc(t("sh.legend"))}"></ul>
      <p class="hint follow-hint" ${first.follow ? "" : "hidden"}>${followHintHtml(first.follow)}</p>
      <div class="search-state" id="search-state" hidden></div>
      ${part("verdict")}
      <div class="live-progress" id="live-progress" aria-live="polite" hidden></div>
    </section>
    ${part("choices")}
    ${first.synopsis ? `<div class="serie-synopsis">${synopsisHtml(first.synopsis, first.synopsis_lang, first.translating)}</div>` : ""}
    ${part("plan")}
    ${part("others")}
    <div class="actionbar" id="actionbar" hidden>
      <div class="actionbar-text" aria-live="polite"><strong id="ab-title"></strong><span id="ab-sub"></span></div>
      <button class="btn btn-primary" type="submit" id="ab-again"></button>
    </div>`;
  rack.ready(card.cover, card.title, { tome: main.querySelector("#sr-tome"), legend: main.querySelector("#sr-legend") });

  const form = main.querySelector("#grab-form");
  const bar = main.querySelector("#actionbar");
  const abTitle = main.querySelector("#ab-title");
  const abSub = main.querySelector("#ab-sub");
  const go = main.querySelector("#ab-go"), again = main.querySelector("#ab-again");
  const stateBox = main.querySelector("#search-state");
  let sending = false;

  /** One quiet line under the shelf while indexers are still answering, or while a download is being sent. */
  function drawState() {
    const s = page.data.search;
    const sent = s?.wanted && s.sending; // a send outranks a search started again meanwhile
    stateBox.hidden = !s?.running && !sent;
    if (stateBox.hidden) { stateBox.innerHTML = ""; return; }
    const what = t(sent ? "series.sendingTitle" : "series.asking");
    const { done, total } = sent || s;
    if (!stateBox.firstElementChild) {
      stateBox.innerHTML = `<p class="status" role="status" data-tone="live">${spinner}<span></span></p><span class="tnum" aria-hidden="true"></span>
        <div class="bar" role="progressbar" aria-valuemin="0"><span></span></div>`;
    }
    const said = stateBox.querySelector(".status span:last-child");
    if (said.textContent !== what) said.textContent = what; // written again, a screen reader would say it again
    stateBox.querySelector(".tnum").textContent = total ? t("series.asked", { done, total }) : "";
    const meter = stateBox.querySelector(".bar");
    meter.setAttribute("aria-label", what);
    meter.setAttribute("aria-valuemax", String(total || 1));
    meter.setAttribute("aria-valuenow", String(done));
    meter.firstElementChild.style.setProperty("--p", String(total ? done / total : 0));
  }

  const label = (icon, text) => {
    const html = `${icon} ${esc(text)}`;
    if (go.dataset.html !== html) go.dataset.html = go.innerHTML = again.innerHTML = html;
  };
  /* The button stands next to the volume. Further down, among the sources, a bar repeats it with what is ticked. */
  let past = false;
  const seen = new IntersectionObserver(([e]) => {
    if (token !== renderToken) return seen.disconnect();
    past = !e.isIntersecting && e.boundingClientRect.bottom < innerHeight / 2;
    showBar();
  });
  const showBar = () => {
    bar.hidden = go.hidden || !past;
    document.body.classList.toggle("has-actionbar", !bar.hidden);
  };
  seen.observe(go.parentElement);

  /* The button only exists when there is something to decide: a complete series shows no dead button. */
  function updateBar() {
    const { data } = page;
    const running = Boolean(data.search?.running);
    const boxes = [...form.querySelectorAll('input[name="rel"]:checked:not(:disabled)')];
    const vols = boxes.flatMap((b) => b.dataset.vols.split(",").filter(Boolean).map(Number)).filter((n) => n >= 1);
    const size = boxes.reduce((sum, b) => sum + Number(b.dataset.size || 0), 0);
    const complete = data.counts.horizon && data.counts.have >= data.counts.horizon;
    go.hidden = !boxes.length && !data.plan.picks.length && !(running && !complete && !data.reader_unknown);
    showBar();
    if (sending) return;
    if (data.search?.wanted) {
      go.disabled = again.disabled = true;
      const sent = data.search.sending;
      label(spinner, t(sent ? "series.sending" : "series.wanted"));
      abTitle.textContent = t(sent ? "series.sendingTitle" : "series.wantedTitle");
      abSub.textContent = t("series.wantedSub");
      return;
    }
    const some = new Set(vols).size; // said in full: next to one volume, "Download" alone reads as "this one"
    label(ICON.down, go.dataset.featLabel || (running && !data.reader_unknown ? t("series.getAll")
      : some ? t("series.downloadSome", { what: tn(some, "n.volume") }) : t("series.download")));
    abTitle.textContent = boxes.length ? humanVolumes(vols) || tn(boxes.length, "n.release") : t(running ? "series.asking" : "series.noneSelected");
    abSub.textContent = boxes.length ? `${tn(boxes.length, "n.torrent")} · ${fmtSize(size)}` : t(running ? "series.getAllHint" : "series.tickOne");
    go.disabled = again.disabled = !boxes.length && !running;
  }

  drawShelf(first);
  applyStagger(main);
  drawState();
  updateBar();
  wireSynopsis(main);
  features.seriesDrawn(token, first); // hook: request status, "ask" button for members
  if (kinds.isAniList(sp.kind)) features.related(main.querySelector(".series-page"), card.id);
  if (first.translating) followTranslation(token, main, () => page.fetch());
  followSearch(token, page);

  /** Open the series again with other choices: a language, an edition, or fresh answers from the indexers. */
  function reopen({ rlang, edition, refresh }) {
    const { data } = page;
    const qs = new URLSearchParams({ q: query, rlang: rlang || data.lang });
    if (rlang) storageSet(localStorage, "lire:rlang", rlang);
    else if (edition) qs.set("edition", edition);
    else {
      if (refresh) qs.set("refresh", "1");
      if (data.variant !== "Standard") qs.set("edition", data.variant);
    }
    const hash = `${seriesHash(sp)}?${qs}`;
    if (location.hash === hash) route(); else location.hash = hash;
  }

  main.firstElementChild.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-edition], [data-rlang], [data-refresh]");
    if (btn) reopen({ rlang: btn.dataset.rlang, edition: btn.dataset.edition, refresh: btn.hasAttribute("data-refresh") });
  });
  const markPaper = () => paper.openPanel(page.data, async (marks) => {
    const { data } = page;
    const fresh = await api(`/api/paper/${data.kind}/${encodeURIComponent(data.slug ?? card.id)}`, { method: "PUT", body: {
      ...marks, lang: data.lang, variant: data.variant === "Standard" ? "" : data.variant, query } });
    toast(t("pap.saved"));
    page.apply(fresh);
  });
  main.querySelector("#sr-more").addEventListener("click", (event) => {
    const { data } = page, owned = data.kavita[0];
    popMenu(event.currentTarget, [
      owned ? { label: t("sh.onShelf"), icon: ICON.books, href: shelf.href(owned.id, data.kind) } : null,
      owned ? { label: t("detail.kavita"), icon: ICON.open, href: owned.url, external: !data.kavita_same_app } : null,
      data.follow ? { label: t("sh.follow"), icon: shelf.ICON.sliders, href: `#/series/${data.follow.id}` } : null,
      paper.menuItem(data, markPaper),
      { label: t("ops.r.open"), icon: ICON.search, href: ops.manualHref(data, query) },
      { label: t("series.refresh"), icon: ICON.refresh, run: () => reopen({ refresh: true }) },
    ].filter(Boolean));
  });
  const followBtn = main.querySelector("[data-follow]");
  followBtn.addEventListener("click", async () => {
    const { data } = page;
    followBtn.disabled = true;
    try {
      if (data.follow) {
        await api(`/api/servarr/series/${data.follow.id}`, { method: "POST", body: { monitored: false } });
        data.follow = null;
        toast(t("follow.removed"));
      } else {
        const res = await api("/api/servarr/follow", { method: "POST", body: {
          kind: data.kind, ref: String(data.card.id), query, lang: data.lang,
          variant: data.variant === "Standard" ? "" : data.variant } });
        data.follow = res.follow;
        toast(followHint(data.follow));
      }
      followBtn.setAttribute("aria-pressed", String(Boolean(data.follow)));
      followBtn.innerHTML = `${data.follow ? ICON.check : ICON.bell} <span>${esc(t(data.follow ? "follow.on" : "follow.off"))}</span>`;
      const hint = main.querySelector(".follow-hint");
      hint.hidden = !data.follow;
      hint.innerHTML = followHintHtml(data.follow);
    } catch (err) {
      if (!(err instanceof AuthError)) toast(errorInfo(err).title + (err.message ? ` : ${err.message}` : ""), true);
    } finally {
      followBtn.disabled = false;
    }
  });

  form.addEventListener("change", (event) => {
    if (event.target.name === "rel") chosen.set(event.target.value, event.target.checked);
    updateBar();
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (go.disabled) return;
    const { data } = page;
    const live = `/api/live/${data.kind}/${encodeURIComponent(data.slug ?? card.id)}`;
    const keys = [...form.querySelectorAll('input[name="rel"]:checked:not(:disabled)')].map((b) => b.value);
    if (!keys.length && !data.search?.running) return;
    sending = true;
    go.disabled = again.disabled = true;
    label(spinner, t("series.sending"));
    try {
      if (data.search?.running && !data.reader_unknown) { // the best sources may still be on their way: Lire picks them once all answered
        const said = (on) => [...chosen].filter(([, v]) => v === on).map(([k]) => k);
        try {
          await api(`${live}/want`, { method: "POST", body: { lang: data.lang, variant: data.variant, skip: said(false), extra: said(true) } });
          data.search.wanted = true;
          toast(t("series.wantedToast"));
          return;
        } catch (err) { // the search ended in between: a normal download
          if (err.status !== 409 || !keys.length) throw err;
        }
      }
      const res = await api(kinds.grabApi(sp.kind, data.slug ?? sp.ref), { method: "POST", body: { keys, lang: data.lang, background: true } });
      if (res.wanted) { // several files are sent on their own, followed as "get everything" is
        if (token !== renderToken) return;
        page.data.search = { ...page.data.search, wanted: true, sending: { done: 0, total: keys.length }, rev: -1 };
        toast(t("series.sendingToast"));
        followSearch(token, page);
        return;
      }
      grabToast(res);
      page.apply(await page.fetch());
      if (token === renderToken) watchSeriesDownloads(token, page);
    } catch (err) {
      if (err instanceof AuthError) return;
      const info = errorInfo(err);
      toast(`${info.title}. ${info.body}`, true);
    } finally {
      sending = false;
      if (token === renderToken) updateBar();
    }
  });
}

/* ---------- Downloads: status = icon + word, rows patched in place ---------- */

const STATUS = {
  downloading: { icon: ICON.down, tone: "live" },
  moving: { icon: ICON.folder, tone: "live" },
  importing: { icon: ICON.books, tone: "live" },
  checking: { icon: ICON.refresh, tone: "idle" },
  searching: { icon: ICON.search, tone: "idle" },
  waiting: { icon: ICON.clock, tone: "idle" },
  awaiting: { icon: ICON.folder, tone: "idle" },
  queued: { icon: ICON.queue, tone: "idle" },
  paused: { icon: ICON.pause, tone: "idle" },
  error: { icon: ICON.alert, tone: "bad" },
  missing: { icon: ICON.fileX, tone: "bad" },
  offline: { icon: ICON.alert, tone: "idle" },
  done: { icon: ICON.check, tone: "done" },
};

/** The group status hides torrent trouble ("waiting" for a broken torrent): surface the worst item state. */
function groupState(g) {
  if (["done", "importing", "moving", "downloading"].includes(g.status)) return g.status;
  const states = new Set(g.items.map((i) => i.state));
  if (states.has("error")) return "error";
  if (states.has("missing")) return "missing";
  if (states.has("offline")) return "offline";
  if (states.size && [...states].every((s) => s === "paused" || s === "done")) return "paused";
  if (states.has("checking")) return "checking";
  if (states.has("queued")) return "queued";
  return STATUS[g.status] ? g.status : "waiting";
}

function statusHtml(state) {
  const s = STATUS[state] || STATUS.waiting;
  return `<span class="status" data-tone="${s.tone}">${state === "importing" ? spinner : s.icon}${esc(t(`dl.status.${state}`))}</span>`;
}

/** Poll fast only while bytes are moving; idle lists refresh every 30 s. */
function nextDelay(groups) {
  return groups.some((g) => ["downloading", "moving", "checking", "importing"].includes(groupState(g))) ? 2500 : 30000;
}

const dlKey = (g) => `${g.kind}|${g.lang}|${g.folder}`;
const dlTag = (g) => (g.lang && g.lang !== "fr" ? ` <span class="tag">${esc(g.lang === "ja" ? "JP" : g.lang.toUpperCase())}</span>` : "");
const dlItems = (g) => g.items.map((i) => `<div class="row-item"><span>${esc(i.name)}</span>${i.state === "done" ? statusHtml("done")
  : `<span class="tnum">${esc(percent(Math.floor(i.progress * 100)))} ${statusHtml(i.state)}</span>`}</div>`).join("");

/** A download on its way, as a card (dl-card.js). */
function dlCard(g) {
  const state = groupState(g), eta = state === "downloading" ? [fmtEta(g.eta), fmtSpeed(g.speed)].filter(Boolean).join(" · ") : fmtSize(g.size);
  return { key: dlKey(g), title: g.folder, cover: g.cover, p: g.progress || 0, pct: percent(Math.floor(g.progress * 100)), tone: STATUS[state].tone, tag: dlTag(g),
    sub: state === "downloading" && eta ? `<span class="visually-hidden">${esc(t("dl.status.downloading"))}</span><span>${esc(eta)}</span>` : `${statusHtml(state)}<span>${esc(eta)}</span>`,
    extra: g.items.length > 1 ? `<details><summary><span>${esc(tn(g.items.length, "n.torrent"))}</span>${ICON.chevron}</summary><div class="row-items">${dlItems(g)}</div></details>` : "" };
}

function dlRowEl() {
  const el = document.createElement("div");
  el.className = "row";
  el.innerHTML = `<span class="row-lead" aria-hidden="true"></span>
    <div class="row-main"><div class="row-title"></div><div class="row-meta"></div></div>
    <div class="row-side"></div>
    <div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100"><span></span></div>
    <details hidden><summary><span></span>${ICON.chevron}</summary><div class="row-items"></div></details>`;
  el.slots = {};
  return el;
}

/** Write a slot only when its content changed: focus, open details and screen reader position survive polling. */
function patch(el, name, html, target) {
  if (el.slots[name] === html) return;
  el.slots[name] = html;
  target.innerHTML = html;
}

function updateDlRow(el, g) {
  const state = groupState(g);
  const { icon, tone } = STATUS[state];
  const finished = g.progress >= 1;
  const pct = Math.floor(g.progress * 100);
  const moving = state === "downloading";
  const detail = moving ? [fmtSpeed(g.speed), fmtEta(g.eta)].filter(Boolean).join(" · ") : "";
  el.dataset.key = dlKey(g);
  el.dataset.tone = tone;
  patch(el, "lead", icon, el.querySelector(".row-lead"));
  patch(el, "title", esc(g.folder) + dlTag(g), el.querySelector(".row-title"));
  patch(el, "meta", statusHtml(state) + (!finished && !moving ? `<span>${esc(fmtSize(g.size))}</span>` : ""), el.querySelector(".row-meta"));
  patch(el, "side", finished ? `<strong>${esc(fmtSize(g.size))}</strong>` : `<strong>${esc(percent(pct))}</strong>${esc(detail)}`, el.querySelector(".row-side"));
  const bar = el.querySelector(".bar");
  bar.setAttribute("aria-label", g.folder);
  bar.setAttribute("aria-valuenow", String(pct));
  bar.dataset.tone = tone === "live" ? "live" : tone;
  bar.firstElementChild.style.setProperty("--p", g.progress || 0);
  const details = el.querySelector("details");
  details.hidden = g.items.length < 2;
  if (g.items.length > 1) {
    patch(el, "count", esc(tn(g.items.length, "n.torrent")), details.querySelector("summary span"));
    patch(el, "items", dlItems(g), details.querySelector(".row-items"));
  }
}

function syncDlList(list, groups) {
  const old = new Map([...list.children].map((el) => [el.dataset.key, el]));
  groups.forEach((g, i) => {
    const key = dlKey(g);
    const el = old.get(key) || dlRowEl();
    old.delete(key);
    updateDlRow(el, g);
    if (list.children[i] !== el) list.insertBefore(el, list.children[i] || null);
  });
  old.forEach((el) => el.remove());
}

function followHint(f) {
  if (!f) return "";
  return f.baseline ? t("follow.hint", { n: f.baseline }) : t("follow.hintAll");
}

const followHintHtml = (f) => (f ? `${esc(followHint(f))} <a href="#/series/${f.id}">${esc(t("follow.open"))}</a>` : "");

const relTime = (ts) => {
  const fmt = new Intl.RelativeTimeFormat(lang, { numeric: "auto" });
  const min = Math.round((ts * 1000 - Date.now()) / 60000);
  if (Math.abs(min) < 60) return fmt.format(min, "minute");
  const h = Math.round(min / 60);
  return Math.abs(h) < 48 ? fmt.format(h, "hour") : fmt.format(Math.round(h / 24), "day");
};

async function renderDownloads(token) {
  setView(`<div class="page">
      <div class="page-head"><div><h1 class="page-title">${esc(activityTitle())}</h1><p class="dl-summary" id="dl-summary" aria-live="polite"></p></div>${activityTabs("now")}</div>
      <div id="dl-asks"></div>      <div id="dl-error"></div>
      <div id="dl">${loadingLine()}</div>
    </div>`, { nav: "downloads" });
  features.downloadsShown(token); // hook: my requests
  const box = main.querySelector("#dl");
  const errBox = main.querySelector("#dl-error");
  const summary = main.querySelector("#dl-summary");
  let built = false;
  async function load() {
    let data;
    try {
      data = await api("/api/downloads");
    } catch (err) {
      if (err instanceof AuthError || token !== renderToken) return null;
      if (!built) {
        summary.textContent = "";
        showError(box, err, () => { box.innerHTML = loadingLine(); load().then((d) => d && poll(token, d, load)); });
        return null;
      }
      showError(errBox, err, load, { compact: true });
      return 30000;
    }
    if (token !== renderToken) return null;
    errBox.innerHTML = data.offline?.length ? `<div class="banner banner-warn" role="status">${ICON.alert}<p>${esc(t("dl.offline", { names: data.offline.join(", ") }))}</p></div>` : "";
    const active = data.groups.filter(isActive);
    const done = data.groups.filter((g) => !isActive(g)).slice(0, 40);
    const speed = active.reduce((s, g) => s + (g.speed || 0), 0);
    summary.innerHTML = active.length
      ? `<span><b>${esc(t("dl.summaryActive", { n: active.length }))}</b></span>${speed ? `<span>${ICON.down.replace("<svg", '<svg width="16" height="16"')} ${esc(fmtSpeed(speed))}</span>` : ""}`
      : esc(data.groups.length ? t("dl.summaryIdle") : "");
    if (!data.groups.length) {
      built = false;
      box.innerHTML = stateHtml({ icon: ICON.down, title: t("dl.nothing"), body: t("dl.nothingHint"), actions: `<a class="btn btn-secondary" href="${homeHash(lastKind, "")}">${ICON.search} ${esc(t("dl.search"))}</a>` });
    } else {
      if (!built) {
        box.innerHTML = `<section id="dl-active"><div class="section-head"><h2>${esc(t("dl.active"))}</h2><span class="count"></span></div><ul class="dls"></ul></section>
          <section id="dl-done" class="section"><div class="section-head"><h2>${esc(t("dl.done"))}</h2><span class="count">${esc(t("dl.doneHint"))}</span></div><div class="list"></div></section>`;
        built = true;
      }
      const a = box.querySelector("#dl-active");
      const d = box.querySelector("#dl-done");
      a.hidden = !active.length;
      d.hidden = !done.length;
      d.classList.toggle("section", Boolean(active.length));
      a.querySelector(".count").textContent = tn(active.length, "n.series");
      syncCards(a.querySelector(".dls"), active.map(dlCard));
      syncDlList(d.querySelector(".list"), done);
    }
    setBadge(active.length);
    return nextDelay(data.groups);
  }
  const first = await load();
  if (first) poll(token, first, load);
}

function errText(err) {
  const info = errorInfo(err);
  return info.title === t("err.title") ? info.body || info.title : `${info.title}. ${info.body}`;
}

/* ---------- Library ---------- */

function progressLabel(p) {
  if (!p || p.status === "new") return t("progress.new");
  if (p.status === "done") return t("progress.done");
  if (!p.pages) return t("feat.filter.reading"); // the page is not known (yet)
  return p.volume ? t("progress.volume", { v: p.volume, page: p.page, pages: p.pages }) : t("progress.page", { page: p.page, pages: p.pages });
}

const langCode = (l) => (l === "ja" ? "JP" : l.toUpperCase());

const coverMeta = (p) => `${p?.status === "done" ? ICON.check : ""}${esc(progressLabel(p))}`;

function libraryCard(s, manage) {
  const pct = s.pages ? Math.min(1, s.read / s.pages) : 0;
  const badge = s.lang ? `<span class="lang-badge"><span aria-hidden="true">${esc(langCode(s.lang))}</span><span class="visually-hidden">${esc(t(`lang.${s.lang}`))}</span></span>` : "";
  const done = s.progress?.status === "done";
  const inner = `<div class="cover"><img src="${esc(s.cover)}" alt="" loading="lazy" decoding="async">${badge}</div>
    <div class="cover-title">${esc(s.name)}</div>
    ${pct > 0 && !done ? `<div class="cover-progress" aria-hidden="true"><span data-p="${pct.toFixed(3)}"></span></div>` : ""}
    <div class="cover-meta">${coverMeta(s.progress)}</div>`;
  if (manage) {
    return `<div class="cover-link managed" data-id="${s.id}">${inner}<button class="cover-delete" type="button" data-delete="${s.id}" data-kind="${esc(s.kind || kinds.DEFAULT)}" data-lang="${esc(s.lang || "")}" data-name="${esc(s.name)}" aria-label="${esc(t("lib.deleteLabel", { name: s.name }))}">${ICON.trash}</button></div>`;
  }
  return `<a class="cover-link" href="${esc(shelf.href(s.id, s.kind))}" data-fly data-id="${s.id}">${inner}</a>`;
}

const STEP = 120; // covers drawn at once: the next ones come while scrolling

/** The covers of a library of any size. The page only holds those reached so far: scrolling near the end brings the
 * next ones, and so does the button there, for who does not scroll. What stays on screen from one show() to the next is
 * left alone: its picture, its focus. */
function coverGrid(box, { manage, start, onDrawn }) {
  box.innerHTML = `<div class="covers stagger"></div>
    <div class="list-next" hidden><p class="hint tnum" id="lib-reach"></p><button class="btn btn-secondary" type="button" aria-describedby="lib-reach">${esc(t("notif.more"))}</button></div>`;
  const covers = box.querySelector(".covers");
  const next = box.querySelector(".list-next");
  const button = next.querySelector("button");
  const cards = new Map(); // id -> {html, el}
  let list = [];
  let limit = start || STEP;

  function draw() {
    const shown = list.slice(0, limit);
    const ids = new Set(shown.map((s) => String(s.id)));
    for (const [id, card] of cards) if (!ids.has(id)) card.el.remove();
    const first = !cards.size && !start; // the first covers come in one after the other, the others at once
    let at = covers.firstElementChild;
    shown.forEach((s, i) => {
      const id = String(s.id);
      const html = libraryCard(s, manage());
      let card = cards.get(id);
      if (card?.html !== html) {
        const holder = document.createElement("template");
        holder.innerHTML = html;
        applyStagger(holder.content);
        const el = holder.content.firstElementChild;
        el.style.setProperty("--i", first ? Math.min(i, 24) : 0);
        if (card?.el === at) at = at?.nextElementSibling ?? null;
        card?.el.remove();
        card = { html, el };
        cards.set(id, card);
      }
      if (card.el === at) at = at.nextElementSibling;
      else covers.insertBefore(card.el, at);
    });
    covers.hidden = !shown.length;
    next.hidden = shown.length >= list.length;
    next.querySelector("p").textContent = t("feat.filter.count", { shown: num(shown.length), total: num(list.length) });
    onDrawn(shown);
  }

  function more() {
    const from = limit;
    const here = document.activeElement === button;
    limit += STEP;
    draw();
    const card = covers.children[from];
    if (here) (card?.querySelector("button") || card)?.focus(); // someone on the button goes on with the first new cover, not pushed down with it
  }

  button.addEventListener("click", more);
  const near = new IntersectionObserver((entries) => {
    if (!box.isConnected) return near.disconnect();
    if (!entries.some((e) => e.isIntersecting)) return;
    more();
    near.unobserve(next); // observed anew: it says at once whether the end is still near
    near.observe(next);
  }, { rootMargin: "800px 0px" });
  near.observe(next);

  return {
    count: () => limit,
    /** Show these series; `fresh` when it is another choice (filter, words), which starts from its beginning. */
    show(series, fresh) {
      list = series;
      if (fresh) limit = STEP;
      draw();
    },
    /** What this person is at in a series, found out after its cover was drawn. */
    locate(s) {
      const card = cards.get(String(s.id));
      if (!card) return;
      card.html = libraryCard(s, manage());
      card.el.querySelector(".cover-meta").innerHTML = coverMeta(s.progress);
    },
  };
}

let dialogSeq = 0;

function confirmDialog({ title, body, confirm, danger = false, tell = false }) {
  return new Promise((resolve) => {
    const id = `dlg-${++dialogSeq}`;
    const dialog = document.createElement("dialog");
    dialog.className = "sheet";
    dialog.setAttribute("aria-labelledby", id);
    dialog.innerHTML = `
      <form method="dialog" class="sheet-body">
        <h2 id="${id}">${esc(title)}</h2>
        <p>${esc(body)}</p>
        <div class="sheet-actions">
          ${tell ? "" : `<button class="btn btn-secondary" value="cancel" type="submit">${esc(t("common.cancel"))}</button>`}
          <button class="btn ${danger ? "btn-danger" : "btn-primary"}" value="ok" type="submit">${esc(confirm)}</button>
        </div>
      </form>`;
    document.body.append(dialog);
    dialog.addEventListener("close", () => {
      resolve(dialog.returnValue === "ok");
      dialog.remove();
    }, { once: true });
    dialog.showModal();
    dialog.querySelector(`[value="${tell ? "ok" : "cancel"}"]`).focus();
  });
}

function listenTime(seconds) {
  const h = Math.floor(seconds / 3600);
  const m = Math.round((seconds % 3600) / 60);
  return h ? t("bk.hours", { h, m: String(m).padStart(2, "0") }) : t("bk.minutes", { m: Math.max(1, m) });
}

async function resetProgress(id, name) {
  const ok = await confirmDialog({ title: t("progress.resetTitle", { name }), body: t("progress.resetBody"), confirm: t("common.remove") });
  if (!ok) return false;
  try {
    await api(`/api/library/${id}/progress`, { method: "DELETE" });
    toast(t("progress.resetDone", { name }));
    return true;
  } catch (err) {
    if (!(err instanceof AuthError)) toast(errText(err), true);
    return false;
  }
}

/** Delete a series and its files (admins), once confirmed. Returns true when it is gone. */
async function deleteSeries({ id, kind, lang: shelfLang, name }) {
  const ok = await confirmDialog({ title: t("lib.deleteTitle", { name }), body: t(kinds.libKey(kind, "deleteBody")), confirm: t("common.delete"), danger: true });
  if (!ok) return false;
  try {
    const res = await api(`/api/admin/library/${id}?${new URLSearchParams({ kind, lang: shelfLang })}`, { method: "DELETE" });
    toast(res.freed ? t("lib.deletedFreed", { name: res.name, size: fmtSize(res.freed) }) : t("lib.deleted", { name: res.name }));
    return true;
  } catch (err) {
    if (!(err instanceof AuthError)) toast(errText(err), true);
    return false;
  }
}

async function renderLibrary(token, { manage = false, kind = kinds.DEFAULT } = {}) {
  keepKind(kind);
  const tabs = `<nav class="seg" aria-label="${esc(t("home.kind"))}">
    ${kinds.TABS.map((k) => `<a href="#/${k.type ? `?type=${k.type}` : ""}"${k.name === kind ? ' aria-current="page"' : ""}>${esc(t(k.label))}</a>`).join("\n    ")}</nav>`;
  const deck = storageGet(localStorage, "lire:deck") === "1"; // something to continue last time: keep its place while it loads
  setView(`<div class="page lib-page">
      <h1 class="page-title${deck ? " visually-hidden" : ""}" id="lib-title">${esc(t("lib.title"))}</h1>
      <section class="now" id="lib-now" aria-label="${esc(t("sh.now"))}"${deck ? "" : " hidden"}>
        <div class="now-text"></div><div class="now-ray" role="group" aria-label="${esc(t("sh.nowShelf"))}"></div></section>
      <div class="lib-bar">${tabs}<div class="lib-tools"><div class="lib-find" id="feat-filters"></div><div id="lib-tools"></div></div></div>
      <div class="banner" id="lib-link" hidden></div>
      <div class="banner banner-live" id="lib-importing" role="status" hidden></div>
      <p class="hint" id="lib-hint" hidden></p>
      <div id="lib" class="lib-grid">${loadingLine()}</div>
    </div>`, { nav: "library" });
  features.libraryShown(token, kind); // hook: reading stats (of this kind), filters
  segScroll(main.querySelector(".lib-bar .seg"));
  Promise.all([linkKavitaFromSession(), linkKomgaFromSession()]).then(() => {
    const note = main.querySelector("#lib-link");
    const rd = readerOf(kind);
    const komga = rd?.name === "komga";
    const linked = komga ? rd.linked : me.kavitaLinked;
    if (!note || linked || token !== renderToken) return;
    const href = komga ? (rd.sso || `${rd.web}/`) : "/kavita/";
    note.innerHTML = `${ICON.book}<p>${esc(t("lib.linkKavita", inReader(kind)))}</p><a class="btn btn-small btn-secondary" href="${esc(href)}">${esc(t("lib.openKavita", inReader(kind)))}</a>`;
    note.hidden = false;
  });
  const box = main.querySelector("#lib");
  const tools = main.querySelector("#lib-tools");
  const hint = main.querySelector("#lib-hint");
  const notice = main.querySelector("#lib-importing");
  let data = { series: [], can_delete: false };
  let signature = null;
  let grid = null;
  const back = places()[depth]; // this page was left lower down: it opens there again
  const located = new Map(); // id -> {read, progress}: what the reader said already, or is being asked

  /** The list says who is under way; the volume and page cost the reader a question per series: only for what is drawn. */
  async function locate(shown) {
    const ask = shown.filter((s) => s.progress.status === "reading" && !s.progress.pages && located.get(s.id)?.read !== s.read);
    for (const s of ask) located.set(s.id, { read: s.read, progress: s.progress });
    for (let i = 0; i < ask.length; i += 60) {
      const some = ask.slice(i, i + 60);
      let found;
      try { found = (await api(`/api/library/positions?ids=${some.map((s) => encodeURIComponent(s.id)).join(",")}`)).positions; } catch { return; } // "Reading" is said all the same
      if (token !== renderToken) return;
      for (const s of some) {
        const now = found[s.id];
        if (!now?.pages) continue;
        located.set(s.id, { read: s.read, progress: now });
        s.progress = now;
        grid?.locate(s);
      }
    }
  }

  /** The "..." menu is there before the series, and without them: it also leads to what does not depend on the reader. */
  function drawTools() {
    if (tools.dataset.manage === String(manage)) return; // a menu open meanwhile keeps its button
    tools.dataset.manage = manage;
    hint.hidden = !manage;
    hint.textContent = manage ? t(kinds.libKey(kind, "manageHint")) : "";
    tools.innerHTML = manage
      ? `<button class="btn btn-on" type="button" id="manage">${ICON.check} <span>${esc(t("lib.doneManaging"))}</span></button>`
      : `<button class="btn btn-icon round" type="button" id="lib-more" aria-haspopup="menu" aria-label="${esc(t("sh.lib.more"))}">${shelf.ICON.more}</button>`;
    tools.querySelector("#manage")?.addEventListener("click", () => { manage = false; draw(); });
    tools.querySelector("#lib-more")?.addEventListener("click", (event) => popMenu(event.currentTarget, [
      me.role === "admin" ? { label: t("sh.lib.followed"), icon: ICON.bell, href: "#/series" } : null,
      { label: t("pap.nav"), icon: ICON.book, href: "#/papier" },
      { label: t("sh.lib.import"), icon: ICON.plus, href: "#/importer" },
      data.can_delete && data.series.length ? { label: t("sh.lib.manage"), icon: ICON.trash, run: () => { manage = true; draw(); } } : null,
    ].filter(Boolean)));
  }

  function draw() {
    drawTools();
    if (data.series.length) {
      grid ??= coverGrid(box, { manage: () => manage, start: back?.cards, onDrawn: locate });
      cardsShown = grid.count;
    } else {
      grid = cardsShown = null;
      box.innerHTML = stateHtml({ title: t(kinds.libKey(kind, "empty")), body: t(kinds.libKey(kind, "emptyHint")), actions: `<a class="btn btn-secondary" href="${homeHash(kind, "")}">${ICON.search} ${esc(t("dl.search"))}</a><a class="btn btn-quiet" href="#/importer">${esc(t("imp.nav"))}</a>` });
    }
    features.libraryDrawn({ box, data, show: grid?.show }); // hook: filters and search
  }

  /* Downloads that finished but Kavita has not indexed yet: say so, and refresh until they land. */
  async function load() {
    let lib;
    let dls;
    try {
      [lib, dls] = await Promise.all([api(`/api/library?kind=${kind}`), api("/api/downloads").catch(() => ({ groups: [] }))]);
    } catch (err) {
      if (err instanceof AuthError || token !== renderToken) return null;
      if (signature === null) showError(box, err, () => { box.innerHTML = loadingLine(); load(); });
      return null;
    }
    if (token !== renderToken) return null;
    lib.series.forEach((s) => {
      s.kind = kind;
      const known = located.get(s.id);
      if (!s.progress.pages && known?.read === s.read) s.progress = known.progress;
    });
    shelf.remember(lib.series, kind);
    const importing = dls.groups.filter((g) => g.status === "importing" && g.kind === kind)
      .map((g) => g.folder.split("/").pop().replace(/^\d{1,3} - /, "")); // "<Author>/<Title>": the title is enough
    notice.hidden = !importing.length;
    notice.innerHTML = importing.length ? `${spinner}<p>${esc(t(kinds.libKey(kind, "importing"), { names: importing.join(", ") }))}</p>` : "";
    const next = lib.series.map((s) => `${s.id}:${s.read}:${s.cover}`).join("|");
    data = lib;
    if (next !== signature && !(manage && signature)) {
      const first = signature === null;
      signature = next;
      draw();
      if (first && back && window.scrollY < 50) window.scrollTo({ top: back.y }); // unless the person moved meanwhile
    }
    return importing.length ? 15000 : null;
  }

  shelf.drawNow(token, main.querySelector("#lib-now"), (n) => {
    storageSet(localStorage, "lire:deck", n ? "1" : "");
    main.querySelector("#lib-title").classList.toggle("visually-hidden", n > 0); // the book being read is the title of the page
  });

  box.addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-delete]");
    if (!btn) return;
    btn.disabled = true;
    if (await deleteSeries({ id: btn.dataset.delete, kind: btn.dataset.kind || kinds.DEFAULT, lang: btn.dataset.lang || "", name: btn.dataset.name })) {
      data.series = data.series.filter((s) => String(s.id) !== btn.dataset.delete);
      draw();
    } else btn.disabled = false;
  });
  drawTools();
  const first = await load();
  if (first) poll(token, first, load);
}

/* ---------- Accounts (admin) ---------- */

async function renderAccounts(token) {
  settingsPage("accounts").innerHTML = `<p class="page-sub">${esc(t("acc.hint"))}</p>
      <form class="add-user" id="add-user" autocomplete="off">
        <label class="visually-hidden" for="new-user">${esc(t("acc.newLabel"))}</label>
        <input class="input" id="new-user" placeholder="${esc(t("acc.newPlaceholder"))}" autocapitalize="none" autocorrect="off" spellcheck="false" maxlength="31" required>
        <button class="btn btn-primary" type="submit">${ICON.plus} ${esc(t("acc.create"))}</button>
      </form>
      <div id="new-cred" aria-live="polite"></div>
      <section id="users" class="section">${loadingLine()}</section>
      <div id="acc-approval"></div>`;
  ops.approvalSwitch(main.querySelector("#acc-approval"));
  const list = main.querySelector("#users");
  const cred = main.querySelector("#new-cred");

  function showCredentials(res, title) {
    const link = res.sso_link ? `<div><dt>${esc(t("acc.ssoLink"))}</dt><dd class="mono">${esc(res.sso_link)}</dd></div>` : "";
    const password = res.password ? `<div><dt>${esc(t("acc.fallback"))}</dt><dd class="mono">${esc(res.password)}</dd></div>` : "";
    cred.innerHTML = `
      <div class="cred" role="status">
        <strong>${esc(title)}</strong>
        <p>${esc(t(res.sso_link ? "acc.ssoShare" : "acc.shareOnce"))}</p>
        <dl>
          <div><dt>${esc(t("acc.address"))}</dt><dd>${esc(location.origin)}</dd></div>
          <div><dt>${esc(t("login.user"))}</dt><dd>${esc(res.username)}</dd></div>
          ${link}${password}
        </dl>
        <p class="hint">${esc(res.sso_note || res.kavita_note || t(res.sso_link ? "acc.ssoHint" : "acc.sameKavita"))}</p>
        <button class="btn btn-secondary" type="button" id="copy-cred">${esc(t("acc.copy"))}</button>
      </div>`;
    cred.querySelector("#copy-cred").addEventListener("click", async () => {
      const lines = [t("acc.msgUrl", { url: location.origin })];
      if (res.sso_link) lines.push(t("acc.msgLink", { link: res.sso_link, name: me.oidc?.name || "SSO" }));
      lines.push(t("acc.msgUser", { user: res.username }));
      if (res.password) lines.push(t("acc.msgPassword", { password: res.password }));
      const text = lines.join("\n");
      try { await navigator.clipboard.writeText(text); toast(t("acc.copied")); } catch { toast(t("acc.copyFailed"), true); }
    });
  }

  async function load() {
    let data;
    try {
      data = await api("/api/admin/users");
    } catch (err) {
      if (err instanceof AuthError || token !== renderToken) return;
      showError(list, err, load);
      return;
    }
    if (token !== renderToken) return;
    list.innerHTML = `<div class="section-head"><h2>${esc(t("acc.people"))}</h2><span class="count">${data.users.length}</span></div>
      <div class="list">${data.users.map((u) => `
      <div class="row">
        <span class="avatar" aria-hidden="true">${esc((u.username[0] || "?").toUpperCase())}</span>
        <div class="row-main">
          <div class="row-title">${esc(u.username)}${u.role === "admin" ? ` <span class="tag good">${ICON.key}${esc(t("acc.admin"))}</span>` : ""}</div>
          <div class="row-meta">${esc(tn(u.grabs, "n.started"))} · ${esc(t("acc.since", { date: date(u.created_at * 1000) }))}</div>
        </div>
        <div class="row-actions">${me.oidc?.accounts ? `<button class="btn btn-small btn-secondary" type="button" data-sso="${u.id}" data-name="${esc(u.username)}">${ICON.key} ${esc(t("acc.ssoButton"))}</button>` : ""}${u.role === "admin" ? "" : `
          <button class="btn btn-small btn-secondary" type="button" data-reset="${u.id}" data-name="${esc(u.username)}">${esc(t("acc.reset"))}</button>
          <button class="btn btn-small btn-quiet" type="button" data-remove="${u.id}" data-name="${esc(u.username)}">${ICON.trash} ${esc(t("common.delete"))}</button>`}
        </div>
      </div>`).join("")}</div>`;
  }

  main.querySelector("#add-user").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = main.querySelector("#new-user");
    const button = event.target.querySelector("button");
    button.disabled = true;
    try {
      const res = await api("/api/admin/users", { method: "POST", body: { username: input.value.trim().toLowerCase() } });
      input.value = "";
      showCredentials(res, t("acc.created", { name: res.username }));
      await load();
    } catch (err) {
      if (!(err instanceof AuthError)) toast(errText(err), true);
    } finally {
      button.disabled = false;
    }
  });

  list.addEventListener("click", async (event) => {
    const reset = event.target.closest("[data-reset]");
    const remove = event.target.closest("[data-remove]");
    const sso = event.target.closest("[data-sso]");
    try {
      if (sso) {
        sso.disabled = true;
        const res = await api(`/api/admin/users/${sso.dataset.sso}/sso-link`, { method: "POST" });
        showCredentials(res, t("acc.ssoTitle", { name: sso.dataset.name }));
        sso.disabled = false;
        cred.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
      if (reset) {
        const name = reset.dataset.name;
        const ok = await confirmDialog({ title: t("acc.resetTitle", { name }), body: t("acc.resetBody"), confirm: t("acc.generate") });
        if (!ok) return;
        showCredentials(await api(`/api/admin/users/${reset.dataset.reset}/password`, { method: "POST" }), t("acc.newPassword", { name }));
      }
      if (remove) {
        const name = remove.dataset.name;
        const ok = await confirmDialog({ title: t("acc.removeTitle", { name }), body: t("acc.removeBody"), confirm: t("common.delete"), danger: true });
        if (!ok) return;
        const res = await api(`/api/admin/users/${remove.dataset.remove}`, { method: "DELETE" });
        if (!res.note) toast(t("acc.removed", { name }));
        else await confirmDialog({ title: t("acc.removed", { name }), body: res.note, confirm: t("common.close"), tell: true });
        await load();
      }
    } catch (err) {
      if (sso) sso.disabled = false;
      if (!(err instanceof AuthError)) toast(errText(err), true);
    }
  });
  await load();
}

/* ---------- Badge ---------- */

function setBadge(n) {
  nav.setCount("dl", n);
}

async function refreshBadge() {
  try {
    const data = await api("/api/downloads");
    setBadge(data.groups.filter(isActive).length);
  } catch { /* the badge is best effort; the downloads page reports the error */ }
}

/* ---------- Boot ---------- */

translateDom();
syncLangButton();
shelf.init({ // hook: helpers handed to shelf.js
  api, esc, t, tn, toast, percent, errText, AuthError, me, ICON, setView, backLink, applyStagger, showError, synopsisHtml, wireSynopsis,
  followTranslation, resetProgress, deleteSeries, goReader, inReader, listenTime, route, token: () => renderToken, related: features.related,
  fmtDay: (day) => ops.fmtDate(Date.parse(day) / 1000, { time: false }),
});
features.init({ // hook: helpers handed to features.js
  api, esc, t, tn, num, percent, toast, confirmDialog, setView, loadingLine, applyStagger, humanVolumes, fmtSize, relTime,
  refreshBadge, spinner, ICON, AuthError, me, token: () => renderToken, errText, stateHtml, statusHtml,
  setCount: nav.setCount, goReader, inReader, resultCard, remember: (cards) => cards.forEach((card) => seen.set(String(card.id), card)),
});
paper.init({ // hook: helpers handed to paper.js
  api, esc, t, tn, toast, setView, loadingLine, ICON, AuthError, token: () => renderToken, errText, stateHtml, showError, coverHtml,
  humanVolumes, route,
});
servarr.init({ // hook: helpers handed to servarr.js
  api, esc, t, tn, toast, confirmDialog, setView, loadingLine, applyStagger, humanVolumes, relTime, spinner, ICON, AuthError,
  me, token: () => renderToken, errText, stateHtml, showError, coverHtml, backLink, inReader,
});
books.init({ // hook: helpers handed to books.js
  api, esc, t, tn, toast, setView, loadingLine, applyStagger, fmtSize, spinner, ICON, AuthError, me, token: () => renderToken,
  errText, stateHtml, showError, partialBanner, coverHtml, backLink, synopsisHtml, wireSynopsis, refreshBadge,
  light, main: () => main, storageGet: (key) => storageGet(localStorage, key),
});
ops.init({ // hook: helpers handed to ops.js
  api, esc, t, tn, num, percent, toast, confirmDialog, setView, loadingLine, applyStagger, humanVolumes, fmtSize, fmtSpeed, fmtEta,
  refreshBadge, spinner, ICON, AuthError, me, token: () => renderToken, errText, stateHtml, showError, poll, backLink, has, refusal,
});
magazines.init({ // hook: helpers handed to magazines.js
  api, esc, t, tn, has, toast, setView, loadingLine, applyStagger, fmtSize, ICON, AuthError, token: () => renderToken,
  errText, stateHtml, showError, backLink, keepKind, main: () => main,
});
document.getElementById("lang").addEventListener("change", chooseLang);
document.getElementById("menu-reader").addEventListener("click", (event) => {
  const btn = event.target.closest("[data-reader]");
  if (btn) chooseReader(btn.dataset.reader);
});
document.addEventListener("click", (event) => { // a reader's link under Lire's domain: refresh its session first
  const link = event.target.closest('a[href^="/komga/"], a[href^="/kavita/"]');
  if (!link || !readerAt(link.getAttribute("href"))?.sso || event.metaKey || event.ctrlKey || event.shiftKey || event.button) return;
  event.preventDefault();
  goReader(link.getAttribute("href"));
});
window.addEventListener("hashchange", route);
window.addEventListener("pagehide", keepPlace);
history.scrollRestoration = "manual"; // pages are drawn after the browser would scroll them
document.addEventListener("error", (event) => {
  const img = event.target;
  if (!(img instanceof HTMLImageElement) || img.dataset.failed || !img.closest(".cover")) return;
  img.dataset.failed = "1";
  const fallback = document.createElement("span");
  fallback.className = "cover-fallback";
  fallback.textContent = img.closest(".cover-link")?.querySelector(".cover-title")?.textContent || "";
  img.replaceWith(fallback);
}, true);
document.getElementById("sso-link").addEventListener("click", async () => {
  menu.hidePopover();
  try { location.href = (await api("/api/me/sso/link", { method: "POST" })).url; } catch (e) { toast(e.message, true); }
});
document.getElementById("logout").addEventListener("click", async () => {
  menu.hidePopover();
  try { await api("/api/logout", { method: "POST" }); } catch { /* the cookie is gone either way */ }
  me.username = "";
  me.role = "";
  renderLogin();
});
const wake = () => { if (document.querySelector("[data-lost]")) { tries = 0; comeBack(0); } };
window.addEventListener("online", wake);
document.addEventListener("visibilitychange", () => { if (!document.hidden) wake(); });
(async function boot() {
  try {
    if (!(await loadSession())) return renderLogin();
  } catch (err) {
    if (err?.code !== "offline") return renderLogin();
    main.innerHTML = `<div class="page">${errorState(err)}</div>`; // signed in or not: nobody knows yet
    main.querySelector("[data-retry]").addEventListener("click", boot);
    return;
  }
  if (new URLSearchParams(location.search).has("signed")) history.replaceState(history.state, "", location.pathname + location.hash);
  await Promise.all([linkKavitaFromSession(), linkKomgaFromSession()]);
  if (await ops.loadUi(setLang)) { translateDom(); syncLangButton(); } // hook: Settings > UI default language
  route();
  refreshBadge();
  update.look();
  setInterval(() => { if (!document.hidden) refreshBadge(); }, 30000);
  setInterval(() => { if (!document.hidden) update.look(); }, 3600000);
})();

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {}));
}
