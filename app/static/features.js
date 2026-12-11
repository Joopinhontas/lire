// Reader features layered on app.js: library filters and stats, next volume, member requests and approvals,
// replacing a stuck download, install hint and offline banner. app.js hands over its helpers through init()
// and calls the hooks below; nothing here touches app.js internals directly.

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
  gaps: svg('<path d="M4 4h3v16H4zM9 4h3v16H9zM16 4h4v16h-4z"/><path d="M14 8v8" stroke-dasharray="2 2.5"/>'),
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
  document.getElementById("menu-anilist")?.addEventListener("click", () => document.getElementById("menu")?.hidePopover?.());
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
  history.replaceState(null, "", `${path || "#/"}${qs ? `?${qs}` : ""}`); // no hashchange: no re-render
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

/** Hook: the library page is on screen (before its grid loads). */
export function libraryShown(token) {
  const head = document.querySelector(".page-head");
  const bar = document.querySelector(".lib-bar");
  if (!head || !bar) return;
  head.insertAdjacentHTML("afterend", '<section class="feat-stats" id="feat-stats" aria-labelledby="h-feat-stats" hidden></section>');
  bar.insertAdjacentHTML("afterend", '<div class="feat-filters" id="feat-filters" hidden></div>');
  document.getElementById("feat-stats").insertAdjacentHTML("afterend", libraryLinks());
  loadStats(token);
}

/** Library entry points: the year in review in December and January, completing the collection always. */
function libraryLinks() {
  const now = new Date();
  const month = now.getMonth() + 1;
  const year = month === 1 ? now.getFullYear() - 1 : now.getFullYear();
  const wrapped = month === 12 || month === 1 ? `
    <a class="wr-teaser" href="#/bilan?y=${year}">
      <span class="wr-teaser-year tnum" aria-hidden="true">${year}</span>
      <span class="wr-teaser-text"><strong>${c.esc(c.t("wr.teaser.title", { year }))}</strong><span>${c.esc(c.t("wr.teaser.body"))}</span></span>
      ${c.ICON.arrow}
    </a>` : "";
  return `<div class="feat-links">${wrapped}
    <a class="btn btn-quiet btn-small" href="#/collection">${ICON.gaps}<span>${c.esc(c.t("col.nav"))}</span></a></div>`;
}

async function loadStats(token) {
  const box = document.getElementById("feat-stats");
  let s;
  try { s = await c.api("/api/stats"); } catch { return; }
  if (token !== c.token() || !box) return;
  if (!s.available) {
    if (s.reason === "kavita_down") {
      box.innerHTML = `<h2 class="visually-hidden" id="h-feat-stats">${c.esc(c.t("feat.stats.title"))}</h2><div class="banner">${c.ICON.alert}<p>${c.esc(c.t("feat.stats.down"))}</p></div>`;
      box.hidden = false;
    }
    return;
  }
  const figure = (value, label) => `<div class="read-fig"><dt>${c.esc(label)}</dt><dd class="tnum">${c.esc(c.num(value))}</dd></div>`;
  const top = s.top ? `
    <button class="read-top" type="button" data-open="${s.top.id}" data-kind="manga" aria-label="${c.esc(`${c.t("feat.stats.top")} : ${s.top.name}`)}">
      <span class="cover"><img src="${c.esc(s.top.cover)}" alt="" loading="lazy" decoding="async"></span>
      <span class="read-top-text"><b>${c.esc(s.top.name)}</b>
        <span>${c.esc([c.t("feat.stats.top"), s.top.volume ? c.t("feat.stats.topVolume", { v: s.top.volume, pct: s.top.pct }) : c.t("feat.stats.topPct", { pct: s.top.pct })].join(" · "))}</span>
        <span class="bar" data-tone="done" role="progressbar" aria-label="${c.esc(s.top.name)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${s.top.pct}"><span data-p="${s.top.pct / 100}"></span></span>
      </span>
    </button>` : "";
  // One reading card, not a row of metric tiles: the series furthest along leads, the month's figures follow.
  box.innerHTML = `
    <h2 class="visually-hidden" id="h-feat-stats">${c.esc(c.t("feat.stats.title"))}</h2>
    <div class="read-card${top ? "" : " read-card-plain"}">
      ${top}
      <dl class="read-figs">
        ${figure(s.volumes_month, c.tn(s.volumes_month, "feat.n.volumeMonth", false))}
        ${figure(s.pages, c.tn(s.pages, "feat.n.pageRead", false))}
        ${figure(s.series_done, c.tn(s.series_done, "feat.n.seriesDone", false))}
      </dl>
    </div>`;
  c.applyStagger(box);
  box.hidden = false;
}

let lib = null; // grid currently shown: { box, data, counts }

/** Hook: the library grid was (re)drawn. Applies the filter and search kept in the URL. */
export function libraryDrawn({ box, data }) {
  const bar = document.getElementById("feat-filters");
  if (!bar) return;
  if (!data.series.length) { bar.hidden = true; return; }
  lib = { box, data, counts: Object.fromEntries(FILTERS.map((f) => [f, data.series.filter((s) => matches(s, f)).length])) };
  if (!bar.dataset.ready) {
    bar.innerHTML = `
      <div class="chips feat-chips" role="group" aria-label="${c.esc(c.t("feat.filter.label"))}"></div>
      <div class="search-box search-box-compact feat-find">${ICON.search}
        <label class="visually-hidden" for="feat-q">${c.esc(c.t("feat.filter.search"))}</label>
        <input class="input" id="feat-q" type="search" autocomplete="off" autocorrect="off" spellcheck="false" enterkeyhint="search" placeholder="${c.esc(c.t("feat.filter.placeholder"))}">
      </div>
      <p class="hint feat-count tnum" aria-live="polite"></p>`;
    bar.dataset.ready = "1";
    const input = bar.querySelector("#feat-q");
    input.value = hashParams().get("q") || "";
    input.addEventListener("input", () => { setHashParams({ q: input.value.trim() }); applyFilters(); });
    bar.querySelector(".feat-chips").addEventListener("click", (event) => {
      const chip = event.target.closest("[data-f]");
      if (!chip) return;
      setHashParams({ f: chip.dataset.f === "all" ? "" : chip.dataset.f });
      applyFilters();
    });
  }
  bar.hidden = false;
  applyFilters();
}

function applyFilters() {
  const bar = document.getElementById("feat-filters");
  if (!bar || !lib) return;
  const { box, data, counts } = lib;
  const p = hashParams();
  const f = FILTERS.includes(p.get("f")) ? p.get("f") : "all";
  const q = fold(p.get("q"));
  // status chips are always there (even at 0, so "Terminés" never vanishes); "recent" only when it has series
  bar.querySelector(".feat-chips").innerHTML = FILTERS.filter((x) => x !== "recent" || x === f || counts[x]).map((x) =>
    `<button class="chip" type="button" data-f="${x}" aria-pressed="${x === f}">${x === f ? ICON.check : ""}${c.esc(c.t(`feat.filter.${x}`))}<small>${counts[x]}</small></button>`).join("");
  const byId = new Map(data.series.map((s) => [String(s.id), s]));
  let shown = 0;
  for (const card of box.querySelectorAll(".covers > *")) {
    const id = card.dataset.open || card.querySelector("[data-delete]")?.dataset.delete;
    const s = byId.get(String(id));
    const visible = Boolean(s) && matches(s, f) && (!q || fold(s.name).includes(q));
    card.hidden = !visible;
    shown += visible ? 1 : 0;
  }
  box.querySelector(".feat-none")?.remove();
  if (!shown) box.insertAdjacentHTML("beforeend", `<div class="feat-none">${c.stateHtml({ icon: ICON.search, title: c.t("feat.filter.none"), body: c.t("feat.filter.noneHint") })}</div>`);
  bar.querySelector(".feat-count").textContent = f === "all" && !q ? "" : c.t("feat.filter.count", { shown, total: data.series.length });
}

/* ---------- Continue reading: next volume, complete the series ---------- */

/** Hook: the "Reprendre" rail finished loading (it may be empty). */
export async function continueDrawn(token, box) {
  let data;
  try { data = await c.api("/api/resume"); } catch { return; }
  if (token !== c.token() || !data.series.length) return;
  if (!box.querySelector(".rail")) {
    box.innerHTML = `<div class="section-head"><h2 id="h-continue">${c.esc(c.t("lib.continue"))}</h2></div><div class="rail continue-rail"></div>`;
  }
  const rail = box.querySelector(".rail");
  for (const s of data.series) {
    const badge = s.lang ? `<span class="lang-badge">${c.esc(s.lang === "ja" ? "JP" : s.lang.toUpperCase())}</span>` : "";
    const done = s.finished ? c.t("feat.next.finished", { n: s.finished }) : c.t("progress.done");
    const missing = s.missing.length ? c.tn(s.missing.length, "feat.n.missing") : "";
    const actions = [];
    if (s.next) {
      actions.push(`<button class="btn btn-secondary btn-small" type="button" data-feat-next="${s.id}" data-volume="${s.next.volumeId}" aria-label="${c.esc(c.t("feat.next.openLabel", { n: s.next.number, name: s.name }))}">${ICON.next}<span>${c.esc(c.t("feat.next.open", { n: s.next.number }))}</span></button>`);
    }
    if (s.complete) {
      actions.push(`<a class="btn btn-quiet btn-small" href="${c.esc(s.complete)}" aria-label="${c.esc(c.t("feat.next.completeLabel", { name: s.name, what: missing || c.t("feat.next.more") }))}">${ICON.plus}<span>${c.esc(c.t("feat.next.complete"))}</span></a>`);
    }
    // One card per series: cover opens the sheet, the body says where the reader stands and what comes next.
    const card = `<div class="resume resume-next">
        <button class="cover cover-button" type="button" data-open="${s.id}" data-kind="${c.esc(s.kind)}" aria-label="${c.esc(s.name)}"><img src="${c.esc(s.cover)}" alt="" loading="lazy" decoding="async">${badge}</button>
        <span class="resume-body"><strong>${c.esc(s.name)}</strong>
          <span class="status" data-tone="done">${ICON.check}${c.esc([done, missing].filter(Boolean).join(" · "))}</span>
          ${actions.length ? `<span class="resume-actions">${actions.join("")}</span>` : ""}</span>
      </div>`;
    const item = rail.querySelector(`[data-unread="${Number(s.id)}"]`)?.closest(".continue-item");
    if (item) item.querySelector(".resume").outerHTML = card;
    else rail.insertAdjacentHTML("afterbegin", `<div class="continue-item">${card}</div>`);
  }
  box.hidden = false;
  c.applyStagger(box);
  box.addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-feat-next]");
    if (!btn) return;
    btn.disabled = true;
    try {
      const res = await c.api(`/api/library/${btn.dataset.featNext}/open`, { method: "POST", body: { volumeId: Number(btn.dataset.volume), page: 1 } });
      location.href = res.url;
    } catch (err) {
      if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
      btn.disabled = false;
    }
  });
}

/* ---------- Requests: series sheet ---------- */

const REQ_ICON = { approved: () => ICON.check, refused: () => ICON.cross, pending: () => ICON.clock };
const REQ_TONE = { approved: "done", refused: "bad", pending: "idle" };
const reqIcon = (status) => (REQ_ICON[status] || REQ_ICON.pending)();
const reqState = (status) => `<span class="status" data-tone="${REQ_TONE[status] || "idle"}">${reqIcon(status)}${c.esc(c.t(`feat.req.${status}`))}</span>`;

function requestLine(r, { withTitle = false } = {}) {
  const when = r.status === "pending" ? c.relTime(r.created_at) : c.relTime(r.decided_at || r.created_at);
  const vols = r.volumes?.length ? c.humanVolumes(r.volumes) : c.tn(r.releases, "n.release");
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
    go.innerHTML = `${c.ICON.down} ${c.esc(c.t("feat.req.ask"))}`;
    document.getElementById("grab-form")?.insertAdjacentHTML("afterbegin", `<p class="hint feat-ask-hint">${c.esc(c.t("feat.req.askHint"))}</p>`);
    const follow = document.querySelector("[data-follow]");
    if (follow?.getAttribute("aria-pressed") === "false") follow.hidden = true; // following grabs on its own: trusted only
  }
  const shown = res.requests.filter((r) => r.status === "pending" || Date.now() / 1000 - (r.decided_at || 0) < 14 * 86400).slice(0, 3);
  if (!shown.length) return;
  const html = shown.map((r) => `
    <div class="banner feat-req${r.status === "refused" ? " banner-warn" : ""}" data-status="${c.esc(r.status)}">
      ${reqIcon(r.status)}
      <p><strong>${c.esc(c.t(`feat.req.${r.status}Line`, { who: r.username || "" }))}</strong>
        <span>${c.esc(requestLine(r))}</span>
        ${r.reason ? `<span class="feat-req-reason">${c.esc(c.t("feat.req.reason", { reason: r.reason }))}</span>` : ""}</p>
      ${r.status === "pending" && !res.approval_required && c.me.role === "admin" ? `<a class="btn btn-secondary btn-small" href="#/approbations">${c.esc(c.t("feat.appr.open"))}</a>` : ""}
      ${r.status === "pending" && c.me.role !== "admin" ? `<button class="btn btn-quiet btn-small" type="button" data-cancel-req="${r.id}">${c.esc(c.t("feat.req.cancel"))}</button>` : ""}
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
  if (res.request) c.toast(c.t("feat.req.sent", { vols: res.request.label ? c.humanVolumes(res.request.volumes) : "" }));
}

/* ---------- Downloads: member requests, stuck sources (admin) ---------- */

/** Hook: the downloads page is on screen. */
export async function downloadsShown(token) {
  const head = document.querySelector(".page > .page-head");
  if (!head) return;
  head.insertAdjacentHTML("afterend", '<div id="feat-dl"></div>');
  const box = document.getElementById("feat-dl");
  box.addEventListener("click", onDownloadsClick);
  await drawDownloads(token, box);
}

async function drawDownloads(token, box) {
  const admin = c.me.role === "admin";
  const [mine, stuck, queue] = await Promise.allSettled([
    admin ? Promise.resolve(null) : c.api("/api/requests"),
    admin ? c.api("/api/admin/stalled") : Promise.resolve(null),
    admin ? c.api("/api/admin/requests") : Promise.resolve(null),
  ]);
  if (token !== c.token()) return;
  let html = "";
  const pending = queue.value?.pending?.length || 0;
  if (pending) {
    html += `<div class="banner banner-warn feat-appr-link">${ICON.shield}<p><strong>${c.esc(c.tn(pending, "feat.n.toApprove"))}</strong></p><a class="btn btn-secondary btn-small" href="#/approbations">${c.esc(c.t("feat.appr.open"))}${c.ICON.arrow}</a></div>`;
  }
  if (stuck.value?.items?.length) {
    html += `<section class="section feat-stuck" aria-labelledby="h-feat-stuck">
      <div class="section-head"><h2 id="h-feat-stuck">${c.esc(c.t("feat.stuck.title"))}</h2><span class="count section-hint">${c.esc(c.t("feat.stuck.hint"))}</span></div>
      <div class="list">${stuck.value.items.map((i) => `
        <div class="row feat-stuck-row" data-tone="bad">
          <span class="row-lead" aria-hidden="true">${c.ICON.alert}</span>
          <div class="row-main">
            <div class="row-title">${c.esc(i.folder)}</div>
            <div class="row-meta">${c.statusHtml(i.state)}<span class="tnum">${Math.floor(i.progress * 100)} %</span><span>${c.esc(c.tn(i.seeds, "n.source"))}</span>${i.stuck_for ? `<span>${c.esc(c.t("feat.stuck.for", { min: Math.max(1, Math.round(i.stuck_for / 60)) }))}</span>` : ""}</div>
            <div class="rel-raw" title="${c.esc(i.name)}">${c.esc(i.name)}</div>
          </div>
          <div class="row-actions"><button class="btn btn-secondary btn-small" type="button" data-replace="${c.esc(i.hash)}" data-name="${c.esc(i.folder)}">${ICON.swap}<span>${c.esc(c.t("feat.stuck.replace"))}</span></button></div>
        </div>`).join("")}</div></section>`;
  }
  const reqs = mine.value?.requests || [];
  if (reqs.length) {
    html += `<section class="section feat-mine" aria-labelledby="h-feat-mine">
      <div class="section-head"><h2 id="h-feat-mine">${c.esc(c.t("feat.req.mine"))}</h2><span class="count section-hint">${c.esc(c.t(mine.value.approval_required ? "feat.req.mineHint" : "feat.req.trustedHint"))}</span></div>
      <div class="list">${reqs.slice(0, 12).map(reqRow).join("")}</div></section>`;
  }
  box.innerHTML = html;
}

async function onDownloadsClick(event) {
  const btn = event.target.closest("[data-replace]");
  if (!btn) return;
  const ok = await c.confirmDialog({ title: c.t("feat.stuck.confirmTitle", { name: btn.dataset.name }), body: c.t("feat.stuck.confirmBody"), confirm: c.t("feat.stuck.replace") });
  if (!ok) return;
  btn.disabled = true;
  btn.innerHTML = `${c.spinner} ${c.esc(c.t("feat.stuck.busy"))}`;
  try {
    await c.api(`/api/admin/downloads/${encodeURIComponent(btn.dataset.replace)}/replace`, { method: "POST" });
    c.toast(c.t("feat.stuck.done", { name: btn.dataset.name }));
    const row = btn.closest(".feat-stuck-row");
    if (!row.parentElement.querySelector(".feat-stuck-row:not(:only-child)")) row.closest(".feat-stuck").remove();
    else row.remove();
  } catch (err) {
    if (err instanceof c.AuthError) return;
    c.toast(c.errText(err), true);
    btn.disabled = false;
    btn.innerHTML = `${ICON.swap}<span>${c.esc(c.t("feat.stuck.replace"))}</span>`;
  }
}

/** One request as a list row: status icon, title, volumes and age, the state in words. */
function reqRow(r, { who = false } = {}) {
  return `
    <div class="row feat-req-row" data-tone="${REQ_TONE[r.status] || "idle"}">
      <span class="row-lead" aria-hidden="true">${reqIcon(r.status)}</span>
      <div class="row-main">
        <div class="row-title"><a href="${c.esc(seriesHref(r))}">${c.esc(r.title)}</a></div>
        <div class="row-meta">${c.esc([who ? r.username : null, requestLine(r)].filter(Boolean).join(" · "))}</div>
        ${r.reason ? `<div class="row-meta feat-req-reason">${c.esc(c.t("feat.req.reason", { reason: r.reason }))}</div>` : ""}
      </div>
      <div class="row-side">${reqState(r.status)}</div>
    </div>`;
}

const seriesHref = (r) => (r.kind === "comics"
  ? `#/bd?${new URLSearchParams({ q: r.query || r.title, rlang: r.lang })}`
  : `#/serie/${r.ref}?${new URLSearchParams({ q: r.query || "", rlang: r.lang })}`);

/* ---------- Approvals (admin) ---------- */

let lastCount = 0;

/** Admins reach Approvals from the account menu (every screen size); the avatar carries the pending count. */
function syncNav() {
  const link = document.getElementById("menu-approvals");
  if (!link) return;
  for (const item of [link, document.getElementById("menu-tidy")]) if (item) item.hidden = c.me.role !== "admin";
  if (!link.dataset.ready) {
    link.dataset.ready = "1";
    for (const a of document.querySelectorAll("#menu a.menu-item")) a.addEventListener("click", () => document.getElementById("menu")?.hidePopover?.());
  }
  if (c.me.role !== "admin") document.getElementById("me-badge").hidden = true;
  if (c.me.role === "admin" && Date.now() - lastCount > 30000) refreshCount();
}

async function refreshCount(data = null) {
  lastCount = Date.now();
  try {
    const q = data || await c.api("/api/admin/requests");
    const n = q.pending.length;
    for (const badge of document.querySelectorAll("#req-badge, #me-badge")) {
      badge.hidden = !n;
      badge.textContent = n ? String(n) : "";
    }
    document.getElementById("req-badge").setAttribute("aria-label", c.tn(n, "feat.n.toApprove"));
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

function pendingCard(r, i) {
  const lang = r.lang && r.lang !== "fr" ? `<span class="tag">${c.esc(r.lang === "ja" ? "JP" : r.lang.toUpperCase())}</span>` : "";
  return `
    <article class="appr" data-id="${r.id}" data-i="${i}">
      <a class="cover" href="${c.esc(seriesHref(r))}" aria-label="${c.esc(r.title)}" tabindex="-1">${r.cover ? `<img src="${c.esc(r.cover)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">` : `<span class="cover-fallback">${c.esc(r.title)}</span>`}</a>
      <div class="appr-body">
        <p class="appr-who"><span class="avatar" aria-hidden="true">${c.esc((r.username || "?").slice(0, 1))}</span><span>${c.esc(c.t("feat.appr.asks", { who: r.username || c.t("feat.appr.gone") }))}</span><span class="appr-when">${c.esc(c.relTime(r.created_at))}</span></p>
        <h3><a href="${c.esc(seriesHref(r))}">${c.esc(r.title)}</a>${lang}</h3>
        <p class="appr-vols">${c.esc(r.volumes?.length ? c.humanVolumes(r.volumes) : c.tn(r.releases, "n.release"))}</p>
        <p class="appr-meta tnum">${c.esc([c.tn(r.releases, "n.torrent"), r.size ? c.fmtSize(r.size) : null].filter(Boolean).join(" · "))}</p>
        <div class="appr-actions">
          <button class="btn btn-on btn-small" type="button" data-approve="${r.id}">${ICON.check}<span>${c.esc(c.t("feat.appr.approve"))}</span></button>
          <button class="btn btn-small" type="button" data-refuse="${r.id}">${ICON.cross}<span>${c.esc(c.t("feat.appr.refuse"))}</span></button>
        </div>
      </div>
    </article>`;
}

/** Route #/approbations (admins only). */
export async function renderApprovals(token) {
  c.setView(`<div class="page feat-approvals">
    <div class="page-head"><div><h1 class="page-title">${c.esc(c.t("feat.appr.title"))}</h1><p class="page-sub">${c.esc(c.t("feat.appr.hint"))}</p></div></div>
    <div id="feat-appr">${c.loadingLine()}</div></div>`, { nav: "approvals" });
  const box = document.getElementById("feat-appr");
  let data;

  async function load() {
    data = await c.api("/api/admin/requests");
    if (token !== c.token()) return;
    refreshCount(data);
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
    const approve = event.target.closest("[data-approve]");
    const refuse = event.target.closest("[data-refuse]");
    const trust = event.target.closest("[data-trust]");
    const btn = approve || refuse || trust;
    if (!btn) return;
    try {
      if (approve) {
        btn.disabled = true;
        btn.innerHTML = `${c.spinner} ${c.esc(c.t("feat.appr.busy"))}`;
        const res = await c.api(`/api/admin/requests/${approve.dataset.approve}/approve`, { method: "POST" });
        c.toast(c.t("feat.appr.approved", { title: res.request.title, who: res.request.username || "" }));
        for (const e of res.errors || []) c.toast(c.t("grab.error", { title: e.title || c.t("grab.unknown"), error: e.error }), true);
        c.refreshBadge();
      }
      if (refuse) {
        const r = data.pending.find((x) => String(x.id) === refuse.dataset.refuse);
        const reason = await askReason(r);
        if (reason === null) return;
        await c.api(`/api/admin/requests/${refuse.dataset.refuse}/refuse`, { method: "POST", body: { reason } });
        c.toast(c.t("feat.appr.refused", { title: r.title }));
      }
      if (trust) {
        btn.disabled = true;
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

const shelfLabel = (p) => `${c.t(p.kind === "comics" ? "feat.tidy.comics" : "feat.tidy.manga")}${p.lang && p.lang !== "fr" ? ` ${p.lang === "ja" ? "JP" : p.lang.toUpperCase()}` : ""}`;

function tidyCard(p) {
  const dup = p.moves.filter((m) => m.duplicate).length;
  const facts = [c.tn(p.moves.length, "feat.n.rename"), dup ? c.tn(dup, "feat.n.duplicate") : null,
    p.unmapped.length ? c.tn(p.unmapped.length, "feat.n.left") : null].filter(Boolean).join(" · ");
  const moves = p.moves.map((m) => `
    <li class="tidy-move"><span class="tidy-from">${c.esc(m.from)}</span>
      <span class="tidy-to"><span aria-hidden="true">→ </span><span class="visually-hidden">${c.esc(c.t("feat.tidy.becomes"))} </span><b>${c.esc(m.to)}</b>${m.duplicate ? ` <span class="tag">${c.esc(c.t("feat.tidy.dupTag"))}</span>` : ""}${m.torrent ? ` <span class="tag">${c.esc(c.t("feat.tidy.seedTag"))}</span>` : ""}</span></li>`).join("");
  const left = p.unmapped.length ? `<p class="tidy-sub">${c.esc(c.t("feat.tidy.leftTitle"))}</p><ul class="tidy-moves">${p.unmapped.map((u) => `<li class="tidy-move"><span class="tidy-from">${c.esc(u)}</span></li>`).join("")}</ul>` : "";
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
    <div id="feat-tidy">${c.loadingLine()}</div></div>`, { nav: "tidy" });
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
      <section class="tidy-auto row" aria-labelledby="h-tidy-auto">
        <div class="row-main"><div class="row-title" id="h-tidy-auto">${c.esc(c.t("feat.tidy.auto"))}</div>
          <div class="row-meta">${c.esc(c.t(data.auto ? "feat.tidy.autoOn" : "feat.tidy.autoOff"))}</div></div>
        <div class="row-actions"><button class="btn btn-small${data.auto ? " btn-on" : ""}" type="button" data-auto aria-pressed="${data.auto}">${data.auto ? ICON.check : ICON.swap}<span>${c.esc(c.t("feat.tidy.autoBtn"))}</span></button></div>
      </section>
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
    const auto = event.target.closest("[data-auto]");
    const apply = event.target.closest("[data-apply]");
    if (!auto && !apply) return;
    try {
      if (auto) {
        auto.disabled = true;
        await c.api("/api/admin/tidy/auto", { method: "POST", body: { auto: auto.getAttribute("aria-pressed") !== "true" } });
      }
      if (apply) {
        const ok = await c.confirmDialog({ title: c.t("feat.tidy.confirmTitle"), body: c.t("feat.tidy.confirmBody", { n: data.totals.moves }), confirm: c.t("feat.tidy.apply") });
        if (!ok) return;
        apply.disabled = true;
        await c.api("/api/admin/tidy", { method: "POST", body: {} });
        c.toast(c.t("feat.tidy.started"));
      }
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
/* ---------- Year in review (wrapped.js, loaded on demand) ---------- */

/** Route #/bilan?y=YYYY. */
export async function renderWrapped(token, params) {
  const wrapped = await import("./wrapped.js?v=18");
  if (token === c.token()) await wrapped.render(token, params, c);
}

/* ---------- Complete the collection ---------- */

const SHELF_MAX = 120; // longer series show their text list only

/** Owned volumes as filled blocks, missing ones as dashed empty blocks: shape and text, never colour alone. */
function gapStrip(s) {
  const top = Math.max(s.last, s.total || 0, ...s.missing);
  if (top > SHELF_MAX) return "";
  const missing = new Set(s.missing);
  return `<span class="col-strip" aria-hidden="true">${Array.from({ length: top }, (_, i) =>
    `<span${missing.has(i + 1) ? ' class="is-missing"' : ""}></span>`).join("")}</span>`;
}

function colTotal(s) {
  if (!s.total) return c.t("col.totalUnknown");
  return c.t("col.total", { n: s.total, source: s.source === "mangaupdates" ? "MangaUpdates" : "AniList" });
}

function colRow(s, approval) {
  const lang = s.lang ? `<span class="tag">${c.esc(s.lang === "ja" ? "JP" : s.lang.toUpperCase())}</span>` : "";
  const ignore = s.ignored
    ? `<button class="btn btn-quiet btn-small" type="button" data-col-ignore="${s.id}" data-on="0" aria-label="${c.esc(c.t("col.unignoreLabel", { name: s.name }))}">${ICON.eye}<span>${c.esc(c.t("col.unignore"))}</span></button>`
    : `<button class="btn btn-quiet btn-small" type="button" data-col-ignore="${s.id}" data-on="1" aria-label="${c.esc(c.t("col.ignoreLabel", { name: s.name }))}">${ICON.eyeOff}<span>${c.esc(c.t("col.ignore"))}</span></button>`;
  return `
    <article class="row col-row" data-id="${s.id}">
      <button class="cover cover-button col-cover" type="button" data-open="${s.id}" data-kind="${c.esc(s.kind)}" aria-label="${c.esc(s.name)}"><img src="${c.esc(s.cover)}" alt="" loading="lazy" decoding="async"></button>
      <div class="row-main">
        <h3 class="row-title">${c.esc(s.name)}${lang}</h3>
        <p class="col-missing"><strong>${c.esc(c.tn(s.missing.length, "feat.n.missing"))}</strong> ${c.esc(c.humanVolumes(s.missing))}</p>
        ${gapStrip(s)}
        <p class="row-meta"><span>${c.esc(c.tn(s.owned, "col.n.owned"))}</span><span>${c.esc(colTotal(s))}</span></p>
      </div>
      <div class="row-actions col-actions">
        ${s.ignored ? "" : `<button class="btn btn-secondary btn-small" type="button" data-col-search="${s.id}" aria-label="${c.esc(c.t("col.searchLabel", { name: s.name }))}">${ICON.search}<span>${c.esc(c.t(approval ? "col.searchAsk" : "col.search"))}</span></button>`}
        ${ignore}
      </div>
    </article>`;
}

/** Route #/collection: series of the whole library with missing volumes. */
export async function renderCollection(token) {
  c.setView(`<div class="page col-page">
    <div class="page-head"><div><h1 class="page-title">${c.esc(c.t("col.title"))}</h1><p class="page-sub" id="col-sub">${c.esc(c.t("col.hint"))}</p></div></div>
    <div id="col">${c.loadingLine()}<p class="hint">${c.esc(c.t("col.slow"))}</p></div></div>`, { nav: "library" });
  const box = document.getElementById("col");
  let data;

  function draw() {
    const shown = data.series.filter((s) => !s.ignored);
    const hidden = data.series.filter((s) => s.ignored);
    const volumes = shown.reduce((n, s) => n + s.missing.length, 0);
    document.getElementById("col-sub").textContent = shown.length
      ? c.t("col.summary", { series: c.tn(shown.length, "n.series"), volumes: c.tn(volumes, "feat.n.missing") }) : c.t("col.hint");
    const list = shown.length
      ? `<div class="list col-list">${shown.map((s) => colRow(s, data.approval_required)).join("")}</div>`
      : c.stateHtml({ icon: ICON.check, title: c.t("col.none"), body: c.t("col.noneHint") });
    const ignored = hidden.length ? `
      <details class="col-ignored"><summary>${c.esc(c.t("col.ignored", { n: hidden.length }))}</summary>
        <div class="list">${hidden.map((s) => colRow(s, data.approval_required)).join("")}</div></details>` : "";
    const ask = data.approval_required ? `<p class="hint col-ask">${c.esc(c.t("feat.req.askHint"))}</p>` : "";
    box.innerHTML = `${ask}${list}${ignored}`;
  }

  async function load() {
    data = await c.api("/api/collection");
    if (token !== c.token()) return;
    draw();
  }

  const vols = (list) => `${c.tn(list.length, "n.volume", false)} ${c.humanVolumes(list, false)}`;

  /** Search, then plan; true once a grab or a request went out (the button then gives way to a status). */
  async function searchAndGrab(s) {
    const plan = await c.api(`/api/collection/${s.id}/plan`, { method: "POST" });
    if (!plan.keys.length) {
      c.toast(c.t("col.nothing", { vols: vols(plan.uncovered) }), true);
      return null;
    }
    const body = [c.t("col.planBody", { releases: c.tn(plan.releases, "n.release"), vols: vols(plan.covered), size: c.fmtSize(plan.size) }),
      plan.uncovered.length ? c.t("col.planLeft", { vols: vols(plan.uncovered) }) : "",
      plan.approval_required ? c.t("feat.req.askHint") : ""].filter(Boolean).join(" ");
    const ok = await c.confirmDialog({ title: c.t("col.planTitle", { name: s.name }), body, confirm: c.t(plan.approval_required ? "feat.req.ask" : "col.grab") });
    if (!ok) return null;
    const path = plan.kind === "comics" ? `/api/comics/${encodeURIComponent(plan.ref)}/grab` : `/api/series/${plan.ref}/grab`;
    const res = await c.api(path, { method: "POST", body: { keys: plan.keys, lang: plan.lang } });
    if (res.request) grabbed(res);
    else c.toast(c.t("col.started", { name: s.name, vols: vols(plan.covered) }));
    for (const e of res.errors || []) c.toast(c.t("grab.error", { title: e.title || c.t("grab.unknown"), error: e.error }), true);
    if (!res.request) c.refreshBadge();
    return res;
  }

  async function search(btn) {
    const s = data.series.find((x) => String(x.id) === btn.dataset.colSearch);
    const label = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = `${c.spinner} ${c.esc(c.t("col.busy"))}`;
    let res = null;
    try {
      res = await searchAndGrab(s);
    } catch (err) {
      if (err instanceof c.AuthError) return;
      c.toast(c.errText(err), true);
    }
    if (res) {
      btn.closest(".col-actions").insertAdjacentHTML("afterbegin", `<span class="status" data-tone="${res.request ? "idle" : "done"}">${res.request ? ICON.clock : ICON.check}${c.esc(c.t(res.request ? "feat.req.pending" : "col.launched"))}</span>`);
      btn.remove();
    } else if (btn.isConnected) {
      btn.disabled = false;
      btn.innerHTML = label;
    }
  }

  box.addEventListener("click", async (event) => {
    const find = event.target.closest("[data-col-search]");
    const ignore = event.target.closest("[data-col-ignore]");
    if (find) return search(find);
    if (!ignore) return;
    ignore.disabled = true;
    try {
      const on = ignore.dataset.on === "1";
      await c.api(`/api/collection/${ignore.dataset.colIgnore}/ignore`, { method: "POST", body: { ignored: on } });
      const s = data.series.find((x) => String(x.id) === ignore.dataset.colIgnore);
      s.ignored = on;
      c.toast(c.t(on ? "col.ignoredToast" : "col.unignoredToast", { name: s.name }));
      draw();
    } catch (err) {
      if (err instanceof c.AuthError) return;
      c.toast(c.errText(err), true);
      ignore.disabled = false;
    }
  });
  await load();
}

/* ---------- PWA: offline banner, install hint ---------- */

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
const EMPTY_BODY = new Set(["landed", "approved", "refused"]);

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
      box.innerHTML = `<form class="feat-al-link" id="feat-al-form" novalidate>
        <div class="field"><label for="feat-al-name">${c.esc(c.t("feat.al.username"))}</label>
          <input class="input" id="feat-al-name" name="username" autocomplete="off" autocapitalize="none" spellcheck="false" required minlength="2" maxlength="30"></div>
        <p class="section-hint">${c.esc(c.t("feat.al.publicHint"))}</p>
        <div><button class="btn btn-primary" type="submit">${c.esc(c.t("feat.al.link"))}</button></div>
      </form>`;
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
      ${last}${queued}
      ${alSection("h-feat-al-current", c.t("feat.al.current"), current, approval, all)}
      ${alSection("h-feat-al-planning", c.t("feat.al.planning"), data.lists.planning || [], approval)}`;
    c.applyStagger(box);
  }

  function done(res, title) {
    if (res.request) c.toast(c.t("feat.al.requested", { title }));
    else if (res.queued) c.toast(c.t("feat.al.queued", { n: res.queued }));
    else if (res.followed) c.toast(c.t("feat.al.followed", { n: res.followed }));
    else c.toast(c.t("feat.al.nothingNew"));
  }

  box.addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = box.querySelector("#feat-al-name");
    const btn = box.querySelector("#feat-al-form button");
    if (!input.value.trim()) { input.focus(); return; }
    btn.disabled = true;
    try {
      await c.api("/api/anilist/link", { method: "POST", body: { username: input.value.trim() } });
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
    const btn = one || all || sync || unlink || refresh;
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
