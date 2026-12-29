// Reader features layered on app.js: library filters and stats, next volume, member requests and approvals,
// install hint and offline banner. app.js hands over its helpers through init()
// and calls the hooks below; nothing here touches app.js internals directly.

import { activityTabs, activityTitle } from "./activity-tabs.js?v=37";
import * as kinds from "./kinds.js?v=37";
import { menu } from "./pop.js?v=37";
import { href as shelfHref } from "./shelf.js?v=37";

let c = null; // helpers from app.js: api, esc, t, tn, toast, ...

const svg = (path, extra = "") => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"${extra}>${path}</svg>`;
const ICON = {
  search: svg('<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/>'),
  next: svg('<path d="M6 5v14l9-7zM18 5v14"/>'),
  plus: svg('<path d="M12 5v14M5 12h14"/>'),
  swap: svg('<path d="M4 8h13l-3-3M20 16H7l3 3"/>'),
  check: svg('<path d="m5 12.5 4.5 4.5L19 7.5"/>', ' stroke-width="2.4"'),
  cross: svg('<path d="M6 6l12 12M18 6 6 18"/>', ' stroke-width="2.2"'),
  clock: svg('<circle cx="12" cy="12" r="8"/><path d="M12 8v4.5l3 2"/>'),
  share: svg('<path d="M12 3v12M8 7l4-4 4 4M6 11H5a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-8a1 1 0 0 0-1-1h-1"/>'),
  offline: svg('<path d="M3 3l18 18M8.5 16.5a5 5 0 0 1 7 0M5 12.5a10 10 0 0 1 4.2-2.4M12 9a10 10 0 0 1 7 3.5M2 8.8A15 15 0 0 1 6.4 6M10 4.1A15 15 0 0 1 22 8.8"/><circle cx="12" cy="20" r="0.6" fill="currentColor"/>'),
  shield: svg('<path d="M12 3 5 6v5c0 4.5 3 8 7 10 4-2 7-5.5 7-10V6z"/><path d="m9 12 2 2 4-4"/>'),
  eyeOff: svg('<path d="M3 3l18 18M10.6 6.1A9.6 9.6 0 0 1 12 6c5 0 8.5 4.5 9.5 6a15 15 0 0 1-3 3.6M6.6 7.6A15 15 0 0 0 2.5 12c1 1.5 4.5 6 9.5 6a9 9 0 0 0 4-.9M9.9 9.9a3 3 0 0 0 4.2 4.2"/>'),
  eye: svg('<path d="M2.5 12c1-1.5 4.5-6 9.5-6s8.5 4.5 9.5 6c-1 1.5-4.5 6-9.5 6s-8.5-4.5-9.5-6z"/><circle cx="12" cy="12" r="3"/>'),
};

export function init(helpers) {
  c = helpers;
  window.addEventListener("offline", () => offlineBanner(true));
  window.addEventListener("online", () => {
    offlineBanner(false);
    c.toast(c.t("feat.online"));
  });
  if (!navigator.onLine) offlineBanner(true);
  for (const a of document.querySelectorAll("#menu a.menu-item")) a.addEventListener("click", () => document.getElementById("menu").hidePopover());
}

const hashParams = () => new URLSearchParams((location.hash.split("?")[1]) || "");

function setHashParams(updates) {
  const [path] = (location.hash || "#/").split("?");
  const params = hashParams();
  for (const [k, v] of Object.entries(updates)) {
    if (v) params.set(k, v);
    else params.delete(k);
  }
  const qs = params.toString();
  history.replaceState(history.state, "", `${path || "#/"}${qs ? `?${qs}` : ""}`); // no hashchange: no re-render
}

const fold = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

/* ---------- Library: stats card, filters and local search ---------- */

const FILTERS = ["all", "new", "reading", "done", "recent"];
const RECENT_DAYS = 30;

function isRecent(s) {
  const at = Date.parse(s.added || "");
  return Number.isFinite(at) && Date.now() - at < RECENT_DAYS * 86400000;
}

function matches(s, filter) {
  if (filter === "recent") return isRecent(s);
  if (filter === "all") return true;
  return (s.progress?.status || "new") === filter;
}

/** Hook: the library page of one kind is on screen (before its grid loads). The figures come after the books. */
export function libraryShown(token, kind = kinds.DEFAULT) {
  document.querySelector(".lib-page").insertAdjacentHTML("beforeend", `<section class="feat-stats" id="feat-stats" aria-labelledby="h-feat-stats" hidden></section>${libraryLinks()}`);
  loadStats(token, kind);
}

/** Library entry point: the year in review, in December only, so it does not linger (Wanted lives in the navigation). */
function libraryLinks() {
  const now = new Date();
  if (now.getMonth() !== 11) return "";
  const year = now.getFullYear();
  return `<div class="feat-links">
    <a class="wr-teaser" href="#/bilan?y=${year}">
      <span class="wr-teaser-year tnum" aria-hidden="true">${year}</span>
      <span class="wr-teaser-text"><strong>${c.esc(c.t("wr.teaser.title", { year }))}</strong><span>${c.esc(c.t("wr.teaser.body"))}</span></span>
      ${c.ICON.arrow}
    </a></div>`;
}

/** The reading card of the kind's tab: its own figures, in its own words ("livre lu ce mois" on Books). */
async function loadStats(token, kind) {
  const box = document.getElementById("feat-stats");
  let s;
  try { s = await c.api(`/api/stats?kind=${encodeURIComponent(kind)}`); } catch { return; }
  if (token !== c.token() || !box) return;
  if (!s.available) {
    if (/^(kavita|komga)_down$/.test(s.reason)) {
      box.innerHTML = `<h2 class="visually-hidden" id="h-feat-stats">${c.esc(c.t("feat.stats.title"))}</h2><div class="banner">${c.ICON.alert}<p>${c.esc(c.t("feat.stats.down", c.inReader(kind)))}</p></div>`;
      box.hidden = false;
    }
    return;
  }
  const figure = (value, label) => `<div class="read-fig"><dt>${c.esc(label)}</dt><dd class="tnum">${c.esc(c.num(value))}</dd></div>`;
  const top = s.top ? `
    <a class="read-top" href="${c.esc(shelfHref(s.top.id, kind))}" data-fly aria-label="${c.esc(`${c.t("feat.stats.top")} : ${s.top.name}`)}">
      <span class="cover"><img src="${c.esc(s.top.cover)}" alt="" loading="lazy" decoding="async"></span>
      <span class="read-top-text"><b>${c.esc(s.top.name)}</b>
        <span>${c.esc([c.t("feat.stats.top"), s.top.volume && !kinds.isSingle(kind) && !kinds.LABELERS[kind] ? c.t("feat.stats.topVolume", { v: s.top.volume, pct: c.percent(s.top.pct) }) : c.t(kinds.libKey(kind, "topPct"), { pct: c.percent(s.top.pct) })].join(" · "))}</span>
        <span class="bar" data-tone="done" role="progressbar" aria-label="${c.esc(s.top.name)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${s.top.pct}"><span data-p="${s.top.pct / 100}"></span></span>
      </span>
    </a>` : "";
  // One reading card, not a row of metric tiles: the series furthest along leads, the month's figures follow.
  box.innerHTML = `
    <h2 class="visually-hidden" id="h-feat-stats">${c.esc(c.t("feat.stats.title"))}</h2>
    <div class="read-card${top ? "" : " read-card-plain"}">
      ${top}
      <dl class="read-figs">
        ${figure(s.volumes_month, c.tn(s.volumes_month, kinds.libKey(kind, "volumeMonth"), false))}
        ${figure(s.pages, c.tn(s.pages, "feat.n.pageRead", false))}
        ${figure(s.series_done, c.tn(s.series_done, kinds.libKey(kind, "seriesDone"), false))}
      </dl>
    </div>`;
  c.applyStagger(box);
  box.hidden = false;
}

let lib = null; // grid currently shown: { box, data, show, counts, choice }

/** Hook: the library has something to show. `show(series, fresh)` draws those the filter and search kept in the URL let through. */
export function libraryDrawn({ box, data, show }) {
  const bar = document.getElementById("feat-filters");
  if (!bar) return;
  if (!data.series.length) { bar.hidden = true; return; }
  lib = { box, data, show, choice: lib?.box === box ? lib.choice : null, counts: Object.fromEntries(FILTERS.map((f) => [f, data.series.filter((s) => matches(s, f)).length])) };
  if (!bar.dataset.ready) {
    bar.innerHTML = `
      <div class="search-box search-box-compact feat-find">${ICON.search}
        <label class="visually-hidden" for="feat-q">${c.esc(c.t("feat.filter.search"))}</label>
        <input class="input" id="feat-q" type="search" autocomplete="off" autocorrect="off" spellcheck="false" enterkeyhint="search" placeholder="${c.esc(c.t("feat.filter.placeholder"))}">
      </div>
      <button class="btn btn-secondary" type="button" id="feat-filter" aria-haspopup="menu"></button>
      <p class="visually-hidden" id="feat-count" aria-live="polite"></p>`;
    bar.dataset.ready = "1";
    const input = bar.querySelector("#feat-q");
    input.value = hashParams().get("q") || "";
    input.addEventListener("input", () => { setHashParams({ q: input.value.trim() }); applyFilters(); });
    bar.querySelector("#feat-filter").addEventListener("click", (event) => {
      const now = currentFilter();
      menu(event.currentTarget, FILTERS.filter((x) => x !== "recent" || x === now || lib.counts[x]).map((x) => (
        { label: c.t(`feat.filter.${x}`), note: c.tn(lib.counts[x], "n.series"), on: x === now, run: () => { setHashParams({ f: x === "all" ? "" : x }); applyFilters(); } })));
    });
  }
  bar.hidden = false;
  applyFilters();
}

function currentFilter() {
  const f = hashParams().get("f");
  return FILTERS.includes(f) ? f : "all";
}

function applyFilters() {
  const bar = document.getElementById("feat-filters");
  if (!bar || !lib) return;
  const { box, data, show } = lib;
  const f = currentFilter(), q = fold(hashParams().get("q"));
  const btn = bar.querySelector("#feat-filter");
  btn.classList.toggle("btn-on", f !== "all");
  btn.setAttribute("aria-label", `${c.t("sh.filter.label")} : ${c.t(`feat.filter.${f}`)}`);
  btn.innerHTML = `<span>${c.esc(c.t(`feat.filter.${f}`))}</span>${c.ICON.chevron}`;
  const found = data.series.filter((s) => matches(s, f) && (!q || fold(s.name).includes(q)));
  const choice = `${f} ${q}`;
  show(found, lib.choice !== null && lib.choice !== choice);
  lib.choice = choice;
  box.querySelector(".feat-none")?.remove();
  if (!found.length) box.insertAdjacentHTML("beforeend", `<div class="feat-none">${c.stateHtml({ icon: ICON.search, title: c.t("feat.filter.none"), body: c.t("feat.filter.noneHint") })}</div>`);
  bar.querySelector("#feat-count").textContent = f === "all" && !q ? "" : c.t("feat.filter.count", { shown: c.num(found.length), total: c.num(data.series.length) });
}

/* ---------- Requests: series sheet ---------- */

const REQ_ICON = { approved: () => ICON.check, refused: () => ICON.cross, pending: () => ICON.clock };
const REQ_TONE = { approved: "done", refused: "bad", pending: "idle" };
const reqIcon = (status) => (REQ_ICON[status] || REQ_ICON.pending)();
const reqState = (r) => r.approving ? `<span class="status" data-tone="live">${c.spinner}${c.esc(c.t("feat.appr.busy"))}</span>`
  : `<span class="status" data-tone="${REQ_TONE[r.status] || "idle"}">${reqIcon(r.status)}${c.esc(c.t(`feat.req.${r.status}`))}</span>`;
/** Under a request: why it was refused, or which files of an accepted one did not leave. */
const reqNotes = (r) => [r.reason ? c.t("feat.req.reason", { reason: r.reason }) : "", r.not_sent ? c.t("feat.req.notSent", { why: r.not_sent }) : ""].filter(Boolean);

function requestLine(r, { withTitle = false } = {}) {
  const when = r.status === "pending" ? c.relTime(r.created_at) : c.relTime(r.decided_at || r.created_at);
  const vols = kinds.isSingle(r.kind) ? c.t(kinds.singleLabel(r.kind)) : r.volumes?.length ? c.humanVolumes(r.volumes, true, r.kind, r.ref) : c.tn(r.releases, "n.release");
  return [withTitle ? r.title : null, vols, when].filter(Boolean).join(" · ");
}

/** Hook: a series sheet was drawn. Members see their request status; the button says "Demander". */
export async function seriesDrawn(token, data) {
  let res;
  const qs = new URLSearchParams({ kind: data.kind, ref: String(data.card.id), lang: data.lang });
  try { res = await c.api(`/api/requests?${qs}`); } catch { return; }
  if (token !== c.token()) return;
  const go = document.getElementById("ab-go");
  if (res.approval_required && go) {
    go.dataset.featLabel = c.t("feat.req.ask");
    go.dispatchEvent(new Event("change", { bubbles: true })); // the page writes its button again, with this label
    document.querySelector('[data-part="verdict"]')?.insertAdjacentHTML("afterend", `<p class="hint feat-ask-hint">${c.esc(c.t("feat.req.askHint"))}</p>`);
    const follow = document.querySelector("[data-follow]");
    if (follow?.getAttribute("aria-pressed") === "false") follow.hidden = true; // following grabs on its own: trusted only
  }
  const shown = res.requests.filter((r) => r.status === "pending" || Date.now() / 1000 - (r.decided_at || 0) < 14 * 86400).slice(0, 3);
  if (!shown.length) return;
  const html = shown.map((r) => `
    <div class="banner feat-req${r.status === "refused" ? " banner-warn" : ""}" data-status="${c.esc(r.status)}">
      ${reqIcon(r.status)}
      <p><strong>${c.esc(c.t(r.approving ? "feat.req.approvingLine" : `feat.req.${r.status}Line`, { who: r.username || "" }))}</strong>
        <span>${c.esc(requestLine(r))}</span>
        ${reqNotes(r).map((note) => `<span class="feat-req-reason">${c.esc(note)}</span>`).join("")}</p>
      ${r.status === "pending" && !res.approval_required && c.me.role === "admin" ? `<a class="btn btn-secondary btn-small" href="#/approbations">${c.esc(c.t("feat.appr.open"))}</a>` : ""}
      ${r.status === "pending" && !r.approving && c.me.role !== "admin" ? `<button class="btn btn-quiet btn-small" type="button" data-cancel-req="${r.id}">${c.esc(c.t("feat.req.cancel"))}</button>` : ""}
    </div>`).join("");
  const anchor = document.querySelector("#h-shelf")?.closest("section");
  if (!anchor) return;
  anchor.insertAdjacentHTML("afterend", `<section class="block feat-reqs" aria-label="${c.esc(c.t("feat.req.title"))}">${html}</section>`);
  anchor.parentElement.querySelector(".feat-reqs").addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-cancel-req]");
    if (!btn) return;
    btn.disabled = true;
    try {
      await c.api(`/api/requests/${btn.dataset.cancelReq}`, { method: "DELETE" });
      c.toast(c.t("feat.req.cancelled"));
      btn.closest(".feat-req").remove();
    } catch (err) {
      if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
      btn.disabled = false;
    }
  });
}

/** Hook: answer of a grab; a held request gets its own message. */
export function grabbed(res) {
  if (res.request) c.toast(c.t("feat.req.sent", { vols: res.request.label ? c.humanVolumes(res.request.volumes, true, res.request.kind, res.request.ref) : "" }));
}

/* ---------- A member's own requests, above their downloads ---------- */

/** Hook: the downloads page of a member is on screen. */
export async function downloadsShown(token) {
  const box = document.getElementById("dl-asks");
  let mine;
  try { mine = await c.api("/api/requests"); } catch { return; } // the downloads say what is wrong
  if (token !== c.token() || !mine.requests.length) return;
  box.innerHTML = `<section class="section" aria-labelledby="h-feat-mine">
    <div class="section-head"><h2 id="h-feat-mine">${c.esc(c.t("feat.req.mine"))}</h2><span class="count section-hint">${c.esc(c.t(mine.approval_required ? "feat.req.mineHint" : "feat.req.trustedHint"))}</span></div>
    <div class="list"></div><div class="list-next"><p class="hint tnum" id="feat-mine-reach"></p><button class="btn btn-secondary" type="button" aria-describedby="feat-mine-reach">${c.esc(c.t("notif.more"))}</button></div></section>`;
  const list = box.querySelector(".list"), next = box.querySelector(".list-next"), total = mine.requests.length;
  const more = (n) => {
    const from = list.children.length;
    list.insertAdjacentHTML("beforeend", mine.requests.slice(from, from + n).map((r) => reqRow(r)).join(""));
    const shown = list.children.length;
    next.hidden = shown >= total;
    next.querySelector("p").textContent = c.t("feat.filter.count", { shown: c.num(shown), total: c.num(total) });
    return list.children[from];
  };
  more(12);
  next.querySelector("button").addEventListener("click", () => more(50)?.querySelector("a")?.focus());
}

/** One request as a list row: status icon, title, volumes and age, the state in words. */
function reqRow(r, { who = false } = {}) {
  return `
    <div class="row feat-req-row" data-tone="${REQ_TONE[r.status] || "idle"}">
      <span class="row-lead" aria-hidden="true">${reqIcon(r.status)}</span>
      <div class="row-main">
        <div class="row-title"><a href="${c.esc(seriesHref(r))}">${c.esc(r.title)}</a><span class="tag">${c.esc(c.t(`mi.kind.${r.kind || "manga"}`))}</span></div>
        <div class="row-meta">${c.esc([who ? r.username : null, requestLine(r)].filter(Boolean).join(" · "))}</div>
        ${reqNotes(r).map((note) => `<div class="row-meta feat-req-reason">${c.esc(note)}</div>`).join("")}
      </div>
      <div class="row-side">${reqState(r)}</div>
    </div>`;
}

const seriesHref = (r) => kinds.seriesHref(r.kind, r.ref, { q: r.query || "", rlang: r.lang }, r.title);

/* ---------- Approvals (admin) ---------- */

let lastCount = 0;

/** The pending count rides on the Approvals entry of the navigation (and on "Plus" where it is tucked away). */
function syncNav() {
  if (c.me.role !== "admin") return c.setCount("req", 0);
  if (Date.now() - lastCount > 30000) refreshCount();
}

async function refreshCount(data = null) {
  lastCount = Date.now();
  try {
    const q = data || await c.api("/api/admin/requests");
    c.setCount("req", q.pending.length, c.tn(q.pending.length, "feat.n.toApprove"));
  } catch { /* best effort */ }
}

function askReason(r) {
  return new Promise((resolve) => {
    const dialog = document.createElement("dialog");
    dialog.className = "sheet";
    dialog.innerHTML = `
      <form method="dialog" class="sheet-body">
        <h2>${c.esc(c.t("feat.appr.refuseTitle", { title: r.title }))}</h2>
        <p>${c.esc(c.t("feat.appr.refuseBody", { who: r.username || "" }))}</p>
        <div class="field"><label for="feat-reason">${c.esc(c.t("feat.appr.reason"))}</label>
          <textarea class="input feat-reason" id="feat-reason" maxlength="300" rows="3" placeholder="${c.esc(c.t("feat.appr.reasonPlaceholder"))}"></textarea></div>
        <div class="sheet-actions">
          <button class="btn btn-secondary" value="cancel" type="submit">${c.esc(c.t("common.cancel"))}</button>
          <button class="btn btn-danger" value="ok" type="submit">${c.esc(c.t("feat.appr.refuse"))}</button>
        </div>
      </form>`;
    document.body.append(dialog);
    dialog.addEventListener("close", () => {
      resolve(dialog.returnValue === "ok" ? dialog.querySelector("textarea").value.trim() : null);
      dialog.remove();
    }, { once: true });
    dialog.showModal();
    dialog.querySelector("textarea").focus();
  });
}

/** A request waiting for an admin: Activity shows it first, #/approbations too. */
export function pendingCard(r, i) {
  const lang = r.lang && r.lang !== "fr" ? `<span class="tag">${c.esc(r.lang === "ja" ? "JP" : r.lang.toUpperCase())}</span>` : "";
  const kind = r.kind && r.kind !== "manga" ? ` <span class="tag">${c.esc(c.t(`ops.kind.${r.kind}`))}</span>` : ""; // 2.6.0
  return `
    <article class="appr" data-id="${r.id}" data-i="${i}">
      <a class="cover" href="${c.esc(seriesHref(r))}" aria-label="${c.esc(r.title)}" tabindex="-1">${r.cover ? `<img src="${c.esc(r.cover)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">` : `<span class="cover-fallback">${c.esc(r.title)}</span>`}</a>
      <div class="appr-body">
        <p class="appr-who"><span class="avatar" aria-hidden="true">${c.esc((r.username || "?").slice(0, 1))}</span><span>${c.esc(c.t("feat.appr.asks", { who: r.username || c.t("feat.appr.gone") }))}</span><span class="appr-when">${c.esc(c.relTime(r.created_at))}</span></p>
        <h3><a href="${c.esc(seriesHref(r))}">${c.esc(r.title)}</a>${lang}${kind}</h3>
        <p class="appr-vols">${c.esc(r.volumes?.length ? c.humanVolumes(r.volumes, true, r.kind, r.ref) : c.tn(r.releases, "n.release"))}</p>
        <p class="appr-meta tnum">${c.esc([c.tn(r.releases, "n.torrent"), r.size ? c.fmtSize(r.size) : null].filter(Boolean).join(" · "))}</p>
        ${r.failed && !r.approving ? `<p class="appr-meta feat-req-reason">${c.esc(r.failed)}</p>` : ""}
        <div class="appr-actions">${r.approving ? `<span class="status" role="status" data-tone="live">${c.spinner}${c.esc(c.t("feat.appr.sending"))}</span>` : `
          <button class="btn btn-on btn-small" type="button" data-approve="${r.id}">${ICON.check}<span>${c.esc(c.t("feat.appr.approve"))}</span></button>
          <button class="btn btn-small" type="button" data-refuse="${r.id}">${ICON.cross}<span>${c.esc(c.t("feat.appr.refuse"))}</span></button>`}
        </div>
      </div>
    </article>`;
}

const sent = new Set(); // requests approved from this tab whose files are still being sent

function approved(r, errors = []) {
  c.toast(c.t("feat.appr.approved", { title: r.title, who: r.username || "" }));
  for (const e of errors) c.toast(c.t("grab.error", { title: e.title || c.t("grab.unknown"), error: e.error }), true);
  if (!errors.length && r.not_sent) c.toast(c.t("feat.req.notSent", { why: r.not_sent }), true);
  c.refreshBadge();
}

/** Hook: the requests were read again (answer of /api/admin/requests). Says how the approvals that went on in the
 * background ended; true while one still runs: the page asks again soon. */
export function settled(data) {
  for (const id of sent) {
    const r = [...data.pending, ...data.recent].find((x) => x.id === id);
    if (r?.approving) continue;
    sent.delete(id);
    if (r?.status === "approved") approved(r);
    else if (r?.failed) c.toast(r.failed, true);
  }
  return data.pending.some((r) => r.approving);
}

/** Answer a request from its "Approve" or "Refuse" button. True once the lists have to be read again. */
export async function answer(btn, pending) {
  const { approve, refuse } = btn.dataset;
  const r = pending.find((x) => String(x.id) === (approve || refuse));
  try {
    if (approve) {
      btn.disabled = true;
      btn.innerHTML = `${c.spinner} ${c.esc(c.t("feat.appr.busy"))}`;
      const res = await c.api(`/api/admin/requests/${approve}/approve`, { method: "POST" });
      if (res.started) { // many files: they are sent one after the other, without this page
        sent.add(res.request.id);
        c.toast(c.t("feat.appr.started", { title: res.request.title }));
      } else approved(res.request, res.errors);
    } else {
      const reason = await askReason(r);
      if (reason === null) return false;
      await c.api(`/api/admin/requests/${refuse}/refuse`, { method: "POST", body: { reason } });
      c.toast(c.t("feat.appr.refused", { title: r.title }));
    }
    refreshCount();
  } catch (err) {
    if (err instanceof c.AuthError) return false;
    c.toast(c.errText(err), true);
  }
  return true;
}

/** Route #/approbations (admins only). */
export async function renderApprovals(token) {
  c.setView(`<div class="page feat-approvals">
    <div class="page-head"><div><h1 class="page-title">${c.esc(activityTitle())}</h1><p class="page-sub">${c.esc(c.t("feat.appr.hint"))}</p></div>${activityTabs("approvals")}</div>
    <div id="feat-appr">${c.loadingLine()}</div></div>`, { nav: "approvals" });
  const box = document.getElementById("feat-appr");
  let data, again;

  async function load() {
    data = await c.api("/api/admin/requests");
    if (token !== c.token()) return;
    refreshCount(data);
    clearTimeout(again);
    if (settled(data)) again = setTimeout(() => token === c.token() && load().catch(() => {}), 3000);
    const off = data.approval ? "" : `<div class="banner">${c.ICON.alert}<p>${c.esc(c.t("feat.appr.off"))}</p></div>`;
    const pending = data.pending.length
      ? `<section aria-labelledby="h-feat-pending"><div class="section-head"><h2 id="h-feat-pending">${c.esc(c.t("feat.appr.pending"))}</h2><span class="count">${c.esc(c.tn(data.pending.length, "feat.n.toApprove"))}</span></div>
        <div class="appr-list stagger">${data.pending.map(pendingCard).join("")}</div></section>`
      : c.stateHtml({ icon: ICON.shield, title: c.t("feat.appr.empty"), body: c.t("feat.appr.emptyHint") });
    const recent = data.recent.length ? `
      <section class="section" aria-labelledby="h-feat-recent">
        <div class="section-head"><h2 id="h-feat-recent">${c.esc(c.t("feat.appr.recent"))}</h2></div>
        <div class="list">${data.recent.map((r) => reqRow(r, { who: true })).join("")}</div>
      </section>` : "";
    const members = data.members.length ? `
      <section class="section" aria-labelledby="h-feat-trust">
        <div class="section-head"><h2 id="h-feat-trust">${c.esc(c.t("feat.appr.trustTitle"))}</h2><span class="count section-hint">${c.esc(c.t("feat.appr.trustHint"))}</span></div>
        <div class="list">${data.members.map((m) => `
          <div class="row">
            <span class="avatar" aria-hidden="true">${c.esc(m.username.slice(0, 1))}</span>
            <div class="row-main"><div class="row-title">${c.esc(m.username)}</div>
              <div class="row-meta">${c.esc(c.t(m.trusted ? "feat.appr.trustedOn" : "feat.appr.trustedOff"))}</div></div>
            <div class="row-actions"><button class="btn btn-small${m.trusted ? " btn-on" : ""}" type="button" data-trust="${m.id}" aria-pressed="${m.trusted}" aria-label="${c.esc(c.t("feat.appr.trustLabel", { name: m.username }))}">${m.trusted ? ICON.check : ICON.shield}<span>${c.esc(c.t("feat.appr.trust"))}</span></button></div>
          </div>`).join("")}</div>
      </section>` : "";
    box.innerHTML = `${off}${pending}${recent}${members}`;
    c.applyStagger(box);
  }

  box.addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-approve], [data-refuse]");
    const trust = event.target.closest("[data-trust]");
    if (btn && !await answer(btn, data.pending)) return;
    if (!btn && !trust) return;
    try {
      if (trust) {
        trust.disabled = true;
        await c.api(`/api/admin/users/${trust.dataset.trust}/trusted`, { method: "POST", body: { trusted: trust.getAttribute("aria-pressed") !== "true" } });
      }
      await load();
    } catch (err) {
      if (err instanceof c.AuthError) return;
      c.toast(c.errText(err), true);
      await load().catch(() => {});
    }
  });
  await load();
}

/* ---------- Tidy the library (admin) ---------- */

const shelfLabel = (p) => `${c.t(kinds.get(p.kind).shelf)}${p.lang && p.lang !== "fr" ? ` ${p.lang === "ja" ? "JP" : p.lang.toUpperCase()}` : ""}`;

function tidyCard(p) {
  const dup = p.moves.filter((m) => m.duplicate).length;
  const facts = [c.tn(p.moves.length, "feat.n.rename"), dup ? c.tn(dup, "feat.n.duplicate") : null,
    p.unmapped.length ? c.tn(p.unmapped.length, "feat.n.left") : null].filter(Boolean).join(" · ");
  const moves = p.moves.map((m) => `
    <li class="tidy-move"><span class="tidy-from">${c.esc(m.from)}</span>
      <span class="tidy-to"><span aria-hidden="true">→ </span><span class="visually-hidden">${c.esc(c.t("feat.tidy.becomes"))} </span><b>${c.esc(m.to)}</b>${m.duplicate ? ` <span class="tag">${c.esc(c.t("feat.tidy.dupTag"))}</span>` : ""}${m.torrent ? ` <span class="tag">${c.esc(c.t("feat.tidy.seedTag"))}</span>` : ""}</span></li>`).join("");
  const assign = `#/import-manuel?${new URLSearchParams({ racine: `${p.kind}:${p.lang}`, chemin: p.folder })}`; // manual-import.js
  const left = p.unmapped.length ? `<p class="tidy-sub">${c.esc(c.t("feat.tidy.leftTitle"))} <a href="${c.esc(assign)}">${c.esc(c.t("mi.tidyLink"))}</a></p><ul class="tidy-moves">${p.unmapped.map((u) => `<li class="tidy-move"><span class="tidy-from">${c.esc(u)}</span></li>`).join("")}</ul>` : "";
  return `
    <details class="tidy-series">
      <summary><span class="tidy-name">${c.esc(p.folder)}</span><span class="tag">${c.esc(shelfLabel(p))}</span>${p.busy ? `<span class="tag">${c.esc(c.t("feat.tidy.busy"))}</span>` : ""}<span class="tidy-facts tnum">${c.esc(facts)}</span></summary>
      ${moves ? `<ul class="tidy-moves">${moves}</ul>` : ""}${left}
    </details>`;
}

/** Route #/ranger (admins only): the plan first, nothing moves before Apply. */
export async function renderTidy(token) {
  c.setView(`<div class="page feat-tidy">
    <div class="page-head"><div><h1 class="page-title">${c.esc(c.t("feat.tidy.title"))}</h1><p class="page-sub">${c.esc(c.t("feat.tidy.hint"))}</p></div></div>
    <div id="feat-tidy">${c.loadingLine()}</div></div>`, { nav: "settings" });
  const box = document.getElementById("feat-tidy");
  let data;

  async function load() {
    data = await c.api("/api/admin/tidy");
    if (token !== c.token()) return;
    const tot = data.totals;
    const last = data.last ? `<p class="tidy-sub">${c.esc(c.t("feat.tidy.last", { moved: data.last.moved, skipped: data.last.skipped, when: c.relTime(data.last.at) }))}</p>` : "";
    const running = data.running ? `<div class="banner" role="status">${c.spinner}<p>${c.esc(c.t("feat.tidy.running"))}</p></div>` : "";
    const restores = data.restores ? `<div class="banner">${ICON.clock}<p>${c.esc(c.tn(data.restores, "feat.n.restore"))}</p></div>` : "";
    box.innerHTML = `${running}${restores}
      <div class="banner">${data.auto ? ICON.check : ICON.clock}<p>${c.esc(c.t(data.auto ? "feat.tidy.onImport" : "feat.tidy.onImportOff"))}</p>
        <a class="btn btn-quiet btn-small" href="#/reglages/gestion-medias">${c.esc(c.t("feat.tidy.settings"))}</a></div>
      <div class="stats tidy-stats">
        <div class="stat"><strong>${c.num(tot.moves)}</strong><span>${c.esc(c.tn(tot.moves, "feat.n.rename", false))}</span></div>
        <div class="stat"><strong>${c.num(tot.duplicates)}</strong><span>${c.esc(c.tn(tot.duplicates, "feat.n.duplicate", false))}</span></div>
        <div class="stat"><strong>${c.num(tot.unmapped)}</strong><span>${c.esc(c.tn(tot.unmapped, "feat.n.left", false))}</span></div>
        <div class="stat"><strong>${c.num(data.series)}</strong><span>${c.esc(c.tn(data.series, "feat.n.seriesFolder", false))}</span></div>
      </div>
      <div class="tidy-apply">
        <button class="btn btn-primary" type="button" data-apply${!tot.moves || data.running ? " disabled" : ""}>${c.esc(c.t("feat.tidy.apply"))}</button>
        ${last}
      </div>
      ${data.plans.length ? `<section class="section" aria-labelledby="h-tidy-plan"><div class="section-head"><h2 id="h-tidy-plan">${c.esc(c.t("feat.tidy.plan"))}</h2><span class="count">${c.esc(c.tn(data.plans.length, "feat.n.seriesFolder"))}</span></div>
        <div class="tidy-list">${data.plans.map(tidyCard).join("")}</div></section>`
        : c.stateHtml({ icon: ICON.check, title: c.t("feat.tidy.clean"), body: c.t("feat.tidy.cleanHint") })}`;
    return data.running ? 4000 : null;
  }

  box.addEventListener("click", async (event) => {
    const apply = event.target.closest("[data-apply]");
    if (!apply) return;
    try {
      const ok = await c.confirmDialog({ title: c.t("feat.tidy.confirmTitle"), body: c.t("feat.tidy.confirmBody", { n: data.totals.moves }), confirm: c.t("feat.tidy.apply") });
      if (!ok) return;
      apply.disabled = true;
      await c.api("/api/admin/tidy", { method: "POST", body: {} });
      c.toast(c.t("feat.tidy.started"));
      await refresh();
    } catch (err) {
      if (err instanceof c.AuthError) return;
      c.toast(c.errText(err), true);
      await refresh().catch(() => {});
    }
  });

  async function refresh() {
    const next = await load();
    if (next && token === c.token()) setTimeout(() => { if (token === c.token()) refresh().catch(() => {}); }, next);
  }
  await refresh();
}

/* ---------- Year in review (wrapped.js, loaded on demand) ---------- */

/** Route #/bilan?y=YYYY. */
export async function renderWrapped(token, params) {
  const wrapped = await import("./wrapped.js?v=37");
  if (token === c.token()) await wrapped.render(token, params, c);
}

function offlineBanner(on) {
  let el = document.getElementById("feat-offline");
  if (!on) { el?.remove(); return; }
  if (el) return;
  document.getElementById("main").insertAdjacentHTML("beforebegin", `<div class="banner banner-warn banner-offline feat-offline" id="feat-offline" role="status">${ICON.offline}<p><strong>${c.esc(c.t("feat.offline.title"))}</strong> ${c.esc(c.t("feat.offline.body"))}</p></div>`);
  el = document.getElementById("feat-offline");
}

const INSTALL_KEY = "lire:install-hint";

function isAppleTouch() {
  const ua = navigator.userAgent;
  return /iPad|iPhone|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
}

function standalone() {
  return navigator.standalone === true || window.matchMedia?.("(display-mode: standalone)").matches;
}

/** iPad and iPhone in Safari get the install hint, once. */
function maybeInstallHint() {
  let seen = "";
  try { seen = localStorage.getItem(INSTALL_KEY) || ""; } catch { return; }
  if (seen || standalone() || !isAppleTouch() || document.getElementById("feat-install")) return;
  try { localStorage.setItem(INSTALL_KEY, String(Date.now())); } catch { /* private mode */ }
  const device = /iPhone|iPod/.test(navigator.userAgent) ? "iPhone" : "iPad";
  document.body.insertAdjacentHTML("beforeend", `
    <aside class="feat-install" id="feat-install" data-device="${device}" aria-labelledby="feat-install-title">
      <img src="/static/icon-180.png" alt="" width="56" height="56">
      <div>
        <h2 id="feat-install-title">${c.esc(c.t("feat.install.title", { device }))}</h2>
        <p>${c.esc(c.t("feat.install.step1"))} <span class="feat-share">${ICON.share}<span class="visually-hidden">${c.esc(c.t("feat.install.share"))}</span></span> ${c.esc(c.t("feat.install.step2"))}</p>
      </div>
      <button class="btn btn-secondary btn-small" type="button" data-install-ok>${c.esc(c.t("feat.install.ok"))}</button>
    </aside>`);
  const el = document.getElementById("feat-install");
  el.querySelector("[data-install-ok]").addEventListener("click", () => el.remove());
}

/** Hook: every route change (signed in). */
export function routed() {
  syncNav();
  maybeInstallHint();
  setupBell();
  setUnread(unread); // the language may have changed: relabel the bell
}

/* ---------- Notifications: bell, badge and panel ---------- */

const NOTIF_POLL = 60000;
let unread = 0;
let notifPolled = 0;
let notifOldest = 0;

function setUnread(n) {
  unread = Number(n) || 0;
  const badge = document.getElementById("bell-badge");
  const bell = document.getElementById("bell");
  if (!badge || !bell) return;
  badge.hidden = !unread;
  badge.textContent = unread > 99 ? "99+" : String(unread);
  bell.setAttribute("aria-label", unread ? `${c.t("notif.title")}, ${c.tn(unread, "notif.n.unread")}` : c.t("notif.title"));
  document.getElementById("notif-all").hidden = !unread;
}

async function pollUnread(force = false) {
  if (!c.me.username || document.hidden || (!force && Date.now() - notifPolled < NOTIF_POLL - 1000)) return;
  notifPolled = Date.now();
  try {
    setUnread((await c.api("/api/notifications/unread")).unread);
  } catch { /* best effort: the next tick retries */ }
}

/** Sentence for one event: the title is the subject (series or release), the body its detail. */
function notifText(n) {
  if (!n.body && EMPTY_BODY.has(n.kind)) return c.t(`notif.${n.kind}0`);
  return c.t(`notif.${n.kind}`, { body: n.body || "" });
}
const EMPTY_BODY = new Set(["imported", "failed", "blocklisted", "request_approved", "request_refused", "grabbed"]);

function notifItem(n) {
  const tag = n.link ? "a" : "button";
  const attrs = n.link ? `href="${c.esc(n.link)}"` : `type="button"`;
  return `<li><${tag} class="notif-item${n.read_at ? "" : " is-unread"}" ${attrs} data-id="${n.id}">
    <span class="notif-dot" aria-hidden="true"></span>
    <span class="notif-body">
      ${n.read_at ? "" : `<span class="visually-hidden">${c.esc(c.t("notif.unread"))}, </span>`}
      <strong>${c.esc(n.title)}</strong>
      <span>${c.esc(notifText(n))}</span>
      <time datetime="${new Date(n.created_at * 1000).toISOString()}">${c.esc(c.relTime(n.created_at))}</time>
    </span></${tag}></li>`;
}

async function loadNotifs(more = false) {
  const list = document.getElementById("notif-list");
  const moreBtn = document.getElementById("notif-more");
  if (!more) list.innerHTML = `<li class="notif-empty">${c.esc(c.t("notif.loading"))}</li>`;
  try {
    const data = await c.api(`/api/notifications${more ? `?before=${notifOldest}` : ""}`);
    setUnread(data.unread);
    notifPolled = Date.now();
    if (!more) list.innerHTML = "";
    list.insertAdjacentHTML("beforeend", data.items.map(notifItem).join(""));
    if (!list.children.length) list.innerHTML = `<li class="notif-empty">${c.esc(c.t("notif.empty"))}</li>`;
    if (data.items.length) notifOldest = data.items[data.items.length - 1].id;
    moreBtn.hidden = !data.more;
  } catch (err) {
    if (!more) list.innerHTML = `<li class="notif-empty">${c.esc(c.errText(err))}</li>`;
  }
}

function markItemRead(item) {
  item.classList.remove("is-unread");
  item.querySelector(".visually-hidden")?.remove();
}

function setupBell() {
  const panel = document.getElementById("notif-panel");
  if (!panel || panel.dataset.ready) return;
  panel.dataset.ready = "1";
  panel.addEventListener("toggle", (event) => { if (event.newState === "open") loadNotifs(); });
  document.getElementById("notif-more").addEventListener("click", () => loadNotifs(true));
  document.getElementById("notif-all").addEventListener("click", async () => {
    try {
      setUnread((await c.api("/api/notifications/read-all", { method: "POST" })).unread);
      panel.querySelectorAll(".is-unread").forEach(markItemRead);
    } catch (err) { c.toast(c.errText(err), true); }
  });
  document.getElementById("notif-list").addEventListener("click", (event) => {
    const item = event.target.closest(".notif-item");
    if (!item) return;
    if (item.classList.contains("is-unread")) {
      markItemRead(item);
      c.api(`/api/notifications/${item.dataset.id}/read`, { method: "POST" }).then((r) => setUnread(r.unread), () => {});
    }
    panel.hidePopover(); // a link item then follows its href
  });
  document.addEventListener("visibilitychange", () => pollUnread(true));
  window.addEventListener("focus", () => pollUnread(true));
  setInterval(() => pollUnread(), NOTIF_POLL);
  pollUnread(true);
}

/* ---------- Links between series ---------- */

const HAVE = { library: "check", followed: "bell", requested: "clock" }; // what Lire has of a series -> its icon

/** Hook, at the end of a manga series page: its universe, then what its readers recommend. Asked when the reader comes near;
 *  without an answer, or without anything to show, the page stays as it is. */
export function related(page, anilistId) {
  const box = document.createElement("div");
  page.append(box);
  const near = new IntersectionObserver(async (entries) => {
    if (box.isConnected && !entries.some((e) => e.isIntersecting)) return;
    near.disconnect();
    if (!box.isConnected) return;
    let found;
    try { found = await c.api(`/api/series/${anilistId}/related`); } catch { return box.remove(); } // a bonus: nothing to say when it fails
    const row = (key, cards) => (cards.length ? `<section class="section" aria-labelledby="h-rel-${key}">
      <div class="section-head"><h2 id="h-rel-${key}">${c.esc(c.t(`feat.rel.${key}`))}</h2></div>
      <div class="rail">${cards.map((e) => c.resultCard(e, e.title, {
        link: e.relation && c.t(`feat.rel.${e.relation}`),
        state: HAVE[e.state] ? `${c.ICON[HAVE[e.state]]}<span class="feat-al-state">${c.esc(c.t(`feat.al.state.${e.state}`))}</span>` : "",
      })).join("")}</div></section>` : "");
    c.remember([...found.universe, ...found.similar]);
    box.innerHTML = row("universe", found.universe) + row("similar", found.similar);
    if (!box.firstElementChild) box.remove();
  }, { rootMargin: "600px 0px" });
  near.observe(box);
}

/* ---------- AniList: the reader's public lists, follow what they read ---------- */

const AL_LANGS = ["fr", "en", "ja", "es", "it", "de"];
const AL_DONE = new Set(["followed", "requested"]);

function alRow(e, approval) {
  const href = `#/serie/${e.id}?${new URLSearchParams({ q: e.title })}`;
  const action = AL_DONE.has(e.state) ? "" : `<button class="btn btn-small btn-secondary" type="button" data-al-follow="${e.id}" aria-label="${c.esc(c.t(approval ? "feat.al.askLabel" : "feat.al.followLabel", { title: e.title }))}">${ICON.plus}<span>${c.esc(c.t(approval ? "feat.req.ask" : "feat.al.follow"))}</span></button>`;
  const cover = e.cover ? `<img class="feat-al-cover" src="${c.esc(e.cover)}" alt="" loading="lazy" width="44" height="64">` : `<span class="feat-al-cover" aria-hidden="true"></span>`;
  return `<div class="row feat-al-row" data-state="${c.esc(e.state)}">
    ${cover}
    <div class="row-main"><div class="row-title"><a href="${c.esc(href)}">${c.esc(e.title)}</a></div>
      <div class="row-meta"><span class="feat-al-state">${c.esc(c.t(`feat.al.state.${e.state}`))}</span>${e.progress ? `<span>${c.esc(c.t("feat.al.progress", { n: e.progress }))}</span>` : ""}</div></div>
    <div class="row-actions">${action}</div>
  </div>`;
}

function alSection(id, title, entries, approval, extra = "") {
  const body = entries.length
    ? `<div class="list">${entries.map((e) => alRow(e, approval)).join("")}</div>`
    : `<p class="section-hint">${c.esc(c.t("feat.al.empty"))}</p>`;
  return `<section class="section" aria-labelledby="${id}">
    <div class="section-head"><h2 id="${id}">${c.esc(title)}</h2><span class="count">${c.esc(String(entries.length))}</span>${extra}</div>
    ${body}</section>`;
}

/** Sending what is read to AniList: get a code there and paste it, then a switch and what went last. How far AniList is
 * behind comes after the page (alBehind): it takes a few requests. */
function alSend(p, linked = false) {
  if (!p) return "";
  const say = (key, params) => c.esc(c.t(key, params));
  const warn = p.expired || p.failed ? `<div class="banner">${c.ICON.alert}<p>${say(p.expired ? "feat.al.send.expired" : "feat.al.send.failed")}</p></div>` : "";
  const last = p.sent.length ? `<p class="section-hint">${say("feat.al.send.last", { when: c.relTime(p.sent_at),
    list: p.sent.map((s) => c.t("feat.al.send.one", { title: s.title, n: s.volumes })).join(", ") })}</p>` : "";
  const connect = p.authorize ? `<p class="section-hint">${say("feat.al.send.step")}</p>
    <form class="feat-al-code" id="feat-al-code-form" novalidate>
      <a class="btn btn-secondary" href="${c.esc(p.authorize)}" target="_blank" rel="noopener noreferrer">${say("feat.al.send.get")}</a>
      <div class="field"><label for="feat-al-code">${say("feat.al.send.code")}</label>
        <input class="input" id="feat-al-code" name="code" type="password" autocomplete="off" autocapitalize="none" spellcheck="false" required maxlength="6000"></div>
      <button class="btn btn-primary" type="submit">${say("feat.al.send.connect")}</button>
    </form>` : "";
  const run = `<div class="feat-al-settings">
      <button class="btn btn-small${p.on ? " btn-on" : ""}" type="button" data-al-send aria-pressed="${p.on}">${p.on ? ICON.check : ICON.clock}<span>${say("feat.al.send.toggle")}</span></button>
      <p class="section-hint">${say(p.on ? "feat.al.send.on" : "feat.al.send.off")}</p></div>`;
  return `<section class="section feat-al-send" aria-labelledby="h-feat-al-send">
    <div class="section-head"><h2 id="h-feat-al-send">${say(linked ? "feat.al.send.title" : "feat.al.link")}</h2></div>
    ${p.connected ? "" : `<p class="section-hint">${say("feat.al.send.hint")}</p>`}${warn}${p.connected ? run : connect}${last}
    <div id="feat-al-behind"></div></section>`;
}

function alBehind(data) {
  const all = data.pending ? `<button class="btn btn-secondary" type="button" data-al-send-all>${c.esc(c.t("feat.al.send.all", { what: c.tn(data.pending, "n.series") }))}</button>` : "";
  const unknown = data.unknown.length ? `<details class="more"><summary><span>${c.esc(c.t("feat.al.send.unknown", { n: data.unknown.length }))}</span></summary>
    <p class="note">${c.esc(c.t("feat.al.send.unknownHint"))}</p><p class="note">${c.esc(data.unknown.join(", "))}</p></details>` : "";
  return all + unknown;
}

/** Route #/anilist: link an AniList account, see its lists against the library, follow what is being read. */
export async function renderAniList(token) {
  c.setView(`<div class="page feat-anilist">
    <div class="page-head"><div><h1 class="page-title">AniList</h1><p class="page-sub">${c.esc(c.t("feat.al.hint"))}</p></div></div>
    <div id="feat-al">${c.loadingLine()}</div></div>`, { nav: "anilist" });
  const box = document.getElementById("feat-al");
  let data;

  async function load(refresh = false) {
    data = await c.api(`/api/anilist${refresh ? "?refresh=1" : ""}`);
    if (token !== c.token()) return;
    if (!data.linked) {
      const byName = `<form class="feat-al-link" id="feat-al-form" novalidate>
        <div class="field"><label for="feat-al-name">${c.esc(c.t("feat.al.username"))}</label>
          <input class="input" id="feat-al-name" name="username" autocomplete="off" autocapitalize="none" spellcheck="false" required minlength="2" maxlength="30"></div>
        <p class="section-hint">${c.esc(c.t("feat.al.publicHint"))}</p>
        <div><button class="btn btn-primary" type="submit">${c.esc(c.t("feat.al.link"))}</button></div>
      </form>`;
      const code = alSend(data.progress); // "" when this server offers no sending: the name is then the only way in
      box.innerHTML = code ? `${code}<details class="more feat-al-name"><summary><span>${c.esc(c.t("feat.al.nameOnly"))}</span>${c.ICON.chevron}</summary>${byName}</details>` : byName;
      return;
    }
    const approval = data.approval_required;
    const current = data.lists.current || [];
    const todo = current.filter((e) => !AL_DONE.has(e.state)).length;
    const all = todo ? `<button class="btn btn-small btn-primary" type="button" data-al-all>${ICON.plus}<span>${c.esc(c.t(approval ? "feat.al.askAll" : "feat.al.followAll"))}</span></button>` : "";
    const last = data.last_result?.error ? `<div class="banner">${c.ICON.alert}<p>${c.esc(c.t("feat.al.syncFailed"))}</p></div>` : "";
    const queued = data.queued ? `<p class="section-hint">${c.esc(c.t("feat.al.queued", { n: data.queued }))}</p>` : "";
    box.innerHTML = `
      <div class="feat-al-account">
        <p>${c.esc(c.t("feat.al.linkedAs", { name: data.username }))}</p>
        <button class="btn btn-small btn-quiet" type="button" data-al-refresh>${c.esc(c.t("feat.al.refresh"))}</button>
        <button class="btn btn-small btn-quiet" type="button" data-al-unlink>${c.esc(c.t("feat.al.unlink"))}</button>
      </div>
      <div class="feat-al-settings">
        <button class="btn btn-small${data.sync ? " btn-on" : ""}" type="button" data-al-sync aria-pressed="${data.sync}">${data.sync ? ICON.check : ICON.clock}<span>${c.esc(c.t("feat.al.sync"))}</span></button>
        <label class="feat-al-lang">${c.esc(c.t("feat.al.lang"))}
          <select class="input" data-al-lang>${AL_LANGS.map((l) => `<option value="${l}"${l === data.lang ? " selected" : ""}>${c.esc(c.t(`lang.${l}`))}</option>`).join("")}</select></label>
        <p class="section-hint">${c.esc(c.t(data.sync ? (approval ? "feat.al.syncOnAsk" : "feat.al.syncOn") : "feat.al.syncOff"))}</p>
      </div>
      ${last}${queued}${alSend(data.progress, true)}
      ${alSection("h-feat-al-current", c.t("feat.al.current"), current, approval, all)}
      ${alSection("h-feat-al-planning", c.t("feat.al.planning"), data.lists.planning || [], approval)}`;
    c.applyStagger(box);
    if (data.progress?.on) loadBehind();
  }

  async function loadBehind() {
    try {
      const behind = await c.api("/api/anilist/progress");
      const place = document.getElementById("feat-al-behind");
      if (token === c.token() && place) place.innerHTML = alBehind(behind);
    } catch { /* the page stands without it */ }
  }

  function done(res, title) {
    if (res.request) c.toast(c.t("feat.al.requested", { title }));
    else if (res.queued) c.toast(c.t("feat.al.queued", { n: res.queued }));
    else if (res.followed) c.toast(c.t("feat.al.followed", { n: res.followed }));
    else c.toast(c.t("feat.al.nothingNew"));
  }

  box.addEventListener("submit", async (event) => {
    event.preventDefault();
    const code = event.target.id === "feat-al-code-form";
    const input = event.target.querySelector("input");
    const btn = event.target.querySelector("button");
    const value = input.value.trim();
    if (!value) { input.focus(); return; }
    btn.disabled = true;
    try {
      if (code) await c.api("/api/anilist/connect", { method: "POST", body: { code: value } });
      else await c.api("/api/anilist/link", { method: "POST", body: { username: value } });
      if (code) c.toast(c.t("feat.al.send.connected"));
      await load();
    } catch (err) {
      if (err instanceof c.AuthError) return;
      c.toast(c.errText(err), true);
      btn.disabled = false;
    }
  });

  box.addEventListener("change", async (event) => {
    const select = event.target.closest("[data-al-lang]");
    if (!select) return;
    try { await c.api("/api/anilist/settings", { method: "PUT", body: { lang: select.value } }); } catch (err) {
      if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
    }
  });

  box.addEventListener("click", async (event) => {
    const one = event.target.closest("[data-al-follow]");
    const all = event.target.closest("[data-al-all]");
    const sync = event.target.closest("[data-al-sync]");
    const unlink = event.target.closest("[data-al-unlink]");
    const refresh = event.target.closest("[data-al-refresh]");
    const send = event.target.closest("[data-al-send]");
    const sendAll = event.target.closest("[data-al-send-all]");
    const btn = one || all || sync || unlink || refresh || send || sendAll;
    if (!btn) return;
    try {
      if (unlink) {
        const ok = await c.confirmDialog({ title: c.t("feat.al.unlinkTitle"), body: c.t("feat.al.unlinkBody"), confirm: c.t("feat.al.unlink"), danger: true });
        if (!ok) return;
        await c.api("/api/anilist", { method: "DELETE" });
      }
      btn.disabled = true;
      if (one) {
        const entry = [...data.lists.current, ...data.lists.planning].find((e) => String(e.id) === one.dataset.alFollow);
        btn.innerHTML = `${c.spinner} ${c.esc(c.t("feat.al.busy"))}`;
        done(await c.api("/api/anilist/follow", { method: "POST", body: { ids: [Number(one.dataset.alFollow)] } }), entry?.title || "");
      }
      if (all) done(await c.api("/api/anilist/follow", { method: "POST", body: { all_current: true } }), "");
      if (send) await c.api("/api/anilist/progress", { method: "PUT", body: { on: send.getAttribute("aria-pressed") !== "true" } });
      if (sendAll) {
        const { pending } = await c.api("/api/anilist/progress/send", { method: "POST" });
        c.toast(c.t("feat.al.send.sending", { what: c.tn(pending, "n.series") }));
        btn.remove();
        return;
      }
      if (sync) await c.api("/api/anilist/settings", { method: "PUT", body: { sync: sync.getAttribute("aria-pressed") !== "true" } });
      await load(Boolean(refresh));
    } catch (err) {
      if (err instanceof c.AuthError) return;
      c.toast(c.errText(err), true);
      await load().catch(() => {});
    }
  });
  await load();
}
