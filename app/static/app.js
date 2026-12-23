import { date, lang, num, percent, setLang, setReader, t, tn, translateDom } from "./i18n.js?v=25";
import * as features from "./features.js?v=25"; // reader features (features.js)
import * as servarr from "./servarr.js?v=25"; // monitored series, wanted, calendar, profiles (servarr.js)
import * as ops from "./ops.js?v=25"; // admin operations: activity, settings, system (ops.js)
import * as nav from "./nav.js?v=25"; // the navigation, one list for every role and screen (nav.js)
import * as kinds from "./kinds.js?v=25"; // what differs between manga, comics, ... (kinds.js)
import * as books from "./books.js?v=25"; // book and author pages, the Books search tab (books.js)
import * as magazines from "./magazines.js?v=25"; // magazines: their search tab and page (magazines.js)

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
  constructor(message, status, code = null) { super(message); this.status = status; this.code = code; }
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

/** JSON API call. Errors carry the HTTP status and, when the server sends one, a machine code (kavita_down...). */
async function api(path, { method = "GET", body, signal } = {}) {
  const headers = { "X-Lire-Lang": lang };
  if (method !== "GET") headers["X-Lire"] = "1";
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), credentials: "same-origin", signal });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new ApiError(t("err.offline"), 0, "offline");
  }
  if (response.status === 401 && path !== "/api/login") {
    renderLogin();
    throw new AuthError();
  }
  let data = null;
  try { data = await response.json(); } catch { data = null; }
  if (!response.ok) {
    // Server contract: {"detail": readable message, "error": stable code} (code only for services that are down).
    const message = typeof data?.detail === "string" ? data.detail : "";
    throw new ApiError(message, response.status, typeof data?.error === "string" ? data.error : null);
  }
  return data;
}

/** Human title and explanation for any failure, in the interface language. */
function errorInfo(err) {
  const code = err?.code;
  if (code && code !== "offline" && code !== "timeout" && has(`err.${code}`)) return { title: t(`err.${code}`), body: t(`err.${code}.body`) };
  if (code === "offline" || err?.status === 0) return { title: t("err.offlineTitle"), body: t("err.offline") };
  if (code === "timeout") return { title: t("err.timeout"), body: t("err.timeout.body") };
  if (!err?.message && err?.status >= 500) return { title: t("err.server"), body: t("err.server.body") };
  return { title: t("err.title"), body: err?.message || t("err.status", { status: err?.status ?? "?" }) };
}

/** Banner for answers that came back incomplete: `partial` (some source searches failed) or `news_error` (a code). */
function partialBanner(data) {
  const text = data?.news_error ? t("err.partialNews", { what: has(`err.${data.news_error}`) ? t(`err.${data.news_error}`) : t("err.server") })
    : data?.partial ? t("err.partialSources") : "";
  return text ? `<div class="banner banner-warn" role="status">${ICON.alert}<p>${esc(text)}</p></div>` : "";
}

function stateHtml({ error = false, icon = "", title, body = "", actions = "", compact = false }) {
  return `<div class="state${error ? " state-error" : ""}${compact ? " state-compact" : ""}"${error ? ' role="alert"' : ""}>
    <span class="state-icon" aria-hidden="true">${icon || (error ? ICON.alert : ICON.books)}</span>
    <strong>${esc(title)}</strong>${body ? `<p>${esc(body)}</p>` : ""}${actions ? `<div class="state-actions">${actions}</div>` : ""}</div>`;
}

function errorState(err, { retry = true, compact = false, extra = "" } = {}) {
  const info = errorInfo(err);
  const again = retry ? `<button class="btn btn-secondary" type="button" data-retry>${ICON.refresh} ${esc(t("err.retry"))}</button>` : "";
  return stateHtml({ error: true, title: info.title, body: info.body, compact, actions: again + extra });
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

const me = { username: "", role: "", oidc: null, kavitaLinked: true, reader: null };

async function loadSession() {
  const s = await api("/api/session");
  me.username = s.user?.username || "";
  me.role = s.user?.role || "";
  me.oidc = s.oidc || null;
  me.kavitaLinked = Boolean(s.kavita_linked);
  useReader(s.reader);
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

/** How deep inside Lire this history entry is: "Retour" uses history.back() only when it stays in the app. */
function trackDepth() {
  const s = history.state;
  if (s && typeof s.lireDepth === "number") depth = s.lireDepth;
  else {
    depth = booted ? depth + 1 : 0;
    history.replaceState({ ...(s || {}), lireDepth: depth }, "");
  }
  booted = true;
}

function backLink(fallback = "#/chercher") {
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
  trackDepth();
  const token = ++renderToken;
  const { parts, params } = parseRoute();
  window.scrollTo({ top: 0 });
  features.routed(); // hook: approvals count, install hint
  try {
    if (ops.owns(parts[0])) return await ops.render(token, parts, params); // hook: activity, settings, system
    if (parts[0] === "approbations" && me.role === "admin") return await features.renderApprovals(token); // hook
    if (parts[0] === "ranger" && me.role === "admin") return await features.renderTidy(token); // hook
    if (parts[0] === "bilan") return await features.renderWrapped(token, params); // hook: year in review
    if (parts[0] === "collection") return location.replace("#/manquants"); // 2.3 link: Wanted lists missing volumes
    if (parts[0] === "anilist") return await features.renderAniList(token); // hook
    if (servarr.ROUTES.includes(parts[0])) return await servarr.render(token, parts, params); // hook
    if (books.owns(parts[0])) return await books.render(token, parts, params); // hook: #/livre, #/auteur
    if (parts[0] === "magazine" && parts[1] && kinds.NAMES.includes("magazine")) return await magazines.renderMagazine(token, decodeURIComponent(parts[1]), params); // hook
    const seriesKind = kinds.fromRoute(parts[0]); // a series page: "#/serie/<id>", "#/bd?q=..."
    if (seriesKind && (kinds.byQuery(seriesKind) || parts[1])) {
      return await renderSeries(token, { kind: seriesKind, ref: kinds.byQuery(seriesKind) ? null : kinds.refFromRoute(seriesKind, parts[1]) }, params);
    }
    if (parts[0] === "telechargements") return await renderDownloads(token);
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

function langButton(id) {
  return `<button class="btn btn-quiet btn-small" type="button" id="${id}" lang="${lang === "fr" ? "en" : "fr"}" aria-label="${esc(t("lang.label"))}">${esc(t("lang.switch"))}</button>`;
}

function switchLang() {
  setLang(lang === "fr" ? "en" : "fr");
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
  const label = document.getElementById("lang-label");
  label.textContent = t("lang.label");
  label.lang = lang === "fr" ? "en" : "fr";
  document.getElementById("lang-code").textContent = t("lang.switch");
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

/** The reader this person reads in (session): names it in every string, and draws the account menu switch. */
function useReader(reader) {
  me.reader = reader || null;
  const available = reader?.available || [];
  setReader(reader?.label || "Kavita", available.map((r) => r.label));
  const box = document.getElementById("menu-reader");
  box.hidden = available.length < 2; // the switch only exists when both readers are set up
  box.querySelector(".reader-switch").innerHTML = available.map((r) => {
    const on = r.name === reader.name;
    return `<button type="button" data-reader="${esc(r.name)}" aria-pressed="${on}">${on ? ICON.check : ICON.book}<span>${esc(r.label)}</span></button>`;
  }).join("");
}

async function chooseReader(name) {
  if (name === me.reader?.name) return;
  try {
    const res = await api("/api/me/reader", { method: "PUT", body: { reader: name } });
    useReader(res.reader);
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

/** Open a reader page. Komga's session ends on its own: sign in again through the provider first, silently, and
 * land on the page asked for (the overlay script on Komga's page reads lire_next). */
async function goReader(url) {
  if (me.reader?.sso && url.startsWith("/komga/") && !(await komgaSession())) {
    const secure = location.protocol === "https:" ? "; secure" : "";
    document.cookie = `lire_next=${encodeURIComponent(url)}; path=/; max-age=300; samesite=lax${secure}`;
    location.href = me.reader.sso;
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
    if (me.reader.name === "komga") me.reader.linked = true;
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
  topbar.hidden = true;
  tabbar.hidden = true;
  if (menu.matches(":popover-open")) menu.hidePopover();
  const shelf = Array.from({ length: 8 }, (_, i) => `<i data-i="${i}"></i>`).join("");
  main.innerHTML = `
    <div class="login view-enter">
      <div class="login-box">
        <div class="login-shelf" aria-hidden="true">${shelf}</div>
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
        <div class="login-foot">${langButton("login-lang")}</div>
      </div>
    </div>`;
  applyStagger(main);
  const form = main.querySelector("form");
  const userInput = form.querySelector("#user");
  const input = form.querySelector("#pw");
  const error = form.querySelector("#pw-error");
  const button = form.querySelector('button[type="submit"]');
  main.querySelector("#login-lang").addEventListener("click", switchLang);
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

function resultCard(card, query) {
  const meta = [card.year, card.volumes ? tn(card.volumes, "n.volume") : null, statusLabel(card.status),
    card.format === "ONE_SHOT" ? t("home.oneShot") : null].filter(Boolean).join(" · ");
  return `
    <a class="cover-link" href="#/serie/${card.id}?q=${encodeURIComponent(query)}">
      <div class="cover">${coverHtml(card.cover, card.title)}</div>
      <div class="cover-title">${esc(card.title)}</div>
      <div class="cover-meta">${esc(meta)}</div>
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
      <div class="section-head"><h2 id="h-active">${esc(t("home.active"))}</h2><a href="#/telechargements">${esc(t("common.seeAll"))}${ICON.arrow.replace("<svg", '<svg width="18" height="18"')}</a></div>
      <div class="list" id="home-dl"></div></section>`;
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
    syncDlList(list, active.slice(0, 3));
    poll(token, nextDelay(active), async () => {
      const data = await api("/api/downloads");
      const now = data.groups.filter(isActive);
      syncDlList(list, now.slice(0, 3));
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

/** Progress per volume from the releases being downloaded (0 to 1). */
function volumeProgress(data) {
  const out = new Map();
  for (const r of [...data.plan.picks, ...data.others]) {
    if (r.state !== "downloading") continue;
    for (const v of r.volumes) out.set(v, r.progress ?? 0);
  }
  return out;
}

function spineLabel(n, state, p) {
  return state === "downloading" && p != null ? t("series.spineLive", { n, pct: percent(Math.floor(p * 100)) }) : t("series.spine", { n, state: t(`shelf.${state}`) });
}

function spineHtml(s, i, prog) {
  const p = s.state === "downloading" ? prog.get(s.n) ?? 0 : null;
  return `<li><span class="spine" data-state="${s.state}" data-n="${s.n}" data-i="${Math.min(i, 90)}"${p != null ? ` data-p="${p}"` : ""}><span class="visually-hidden">${esc(spineLabel(s.n, s.state, p))}</span><span aria-hidden="true">${s.n}</span></span></li>`;
}

function legendHtml(data) {
  const c = data.counts;
  return [
    ["owned", c.owned], ["downloading", c.downloading], ["planned", c.planned],
    ["missing", Math.max(0, c.missing - c.dead)], ["dead", c.dead],
  ].filter(([, n]) => n > 0)
    .map(([state, n]) => `<span><i data-state="${state}" aria-hidden="true"></i><b>${n}</b> ${esc(t(`shelf.${state}`))}</span>`).join("");
}

function shelfHtml(data) {
  const prog = volumeProgress(data);
  return `<div class="shelf-wrap"><ol class="shelf" aria-label="${esc(t("series.shelfLabel", { n: data.shelf.length }))}">${data.shelf.map((s, i) => spineHtml(s, i, prog)).join("")}</ol></div><div class="legend">${legendHtml(data)}</div>`;
}

/** The shelf after new results: only the spines that changed move, so the reader keeps their place. */
function patchShelf(box, data) {
  const spines = [...box.querySelectorAll(".spine")];
  if (!spines.length || spines.length > data.shelf.length) {
    box.innerHTML = data.shelf.length ? shelfHtml(data) : data.search?.running ? skelShelf(data.card.volumes) : stateHtml({ title: t("series.noVolumes"), body: t("series.noVolumesHint") });
    box.querySelectorAll(".shelf").forEach((el) => shelfFit.observe(el));
    return applyStagger(box);
  }
  const prog = volumeProgress(data);
  const shelf = box.querySelector(".shelf");
  data.shelf.forEach((s, i) => {
    const el = spines[i];
    if (!el) return shelf.insertAdjacentHTML("beforeend", spineHtml(s, 0, prog));
    const p = s.state === "downloading" ? prog.get(s.n) ?? 0 : null;
    if (p != null) el.dataset.p = p;
    if (el.dataset.state === s.state) return;
    el.dataset.state = s.state;
    el.firstElementChild.textContent = spineLabel(s.n, s.state, p);
    el.dataset.i = Math.min(i % 12, 12);
    el.style.animation = "none"; // play the arrival again for this one only
    void el.offsetWidth;
    el.style.animation = "";
  });
  shelf.setAttribute("aria-label", t("series.shelfLabel", { n: data.shelf.length }));
  box.querySelector(".legend").innerHTML = legendHtml(data);
  applyStagger(box);
}

const skelShelf = (n) => `<div class="skel-shelf" aria-hidden="true">${Array.from({ length: Math.min(n || 24, 60) }, (_, i) => `<i data-i="${i}"></i>`).join("")}</div>`;

/** Shelf rows of equal length: as many spines per row as fit, then spread evenly so no tome sits alone on a row. */
const shelfFit = new ResizeObserver((entries) => entries.forEach(({ target }) => {
  if (!target.isConnected) return shelfFit.unobserve(target);
  const style = getComputedStyle(target);
  const gap = parseFloat(style.columnGap) || 0;
  const fits = Math.max(1, Math.floor((target.clientWidth + gap) / ((parseFloat(style.getPropertyValue("--spine-min")) || 30) + gap)));
  target.style.setProperty("--cols", String(Math.ceil(target.children.length / Math.ceil(target.children.length / fits))));
}));

function verdict(data) {
  const c = data.counts;
  const picks = data.plan.picks;
  if (data.search?.running && !picks.length && !(c.horizon && c.owned >= c.horizon)) return [t("verdict.searching"), t("verdict.searchingSub")];
  if (data.search?.error && !data.found) return [t(`err.${data.search.error}`), t(`err.${data.search.error}.body`)];
  if (!data.found) return [t("verdict.nothing"), t("verdict.nothingSub")];
  if (picks.length) {
    const vols = picks.flatMap((p) => p.volumes).filter((n) => n >= 1);
    return [t("verdict.toGet", { vols: humanVolumes(vols) }),
      t("verdict.toGetSub", { torrents: tn(picks.length, "n.torrent"), size: fmtSize(data.plan.size), folder: data.folder })];
  }
  if (c.horizon && c.owned >= c.horizon) return [t("verdict.complete"), t("verdict.completeSub")];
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
    <div class="page">
      ${backLink()}
      <div class="series">
        <div class="series-cover"><div class="cover${card?.cover ? "" : " skel"}">${card?.cover ? coverHtml(card.cover, card.title, "(max-width: 699px) 120px, (max-width: 900px) 160px, 300px") : ""}</div></div>
        <article>
          <header class="series-head">
            ${card?.title ? `<h1 class="series-title">${esc(card.title)}</h1>` : '<div class="skel skel-title"></div>'}
            ${card?.authors?.length ? `<p class="facts"><span>${esc(card.authors.join(", "))}</span>${card.year ? `<span>${esc(card.year)}</span>` : ""}</p>` : '<div class="skel skel-sub"></div>'}
          </header>
          <div class="skel-shelf" role="status" aria-label="${esc(t("series.opening"))}">${Array.from({ length: Math.min(card?.volumes || 24, 60) }, (_, n) => `<i data-i="${n}"></i>`).join("")}</div>
        </article>
      </div>
    </div>`, { nav: "series" });
  applyStagger(main);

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
  drawSeries(token, sp, query, data);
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
  const releases = [...data.plan.picks, ...data.others].filter((r) => r.state === "downloading");
  if (!data.counts.downloading && !releases.length) return;
  const box = main.querySelector("#live-progress");
  const tick = async () => {
    const dl = await api("/api/downloads");
    if (token !== renderToken) return null;
    setBadge(dl.groups.filter(isActive).length);
    const g = dl.groups.find((x) => x.folder === data.folder && x.lang === data.lang && x.kind === data.kind);
    if (!g || g.progress >= 1) {
      box.hidden = false;
      box.innerHTML = `<p class="status" data-tone="live">${spinner}${esc(t("series.liveDone"))}</p>`;
      const fresh = await page.fetch();
      if (token !== renderToken) return null;
      box.hidden = true;
      page.apply(fresh);
      return null;
    }
    const byName = new Map(g.items.map((i) => [squash(i.name), i.progress]));
    const perVol = new Map();
    for (const r of releases) {
      const p = byName.get(squash(r.title));
      for (const v of r.volumes) perVol.set(v, p ?? g.progress);
    }
    main.querySelectorAll('.spine[data-state="downloading"]').forEach((el) => {
      const n = Number(el.dataset.n);
      const p = perVol.get(n) ?? g.progress;
      el.style.setProperty("--p", p);
      el.firstElementChild.textContent = spineLabel(n, "downloading", p);
    });
    const pct = Math.floor(g.progress * 100);
    const state = groupState(g);
    const detail = state === "downloading" ? [fmtSpeed(g.speed), fmtEta(g.eta)].filter(Boolean).join(" · ") : "";
    box.hidden = false;
    box.innerHTML = `<div class="row-meta">${statusHtml(state)}<strong class="tnum">${esc(t("series.live", { pct: percent(pct) }))}</strong>${detail ? `<span>${esc(detail)}</span>` : ""}</div>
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
  const languages = data.languages.length // one language still says which one, like before the redesign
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
    banner: down && data.found ? `<div class="banner banner-warn" role="status">${ICON.alert}<p>${esc(t("series.stale"))}</p></div>` : partialBanner(data),
    choices: languages || editions ? `<div class="choices">${languages}${editions}</div>` : "",
    verdict: `<div class="verdict-box"><p class="verdict">${esc(headline)}</p><p class="verdict-sub">${esc(sub + deadNote)}</p>${down && !data.found ? `<p><button class="btn btn-secondary" type="button" data-refresh>${ICON.refresh} ${esc(t("err.retry"))}</button></p>` : ""}</div>`,
    plan: data.plan.picks.length > 5 ? `
      <details class="more">
        <summary><span>${esc(t("series.picks"))} <span class="hint">(${data.plan.picks.length}, ${esc(t("series.picksHint"))})</span></span>${ICON.chevron}</summary>
        <div class="releases">${data.plan.picks.map((r) => row(r, true)).join("")}</div>
      </details>` : data.plan.picks.length ? `
      <section class="block" aria-labelledby="h-plan">
        <h2 class="block-title" id="h-plan">${esc(t("series.picks"))} <small>${esc(t("series.picksHint"))}</small></h2>
        <div class="releases">${data.plan.picks.map((r) => row(r, true)).join("")}</div>
      </section>` : "",
    others: others.length ? `
      <details class="more">
        <summary><span>${esc(t("series.others"))} <span class="hint">(${others.length})</span></span>${ICON.chevron}</summary>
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
      if (err.status === 409) return route(); // the server restarted meanwhile: open the page again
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

function drawSeries(token, sp, query, first) {
  const card = first.card;
  const title = first.fr[0] || card.title;
  const subtitle = [card.romaji, card.english].filter((x) => x && x !== title)[0] || "";
  const facts = [card.authors.join(", "), card.year, statusLabel(card.status),
    card.volumes ? t("series.publishedJp", { n: tn(card.volumes, "n.volumePublished") }) : null].filter(Boolean);
  const chosen = new Map(); // what the reader ticked or unticked, kept while results keep coming
  const shown = seriesParts(first, chosen);
  const part = (name) => `<div class="part" data-part="${name}">${shown[name]}</div>`;
  const kavita = first.kavita[0];
  const ambient = card.cover ? `<div class="ambient" aria-hidden="true"><img src="${esc(card.cover.replace("/cover/large/", "/cover/medium/"))}" alt="" referrerpolicy="no-referrer"></div>` : "";

  const page = {
    data: first,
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
      patchShelf(main.querySelector("#shelf-box"), data);
      main.querySelector("#h-shelf small").textContent = data.counts.horizon ? tn(data.counts.horizon, "n.volume") : "";
      drawState();
      updateBar();
    },
  };

  setView(`
    <div class="page">
      ${ambient}
      ${backLink()}
      <div class="series">
        <aside class="series-cover">
          <div class="cover">${coverHtml(card.cover, title, "(max-width: 699px) 120px, (max-width: 900px) 160px, 300px")}</div>
          <div class="series-actions">
            ${kavita ? `<a class="btn btn-secondary" ${kavitaLink(kavita.url, first.kavita_same_app)}>${first.kavita_same_app ? ICON.book : ICON.open} ${esc(t("series.read"))}</a>` : ""}
            <button class="btn btn-follow" type="button" data-follow aria-pressed="${Boolean(first.follow)}">${first.follow ? ICON.check : ICON.bell} <span>${esc(t(first.follow ? "follow.on" : "follow.off"))}</span></button>
            <p class="hint follow-hint" ${first.follow ? "" : "hidden"}>${followHintHtml(first.follow)}</p>
            <button class="btn btn-quiet" type="button" data-refresh>${ICON.refresh} ${esc(t("series.refresh"))}</button>
          </div>
        </aside>
        <article>
          <header class="series-head">
            <h1 class="series-title">${esc(title)}</h1>
            ${subtitle ? `<p class="series-sub">${esc(subtitle)}</p>` : ""}
            <p class="facts">${facts.map((f) => `<span>${esc(f)}</span>`).join("")}</p>
          </header>
          ${first.synopsis ? `<div class="series-synopsis">${synopsisHtml(first.synopsis, first.synopsis_lang, first.translating)}</div>` : ""}
          ${part("banner")}
          ${part("choices")}
          <section class="block" aria-labelledby="h-shelf">
            <h2 class="block-title" id="h-shelf">${esc(t("series.shelf"))} <small>${first.counts.horizon ? esc(tn(first.counts.horizon, "n.volume")) : ""}</small></h2>
            <div id="shelf-box"></div>
            <div class="search-state" id="search-state" hidden></div>
            ${part("verdict")}
            <div class="live-progress" id="live-progress" aria-live="polite" hidden></div>
          </section>
          <form id="grab-form">
            ${part("plan")}
            ${part("others")}
            <div class="actionbar" id="actionbar" hidden>
              <div class="actionbar-text" aria-live="polite"><strong id="ab-title"></strong><span id="ab-sub"></span></div>
              <button class="btn btn-primary" type="submit" id="ab-go">${ICON.down} ${esc(t("series.download"))}</button>
            </div>
          </form>
        </article>
      </div>
    </div>`, { nav: "series" });

  const form = main.querySelector("#grab-form");
  const bar = main.querySelector("#actionbar");
  const abTitle = main.querySelector("#ab-title");
  const abSub = main.querySelector("#ab-sub");
  const go = main.querySelector("#ab-go");
  const stateBox = main.querySelector("#search-state");
  let sending = false;

  /** One quiet line under the shelf while indexers are still answering. */
  function drawState() {
    const s = page.data.search;
    stateBox.hidden = !s?.running;
    if (!s?.running) { stateBox.innerHTML = ""; return; }
    if (!stateBox.firstElementChild) {
      stateBox.innerHTML = `<p class="status" role="status" data-tone="live">${spinner}<span>${esc(t("series.asking"))}</span></p><span class="tnum" aria-hidden="true"></span>
        <div class="bar" role="progressbar" aria-label="${esc(t("series.asking"))}" aria-valuemin="0"><span></span></div>`;
    }
    stateBox.querySelector(".tnum").textContent = s.total ? t("series.asked", { done: s.done, total: s.total }) : "";
    const meter = stateBox.querySelector(".bar");
    meter.setAttribute("aria-valuemax", String(s.total || 1));
    meter.setAttribute("aria-valuenow", String(s.done));
    meter.firstElementChild.style.setProperty("--p", String(s.total ? s.done / s.total : 0));
  }

  const label = (icon, text) => { const html = `${icon} ${esc(text)}`; if (go.dataset.html !== html) { go.dataset.html = html; go.innerHTML = html; } };

  /* The bar only exists when there is something to decide: a complete series shows no dead button. */
  function updateBar() {
    const { data } = page;
    const running = Boolean(data.search?.running);
    const boxes = [...form.querySelectorAll('input[name="rel"]:checked:not(:disabled)')];
    const vols = boxes.flatMap((b) => b.dataset.vols.split(",").filter(Boolean).map(Number)).filter((n) => n >= 1);
    const size = boxes.reduce((sum, b) => sum + Number(b.dataset.size || 0), 0);
    const complete = data.counts.horizon && data.counts.owned >= data.counts.horizon;
    bar.hidden = !boxes.length && !data.plan.picks.length && !(running && !complete);
    document.body.classList.toggle("has-actionbar", !bar.hidden);
    if (sending) return;
    if (data.search?.wanted) {
      go.disabled = true;
      label(spinner, t("series.wanted"));
      abTitle.textContent = t("series.wantedTitle");
      abSub.textContent = t("series.wantedSub");
      return;
    }
    label(ICON.down, go.dataset.featLabel || t(running ? "series.getAll" : "series.download"));
    abTitle.textContent = boxes.length ? humanVolumes(vols) || tn(boxes.length, "n.release") : t(running ? "series.asking" : "series.noneSelected");
    abSub.textContent = boxes.length ? `${tn(boxes.length, "n.torrent")} · ${fmtSize(size)}` : t(running ? "series.getAllHint" : "series.tickOne");
    go.disabled = !boxes.length && !running;
  }

  patchShelf(main.querySelector("#shelf-box"), first);
  applyStagger(main);
  drawState();
  updateBar();
  wireSynopsis(main);
  features.seriesDrawn(token, first); // hook: request status, "ask" button for members
  ops.seriesDrawn(token, first, query); // hook: interactive search link
  if (first.translating) followTranslation(token, main, () => page.fetch());
  followSearch(token, page);

  main.firstElementChild.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-edition], [data-rlang], [data-refresh]");
    if (!btn) return;
    const { data } = page;
    const qs = new URLSearchParams({ q: query, rlang: data.lang });
    if (btn.dataset.rlang) {
      storageSet(localStorage, "lire:rlang", btn.dataset.rlang);
      qs.set("rlang", btn.dataset.rlang);
    } else if (btn.dataset.edition) qs.set("edition", btn.dataset.edition);
    else {
      qs.set("refresh", "1");
      if (data.variant !== "Standard") qs.set("edition", data.variant);
    }
    const hash = `${seriesHash(sp)}?${qs}`;
    if (location.hash === hash) route(); else location.hash = hash;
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
    go.disabled = true;
    label(spinner, t("series.sending"));
    try {
      if (data.search?.running) { // the best sources may still be on their way: Lire picks them once all answered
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
      grabToast(await api(kinds.grabApi(sp.kind, data.slug ?? sp.ref), { method: "POST", body: { keys, lang: data.lang } }));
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
  queued: { icon: ICON.queue, tone: "idle" },
  paused: { icon: ICON.pause, tone: "idle" },
  error: { icon: ICON.alert, tone: "bad" },
  missing: { icon: ICON.fileX, tone: "bad" },
  done: { icon: ICON.check, tone: "done" },
};

/** The group status hides torrent trouble ("waiting" for a broken torrent): surface the worst item state. */
function groupState(g) {
  if (["done", "importing", "moving", "downloading"].includes(g.status)) return g.status;
  const states = new Set(g.items.map((i) => i.state));
  if (states.has("error")) return "error";
  if (states.has("missing")) return "missing";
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
  const langTag = g.lang && g.lang !== "fr" ? ` <span class="tag">${esc(g.lang === "ja" ? "JP" : g.lang.toUpperCase())}</span>` : "";
  el.dataset.key = dlKey(g);
  el.dataset.tone = tone;
  patch(el, "lead", icon, el.querySelector(".row-lead"));
  patch(el, "title", esc(g.folder) + langTag, el.querySelector(".row-title"));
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
    patch(el, "items", g.items.map((i) => `<div class="row-item"><span>${esc(i.name)}</span>${i.state === "done" ? statusHtml("done")
      : `<span class="tnum">${esc(percent(Math.floor(i.progress * 100)))} ${statusHtml(i.state)}</span>`}</div>`).join(""), details.querySelector(".row-items"));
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
      <div class="page-head"><div><h1 class="page-title">${esc(t("dl.title"))}</h1><p class="dl-summary" id="dl-summary" aria-live="polite"></p></div></div>
      <div id="dl-error"></div>
      <div id="dl">${loadingLine()}</div>
    </div>`, { nav: "downloads" });
  features.downloadsShown(token); // hook: my requests, stuck sources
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
    errBox.innerHTML = "";
    const active = data.groups.filter(isActive);
    const done = data.groups.filter((g) => !isActive(g)).slice(0, 40);
    const speed = active.reduce((s, g) => s + (g.speed || 0), 0);
    summary.innerHTML = active.length
      ? `<span><b>${esc(t("dl.summaryActive", { n: active.length }))}</b></span>${speed ? `<span>${ICON.down.replace("<svg", '<svg width="16" height="16"')} ${esc(fmtSpeed(speed))}</span>` : ""}`
      : esc(data.groups.length ? t("dl.summaryIdle") : "");
    if (!data.groups.length) {
      built = false;
      box.innerHTML = stateHtml({ icon: ICON.down, title: t("dl.nothing"), body: t("dl.nothingHint"), actions: `<a class="btn btn-secondary" href="#/chercher">${ICON.search} ${esc(t("dl.search"))}</a>` });
    } else {
      if (!built) {
        box.innerHTML = `<section id="dl-active"><div class="section-head"><h2>${esc(t("dl.active"))}</h2><span class="count"></span></div><div class="list"></div></section>
          <section id="dl-done" class="section"><div class="section-head"><h2>${esc(t("dl.done"))}</h2><span class="count">${esc(t("dl.doneHint"))}</span></div><div class="list"></div></section>`;
        built = true;
      }
      const a = box.querySelector("#dl-active");
      const d = box.querySelector("#dl-done");
      a.hidden = !active.length;
      d.hidden = !done.length;
      d.classList.toggle("section", Boolean(active.length));
      a.querySelector(".count").textContent = tn(active.length, "n.series");
      syncDlList(a.querySelector(".list"), active);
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

function kavitaLink(url, sameApp) {
  return sameApp ? `href="${esc(url)}"` : `href="${esc(url)}" target="_blank" rel="noopener"`;
}

function progressLabel(p) {
  if (!p || p.status === "new") return t("progress.new");
  if (p.status === "done") return t("progress.done");
  return p.volume ? t("progress.volume", { v: p.volume, page: p.page, pages: p.pages }) : t("progress.page", { page: p.page, pages: p.pages });
}

const langCode = (l) => (l === "ja" ? "JP" : l.toUpperCase());

function libraryCard(s, i, { manage = false } = {}) {
  const pct = s.pages ? Math.min(1, s.read / s.pages) : 0;
  const badge = s.lang ? `<span class="lang-badge"><span aria-hidden="true">${esc(langCode(s.lang))}</span><span class="visually-hidden">${esc(t(`lang.${s.lang}`))}</span></span>` : "";
  const done = s.progress?.status === "done";
  const inner = `<div class="cover"><img src="${esc(s.cover)}" alt="" loading="lazy" decoding="async">${badge}</div>
    <div class="cover-title">${esc(s.name)}</div>
    ${pct > 0 && !done ? `<div class="cover-progress" aria-hidden="true"><span data-p="${pct.toFixed(3)}"></span></div>` : ""}
    <div class="cover-meta">${done ? ICON.check : ""}${esc(progressLabel(s.progress))}</div>`;
  if (manage) {
    return `<div class="cover-link managed" data-i="${Math.min(i, 24)}">${inner}<button class="cover-delete" type="button" data-delete="${s.id}" data-kind="${esc(s.kind || kinds.DEFAULT)}" data-lang="${esc(s.lang || "")}" data-name="${esc(s.name)}" aria-label="${esc(t("lib.deleteLabel", { name: s.name }))}">${ICON.trash}</button></div>`;
  }
  return `<button class="cover-link cover-button" type="button" data-i="${Math.min(i, 24)}" data-open="${s.id}" data-kind="${esc(s.kind || kinds.DEFAULT)}">${inner}</button>`;
}

function volumeName(v) {
  // Kavita files loose chapters and specials under negative or zero volume numbers (-100000): call them specials.
  const special = !v.name || /^-?\d+$/.test(v.name) && Number(v.name) <= 0;
  return v.number !== null && v.number > 0 ? t("detail.volumeN", { n: v.number }) : special ? t("detail.special") : v.name;
}

function volState(v) {
  return v.pages && v.read >= v.pages ? "done" : v.read > 0 ? "reading" : "new";
}

function volStateLabel(v) {
  const s = volState(v);
  return s === "done" ? t("detail.volDone") : s === "reading" ? t("detail.volReading", { page: v.read, pages: v.pages }) : t("detail.volNew");
}

async function loadVolumes(id, box) {
  const grid = box.querySelector(".vol-grid");
  const panel = box.querySelector(".vol-panel");
  const status = box.querySelector(".vol-status");
  let data;
  try {
    data = await api(`/api/library/${id}/volumes`);
  } catch (err) {
    if (err instanceof AuthError) return;
    box.hidden = false;
    showError(status, err, () => { status.innerHTML = ""; loadVolumes(id, box); }, { compact: true });
    return;
  }
  if (!data.volumes.length) return;
  grid.innerHTML = data.volumes.map((v, i) => {
    const state = volState(v);
    const label = v.number !== null && v.number > 0 ? v.number : "HS";
    const bar = state === "reading" ? `<i aria-hidden="true" data-p="${(v.read / v.pages).toFixed(3)}"></i>` : "";
    return `<button type="button" class="vol" data-i="${i}" data-state="${state}" aria-pressed="false" aria-label="${esc(volumeName(v))}, ${esc(volStateLabel(v))}, ${esc(tn(v.pages, "n.page"))}">${esc(String(label))}${bar}</button>`;
  }).join("");
  grid.querySelectorAll("[data-p]").forEach((el) => el.style.setProperty("--p", el.dataset.p));
  box.hidden = false;

  function show(i) {
    const v = data.volumes[i];
    const max = Math.max(1, v.pages);
    grid.querySelectorAll(".vol").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.i === String(i))));
    const start = v.read > 0 && v.read < v.pages ? v.read + 1 : 1;
    panel.innerHTML = `
      <div class="vol-head"><strong>${esc(volumeName(v))}</strong><span class="hint">${esc(volStateLabel(v))}${volState(v) === "reading" ? "" : ` · ${esc(tn(v.pages, "n.page"))}`}</span></div>
      <div class="stepper">
        <button class="btn btn-icon btn-secondary" type="button" data-step="-1" aria-label="${esc(t("detail.prevPage"))}">${ICON.minus}</button>
        <input type="range" min="1" max="${max}" value="${start}" step="1" aria-label="${esc(t("detail.pagePick"))}">
        <button class="btn btn-icon btn-secondary" type="button" data-step="1" aria-label="${esc(t("detail.nextPage"))}">${ICON.plus}</button>
      </div>
      <output class="stepper-out" aria-live="polite">${esc(t("detail.pageOf", { n: start, total: v.pages }))}</output>
      <div class="detail-actions">
        <button class="btn btn-primary" type="button" data-go>${ICON.book} <span>${esc(t("detail.readFrom", { n: start }))}</span></button>
        <button class="btn btn-secondary" type="button" data-start>${esc(t("detail.fromStart"))}</button>
      </div>`;
    panel.hidden = false;
    const range = panel.querySelector("input");
    const out = panel.querySelector("output");
    const goLabel = panel.querySelector("[data-go] span");
    const sync = () => {
      out.textContent = t("detail.pageOf", { n: range.value, total: v.pages });
      goLabel.textContent = t("detail.readFrom", { n: range.value });
    };
    range.addEventListener("input", sync);
    panel.querySelectorAll("[data-step]").forEach((b) => b.addEventListener("click", () => {
      range.value = String(Math.min(max, Math.max(1, Number(range.value) + Number(b.dataset.step))));
      sync();
    }));
    const open = async (page, btn) => {
      btn.disabled = true;
      try {
        const res = await api(`/api/library/${id}/open`, { method: "POST", body: { volumeId: v.volumeId, page } });
        await goReader(res.url);
      } catch (err) {
        if (!(err instanceof AuthError)) toast(errText(err), true);
        btn.disabled = false;
      }
    };
    panel.querySelector("[data-go]").addEventListener("click", (e) => open(Number(range.value), e.currentTarget));
    panel.querySelector("[data-start]").addEventListener("click", (e) => open(1, e.currentTarget));
  }
  grid.addEventListener("click", (event) => {
    const btn = event.target.closest(".vol");
    if (btn) show(Number(btn.dataset.i));
  });
}

let dialogSeq = 0;

async function openDetails(id, kind = kinds.DEFAULT) {
  const token = renderToken;
  const titleId = `dlg-${++dialogSeq}`;
  const dialog = document.createElement("dialog");
  dialog.className = "sheet sheet-detail";
  dialog.setAttribute("aria-labelledby", titleId);
  dialog.innerHTML = `<div class="detail"><h2 class="visually-hidden" id="${titleId}">${esc(t("common.loading"))}</h2>${loadingLine()}</div>`;
  document.body.append(dialog);
  dialog.addEventListener("close", () => dialog.remove(), { once: true });
  dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
  dialog.showModal();
  const fetcher = () => api(`/api/library/${id}/details?kind=${encodeURIComponent(kind)}`);
  try {
    const d = await fetcher();
    const p = d.progress;
    const where = p.status === "reading"
      ? (p.volume ? t("detail.where", { page: p.page, v: p.volume }) : t("detail.wherePage", { page: p.page }))
      : t(p.status === "done" ? "detail.allRead" : "detail.notStarted");
    const action = t(p.status === "reading" ? "detail.resume" : p.status === "done" ? "detail.reread" : "detail.start");
    const facts = [d.authors?.join(", "), d.year, statusLabel(d.status), d.volumes ? tn(d.volumes, "n.volumePublished") : null].filter(Boolean);
    const pct = p.pages ? Math.min(1, p.page / p.pages) : 0;
    dialog.innerHTML = `
      <div class="detail">
        <button class="btn btn-icon detail-close" type="button" aria-label="${esc(t("common.close"))}">${ICON.x}</button>
        <div class="detail-cover cover"><img src="${esc(d.cover)}" alt=""></div>
        <div class="detail-body">
          <h2 id="${titleId}">${esc(d.title)}</h2>
          ${d.title !== d.name ? `<p class="series-sub">${esc(d.name)}</p>` : ""}
          ${facts.length ? `<p class="facts">${facts.map((f) => `<span>${esc(f)}</span>`).join("")}</p>` : ""}
          <div class="detail-progress">
            <strong>${esc(where)}</strong>
            ${p.status === "reading" ? `<div class="bar" role="progressbar" aria-label="${esc(where)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(pct * 100)}"><span data-p="${pct}"></span></div>` : ""}
            <div class="detail-actions">
              ${p.read_url ? `<a class="btn btn-primary" href="${esc(p.read_url)}">${ICON.book} ${esc(action)}</a>` : ""}
              <a class="btn btn-secondary" href="${esc(d.url)}">${ICON.open} ${esc(t("detail.kavita"))}</a>
              ${d.listen ? `<a class="btn btn-secondary" href="${esc(d.listen.url)}" target="_blank" rel="noopener">${ICON.headphones} ${esc(t("bk.listenAudio"))}</a>` : ""}
              ${p.status !== "new" ? `<button class="btn btn-quiet" type="button" data-reset>${esc(t("progress.resetShort"))}</button>` : ""}
            </div>
          </div>
          <section class="vol-picker" aria-labelledby="h-vols-${titleId}" hidden>
            <h3 class="block-title" id="h-vols-${titleId}">${esc(t("detail.volumes"))} <small>${esc(t("detail.pickVolume"))}</small></h3>
            <div class="vol-status"></div>
            <div class="vol-grid" role="group" aria-labelledby="h-vols-${titleId}"></div>
            <div class="vol-legend" aria-hidden="true"><span><i></i>${esc(t("detail.volNew"))}</span><span><i data-state="reading"></i>${esc(t("detail.volReadingShort"))}</span><span><i data-state="done"></i>${esc(t("detail.volDone"))}</span></div>
            <div class="vol-panel" hidden></div>
          </section>
          ${d.synopsis ? `<p class="synopsis detail-synopsis" lang="${esc(d.synopsis_lang)}">${esc(d.synopsis)}</p>
            <p class="translating hint" ${d.translating ? "" : "hidden"}>${spinner}${esc(t("series.translating"))}</p>` : ""}
        </div>
      </div>`;
    applyStagger(dialog);
    dialog.querySelector(".detail-close").addEventListener("click", () => dialog.close());
    dialog.querySelector("[data-reset]")?.addEventListener("click", async () => {
      if (!(await resetProgress(id, d.name))) return;
      dialog.close();
      if (token === renderToken) route();
    });
    if (d.translating) followTranslation(token, dialog, fetcher);
    loadVolumes(id, dialog.querySelector(".vol-picker"));
  } catch (err) {
    if (err instanceof AuthError) { dialog.close(); return; }
    dialog.innerHTML = `<div class="sheet-body"><h2 class="visually-hidden" id="${titleId}">${esc(t("err.title"))}</h2>${errorState(err, { retry: false, extra: `<button class="btn" type="button" data-close>${esc(t("common.close"))}</button>` })}</div>`;
    dialog.querySelector("[data-close]").addEventListener("click", () => dialog.close());
  }
}

document.addEventListener("click", (event) => {
  const card = event.target.closest("[data-open]");
  if (card) openDetails(card.dataset.open, card.dataset.kind || kinds.DEFAULT);
});

function confirmDialog({ title, body, confirm, danger = false }) {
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
          <button class="btn btn-secondary" value="cancel" type="submit">${esc(t("common.cancel"))}</button>
          <button class="btn ${danger ? "btn-danger" : "btn-primary"}" value="ok" type="submit">${esc(confirm)}</button>
        </div>
      </form>`;
    document.body.append(dialog);
    dialog.addEventListener("close", () => {
      resolve(dialog.returnValue === "ok");
      dialog.remove();
    }, { once: true });
    dialog.showModal();
    dialog.querySelector('[value="cancel"]').focus();
  });
}

/** A Continue card of an audiobook being listened to: the time left, opens its Audiobookshelf page. Progress is
 * Audiobookshelf's: no remove button here. */
function listenCard(s, i) {
  const left = s.seconds_left ? t("bk.listenLeft", { time: listenTime(s.seconds_left) }) : t("bk.audiobook");
  const label = `${t("bk.audiobook")} · ${left}`;
  return `<div class="continue-item" data-i="${i}"><a class="resume" href="${esc(s.url)}" target="_blank" rel="noopener" aria-label="${esc(t("bk.listen"))} ${esc(s.name)}, ${esc(label)}">
    <div class="cover"><img src="${esc(s.cover)}" alt="" loading="lazy" decoding="async"></div>
    <span class="resume-body"><strong>${esc(s.name)}</strong><span class="resume-kind">${ICON.headphones}<span>${esc(label)}</span></span>
      <span class="cover-progress" aria-hidden="true"><span data-p="${(s.ratio || 0).toFixed(3)}"></span></span>
      <span class="resume-go">${esc(t("bk.listen"))}${ICON.arrow}</span></span></a></div>`;
}

function listenTime(seconds) {
  const h = Math.floor(seconds / 3600);
  const m = Math.round((seconds % 3600) / 60);
  return h ? t("bk.hours", { h, m: String(m).padStart(2, "0") }) : t("bk.minutes", { m: Math.max(1, m) });
}

function continueCard(s, i) {
  if (s.listen) return listenCard(s, i);
  const pct = s.pages ? Math.min(1, s.read / s.pages) : 0;
  const label = progressLabel(s.progress);
  const body = `<div class="cover"><img src="${esc(s.cover)}" alt="" loading="lazy" decoding="async"></div>
    <span class="resume-body"><strong>${esc(s.name)}</strong><span>${esc(label)}</span>
      <span class="cover-progress" aria-hidden="true"><span data-p="${pct.toFixed(3)}"></span></span>
      <span class="resume-go">${esc(t("detail.resume"))}${ICON.arrow}</span></span>`;
  const open = s.progress?.read_url
    ? `<a class="resume" href="${esc(s.progress.read_url)}" aria-label="${esc(t("detail.resume"))} ${esc(s.name)}, ${esc(label)}">${body}</a>`
    : `<button class="resume" type="button" data-open="${s.id}" data-kind="${esc(s.kind)}" aria-label="${esc(s.name)}, ${esc(label)}">${body}</button>`;
  return `<div class="continue-item" data-i="${i}">${open}<button class="btn btn-icon btn-quiet continue-remove" type="button" data-unread="${s.id}" data-name="${esc(s.name)}" aria-label="${esc(t("progress.resetTitle", { name: s.name }))}">${ICON.x}</button></div>`;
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

async function loadContinue(token, box) {
  try {
    const data = await api("/api/continue");
    if (token !== renderToken || !data.series.length) return;
    box.innerHTML = `<div class="section-head"><h2 id="h-continue">${esc(t("lib.continue"))}</h2></div><div class="rail continue-rail">${data.series.map(continueCard).join("")}</div>`;
    box.hidden = false;
    applyStagger(box);
    box.onclick = async (event) => {
      const btn = event.target.closest("[data-unread]");
      if (!btn || !(await resetProgress(btn.dataset.unread, btn.dataset.name))) return;
      btn.closest(".continue-item").remove();
      if (!box.querySelector(".continue-item")) box.hidden = true;
    };
  } catch { /* reading progress is a bonus, the library below reports its own errors */ }
}

async function renderLibrary(token, { manage = false, kind = kinds.DEFAULT } = {}) {
  const tabs = `<nav class="seg" aria-label="${esc(t("home.kind"))}">
    ${kinds.TABS.map((k) => `<a href="#/${k.type ? `?type=${k.type}` : ""}"${k.name === kind ? ' aria-current="page"' : ""}>${esc(t(k.label))}</a>`).join("\n    ")}</nav>`;
  setView(`<div class="page">
      <section class="section continue" id="lib-continue" aria-labelledby="h-continue" hidden></section>
      <div class="page-head"><div><h1 class="page-title">${esc(t("lib.title"))}</h1><p class="page-sub" id="lib-hint"></p></div></div>
      <div class="lib-bar">${tabs}<div id="lib-tools"></div></div>
      <div class="banner" id="lib-link" hidden></div>
      <div class="banner banner-live" id="lib-importing" role="status" hidden></div>
      <div id="lib" class="lib-grid">${loadingLine()}</div>
    </div>`, { nav: "library" });
  features.libraryShown(token, kind); // hook: reading stats (of this kind), filters
  segScroll(main.querySelector(".lib-bar .seg"));
  Promise.all([linkKavitaFromSession(), linkKomgaFromSession()]).then(() => {
    const note = main.querySelector("#lib-link");
    const komga = me.reader?.name === "komga";
    const linked = komga ? me.reader.linked : me.kavitaLinked;
    if (!note || linked || token !== renderToken) return;
    const href = komga ? (me.reader.sso || `${me.reader.web}/`) : "/kavita/";
    note.innerHTML = `${ICON.book}<p>${esc(t("lib.linkKavita"))}</p><a class="btn btn-small btn-secondary" href="${esc(href)}">${esc(t("lib.openKavita"))}</a>`;
    note.hidden = false;
  });
  const box = main.querySelector("#lib");
  const tools = main.querySelector("#lib-tools");
  const hint = main.querySelector("#lib-hint");
  const notice = main.querySelector("#lib-importing");
  let data = { series: [], can_delete: false };
  let signature = null;

  function draw() {
    hint.textContent = data.series.length ? `${tn(data.series.length, kinds.libKey(kind, "count"))} · ${t(kinds.libKey(kind, manage ? "manageHint" : "hint"))}` : "";
    tools.innerHTML = data.can_delete && data.series.length
      ? `<button class="btn${manage ? " btn-on" : ""}" type="button" id="manage" aria-pressed="${manage}">${manage ? ICON.check : ICON.trash} <span class="btn-label">${esc(t(manage ? "lib.doneManaging" : "lib.manage"))}</span></button>`
      : "";
    box.innerHTML = data.series.length
      ? `<div class="covers stagger">${data.series.map((s, i) => libraryCard(s, i, { manage })).join("")}</div>`
      : stateHtml({ title: t(kinds.libKey(kind, "empty")), body: t(kinds.libKey(kind, "emptyHint")), actions: `<a class="btn btn-secondary" href="#/chercher">${ICON.search} ${esc(t("dl.search"))}</a><a class="btn btn-quiet" href="#/importer">${esc(t("imp.nav"))}</a>` });
    applyStagger(box);
    features.libraryDrawn({ box, data }); // hook: filters and search
    tools.querySelector("#manage")?.addEventListener("click", () => { manage = !manage; draw(); });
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
    lib.series.forEach((s) => { s.kind = kind; });
    const importing = dls.groups.filter((g) => g.status === "importing" && g.kind === kind).map((g) => g.folder);
    notice.hidden = !importing.length;
    notice.innerHTML = importing.length ? `${spinner}<p>${esc(t(kinds.libKey(kind, "importing"), { names: importing.join(", ") }))}</p>` : "";
    const next = lib.series.map((s) => `${s.id}:${s.read}:${s.cover}`).join("|");
    data = lib;
    if (next !== signature && !(manage && signature)) {
      signature = next;
      draw();
    }
    return importing.length ? 15000 : null;
  }

  const continueBox = main.querySelector("#lib-continue");
  loadContinue(token, continueBox).then(() => features.continueDrawn(token, continueBox)); // hook: next volume

  box.addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-delete]");
    if (!btn) return;
    const id = btn.dataset.delete;
    const name = btn.dataset.name;
    const ok = await confirmDialog({ title: t("lib.deleteTitle", { name }), body: t(kinds.libKey(kind, "deleteBody")), confirm: t("common.delete"), danger: true });
    if (!ok) return;
    btn.disabled = true;
    btn.innerHTML = spinner;
    try {
      const res = await api(`/api/admin/library/${id}?${new URLSearchParams({ kind: btn.dataset.kind || kinds.DEFAULT, lang: btn.dataset.lang || "" })}`, { method: "DELETE" });
      toast(res.freed ? t("lib.deletedFreed", { name: res.name, size: fmtSize(res.freed) }) : t("lib.deleted", { name: res.name }));
      data.series = data.series.filter((s) => String(s.id) !== id);
      draw();
    } catch (err) {
      if (err instanceof AuthError) return;
      toast(errText(err), true);
      btn.disabled = false;
      btn.innerHTML = ICON.trash;
    }
  });
  const first = await load();
  if (first) poll(token, first, load);
}

/* ---------- Accounts (admin) ---------- */

async function renderAccounts(token) {
  setView(`
    <div class="page">
      <div class="page-head"><div><h1 class="page-title">${esc(t("acc.title"))}</h1><p class="page-sub">${esc(t("acc.hint"))}</p></div></div>
      <form class="add-user" id="add-user" autocomplete="off">
        <label class="visually-hidden" for="new-user">${esc(t("acc.newLabel"))}</label>
        <input class="input" id="new-user" placeholder="${esc(t("acc.newPlaceholder"))}" autocapitalize="none" autocorrect="off" spellcheck="false" maxlength="31" required>
        <button class="btn btn-primary" type="submit">${ICON.plus} ${esc(t("acc.create"))}</button>
      </form>
      <div id="new-cred" aria-live="polite"></div>
      <section id="users" class="section">${loadingLine()}</section>
    </div>`, { nav: "accounts" });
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
        await api(`/api/admin/users/${remove.dataset.remove}`, { method: "DELETE" });
        toast(t("acc.removed", { name }));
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
features.init({ // hook: helpers handed to features.js
  api, esc, t, tn, num, percent, toast, confirmDialog, setView, loadingLine, applyStagger, humanVolumes, fmtSize, relTime,
  refreshBadge, spinner, ICON, AuthError, me, token: () => renderToken, errText, stateHtml, statusHtml,
  setCount: nav.setCount, goReader,
});
servarr.init({ // hook: helpers handed to servarr.js
  api, esc, t, tn, toast, confirmDialog, setView, loadingLine, applyStagger, humanVolumes, relTime, spinner, ICON, AuthError,
  me, token: () => renderToken, errText, stateHtml, showError, coverHtml, backLink, settingsTabs: ops.settingsTabs,
});
books.init({ // hook: helpers handed to books.js
  api, esc, t, tn, toast, setView, loadingLine, applyStagger, fmtSize, spinner, ICON, AuthError, me, token: () => renderToken,
  errText, stateHtml, showError, partialBanner, coverHtml, backLink, synopsisHtml, wireSynopsis, refreshBadge,
  main: () => main, storageGet: (key) => storageGet(localStorage, key),
});
ops.init({ // hook: helpers handed to ops.js
  api, esc, t, tn, num, percent, toast, confirmDialog, setView, loadingLine, applyStagger, humanVolumes, fmtSize, fmtSpeed, fmtEta,
  refreshBadge, spinner, ICON, AuthError, me, token: () => renderToken, errText, stateHtml, showError, poll, backLink, has,
});
magazines.init({ // hook: helpers handed to magazines.js
  api, esc, t, tn, has, toast, setView, loadingLine, applyStagger, fmtSize, ICON, AuthError, token: () => renderToken,
  errText, stateHtml, showError, backLink, main: () => main,
});
document.getElementById("lang").addEventListener("click", switchLang);
document.getElementById("menu-reader").addEventListener("click", (event) => {
  const btn = event.target.closest("[data-reader]");
  if (btn) chooseReader(btn.dataset.reader);
});
document.addEventListener("click", (event) => { // a Komga link under Lire's domain: refresh its session first
  const link = event.target.closest('a[href^="/komga/"]');
  if (!link || !me.reader?.sso || event.metaKey || event.ctrlKey || event.shiftKey || event.button) return;
  event.preventDefault();
  goReader(link.getAttribute("href"));
});
window.addEventListener("hashchange", route);
document.addEventListener("error", (event) => {
  const img = event.target;
  if (!(img instanceof HTMLImageElement) || img.dataset.failed || !img.closest(".cover")) return;
  img.dataset.failed = "1";
  const fallback = document.createElement("span");
  fallback.className = "cover-fallback";
  fallback.textContent = img.closest(".cover-link, .resume")?.querySelector(".cover-title, strong")?.textContent || "";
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
(async () => {
  try {
    if (!(await loadSession())) return renderLogin();
  } catch {
    return renderLogin();
  }
  if (new URLSearchParams(location.search).has("signed")) history.replaceState(history.state, "", location.pathname + location.hash);
  await Promise.all([linkKavitaFromSession(), linkKomgaFromSession()]);
  if (await ops.loadUi(setLang)) { translateDom(); syncLangButton(); } // hook: Settings > UI default language
  route();
  refreshBadge();
  setInterval(() => { if (!document.hidden) refreshBadge(); }, 30000);
})();

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {}));
}
