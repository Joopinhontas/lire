// Operations side for admins, Sonarr style: Activity (queue, history, blocklist), interactive search, Settings,
// System, and the admin navigation (sidebar from 700 px, bottom tab bar with a "Plus" menu below).
// app.js hands over its helpers through init() and calls owns()/render()/routed()/seriesDrawn().
//
// Other pages plug into the admin navigation with registerNav({ id, href, label, icon, order, tab }):
// order 10 library, 20 search, 30 calendar, 40 activity, 50 wanted, 60 downloads, 70 settings, 80 system.
// `label` is an i18n key, `icon` an <svg> string, `tab: true` keeps it in the phone tab bar (four at most).
import { extend } from "./i18n.js?v=18";
import STRINGS from "./ops-i18n.js?v=18";
import { h, ICON, fmtDate, ui } from "./ops-core.js?v=18";
import * as activity from "./ops-activity.js?v=18";
import * as search from "./ops-search.js?v=18";
import * as settingsPage from "./ops-settings.js?v=18";
import * as systemPage from "./ops-system.js?v=18";

extend(STRINGS);
export { fmtDate, ui }; // for other pages: dates in the chosen format, first day of the week

const NAV = [
  { id: "library", href: "#/", label: "nav.library", icon: ICON.books, order: 10, tab: true },
  { id: "home", href: "#/chercher", label: "nav.search", icon: ICON.search, order: 20, tab: true },
  { id: "activity", href: "#/activite", label: "ops.nav.activity", icon: ICON.activity, order: 40, tab: true, badge: true },
  { id: "downloads", href: "#/telechargements", label: "nav.downloads", icon: ICON.get, order: 60 },
  { id: "approvals", href: "#/approbations", label: "feat.appr.nav", icon: ICON.shield, order: 65 },
  { id: "settings", href: "#/reglages", label: "ops.nav.settings", icon: ICON.settings, order: 70 },
  { id: "system", href: "#/systeme", label: "ops.nav.system", icon: ICON.system, order: 80 },
  { id: "accounts", href: "#/comptes", label: "nav.accounts", icon: ICON.users, order: 90 },
];
const ROUTES = { activite: activity, manuel: search, reglages: settingsPage, systeme: systemPage };
let built = "";       // language the admin navigation was built in
let memberTabs = null; // the original tab bar, given back if a member signs in afterwards

export function registerNav(item) {
  const at = NAV.findIndex((x) => x.id === item.id);
  if (at >= 0) NAV.splice(at, 1);
  NAV.push(item);
  NAV.sort((a, b) => a.order - b.order);
  if (built) buildNav();
}

export function init(helpers) {
  Object.assign(h, helpers);
}

/** Routes this module draws. The interactive search is open to everyone (members' grabs become requests). */
export const owns = (first) => Boolean(ROUTES[first]) && (first === "manuel" || h.me.role === "admin");

export function render(token, parts, params) {
  return ROUTES[parts[0]].render(token, parts, params);
}

const slugOf = (href) => href.replace(/^#\/?/, "").split(/[/?]/)[0];

function navLink(item, cls) {
  return `<a href="${item.href}" data-nav="${item.id}" class="${cls}">${item.icon}<span>${h.esc(h.t(item.label))}</span>${item.badge ? '<span class="badge dl-badge" hidden></span>' : ""}</a>`;
}

function buildNav() {
  built = document.documentElement.lang;
  memberTabs ??= document.getElementById("tabbar").innerHTML;
  document.body.classList.add("ops-admin");
  let side = document.getElementById("ops-side");
  if (!side) {
    document.getElementById("topbar").insertAdjacentHTML("afterend", `<nav class="ops-side" id="ops-side" aria-label="${h.esc(h.t("ops.nav.label"))}"></nav>`);
    side = document.getElementById("ops-side");
  }
  side.innerHTML = NAV.map((item) => navLink(item, "ops-side-link")).join("");
  const tabs = NAV.filter((x) => x.tab).slice(0, 4);
  const rest = NAV.filter((x) => !tabs.includes(x));
  const bar = document.getElementById("tabbar");
  bar.innerHTML = tabs.map((item) => navLink(item, "")).join("") + `
    <button type="button" class="ops-more" id="ops-more" popovertarget="ops-more-menu" aria-haspopup="menu">${ICON.more}<span>${h.esc(h.t("ops.nav.more"))}</span></button>`;
  let menu = document.getElementById("ops-more-menu");
  if (!menu) {
    document.body.insertAdjacentHTML("beforeend", `<div class="menu ops-more-menu" id="ops-more-menu" popover aria-label="${h.esc(h.t("ops.nav.more"))}"></div>`);
    menu = document.getElementById("ops-more-menu");
    menu.addEventListener("click", (event) => { if (event.target.closest("a")) menu.hidePopover(); });
  }
  menu.innerHTML = rest.map((item) => navLink(item, "menu-item")).join("");
  h.refreshBadge();
}

/** Hook: every route change. Builds the admin navigation once, marks the current entry everywhere. */
export function routed(parts = []) {
  if (h.me.role !== "admin") {
    if (built) { // a member signed in on the same page: plain navigation again
      built = "";
      document.body.classList.remove("ops-admin");
      document.getElementById("tabbar").innerHTML = memberTabs;
    }
    return;
  }
  if (built !== document.documentElement.lang) buildNav();
  const slug = parts[0] || "";
  const current = NAV.find((x) => slugOf(x.href) === slug);
  if (!current && ["serie", "bd", "manuel"].includes(slug)) return; // series pages keep the last section
  const more = document.getElementById("ops-more");
  const inMenu = current && !NAV.filter((x) => x.tab).slice(0, 4).includes(current);
  if (inMenu) more.setAttribute("aria-current", "page");
  else more.removeAttribute("aria-current");
}

/** Hook: the series page is drawn. Adds "Recherche manuelle" next to the other series actions. */
export function seriesDrawn(token, data, query) {
  const actions = document.querySelector(".series-actions");
  if (!actions || actions.querySelector("[data-manual]")) return;
  const qs = new URLSearchParams({ kind: data.kind, ref: data.kind === "comics" ? data.slug : data.card.id, q: query || "", rlang: data.lang });
  actions.querySelector("[data-refresh]")?.insertAdjacentHTML("beforebegin",
    `<a class="btn btn-quiet" href="#/manuel?${h.esc(qs)}" data-manual>${ICON.search} ${h.esc(h.t("ops.r.open"))}</a>`);
}

/** Display preferences from Settings > UI: date format, first day of week, default language. */
export async function loadUi(setLang) {
  try {
    Object.assign(ui, await h.api("/api/ui-settings"));
  } catch { return false; }
  let saved = "";
  try { saved = localStorage.getItem("lire:lang") || ""; } catch { /* private mode */ }
  if (!saved && ui.language && ui.language !== document.documentElement.lang) {
    setLang(ui.language);
    return true; // the caller redraws in the new language
  }
  return false;
}
