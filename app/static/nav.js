// The navigation, one list for everyone. Admins get the whole of it, Sonarr style: a sidebar from 700 px, a bottom
// tab bar with a "Plus" menu on phones. Members get the short list: top bar links, the same tab bar on phones.
// app.js calls build() once the session is known (and after a language change) and mark() on every view.
import { t } from "./i18n.js?v=19";
import { ICON } from "./ops-core.js?v=19";

// `tab` keeps an entry in the phone tab bar (four at most, the rest goes under "Plus"); `badge` names the count
// it carries: "dl" downloads in progress, "req" requests waiting for an admin.
const IMPORT_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 13v5a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-5M4 13l2.5-7h11l2.5 7M4 13h4.5l1 2h5l1-2H20M12 5v6m0 0-2.5-2.5M12 11l2.5-2.5"/></svg>';
const NAV = [
  { id: "library", href: "#/", label: "nav.library", icon: ICON.books, tab: true },
  { id: "home", href: "#/chercher", label: "nav.search", icon: ICON.search, tab: true },
  { id: "monitored", href: "#/series", label: "nav.series", icon: ICON.bookmark, tab: true, admin: true },
  { id: "calendar", href: "#/calendrier", label: "nav.calendar", icon: ICON.calendar, admin: true },
  { id: "activity", href: "#/activite", label: "nav.activity", icon: ICON.activity, tab: true, badge: "dl", admin: true },
  { id: "wanted", href: "#/manquants", label: "nav.wanted", icon: ICON.alert, admin: true },
  { id: "manualimport", href: "#/import-manuel", label: "nav.manualImport", icon: IMPORT_ICON, admin: true },
  { id: "downloads", href: "#/telechargements", label: "nav.requests", icon: ICON.get, tab: true, badge: "dl", member: true },
  { id: "approvals", href: "#/approbations", label: "feat.appr.nav", icon: ICON.shield, badge: "req", admin: true },
  { id: "settings", href: "#/reglages", label: "nav.settings", icon: ICON.settings, admin: true },
  { id: "system", href: "#/systeme", label: "nav.system", icon: ICON.system, admin: true },
  { id: "accounts", href: "#/comptes", label: "nav.accounts", icon: ICON.users, admin: true },
];
const counts = { dl: 0, req: 0 };
let items = [];
let current = "";

const esc = (v) => String(v).replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[ch]);

function link(item, cls) {
  const badge = item.badge ? `<span class="badge" data-badge="${item.badge}" hidden></span>` : "";
  return `<a href="${item.href}" data-nav="${item.id}" class="${cls}">${item.icon}<span>${esc(t(item.label))}</span>${badge}</a>`;
}

/** Draw the navigation for this role: top bar links (members), sidebar (admins), tab bar and its "Plus" menu. */
export function build(role) {
  const admin = role === "admin";
  items = NAV.filter((x) => (admin ? !x.member : !x.admin));
  const tabs = items.filter((x) => x.tab).slice(0, 4);
  const rest = items.filter((x) => !tabs.includes(x));
  document.body.classList.toggle("ops-admin", admin);
  document.querySelector(".topbar .nav").innerHTML = items.map((x) => link(x, "")).join("");
  const side = document.getElementById("side");
  side.setAttribute("aria-label", t("nav.sections"));
  side.innerHTML = admin ? items.map((x) => link(x, "ops-side-link")).join("") : "";
  const more = rest.length ? `<button type="button" class="ops-more" id="nav-more" popovertarget="nav-more-menu" aria-haspopup="menu">${ICON.more}<span>${esc(t("nav.more"))}</span><span class="badge" data-badge="more" hidden></span></button>` : "";
  document.getElementById("tabbar").innerHTML = tabs.map((x) => link(x, "")).join("") + more;
  const menu = document.getElementById("nav-more-menu");
  menu.setAttribute("aria-label", t("nav.more"));
  menu.innerHTML = rest.map((x) => link(x, "menu-item")).join("");
  mark(current);
  for (const name of Object.keys(counts)) setCount(name, counts[name]);
}

/** Mark the current section everywhere it is listed ("Plus" stands for the entries of its menu). */
export function mark(id) {
  current = id;
  for (const a of document.querySelectorAll("[data-nav]")) {
    if (a.dataset.nav === id) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  const more = document.getElementById("nav-more");
  if (!more) return;
  if (document.querySelector(`#nav-more-menu [data-nav="${id}"]`)) more.setAttribute("aria-current", "page");
  else more.removeAttribute("aria-current");
}

/** Show a count on the entries that carry it; "Plus" shows the one of the entries it hides. */
export function setCount(name, n, label = "") {
  counts[name] = n;
  for (const b of document.querySelectorAll(`[data-badge="${name}"]`)) {
    b.hidden = !n;
    b.textContent = n ? String(n) : "";
    if (label) b.setAttribute("aria-label", label);
  }
  const hidden = [...document.querySelectorAll("#nav-more-menu [data-badge]")].reduce((sum, b) => sum + (counts[b.dataset.badge] || 0), 0);
  const more = document.querySelector('[data-badge="more"]');
  if (more) {
    more.hidden = !hidden;
    more.textContent = hidden ? String(hidden) : "";
  }
}

document.addEventListener("click", (event) => {
  if (event.target.closest("#nav-more-menu a")) document.getElementById("nav-more-menu").hidePopover();
});
