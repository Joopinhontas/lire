// The navigation: four entries at most, the same on every screen. A pill in the top bar, a tab bar on phones.
// Every other page belongs to one of them (AREA) and is reached from it.
// app.js calls build() once the session is known (and after a language change) and mark() on every view.
import { t } from "./i18n.js?v=40";
import { ICON } from "./ops-core.js?v=40";

// `badge` lists the counts an entry carries: "dl" downloads in progress, "req" requests waiting for an admin,
// "upd" a new version of Lire.
const NAV = [
  { id: "library", href: "#/", label: "nav.library", icon: ICON.books, kind: true },
  { id: "search", href: "#/chercher", label: "nav.search", icon: ICON.search, kind: true },
  { id: "activity", href: "#/activite", label: "nav.activity", icon: ICON.activity, badge: ["dl", "req"], admin: true },
  { id: "activity", href: "#/telechargements", label: "nav.requests", icon: ICON.get, badge: ["dl"], member: true },
  { id: "settings", href: "#/reglages", label: "nav.settings", icon: ICON.settings, badge: ["upd"], admin: true },
];
/** The entry each section of the app lives under (setView names the section). */
const AREA = { home: "search", monitored: "library", import: "library", anilist: "library", paper: "library", calendar: "activity", wanted: "activity",
  downloads: "activity", approvals: "activity", system: "settings", accounts: "settings" };
const counts = { dl: 0, req: 0, upd: 0 };
const labels = {};
let current = "";

const esc = (v) => String(v).replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[ch]);

let kindType = "";
const hrefOf = (item) => (item.kind && kindType ? `${item.href}?type=${kindType}` : item.href);

function link(item) {
  const badge = item.badge ? `<span class="badge" data-badge="${item.badge.join(" ")}" hidden></span>` : "";
  return `<a href="${hrefOf(item)}" data-nav="${item.id}">${item.icon}<span>${esc(t(item.label))}</span>${badge}</a>`;
}

/** Draw the navigation for this role, in the top bar and in the phone tab bar. */
export function build(role) {
  const admin = role === "admin";
  const html = NAV.filter((x) => (admin ? !x.member : !x.admin)).map(link).join("");
  document.querySelector(".topbar .nav").innerHTML = html;
  document.getElementById("tabbar").innerHTML = html;
  mark(current);
  drawCounts();
}

/** Library and Search open on the kind somebody was looking at (its ?type=, "" for the default one). */
export function keepKind(type) {
  kindType = type;
  for (const item of NAV) {
    if (!item.kind) continue;
    for (const a of document.querySelectorAll(`[data-nav="${item.id}"]`)) a.setAttribute("href", hrefOf(item));
  }
}

/** Mark the entry the current section belongs to. */
export function mark(section) {
  current = section;
  const id = AREA[section] || section;
  for (const a of document.querySelectorAll("[data-nav]")) {
    if (a.dataset.nav === id) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
}

function drawCounts() {
  for (const b of document.querySelectorAll("[data-badge]")) {
    const names = b.dataset.badge.split(" "), n = names.reduce((sum, x) => sum + counts[x], 0);
    b.hidden = !n;
    b.textContent = n ? String(n) : "";
    const said = names.map((x) => counts[x] && labels[x]).filter(Boolean).join(", ");
    if (said) b.title = said;
    else b.removeAttribute("title");
  }
}

/** Show a count on the entry that carries it. `label` says what is counted. */
export function setCount(name, n, label = "") {
  counts[name] = n;
  labels[name] = label;
  drawCounts();
}
