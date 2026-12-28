// Monitored series, Sonarr style: series index (posters or table, filters, bulk edit), series detail with one row
// per volume, Wanted (missing and cutoff unmet), calendar with an iCal feed, quality and release profiles.
// app.js hands over its helpers through init() and routes #/series, #/manquants, #/calendrier and #/profils here
// (profiles are a page of Settings).
// Strings live in servarr-i18n.js.
import { locale, t } from "./i18n.js?v=35";
import { activityTabs, activityTitle } from "./activity-tabs.js?v=35";
import * as kinds from "./kinds.js?v=35";
import { settingsPage } from "./settings-frame.js?v=35";

let c = null; // helpers from app.js: api, esc, t, toast, setView, ...

export const ROUTES = ["series", "manquants", "calendrier", "profils"];


const svg = (body, extra = "") => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"${extra}>${body}</svg>`;
const ICON = {
  bellOff: svg('<path d="M6 16V11a6 6 0 0 1 9.3-5M18 11v5l1.5 2H8M10 20a2 2 0 0 0 4 0M4 4l16 16"/>'),
  up: svg('<path d="M12 19V5m0 0-6 6m6-6 6 6"/>'),
  upgrade: svg('<path d="M12 20V9m0 0-4.5 4.5M12 9l4.5 4.5M5 4h14"/>'),
  grid: svg('<path d="M4 4h6v7H4zM14 4h6v7h-6zM4 15h6v5H4zM14 15h6v5h-6z"/>'),
  table: svg('<path d="M4 6h16M4 12h16M4 18h16"/>'),
  left: svg('<path d="M15 5l-7 7 7 7"/>'),
  right: svg('<path d="m9 5 7 7-7 7"/>'),
  cal: svg('<rect x="4" y="5.5" width="16" height="14.5" rx="1.5"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4"/>'),
  copy: svg('<rect x="8.5" y="8.5" width="11" height="11" rx="1.5"/><path d="M15.5 8.5V5.5a1 1 0 0 0-1-1h-9a1 1 0 0 0-1 1v9a1 1 0 0 0 1 1h3"/>'),
  sliders: svg('<path d="M5 7h9M18 7h1M5 17h3M12 17h7"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>'),
};
const VSTATE = () => ({
  downloaded: { icon: c.ICON.check, tone: "done" },
  downloading: { icon: c.ICON.down, tone: "live" },
  unreleased: { icon: c.ICON.clock, tone: "idle" },
  unmonitored: { icon: ICON.bellOff, tone: "idle" },
  missing: { icon: c.ICON.alert, tone: "bad" },
});

export function init(helpers) {
  c = helpers;
}

const esc = (v) => c.esc(v);
const fmtDate = (iso, opts = { day: "numeric", month: "long", year: "numeric" }) =>
  new Date(`${iso}T12:00:00`).toLocaleDateString(locale(), opts);
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const fold = (x) => String(x || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const langTag = (l) => (l && l !== "fr" ? `<span class="tag">${esc(l === "ja" ? "JP" : l.toUpperCase())}</span>` : "");
const isAdmin = () => c.me.role === "admin";

function stateHtml(state) {
  const st = VSTATE()[state] || VSTATE().missing;
  return `<span class="status" data-tone="${st.tone}">${st.icon}${esc(c.t(`srv.state.${state}`))}</span>`;
}

function monitorHtml(on) {
  return `<span class="status srv-mon" data-tone="${on ? "live" : "idle"}">${on ? c.ICON.bell : ICON.bellOff}${esc(c.t(on ? "srv.monitored" : "srv.unmonitored"))}</span>`;
}

function page(title, sub = "", tabs = "") {
  return `<div class="page srv">
    <div class="page-head srv-head"><div><h1 class="page-title">${esc(title)}</h1>${sub}</div>${tabs}</div>
    <div id="srv-body">${c.loadingLine()}</div></div>`;
}

function fail(token, err, retry) {
  if (err instanceof c.AuthError || token !== c.token()) return;
  const box = document.getElementById("srv-body") || document.getElementById("ops-body"); // profiles sit in Settings
  if (box) c.showError(box, err, retry);
}

/** The end of a search that goes on in the background: its series then, or null once the page is left. */
async function searched(token, id) {
  for (;;) {
    await new Promise((done) => setTimeout(done, 3000));
    if (token !== c.token()) return null;
    try {
      const data = await c.api(`/api/servarr/series/${id}`);
      if (!data.searching) return data;
    } catch (err) {
      if (err instanceof c.AuthError || err.status === 404) return null;
    }
  }
}

/** Toast describing what a search did (its result, or the `last_result` of the series). */
function reportSearch(name, r, s = {}) {
  if (r.not_sent) c.toast(c.t("srv.res.notSent", { name, why: r.not_sent }), true);
  if (r.error) c.toast(c.t("srv.res.error", { name, err: r.error }), true);
  else if (r.grabbed.length) c.toast(c.t("srv.res.grabbed", { name, vols: c.humanVolumes(r.grabbed, true, s.kind, s.ref) }));
  else if (r.upgraded.length) c.toast(c.t("srv.res.upgraded", { name, vols: c.humanVolumes(r.upgraded, true, s.kind, s.ref) }));
  else if (r.requested) c.toast(c.t("srv.res.requested", { name }));
  else if (r.review.length) c.toast(c.t("srv.res.review", { name }));
  else if (!r.not_sent) c.toast(c.t("srv.res.nothing", { name }));
}

export async function render(token, parts, params) {
  if (parts[0] === "series" && parts[1]) return renderDetail(token, Number(parts[1]));
  if (parts[0] === "manquants") return renderWanted(token, params.get("type") === "cutoff" ? "cutoff" : "missing");
  if (parts[0] === "calendrier") return renderCalendar(token, params);
  if (parts[0] === "profils" && isAdmin()) return renderProfiles(token);
  return renderIndex(token, params);
}

/* ---------- Series index ---------- */

const FILTERS = {
  all: () => true,
  monitored: (x) => x.monitored,
  unmonitored: (x) => !x.monitored,
  missing: (x) => x.counts.missing > 0,
  continuing: (x) => !x.ended,
  ended: (x) => x.ended,
};

/** "12 sur 14", never a made-up total: without a proven count for this edition the volumes are the known ones,
 * and a series of unnumbered books (one-shots, albums) says how many books it holds. */
function ownedText(x, short = false) {
  const { downloaded, total } = x.counts;
  if (!total) return x.loose ? c.tn(x.loose, "srv.n.loose") : c.t("srv.noVolumes");
  return c.t(x.total || short ? "srv.owned" : "srv.ownedKnown", { owned: downloaded, total });
}
const ownedShare = (x) => (x.counts.total ? x.counts.downloaded / x.counts.total : x.loose ? 1 : 0);

function posterCard(x, i, picking, picked) {
  const inner = `
    <div class="cover">${c.coverHtml(x.cover, x.title)}${x.lang !== "fr" ? `<span class="lang-badge">${esc(x.lang === "ja" ? "JP" : x.lang.toUpperCase())}</span>` : ""}
      ${picking ? `<span class="srv-tick" aria-hidden="true">${c.ICON.check}</span>` : ""}</div>
    <div class="cover-title">${esc(x.title)}</div>
    <div class="cover-progress" aria-hidden="true"><span data-p="${ownedShare(x).toFixed(3)}"></span></div>
    <div class="cover-meta srv-meta">${x.monitored ? c.ICON.bell : ICON.bellOff}<span class="visually-hidden">${esc(c.t(x.monitored ? "srv.monitored" : "srv.unmonitored"))}, </span>
      <span>${esc(ownedText(x))}</span>
      ${x.counts.missing ? `<span class="srv-gap">${c.ICON.alert}${esc(c.tn(x.counts.missing, "srv.n.missing"))}</span>` : ""}</div>`;
  if (picking) {
    return `<label class="cover-link srv-card srv-pick" data-i="${Math.min(i, 24)}"><input type="checkbox" data-pick="${x.id}"${picked.has(x.id) ? " checked" : ""} aria-label="${esc(c.t("srv.bulkPick", { name: x.title }))}">${inner}</label>`;
  }
  return `<a class="cover-link srv-card" href="#/series/${x.id}" data-i="${Math.min(i, 24)}">${inner}</a>`;
}

function tableHtml(rows, picking, picked) {
  return `<div class="srv-table-wrap"><table class="srv-table">
    <thead><tr>${picking ? '<th scope="col"><span class="visually-hidden">✓</span></th>' : ""}
      <th scope="col">${esc(c.t("srv.col.monitor"))}</th><th scope="col">${esc(c.t("srv.col.title"))}</th>
      <th scope="col">${esc(c.t("srv.col.volumes"))}</th><th scope="col">${esc(c.t("srv.col.missing"))}</th>
      <th scope="col">${esc(c.t("srv.col.next"))}</th><th scope="col">${esc(c.t("srv.col.profile"))}</th>
      <th scope="col">${esc(c.t("srv.col.status"))}</th></tr></thead>
    <tbody>${rows.map((x) => `<tr>
      ${picking ? `<td><input type="checkbox" class="srv-check" data-pick="${x.id}"${picked.has(x.id) ? " checked" : ""} aria-label="${esc(c.t("srv.bulkPick", { name: x.title }))}"></td>` : ""}
      <td data-label="${esc(c.t("srv.col.monitor"))}">${monitorHtml(x.monitored)}</td>
      <th scope="row" data-label="${esc(c.t("srv.col.title"))}"><a href="#/series/${x.id}">${esc(x.title)}</a> ${langTag(x.lang)}</th>
      <td data-label="${esc(c.t("srv.col.volumes"))}" class="tnum"><span>${esc(ownedText(x))}</span>
        <span class="bar srv-bar" aria-hidden="true" data-tone="done"><span data-p="${ownedShare(x).toFixed(3)}"></span></span></td>
      <td data-label="${esc(c.t("srv.col.missing"))}" class="tnum">${x.counts.missing ? `<span class="status" data-tone="bad">${c.ICON.alert}${x.counts.missing}</span>` : "0"}</td>
      <td data-label="${esc(c.t("srv.col.next"))}">${x.next ? esc(c.t("srv.next", { n: x.next.number, date: fmtDate(x.next.date, { day: "numeric", month: "short", year: "numeric" }) })) : `<span class="hint">${esc(c.t("srv.nextNone"))}</span>`}</td>
      <td data-label="${esc(c.t("srv.col.profile"))}">${esc(x.profile.name)}</td>
      <td data-label="${esc(c.t("srv.col.status"))}">${esc(c.t(x.ended ? "srv.ended" : "srv.continuing"))}</td></tr>`).join("")}</tbody></table></div>`;
}

async function renderIndex(token, params) {
  c.setView(page(c.t("srv.title"), '<p class="page-sub" id="srv-sum"></p>'), { nav: "monitored" });
  let data;
  try { data = await c.api("/api/servarr/series"); } catch (err) { return fail(token, err, () => renderIndex(token, params)); }
  if (token !== c.token()) return;
  const ui = { filter: FILTERS[params.get("f")] ? params.get("f") : "all", q: "", picking: false, picked: new Set(),
    view: (() => { try { return localStorage.getItem("lire:srv-view") || "posters"; } catch { return "posters"; } })() };
  const all = data.series;
  const missing = all.reduce((n, x) => n + (x.monitored ? x.counts.missing : 0), 0);
  document.getElementById("srv-sum").textContent = c.t("srv.summary", { series: c.tn(all.length, "srv.n.series"), missing: c.tn(missing, "srv.n.missing") });
  const box = document.getElementById("srv-body");
  if (!all.length) {
    box.innerHTML = c.stateHtml({ icon: c.ICON.bell, title: c.t("srv.empty"), body: c.t("srv.emptyHint") });
    return;
  }
  box.innerHTML = `
    <div class="srv-bar-top">
      <div class="chips" role="group" aria-label="${esc(c.t("srv.filter.label"))}">${Object.keys(FILTERS).map((f) =>
        `<button class="chip" type="button" data-filter="${f}" aria-pressed="${f === ui.filter}">${esc(c.t(`srv.filter.${f}`))} <small>${all.filter(FILTERS[f]).length}</small></button>`).join("")}</div>
      <div class="srv-tools">
        <div class="search-box search-box-compact srv-find">${c.ICON.search}<input class="input" type="search" id="srv-q" aria-label="${esc(c.t("srv.find"))}" placeholder="${esc(c.t("srv.findPlaceholder"))}" autocomplete="off"></div>
        <div class="seg srv-view" role="group" aria-label="${esc(c.t("srv.view"))}">
          <button type="button" data-view="posters" aria-pressed="${ui.view === "posters"}">${ICON.grid}<span>${esc(c.t("srv.view.posters"))}</span></button>
          <button type="button" data-view="table" aria-pressed="${ui.view === "table"}">${ICON.table}<span>${esc(c.t("srv.view.table"))}</span></button>
        </div>
        ${isAdmin() ? `<button class="btn btn-secondary btn-small" type="button" id="srv-bulk" aria-pressed="false">${ICON.sliders}<span>${esc(c.t("srv.bulk"))}</span></button>` : ""}
      </div>
    </div>
    <div id="srv-list"></div>
    <div class="actionbar srv-actionbar" id="srv-actions" hidden>
      <div class="actionbar-text" aria-live="polite"><strong id="srv-count"></strong></div>
      <div class="srv-bulk-actions">
        <button class="btn btn-secondary btn-small" type="button" data-bulk="on">${c.ICON.bell} ${esc(c.t("srv.bulkMonitor"))}</button>
        <button class="btn btn-secondary btn-small" type="button" data-bulk="off">${ICON.bellOff} ${esc(c.t("srv.bulkUnmonitor"))}</button>
        <label class="visually-hidden" for="srv-bulk-profile">${esc(c.t("srv.bulkProfile"))}</label>
        <select class="input srv-select" id="srv-bulk-profile">${data.profiles.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("")}</select>
        <button class="btn btn-secondary btn-small" type="button" data-bulk="profile">${esc(c.t("srv.bulkApply"))}</button>
      </div>
    </div>`;
  const list = box.querySelector("#srv-list");
  const draw = () => {
    const rows = all.filter(FILTERS[ui.filter]).filter((x) => !ui.q || fold(x.title).includes(fold(ui.q)));
    if (!rows.length) list.innerHTML = c.stateHtml({ icon: c.ICON.search, title: c.t("srv.none"), body: c.t("srv.noneHint"), compact: true });
    else if (ui.view === "table") list.innerHTML = tableHtml(rows, ui.picking, ui.picked);
    else list.innerHTML = `<div class="covers srv-covers">${rows.map((x, i) => posterCard(x, i, ui.picking, ui.picked)).join("")}</div>`;
    c.applyStagger(list);
    const bar = box.querySelector("#srv-actions");
    bar.hidden = !ui.picking;
    document.body.classList.toggle("has-actionbar", ui.picking);
    box.querySelector("#srv-count").textContent = ui.picked.size ? c.t("srv.bulkCount", { n: ui.picked.size }) : c.t("srv.bulkNone");
    bar.querySelectorAll("button").forEach((b) => { b.disabled = !ui.picked.size; });
  };
  draw();
  box.querySelectorAll("[data-filter]").forEach((b) => b.addEventListener("click", () => {
    ui.filter = b.dataset.filter;
    box.querySelectorAll("[data-filter]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    draw();
  }));
  box.querySelectorAll("[data-view]").forEach((b) => b.addEventListener("click", () => {
    ui.view = b.dataset.view;
    try { localStorage.setItem("lire:srv-view", ui.view); } catch { /* private mode */ }
    box.querySelectorAll("[data-view]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    draw();
  }));
  box.querySelector("#srv-q").addEventListener("input", (e) => { ui.q = e.target.value.trim(); draw(); });
  box.querySelector("#srv-bulk")?.addEventListener("click", (e) => {
    ui.picking = !ui.picking;
    ui.picked.clear();
    e.currentTarget.setAttribute("aria-pressed", String(ui.picking));
    e.currentTarget.querySelector("span").textContent = c.t(ui.picking ? "srv.bulkDone" : "srv.bulk");
    draw();
  });
  list.addEventListener("change", (e) => {
    const box2 = e.target.closest("[data-pick]");
    if (!box2) return;
    const id = Number(box2.dataset.pick);
    if (box2.checked) ui.picked.add(id); else ui.picked.delete(id);
    draw();
    list.querySelector(`[data-pick="${id}"]`)?.focus();
  });
  box.querySelectorAll("[data-bulk]").forEach((b) => b.addEventListener("click", async () => {
    const body = { ids: [...ui.picked] };
    if (b.dataset.bulk === "profile") body.profile_id = Number(box.querySelector("#srv-bulk-profile").value);
    else body.monitored = b.dataset.bulk === "on";
    b.disabled = true;
    try {
      await c.api("/api/admin/servarr/bulk", { method: "POST", body });
      c.toast(c.t("srv.bulkSaved", { n: body.ids.length }));
      document.body.classList.remove("has-actionbar");
      renderIndex(token, new URLSearchParams({ f: ui.filter }));
    } catch (err) {
      b.disabled = false;
      if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
    }
  }));
}

/* ---------- Series detail ---------- */

/** A volume's name in this series: "Tome 12", or a magazine issue "#130" / "03/2026" / "Hors-série 24" (2.6.0). */
const volName = (data, n) => kinds.volumeLabel(data.kind, n, data.ref) ?? c.t("srv.volume", { n });
/** The few characters on a volume's spine: "12", "#130", "03/26", "HS 24". */
const volShort = (data, n) => {
  const label = kinds.volumeLabel(data.kind, n, data.ref);
  if (label === null) return String(n);
  return n >= 100000 ? label.replace(/\/\d\d(\d\d)$/, "/$1") : data.ref.endsWith(":hs") ? `HS ${n}` : label;
};

function volRow(v, data) {
  const name = volName(data, v.number);
  const tags = [v.format ? `<span class="tag">${esc(v.format.toUpperCase())}</span>` : "",
    v.cutoff_unmet ? `<span class="tag state">${ICON.upgrade}${esc(c.t("srv.cutoffUnmet"))}</span>` : "",
    v.upgrading ? `<span class="tag state">${c.ICON.down}${esc(c.t("srv.upgrading"))}</span>` : ""].join("");
  const canSearch = data.searchable && !data.searching && v.state !== "downloaded" && v.state !== "downloading" && v.state !== "unreleased";
  return `<li class="srv-vol" data-state="${v.state}">
    <span class="srv-vol-n tnum" aria-hidden="true">${esc(volShort(data, v.number))}</span>
    <div class="srv-vol-main"><strong class="visually-hidden">${esc(name)}</strong>${stateHtml(v.state)}
      <span class="srv-vol-meta">${v.date ? `<span>${c.ICON.clock}${esc(fmtDate(v.date))}</span>` : ""}${tags}${v.file ? `<span class="srv-file" title="${esc(v.file)}">${esc(v.file)}</span>` : ""}</span></div>
    <div class="srv-vol-actions">
      ${canSearch ? `<button class="btn btn-icon btn-quiet" type="button" data-vsearch="${v.number}" aria-label="${esc(kinds.LABELERS[data.kind] ? c.t("mag.searchIssue", { issue: name }) : c.t("srv.searchVolume", { n: v.number }))}">${c.ICON.search}</button>` : ""}
      ${data.can_edit ? `<button class="btn btn-icon btn-quiet srv-vmon" type="button" data-vmon="${v.number}" aria-pressed="${v.monitored}" aria-label="${esc(kinds.LABELERS[data.kind] ? c.t("mag.monitorIssue", { issue: name }) : c.t("srv.monitorVolume", { n: v.number }))}">${v.monitored ? c.ICON.bell : ICON.bellOff}</button>` : ""}
    </div></li>`;
}

async function renderDetail(token, id) {
  c.setView(`<div class="page srv">${c.backLink("#/series")}<div id="srv-body">${c.loadingLine()}</div></div>`, { nav: "monitored" });
  let data;
  try { data = await c.api(`/api/servarr/series/${id}`); } catch (err) { return fail(token, err, () => renderDetail(token, id)); }
  if (token !== c.token()) return;
  drawDetail(token, id, data);
}

let following = null; // the page (its token) that waits for the end of a search

function drawDetail(token, id, data) {
  const box = document.getElementById("srv-body");
  if (!box) return;
  const cnt = data.counts;
  const last = data.last_result;
  const lastLine = !data.searchable ? c.t("srv.unmatched")
    : data.searched_at ? c.t("srv.lastSearch", { ago: c.relTime(data.searched_at) }) : c.t("srv.neverSearched");
  const facts = [c.t(data.ended ? "srv.ended" : "srv.continuing"),
    data.total ? c.tn(data.total, "n.volumePublished") : data.counts.total ? c.t("srv.totalUnknown") : null,
    c.t("srv.shelf", { name: data.shelf }), data.profile.name, data.variant !== "Standard" ? data.variant : null].filter(Boolean);
  box.innerHTML = `
    <div class="series srv-detail">
      <aside class="series-cover">
        <div class="cover">${c.coverHtml(data.cover, data.title, "(max-width: 699px) 120px, (max-width: 900px) 160px, 300px")}</div>
        <div class="series-actions">
          ${data.searchable ? `<button class="btn btn-primary" type="button" id="srv-search"${cnt.missing && !data.searching ? "" : " disabled"}>${data.searching ? `${c.spinner} ${esc(c.t("srv.searching"))}` : `${c.ICON.search} ${esc(c.t("srv.searchMissing"))}`}</button>` : ""}
          ${data.can_edit ? `<button class="btn btn-follow" type="button" id="srv-monitor" aria-pressed="${data.monitored}">${data.monitored ? c.ICON.bell : ICON.bellOff} <span>${esc(c.t(data.monitored ? "srv.monitored" : "srv.monitorOn"))}</span></button>` : monitorHtml(data.monitored)}
          ${data.releases_link ? `<a class="btn btn-secondary" href="${esc(data.releases_link)}">${c.ICON.books} ${esc(c.t("srv.releases"))}</a>` : ""}
          <button class="btn btn-quiet" type="button" id="srv-refresh">${c.ICON.refresh} ${esc(c.t("srv.refresh"))}</button>
        </div>
      </aside>
      <article>
        <header class="series-head">
          <h1 class="series-title">${esc(data.title)} ${langTag(data.lang)}</h1>
          <p class="facts">${facts.map((f) => `<span>${esc(f)}</span>`).join("")}</p>
        </header>
        <dl class="srv-stats">
          <div class="stat"><dd class="tnum">${esc(ownedText(data, true))}</dd><dt>${esc(c.t("srv.stat.owned"))}</dt></div>
          <div class="stat"><dd class="tnum">${cnt.missing}</dd><dt>${esc(c.t("srv.stat.missing"))}</dt></div>
          <div class="stat"><dd class="tnum">${cnt.unreleased}</dd><dt>${esc(c.t("srv.stat.unreleased"))}</dt></div>
          <div class="stat">${data.next ? `<dd>${esc(c.t("srv.next", { n: data.next.number, date: fmtDate(data.next.date, { day: "numeric", month: "short" }) }))}</dd>` : `<dd class="srv-dd-quiet">${esc(c.t("srv.nextNone"))}</dd>`}<dt>${esc(c.t("srv.stat.next"))}</dt></div>
        </dl>
        <p class="hint srv-last"${last?.error || last?.not_sent ? ' data-tone="bad"' : ""}>${esc(lastLine)}${last?.error ? ` · ${esc(c.t("srv.res.error", { name: data.title, err: last.error }))}` : ""}${last?.not_sent ? ` · ${esc(c.t("srv.res.notSent", { name: data.title, why: last.not_sent }))}` : ""}${!last?.error && last?.review?.length ? ` · ${esc(c.t("srv.res.review", { name: data.title }))}` : ""}</p>
        ${data.can_edit ? `
        <details class="more srv-settings">
          <summary><span>${ICON.sliders} ${esc(c.t("srv.settings"))}</span>${c.ICON.chevron}</summary>
          <form class="srv-form" id="srv-settings">
            <div class="field"><label for="srv-profile">${esc(c.t("srv.profile"))}</label>
              <select class="input" id="srv-profile">${data.profiles.map((p) => `<option value="${p.id}"${p.id === data.profile.id ? " selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>
            <div class="field"><label for="srv-variant">${esc(c.t("srv.edition"))}</label>
              <input class="input" id="srv-variant" maxlength="40" value="${esc(data.variant)}" aria-describedby="srv-variant-hint"><p class="hint" id="srv-variant-hint">${esc(c.t("srv.editionHint"))}</p></div>
            <label class="srv-check-line"><input type="checkbox" id="srv-new"${data.monitor_new ? " checked" : ""}> ${esc(c.t("srv.monitorNew"))}</label>
            <div><button class="btn btn-secondary btn-small" type="submit">${esc(c.t("srv.save"))}</button></div>
          </form>
        </details>` : ""}
        <section class="block" aria-labelledby="h-srv-vols">
          <div class="srv-vols-head"><h2 class="block-title" id="h-srv-vols">${esc(c.t(kinds.LABELERS[data.kind] ? "mag.issues" : "srv.volumes"))} <small>${cnt.total}</small></h2>
            ${data.can_edit && data.volumes.length ? `<div class="srv-vols-tools"><button class="btn btn-quiet btn-small" type="button" data-all="1">${c.ICON.bell} ${esc(c.t("srv.monitorAll"))}</button><button class="btn btn-quiet btn-small" type="button" data-all="0">${ICON.bellOff} ${esc(c.t("srv.monitorNone"))}</button></div>` : ""}</div>
          ${data.volumes.length ? `<ol class="srv-vols">${data.volumes.map((v) => volRow(v, data)).join("")}</ol>`
            : c.stateHtml({ title: data.loose ? c.tn(data.loose, "srv.n.loose") : c.t("srv.noVolumes"), body: c.t(data.loose ? "srv.looseHint" : "srv.noVolumesHint"), compact: true })}
          ${data.loose && data.volumes.length ? `<p class="hint">${esc(c.t("srv.looseAlso", { books: c.tn(data.loose, "srv.n.loose") }))}</p>` : ""}
        </section>
      </article>
    </div>`;
  c.applyStagger(box);
  const redraw = (next) => { if (token === c.token()) drawDetail(token, id, next); };
  if (data.searching && following !== token) { // asked for here or before: the page says how it ends
    following = token;
    searched(token, id).then((next) => {
      following = null;
      if (!next) return;
      reportSearch(next.title, next.last_result, next);
      redraw(next);
    });
  }
  const busy = async (btn, fn) => {
    if (btn) btn.disabled = true;
    try { await fn(); } catch (err) {
      if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
      if (btn) btn.disabled = false;
    }
  };
  box.querySelector("#srv-search")?.addEventListener("click", (e) => busy(e.currentTarget, async () => {
    const btn = e.currentTarget;
    btn.innerHTML = `${c.spinner} ${esc(c.t("srv.searching"))}`;
    const res = await c.api(`/api/servarr/series/${id}/search`, { method: "POST", body: {} });
    if (res.started) c.toast(c.t("srv.searchStarted", { name: data.title }));
    else reportSearch(data.title, res.result, data);
    redraw(res.series);
  }));
  box.querySelector("#srv-monitor")?.addEventListener("click", (e) => busy(e.currentTarget, async () => {
    redraw(await c.api(`/api/servarr/series/${id}`, { method: "POST", body: { monitored: !data.monitored } }));
    document.getElementById("srv-monitor")?.focus();
  }));
  box.querySelector("#srv-refresh").addEventListener("click", (e) => busy(e.currentTarget, async () => {
    e.currentTarget.innerHTML = `${c.spinner} ${esc(c.t("srv.refresh"))}`;
    redraw(await c.api(`/api/servarr/series/${id}/refresh`, { method: "POST" }));
  }));
  box.querySelector("#srv-settings")?.addEventListener("submit", (e) => {
    e.preventDefault();
    busy(e.submitter, async () => {
      redraw(await c.api(`/api/servarr/series/${id}`, { method: "POST", body: {
        profile_id: Number(box.querySelector("#srv-profile").value), variant: box.querySelector("#srv-variant").value.trim() || "Standard",
        monitor_new: box.querySelector("#srv-new").checked } }));
      c.toast(c.t("srv.saved"));
    });
  });
  box.querySelectorAll("[data-all]").forEach((b) => b.addEventListener("click", () => busy(b, async () => {
    redraw(await c.api(`/api/servarr/series/${id}/volumes`, { method: "POST", body: {
      numbers: data.volumes.map((v) => v.number), monitored: b.dataset.all === "1" } }));
  })));
  box.querySelector(".srv-vols")?.addEventListener("click", (e) => {
    const mon = e.target.closest("[data-vmon]");
    const find = e.target.closest("[data-vsearch]");
    if (mon) {
      const n = Number(mon.dataset.vmon);
      busy(mon, async () => {
        redraw(await c.api(`/api/servarr/series/${id}/volumes`, { method: "POST", body: { numbers: [n], monitored: mon.getAttribute("aria-pressed") !== "true" } }));
        document.querySelector(`[data-vmon="${n}"]`)?.focus();
      });
    } else if (find) {
      const n = Number(find.dataset.vsearch);
      find.innerHTML = c.spinner;
      busy(find, async () => {
        const res = await c.api(`/api/servarr/series/${id}/search`, { method: "POST", body: { numbers: [n] } });
        if (res.started) c.toast(c.t("srv.searchStarted", { name: data.title }));
        else reportSearch(`${data.title} ${kinds.volumeLabel(data.kind, n, data.ref) ?? `T${n}`}`, res.result, data);
        redraw(res.series);
      });
    }
  });
}

/* ---------- Wanted ---------- */

function groupBySeries(items) {
  const out = new Map();
  for (const it of items) {
    const g = out.get(it.series_id) || { ...it, numbers: [], formats: new Set() };
    g.numbers.push(it.number);
    if (it.format) g.formats.add(it.format.toUpperCase());
    out.set(it.series_id, g);
  }
  return [...out.values()];
}

/** One series of the Wanted lists: which volumes are missing, when they were last looked for. */
function wantedRow(g, kind) {
  const line = kind === "cutoff"
    ? c.t("srv.wanted.cutoffLine", { vols: c.humanVolumes(g.numbers, true, g.kind, g.ref), formats: [...g.formats].join(", "), cutoff: g.cutoff.toUpperCase() }) + (g.upgrades ? "" : ` · ${c.t("srv.wanted.upgradesOff")}`)
    : kinds.isSingle(g.kind) ? c.t(kinds.singleLabel(g.kind)) : c.humanVolumes(g.numbers, true, g.kind, g.ref);
  const when = g.searched_at ? c.t("srv.lastSearch", { ago: c.relTime(g.searched_at) }) : c.t("srv.neverSearched");
  return `<div class="row" data-tone="${kind === "cutoff" ? "idle" : "bad"}">
    <span class="row-lead" aria-hidden="true">${kind === "cutoff" ? ICON.upgrade : c.ICON.alert}</span>
    <div class="row-main">
      <div class="row-title"><a href="#/series/${g.series_id}">${esc(g.title)}</a>${langTag(g.lang)}</div>
      <div class="row-meta"><span>${esc(line)}</span><span class="hint">${esc(g.searchable ? when : c.t("srv.unmatched"))}</span></div>
    </div>
    <div class="row-actions">${g.searchable ? `<button class="btn btn-secondary btn-small" type="button"${g.searching ? " disabled" : ""} data-search="${g.series_id}" data-numbers="${g.numbers.join(",")}" data-name="${esc(g.title)}" data-kind="${esc(g.kind)}" data-ref="${esc(g.ref || "")}">${g.searching ? `${c.spinner} ${esc(c.t("srv.searching"))}` : `${c.ICON.search} ${esc(c.t("srv.searchMissing"))}`}</button>` : ""}</div>
  </div>`;
}

/** Activity > Now: the first series with missing volumes, and the way to the others. */
export function missingBrief(items, max = 5) {
  const groups = groupBySeries(items);
  if (!groups.length) return "";
  return `<section class="section" aria-labelledby="h-miss"><div class="section-head"><h2 id="h-miss">${esc(c.t("srv.wanted.brief"))}</h2>
      ${isAdmin() ? `<button class="btn btn-secondary btn-small" type="button" data-search-all>${c.ICON.search} ${esc(c.t("srv.wanted.searchAll"))}</button>` : ""}</div>
    <div class="list srv-wanted">${groups.slice(0, max).map((g) => wantedRow(g, "brief")).join("")}</div>
    ${groups.length > max ? `<p class="ops-link"><a class="btn btn-quiet btn-small" href="#/manquants">${esc(c.t("srv.wanted.all", { n: groups.length }))}${c.ICON.arrow}</a></p>` : ""}</section>`;
}

/** The button of a row: look for the missing volumes of its series now. */
export async function searchSeries(b) {
  b.disabled = true;
  b.innerHTML = `${c.spinner} ${esc(c.t("srv.searching"))}`;
  try {
    const res = await c.api(`/api/servarr/series/${b.dataset.search}/search`, { method: "POST", body: { numbers: b.dataset.numbers.split(",").map(Number) } });
    let { result } = res;
    if (res.started) {
      c.toast(c.t("srv.searchStarted", { name: b.dataset.name }));
      result = (await searched(c.token(), b.dataset.search))?.last_result;
      if (!result) return false;
    }
    reportSearch(b.dataset.name, result, { kind: b.dataset.kind, ref: b.dataset.ref });
    return true;
  } catch (err) {
    if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
    b.disabled = false;
    b.innerHTML = `${c.ICON.search} ${esc(c.t("srv.searchMissing"))}`;
    return false;
  }
}

/** Look for every missing volume now. */
export async function searchAll(btn) {
  btn.disabled = true;
  try {
    const res = await c.api("/api/admin/servarr/search-all", { method: "POST" });
    c.toast(c.t(res.started ? "srv.wanted.searchAllStarted" : "srv.wanted.searchAllBusy"));
  } catch (err) { if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true); }
}

async function renderWanted(token, kind) {
  c.setView(page(activityTitle(), `<p class="page-sub">${esc(c.t("srv.wanted.auto"))}</p>`, activityTabs("wanted")), { nav: "wanted" });
  let missing, cutoff;
  try {
    [missing, cutoff] = await Promise.all([c.api("/api/servarr/wanted?kind=missing"), c.api("/api/servarr/wanted?kind=cutoff")]);
  } catch (err) { return fail(token, err, () => renderWanted(token, kind)); }
  if (token !== c.token()) return;
  const data = kind === "cutoff" ? cutoff : missing;
  const groups = groupBySeries(data.items);
  const box = document.getElementById("srv-body");
  const empty = kind === "cutoff"
    ? c.stateHtml({ icon: c.ICON.check, title: c.t("srv.wanted.cutoffEmpty"), body: c.t("srv.wanted.cutoffHint") })
    : c.stateHtml({ icon: c.ICON.check, title: c.t("srv.wanted.empty"), body: c.t("srv.wanted.emptyHint") });
  box.innerHTML = `
    <div class="srv-bar-top">
      <div class="seg" role="group" aria-label="${esc(c.t("srv.wanted.kind"))}">
        <a href="#/manquants"${kind === "missing" ? ' aria-current="page"' : ""}>${esc(c.t("srv.wanted.missing"))} <small>${missing.total}</small></a>
        <a href="#/manquants?type=cutoff"${kind === "cutoff" ? ' aria-current="page"' : ""}>${esc(c.t("srv.wanted.cutoff"))} <small>${cutoff.total}</small></a>
      </div>
      ${isAdmin() && kind === "missing" && missing.total ? `<button class="btn btn-secondary btn-small" type="button" id="srv-all">${c.ICON.search} ${esc(c.t("srv.wanted.searchAll"))}</button>` : ""}
    </div>
    ${groups.length ? `<div class="list srv-wanted">${groups.map((g) => wantedRow(g, kind)).join("")}</div>` : empty}`;
  box.querySelector("#srv-all")?.addEventListener("click", (e) => searchAll(e.currentTarget));
  const busy = groups.find((g) => g.searching); // started before this page was opened
  if (busy) searched(token, busy.series_id).then((done) => done && renderWanted(token, kind));
  box.querySelectorAll("[data-search]").forEach((b) => b.addEventListener("click", async () => {
    if (await searchSeries(b) && token === c.token()) renderWanted(token, kind);
  }));
}

/* ---------- Calendar ---------- */

function monthStart(param) {
  const m = /^(\d{4})-(\d{2})$/.exec(param || "");
  const now = new Date();
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, 1) : new Date(now.getFullYear(), now.getMonth(), 1);
}

const monthParam = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;

/** A release on a day of the month grid: "T70" / "Vol. 70", a magazine issue "#130" or "03/2026" (2.6.0); a book has
 * one volume, its title says it all. Exported for tests/ui_format.mjs. */
export const issueOf = (e) => e.label || (kinds.isSingle(e.kind) ? "" : t("srv.volShort", { n: e.number }));
/** An expected issue whose estimated date has passed: late, still awaited (said in words, not by colour). */
const isLate = (e) => e.expected && e.date < isoDay(new Date());
const expectedTag = (e) => (e.expected ? ` <span class="tag srv-expected">${esc(c.t(isLate(e) ? "mag.late" : "mag.expected"))}</span>` : "");

function eventLine(e) {
  return `<a class="row srv-event" href="#/series/${e.series_id}">
    <span class="row-lead" aria-hidden="true">${VSTATE()[e.state]?.icon || c.ICON.clock}</span>
    <div class="row-main"><div class="row-title">${esc(e.title)} <span class="srv-tnum tnum">${esc(kinds.isSingle(e.kind) ? c.t(kinds.singleLabel(e.kind)) : e.label || c.t("srv.volume", { n: e.number }))}</span>${langTag(e.lang)}${expectedTag(e)}</div>
      <div class="row-meta">${isLate(e) ? `<span class="status" data-tone="idle">${c.ICON.clock}${esc(c.t("mag.lateHint"))}</span>` : stateHtml(e.state)}</div></div>
    <div class="row-side">${esc(fmtDate(e.date, { weekday: "short", day: "numeric", month: "short" }))}</div></a>`;
}

function agendaHtml(events) {
  const days = new Map();
  for (const e of events) days.set(e.date, [...(days.get(e.date) || []), e]);
  return [...days.entries()].map(([d, evts]) => `<section class="srv-day" aria-label="${esc(fmtDate(d))}">
    <h3 class="srv-day-title">${esc(fmtDate(d, { weekday: "long", day: "numeric", month: "long" }))}</h3>
    <div class="list">${evts.map(eventLine).join("")}</div></section>`).join("");
}

function monthGrid(first, events, today) {
  const start = new Date(first);
  start.setDate(1 - ((first.getDay() + 6) % 7)); // weeks start on Monday
  const byDay = new Map();
  for (const e of events) byDay.set(e.date, [...(byDay.get(e.date) || []), e]);
  const heads = [...Array(7)].map((_, i) => new Date(2024, 0, 1 + i).toLocaleDateString(locale(), { weekday: "short" }));
  const cells = [];
  for (let i = 0; i < 42; i++) {
    const d = new Date(start);
    d.setDate(start.getDate() + i);
    if (i === 35 && d.getMonth() !== first.getMonth()) break;
    const iso = isoDay(d);
    const evts = byDay.get(iso) || [];
    const label = evts.length ? c.t("srv.cal.dayEvents", { date: fmtDate(iso), list: evts.map((e) => `${[e.title, issueOf(e)].filter(Boolean).join(" ")}${e.expected ? ` (${c.t(isLate(e) ? "mag.late" : "mag.expected")})` : ""}`).join(", ") }) : fmtDate(iso);
    cells.push(`<li class="srv-cell${d.getMonth() !== first.getMonth() ? " srv-out" : ""}${iso === today ? " srv-today" : ""}" aria-label="${esc(label)}${iso === today ? `, ${esc(c.t("srv.cal.todayMark"))}` : ""}">
      <span class="srv-daynum tnum" aria-hidden="true">${d.getDate()}</span>
      ${evts.length ? `<span class="srv-count tnum" aria-hidden="true">${evts.length}</span><ul class="srv-chips" aria-hidden="true">${evts.slice(0, 3).map((e) =>
        `<li class="srv-chip" data-state="${e.state}"${e.expected ? " data-expected" : ""}>${VSTATE()[e.state]?.icon || ""}<span class="srv-chip-t">${esc(e.title)}</span>${issueOf(e) ? `<span class="srv-chip-n tnum">${esc(issueOf(e))}</span>` : ""}${e.expected ? `<em>${esc(c.t(isLate(e) ? "mag.late" : "mag.expected"))}</em>` : ""}</li>`).join("")}${evts.length > 3 ? `<li class="srv-more">+${evts.length - 3}</li>` : ""}</ul>` : ""}</li>`);
  }
  return `<div class="srv-month"><ol class="srv-heads" aria-hidden="true">${heads.map((h) => `<li>${esc(h)}</li>`).join("")}</ol><ol class="srv-grid">${cells.join("")}</ol></div>`;
}

async function renderCalendar(token, params) {
  const view = params.get("vue") === "agenda" ? "agenda" : "mois";
  const first = monthStart(params.get("m"));
  c.setView(page(activityTitle(), "", activityTabs("calendar")), { nav: "calendar" });
  const today = isoDay(new Date());
  const start = view === "agenda" ? today : isoDay(new Date(first.getFullYear(), first.getMonth(), 1 - 7));
  const endDate = view === "agenda" ? new Date(Date.now() + 183 * 86400000) : new Date(first.getFullYear(), first.getMonth() + 1, 7);
  let data;
  let ical;
  try {
    [data, ical] = await Promise.all([c.api(`/api/calendar?start=${start}&end=${isoDay(endDate)}`), c.api("/api/me/ical")]);
  } catch (err) { return fail(token, err, () => renderCalendar(token, params)); }
  if (token !== c.token()) return;
  const prev = new Date(first.getFullYear(), first.getMonth() - 1, 1);
  const next = new Date(first.getFullYear(), first.getMonth() + 1, 1);
  const inMonth = data.events.filter((e) => e.date.startsWith(monthParam(first)));
  const listed = view === "agenda" ? data.events : inMonth;
  const box = document.getElementById("srv-body");
  const noKey = isAdmin() && data.release_dates === false // Settings > Lists: dates need a Google Books key
    ? `<div class="banner banner-warn" role="status">${c.ICON.alert}<p>${esc(c.t("books.calHint"))}</p><a class="btn btn-quiet btn-small" href="#/reglages/listes">${esc(c.t("books.calLink"))}</a></div>` : "";
  box.innerHTML = `${noKey}
    <div class="srv-bar-top">
      <div class="seg" role="group" aria-label="${esc(c.t("srv.cal.view"))}">
        <a href="#/calendrier?vue=mois&m=${monthParam(first)}"${view === "mois" ? ' aria-current="page"' : ""}>${esc(c.t("srv.cal.month"))}</a>
        <a href="#/calendrier?vue=agenda"${view === "agenda" ? ' aria-current="page"' : ""}>${esc(c.t("srv.cal.agenda"))}</a>
      </div>
      ${view === "mois" ? `<div class="srv-monthnav">
        <a class="btn btn-icon btn-secondary" href="#/calendrier?vue=mois&m=${monthParam(prev)}" aria-label="${esc(c.t("srv.cal.prev"))}">${ICON.left}</a>
        <h2 class="srv-monthname" aria-live="polite">${esc(first.toLocaleDateString(locale(), { month: "long", year: "numeric" }))}</h2>
        <a class="btn btn-icon btn-secondary" href="#/calendrier?vue=mois&m=${monthParam(next)}" aria-label="${esc(c.t("srv.cal.next"))}">${ICON.right}</a>
        <a class="btn btn-quiet btn-small" href="#/calendrier?vue=mois">${esc(c.t("srv.cal.today"))}</a></div>` : ""}
    </div>
    ${view === "mois" ? monthGrid(first, data.events, today) : ""}
    <section class="section srv-agenda" aria-labelledby="h-srv-agenda">
      <h2 class="block-title" id="h-srv-agenda">${esc(c.t(view === "mois" ? "srv.cal.thisMonth" : "srv.cal.upcoming"))} <small>${listed.length}</small></h2>
      ${listed.length ? agendaHtml(listed) : c.stateHtml({ icon: ICON.cal, title: c.t("srv.cal.empty"), body: c.t("srv.cal.emptyHint"), compact: true })}
    </section>
    <section class="section srv-ical" aria-labelledby="h-srv-ical" id="srv-ical"></section>`;
  drawIcal(box.querySelector("#srv-ical"), ical);
}

function drawIcal(box, status, url = "") {
  box.innerHTML = `<h2 class="block-title" id="h-srv-ical">${ICON.cal} ${esc(c.t("srv.ical.title"))}</h2>
    <p class="hint">${esc(c.t("srv.ical.body"))}</p>
    ${url ? `<div class="srv-ical-url"><label class="visually-hidden" for="srv-ical-url">${esc(c.t("srv.ical.url"))}</label><input class="input" id="srv-ical-url" readonly value="${esc(url)}">
      <button class="btn btn-secondary btn-small" type="button" data-ical="copy">${ICON.copy} ${esc(c.t("srv.ical.copy"))}</button></div>`
      : status.active ? `<p>${esc(c.t("srv.ical.active", { date: new Date(status.created_at * 1000).toLocaleDateString(locale()) }))}</p>` : ""}
    <div class="state-actions">
      <button class="btn btn-secondary btn-small" type="button" data-ical="new">${esc(c.t(status.active || url ? "srv.ical.renew" : "srv.ical.create"))}</button>
      ${status.active || url ? `<button class="btn btn-quiet btn-small" type="button" data-ical="revoke">${esc(c.t("srv.ical.revoke"))}</button>` : ""}
    </div>`;
  box.querySelectorAll("[data-ical]").forEach((b) => b.addEventListener("click", async () => {
    const what = b.dataset.ical;
    if (what === "copy") {
      const input = box.querySelector("#srv-ical-url");
      try { await navigator.clipboard.writeText(input.value); c.toast(c.t("srv.ical.copied")); } catch { input.select(); }
      return;
    }
    b.disabled = true;
    try {
      if (what === "new") {
        const res = await c.api("/api/me/ical", { method: "POST" });
        drawIcal(box, { active: true, created_at: Date.now() / 1000 }, res.url);
        box.querySelector("#srv-ical-url")?.focus();
      } else {
        await c.api("/api/me/ical", { method: "DELETE" });
        c.toast(c.t("srv.ical.revoked"));
        drawIcal(box, { active: false });
      }
    } catch (err) {
      b.disabled = false;
      if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
    }
  }));
}

/* ---------- Profiles (admin) ---------- */

function qualityForm(p, formats, sources) {
  const order = [...p.formats, ...formats.filter((f) => !p.formats.includes(f))];
  return `<form class="srv-prof" data-pid="${p.id || ""}">
    <div class="field"><label for="qp-name-${p.id || "new"}">${esc(c.t("srv.prof.name"))}</label><input class="input" id="qp-name-${p.id || "new"}" name="name" maxlength="40" required value="${esc(p.name)}"></div>
    <fieldset class="srv-fieldset"><legend>${esc(c.t("srv.prof.formats"))}</legend>
      <ol class="srv-formats">${order.map((f) => `<li data-format="${f}">
        <label class="srv-check-line"><input type="checkbox" name="fmt" value="${f}"${p.formats.includes(f) ? " checked" : ""} aria-label="${esc(c.t("srv.prof.allowed", { f: f.toUpperCase() }))}"> <span class="tag">${f.toUpperCase()}</span></label>
        <button class="btn btn-icon btn-quiet" type="button" data-move="-1" aria-label="${esc(c.t("srv.prof.up", { f: f.toUpperCase() }))}">${ICON.up}</button>
        <button class="btn btn-icon btn-quiet srv-down" type="button" data-move="1" aria-label="${esc(c.t("srv.prof.down", { f: f.toUpperCase() }))}">${ICON.up}</button></li>`).join("")}</ol>
    </fieldset>
    <div class="srv-form-grid">
      <div class="field"><label for="qp-cut-${p.id || "new"}">${esc(c.t("srv.prof.cutoff"))}</label><select class="input" id="qp-cut-${p.id || "new"}" name="cutoff">${formats.map((f) => `<option value="${f}"${f === p.cutoff ? " selected" : ""}>${f.toUpperCase()}</option>`).join("")}</select></div>
      <div class="field"><label for="qp-src-${p.id || "new"}">${esc(c.t("srv.prof.source"))}</label><select class="input" id="qp-src-${p.id || "new"}" name="source">${sources.map((x) => `<option value="${x}"${x === p.source ? " selected" : ""}>${esc(c.t(`srv.prof.source.${x}`))}</option>`).join("")}</select></div>
      <div class="field"><label for="qp-seed-${p.id || "new"}">${esc(c.t("srv.prof.seeders"))}</label><input class="input" type="number" min="0" max="1000" id="qp-seed-${p.id || "new"}" name="min_seeders" value="${p.min_seeders}"></div>
      <div class="field"><label for="qp-min-${p.id || "new"}">${esc(c.t("srv.prof.minMb"))}</label><input class="input" type="number" min="0" step="1" id="qp-min-${p.id || "new"}" name="min_mb" value="${p.min_mb}"></div>
      <div class="field"><label for="qp-max-${p.id || "new"}">${esc(c.t("srv.prof.maxMb"))}</label><input class="input" type="number" min="0" step="1" id="qp-max-${p.id || "new"}" name="max_mb" value="${p.max_mb}"></div>
    </div>
    <label class="srv-check-line"><input type="checkbox" name="upgrades"${p.upgrades ? " checked" : ""}> ${esc(c.t("srv.prof.upgrades"))}</label>
    <div class="state-actions"><button class="btn btn-secondary btn-small" type="submit">${esc(c.t("srv.save"))}</button>
      ${p.id ? `<button class="btn btn-quiet btn-small" type="button" data-delete>${c.ICON.trash} ${esc(c.t("srv.prof.delete"))}</button>` : ""}</div>
  </form>`;
}

function releaseForm(rp) {
  const id = rp.id || "new";
  return `<form class="srv-prof" data-rid="${rp.id || ""}">
    <div class="srv-form-grid">
      <div class="field"><label for="rp-name-${id}">${esc(c.t("srv.prof.name"))}</label><input class="input" id="rp-name-${id}" name="name" maxlength="40" required value="${esc(rp.name)}"></div>
      <div class="field"><label for="rp-req-${id}">${esc(c.t("srv.prof.required"))}</label><input class="input" id="rp-req-${id}" name="required" value="${esc(rp.required.join(", "))}"></div>
      <div class="field"><label for="rp-ign-${id}">${esc(c.t("srv.prof.ignored"))}</label><input class="input" id="rp-ign-${id}" name="ignored" value="${esc(rp.ignored.join(", "))}"></div>
    </div>
    <div class="field"><label for="rp-pref-${id}">${esc(c.t("srv.prof.preferred"))}</label><textarea class="input srv-textarea" id="rp-pref-${id}" name="preferred" rows="3">${esc(rp.preferred.map(([term, score]) => `${term} = ${score}`).join("\n"))}</textarea></div>
    <label class="srv-check-line"><input type="checkbox" name="enabled"${rp.enabled ? " checked" : ""}> ${esc(c.t("srv.prof.enabled"))}</label>
    <div class="state-actions"><button class="btn btn-secondary btn-small" type="submit">${esc(c.t("srv.save"))}</button>
      ${rp.id ? `<button class="btn btn-quiet btn-small" type="button" data-delete>${c.ICON.trash} ${esc(c.t("srv.prof.delete"))}</button>` : ""}</div>
  </form>`;
}

const terms = (text) => text.split(",").map((x) => x.trim()).filter(Boolean);

async function renderProfiles(token) {
  const box = settingsPage("profiles", { cls: "srv" });
  let data;
  try { data = await c.api("/api/profiles"); } catch (err) { return fail(token, err, () => renderProfiles(token)); }
  if (token !== c.token()) return;
  const blankQ = { name: "", formats: ["cbz", "cbr", "pdf", "epub"], cutoff: "cbz", upgrades: false, source: "digital", min_seeders: 1, min_mb: 0, max_mb: 0 };
  const blankR = { name: "", required: [], ignored: [], preferred: [], enabled: true };
  box.innerHTML = `
    <section class="block" aria-labelledby="h-qp"><h2 class="block-title" id="h-qp">${esc(c.t("srv.prof.quality"))}</h2><p class="hint">${esc(c.t("srv.prof.qualityHint"))}</p>
      <div class="srv-profs" id="srv-qps">${data.profiles.map((p) => qualityForm(p, data.formats, data.sources)).join("")}</div>
      <button class="btn btn-quiet btn-small" type="button" id="srv-new-qp">${c.ICON.plus} ${esc(c.t("srv.prof.new"))}</button></section>
    <section class="block" aria-labelledby="h-rp"><h2 class="block-title" id="h-rp">${esc(c.t("srv.prof.release"))}</h2><p class="hint">${esc(c.t("srv.prof.releaseHint"))}</p>
      <div class="srv-profs" id="srv-rps">${data.release_profiles.length ? data.release_profiles.map(releaseForm).join("") : `<p class="hint">${esc(c.t("srv.prof.none"))}</p>`}</div>
      <button class="btn btn-quiet btn-small" type="button" id="srv-new-rp">${c.ICON.plus} ${esc(c.t("srv.prof.newRelease"))}</button></section>`;
  box.querySelector("#srv-new-qp").addEventListener("click", (e) => {
    box.querySelector("#srv-qps").insertAdjacentHTML("beforeend", qualityForm(blankQ, data.formats, data.sources));
    e.currentTarget.hidden = true;
    box.querySelector("#srv-qps form:last-child input").focus();
  });
  box.querySelector("#srv-new-rp").addEventListener("click", (e) => {
    const list = box.querySelector("#srv-rps");
    if (!data.release_profiles.length) list.innerHTML = "";
    list.insertAdjacentHTML("beforeend", releaseForm(blankR));
    e.currentTarget.hidden = true;
    list.querySelector("form:last-child input").focus();
  });
  box.addEventListener("click", async (e) => {
    const move = e.target.closest("[data-move]");
    if (move) {
      const li = move.closest("li");
      const sibling = move.dataset.move === "-1" ? li.previousElementSibling : li.nextElementSibling;
      if (sibling) {
        if (move.dataset.move === "-1") sibling.before(li); else sibling.after(li);
        move.focus();
      }
      return;
    }
    const del = e.target.closest("[data-delete]");
    if (!del) return;
    const form = del.closest("form");
    const name = form.elements.name.value;
    if (!(await c.confirmDialog({ title: c.t("srv.prof.deleteTitle", { name }), body: c.t("srv.prof.deleteBody"), confirm: c.t("srv.prof.delete"), danger: true }))) return;
    try {
      await c.api(form.dataset.pid ? `/api/admin/profiles/${form.dataset.pid}` : `/api/admin/release-profiles/${form.dataset.rid}`, { method: "DELETE" });
      renderProfiles(token);
    } catch (err) { if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true); }
  });
  box.addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target;
    const f = form.elements;
    let path;
    let body;
    if ("pid" in form.dataset) {
      body = { name: f.name.value.trim(), formats: [...form.querySelectorAll('[name="fmt"]')].filter((x) => x.checked).map((x) => x.value),
        cutoff: f.cutoff.value, upgrades: f.upgrades.checked, source: f.source.value, min_seeders: Number(f.min_seeders.value) || 0,
        min_mb: Number(f.min_mb.value) || 0, max_mb: Number(f.max_mb.value) || 0 };
      path = form.dataset.pid ? `/api/admin/profiles/${form.dataset.pid}` : "/api/admin/profiles";
    } else {
      body = { name: f.name.value.trim(), required: terms(f.required.value), ignored: terms(f.ignored.value), enabled: f.enabled.checked,
        preferred: f.preferred.value.split("\n").map((l) => l.split("=")).filter((p) => p[0].trim()).map(([term, score]) => [term.trim(), Math.round(Number(score) || 0)]) };
      path = form.dataset.rid ? `/api/admin/release-profiles/${form.dataset.rid}` : "/api/admin/release-profiles";
    }
    const isNew = !(form.dataset.pid || form.dataset.rid);
    try {
      await c.api(path, { method: isNew ? "POST" : "PUT", body });
      c.toast(c.t("srv.prof.saved"));
      if (isNew) renderProfiles(token);
    } catch (err) { if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true); }
  });
}
