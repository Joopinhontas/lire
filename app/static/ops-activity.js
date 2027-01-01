// Activity: Now (requests to answer, every download client live with the actions each one can do, missing volumes),
// History (filtered, paged), Blocklist. The strip that links them is activity-tabs.js.
import { h, ICON, badge, busy, fmtDate, fmtDuration, fromNow, formDialog, page, params, setParams } from "./ops-core.js?v=41";
import { activityTabs, activityTitle } from "./activity-tabs.js?v=41";
import { sync as syncCards } from "./dl-card.js?v=41";
import { menu } from "./pop.js?v=41";
import * as features from "./features.js?v=41";
import * as kinds from "./kinds.js?v=41";
import * as servarr from "./servarr.js?v=41";

/** The volumes tag of a queue, history or blocklist row: "T1-3", a magazine issue "#130" / "03/2026" (2.6.0), or
 *  for a book (one volume per work) its kind instead of "V1". */
const volsText = (x) => (kinds.isSingle(x.kind) || !x.volumes ? "" : kinds.volumesLabel(x.kind, x.volumes, x.ref) ?? h.t("ops.vols", { v: x.volumes }));
const volsTag = (x) => (kinds.isSingle(x.kind) ? `<span class="tag">${h.esc(h.t(`mi.kind.${x.kind}`))}</span>`
  : x.volumes ? `<span class="tag">${h.esc(kinds.volumesLabel(x.kind, x.volumes, x.ref) ?? h.t("ops.vols", { v: x.volumes }))}</span>` : "");

const STATE = {
  downloading: [ICON.get, "live"], importing: [ICON.books, "live"], moving: [ICON.books, "live"],
  checking: [ICON.recheck, "idle"], searching: [ICON.search, "idle"], waiting: [ICON.pause, "idle"],
  awaiting: [ICON.pause, "idle"], queued: [ICON.top, "idle"], paused: [ICON.pause, "idle"], set_aside: [ICON.block, "bad"],
  error: [ICON.alert, "bad"], missing: [ICON.alert, "bad"], offline: [ICON.alert, "idle"], done: [ICON.check, "done"],
};

export async function render(token, parts) {
  if (parts[1] === "historique") return renderHistory(token);
  if (parts[1] === "liste-noire") return renderBlocklist(token);
  return renderNow(token);
}

/* ---------- Now: requests to answer, downloads, volumes nobody has found yet ---------- */

const seriesHref = (i) => (i.ref ? kinds.seriesHref(i.kind, i.ref, { rlang: i.lang }, i.series) : "");
const langTag = (i) => (i.lang && i.lang !== "fr" ? `<span class="tag">${h.esc(i.lang.toUpperCase())}</span>` : "");
const isDone = (i) => i.state === "done";

function stateBadge(state) {
  const [icon, tone] = STATE[state] || STATE.waiting;
  return badge(state === "importing" ? h.spinner : icon, h.t(`ops.q.state.${state}`), tone);
}

const moreBtn = (i) => `<button class="btn btn-quiet round" type="button" data-more="${h.esc(i.hash)}" aria-haspopup="menu" aria-expanded="false" aria-label="${h.esc(h.t("ops.q.actionsFor", { name: i.series }))}">${ICON.more}</button>`;

/** A download of the queue as a cover that fills (dl-card.js). `stuck`: seconds without any progress. */
function card(i, stuck) {
  const [, tone] = STATE[i.state] || STATE.waiting;
  const moving = i.state === "downloading" ? [h.fmtEta(i.eta), h.fmtSpeed(i.dlspeed)].filter(Boolean).join(" · ") : h.fmtSize(i.size);
  return {
    key: i.hash, title: i.series, cover: i.cover, p: i.progress, pct: h.percent(Math.floor(i.progress * 100)), href: seriesHref(i),
    plate: volsText(i),
    tone: stuck ? "bad" : tone, tag: ` ${kinds.isSingle(i.kind) ? volsTag(i) : ""}${langTag(i)}`, more: moreBtn(i),
    sub: stuck ? badge(ICON.alert, h.t("ops.q.stuck", { t: fmtDuration(stuck) }), "bad") : i.state === "downloading" && moving ? `<span class="visually-hidden">${h.esc(h.t("ops.q.state.downloading"))}</span><span>${h.esc(moving)}</span>` : `${stateBadge(i.state)}<span>${h.esc(moving)}</span>`,
    extra: i.problem ? `<p class="hint">${h.esc(h.t(`ops.q.problem.${i.problem.code}`, i.problem))}</p>` : (stuck || tone === "bad") && canReplace(i) ? `<button class="btn btn-secondary btn-small" type="button" data-replace="${h.esc(i.hash)}">${ICON.swap}<span>${h.esc(h.t("ops.q.another"))}</span></button>` : "",
  };
}

const doneRow = (i) => `<div class="row" data-tone="done"><span class="row-lead" aria-hidden="true">${ICON.check}</span>
  <div class="row-main"><div class="row-title">${seriesHref(i) ? `<a href="${h.esc(seriesHref(i))}">${h.esc(i.series)}</a>` : h.esc(i.series)}${volsTag(i)}${langTag(i)}</div>
    <div class="row-meta">${stateBadge(i.state)}<span class="tnum">${h.esc(h.fmtSize(i.size))}</span></div></div>
  <div class="row-actions">${moreBtn(i)}</div></div>`;

const canReplace = (i) => i.lire && i.progress < 1 && !["set_aside", "offline"].includes(i.state);

/** What this download is, said at the top of its menu: release, sources, place in the queue, client, reader. */
const facts = (i) => [i.name, [h.fmtSize(i.size), i.progress < 1 && i.seeds_total ? h.t("ops.q.seeds", { n: i.seeds, total: i.seeds_total }) : "",
  i.priority > 0 ? h.t("ops.q.position", { n: i.priority }) : "", i.client, i.user].filter(Boolean).join(" · ")];

function actions(i, act) {
  const paused = ["paused", "set_aside"].includes(i.state);
  const can = (action) => !i.can || i.can.includes(action); // what this item's client knows how to do
  const item = (action, icon, label, more = {}) => ({ icon, label: h.t(label), run: (btn) => act(btn, i, action), ...more });
  const order = i.progress < 1 && can("queue");
  return [
    can("pause") && (paused ? item("resume", ICON.play, "ops.q.resume") : item("pause", ICON.pause, "ops.q.pause")),
    canReplace(i) && item("replace", ICON.swap, "ops.q.replace"),
    i.ref && { icon: ICON.search, label: h.t("ops.q.manual"), href: `#/manuel?${new URLSearchParams({ kind: i.kind, ref: i.ref, rlang: i.lang })}` },
    can("recheck") && item("recheck", ICON.recheck, "ops.q.recheck"),
    order && null,
    order && item("top", ICON.top, "ops.q.top"), order && item("up", ICON.up, "ops.q.up"),
    order && item("down", ICON.down, "ops.q.down"), order && item("bottom", ICON.bottom, "ops.q.bottom"),
    ...(i.state === "offline" ? [] : [null, item("remove", ICON.trash, "ops.q.remove", { danger: true })]),
  ].filter((x) => x !== false && x !== undefined && x !== "");
}

async function removeDialog(i) {
  const data = await formDialog({
    title: h.t("ops.q.removeTitle", { name: i.series }), body: h.t("ops.q.removeBody"), confirm: h.t("ops.q.remove"), danger: true,
    fields: `<div class="ops-checks">
      <label class="ops-check"><input type="checkbox" name="blocklist"><span><b>${h.esc(h.t("ops.q.removeBlock"))}</b><small>${h.esc(h.t("ops.q.removeBlockHint"))}</small></span></label>
      ${!i.can || i.can.includes("delete_files") ? `<label class="ops-check"><input type="checkbox" name="delete_files"><span><b>${h.esc(h.t("ops.q.removeFiles"))}</b><small>${h.esc(h.t("ops.q.removeFilesHint"))}</small></span></label>`
        : `<p>${badge(ICON.info, i.apart ? h.t("ops.q.keepsApart") : h.t("ops.q.keepsFiles", { client: i.client || "" }), "idle")}</p>`}
    </div>`,
  });
  return data && { blocklist: data.has("blocklist"), delete_files: data.has("delete_files") };
}

async function renderNow(token) {
  const box = page({ title: activityTitle(), tabsHtml: activityTabs("now"), nav: "activity" });
  let all = params().get("all") === "1";
  box.innerHTML = `<div id="act-asks"></div><div id="act-err"></div>
    <section aria-labelledby="act-h"><div class="section-head"><h2 id="act-h"></h2><span class="count" id="act-speed"></span><button class="chip" type="button" data-all aria-pressed="${all}">${h.esc(h.t("ops.q.showDone"))}</button></div>
      <ul class="dls" id="act-dls"></ul><div id="act-none">${h.loadingLine()}</div><div class="list" id="act-done"></div></section>
    <div id="act-miss"></div>`;
  const at = (id) => box.querySelector(`#act-${id}`);
  let items = [], asks = null, doneHtml = "", sideAt = 0, again;

  /** Requests and missing volumes change slowly: once a minute, and after an answer. */
  async function side() {
    sideAt = Date.now();
    const [req, miss] = await Promise.allSettled([h.api("/api/admin/requests"), h.api("/api/servarr/wanted?by=series&kind=missing")]);
    if (token !== h.token()) return;
    if (req.value) {
      asks = req.value;
      clearTimeout(again);
      if (features.settled(asks)) again = setTimeout(() => token === h.token() && side(), 3000);
      at("asks").innerHTML = asks.pending.length ? `<div class="appr-list act-asks">${asks.pending.map(features.pendingCard).join("")}</div>` : "";
    }
    if (miss.value) at("miss").innerHTML = servarr.missingBrief(miss.value.items);
  }

  async function load() {
    let data, stalled;
    try {
      [data, stalled] = await Promise.all([h.api(`/api/admin/queue${all ? "?all=true" : ""}`), h.api("/api/admin/stalled").catch(() => ({ items: [] }))]);
    } catch (err) {
      if (err instanceof h.AuthError || token !== h.token()) return null;
      at("none").innerHTML = "";
      h.showError(at("err"), err, load, { compact: true });
      return 15000;
    }
    if (token !== h.token()) return null;
    if (Date.now() - sideAt > 60000) side();
    at("err").innerHTML = data.offline?.length ? `<div class="banner banner-warn" role="status">${ICON.alert}<p>${h.esc(h.t("dl.offline", { names: data.offline.join(", ") }))}</p></div>` : "";
    items = data.items;
    const stuck = new Map(stalled.items.filter((x) => x.stuck_for > 600).map((x) => [x.hash, x.stuck_for])); // just started is not stuck
    const live = items.filter((i) => !isDone(i)), done = items.filter(isDone);
    at("h").textContent = h.t(live.length ? "ops.act.onWay" : "ops.act.idle", { n: live.length });
    at("speed").textContent = data.total_speed ? h.fmtSpeed(data.total_speed) : "";
    syncCards(at("dls"), live.map((i) => card(i, stuck.get(i.hash))));
    at("dls").hidden = !live.length;
    const none = live.length ? "" : `<p class="hint">${h.esc(h.t("ops.q.emptyHint"))}</p>`;
    if (at("none").innerHTML !== none) at("none").innerHTML = none;
    const html = done.map(doneRow).join("");
    if (html !== doneHtml) at("done").innerHTML = doneHtml = html;
    return live.some((i) => ["downloading", "checking", "moving", "importing"].includes(i.state)) ? 3000 : 10000;
  }

  async function act(btn, i, action) {
    const base = `/api/admin/queue/${i.hash}`;
    if (action === "remove") {
      const body = await removeDialog(i);
      if (!body) return;
      if (await busy(btn, () => h.api(`${base}/remove`, { method: "POST", body }))) h.toast(h.t(body.delete_files ? "ops.q.removedFiles" : "ops.q.removed", { name: i.series }));
    } else if (action === "replace") {
      const ok = await h.confirmDialog({ title: h.t("ops.q.replaceTitle", { name: i.series }), body: h.t("ops.q.replaceBody"), confirm: h.t("ops.q.replace") });
      if (!ok) return;
      const res = await busy(btn, () => h.api(`${base}/replace`, { method: "POST" }));
      if (res) h.toast(h.t("ops.q.replaced", { name: i.series, n: res.added.length }));
    } else if (await busy(btn, () => h.api(`${base}/action`, { method: "POST", body: { action } }))) {
      h.toast(h.t(`ops.q.done.${action}`, { name: i.series }));
    }
    await load();
  }

  box.addEventListener("click", async (event) => {
    const el = event.target.closest("[data-all], [data-more], [data-replace], [data-approve], [data-refuse], [data-search], [data-search-all]");
    if (!el) return;
    const i = items.find((x) => x.hash === (el.dataset.more || el.dataset.replace));
    if (el.dataset.more) menu(el, actions(i, act), { head: facts(i) });
    else if (el.dataset.replace) act(el, i, "replace");
    else if (el.dataset.searchAll !== undefined) servarr.searchAll(el);
    else if (el.dataset.search) {
      if (await servarr.searchSeries(el)) await Promise.all([side(), load()]);
    }
    else if (el.dataset.all !== undefined) {
      all = !all;
      el.setAttribute("aria-pressed", String(all));
      setParams({ all: all ? "1" : "" });
      await load();
    } else if (await features.answer(el, asks.pending)) {
      await side();
      await load();
    }
  });
  side();
  const first = await load();
  if (first) h.poll(token, first, load);
}

/* ---------- History ---------- */

const EVENT_ICON = {
  grabbed: [ICON.get, "live"], imported: [ICON.books, "done"], renamed: [ICON.edit, "idle"], failed: [ICON.alert, "bad"],
  blocklisted: [ICON.block, "bad"], upgraded: [ICON.arrowUp, "live"], deleted: [ICON.trash, "idle"],
  removed: [ICON.x, "idle"], request_approved: [ICON.shield, "done"], request_refused: [ICON.x, "idle"],
  book_announced: [ICON.books, "live"],
};

function eventDetails(e) {
  const d = e.details || {};
  const bits = [];
  if (d.reason) bits.push(h.has(`ops.h.reason.${d.reason}`) ? h.t(`ops.h.reason.${d.reason}`) : d.reason);
  if (d.override) bits.push(h.t("ops.h.override"));
  if (d.member) bits.push(h.t("ops.h.member", { name: d.member }));
  if (d.indexer) bits.push(d.indexer);
  if (d.size) bits.push(h.fmtSize(d.size));
  if (d.delete_files) bits.push(h.t("ops.h.filesDeleted"));
  if (d.hours) bits.push(h.t("ops.h.stalledFor", { n: d.hours }));
  if (d.backfill) bits.push(h.t("ops.h.backfill"));
  if (d.manual) bits.push(h.t("mi.h.manual"));
  return bits.join(" · ");
}

function historyRow(e) {
  const [icon, tone] = EVENT_ICON[e.event] || [ICON.info, "idle"];
  const extra = eventDetails(e);
  return `<div class="row ops-h" data-tone="${tone}">
    <span class="row-lead" aria-hidden="true">${icon}</span>
    <div class="row-main">
      <div class="row-title">${h.esc(e.series || e.release || "?")}${volsTag(e)}</div>
      <div class="row-meta">${badge(icon, h.t(`ops.ev.${e.event}`), tone)}<span>${h.esc(e.username || h.t("ops.h.system"))}</span>${extra ? `<span>${h.esc(extra)}</span>` : ""}</div>
      ${e.release && e.release !== e.series ? `<div class="rel-raw" title="${h.esc(e.release)}">${h.esc(e.release)}</div>` : ""}
    </div>
    <div class="row-side"><time datetime="${new Date(e.at * 1000).toISOString()}" title="${h.esc(fmtDate(e.at))}">${h.esc(fromNow(e.at))}</time><span>${h.esc(fmtDate(e.at))}</span></div>
  </div>`;
}

async function renderHistory(token) {
  const box = page({ title: activityTitle(), tabsHtml: activityTabs("history"), nav: "activity" });
  const p = params();
  const f = { event: p.get("event") || "", user: p.get("user") || "", series: p.get("series") || "", since: p.get("since") || "", until: p.get("until") || "", page: Number(p.get("page")) || 1 };
  box.innerHTML = `<form class="ops-filters" id="ops-hf">
      <div class="field"><label for="hf-series">${h.esc(h.t("ops.h.series"))}</label><input class="input" id="hf-series" name="series" type="search" value="${h.esc(f.series)}" maxlength="80" autocomplete="off"></div>
      <div class="field"><label for="hf-event">${h.esc(h.t("ops.h.event"))}</label><select class="input" id="hf-event" name="event"><option value="">${h.esc(h.t("ops.h.allEvents"))}</option></select></div>
      <div class="field"><label for="hf-user">${h.esc(h.t("ops.h.user"))}</label><select class="input" id="hf-user" name="user"><option value="">${h.esc(h.t("ops.h.allUsers"))}</option><option value="system">${h.esc(h.t("ops.h.system"))}</option></select></div>
      <div class="field"><label for="hf-since">${h.esc(h.t("ops.h.since"))}</label><input class="input" id="hf-since" name="since" type="date" value="${h.esc(f.since)}"></div>
      <div class="field"><label for="hf-until">${h.esc(h.t("ops.h.until"))}</label><input class="input" id="hf-until" name="until" type="date" value="${h.esc(f.until)}"></div>
    </form><div id="ops-hl" aria-live="polite">${h.loadingLine()}</div>`;
  const form = box.querySelector("#ops-hf");
  const out = box.querySelector("#ops-hl");
  let filled = false;

  async function load() {
    const qs = new URLSearchParams(Object.entries(f).filter(([, v]) => v).map(([k, v]) => [k, String(v)]));
    let data;
    try {
      data = await h.api(`/api/admin/history?${qs}&size=40`);
    } catch (err) {
      if (!(err instanceof h.AuthError) && token === h.token()) h.showError(out, err, load);
      return;
    }
    if (token !== h.token()) return;
    if (!filled) {
      filled = true;
      form.event.insertAdjacentHTML("beforeend", data.events.map((e) => `<option value="${e}"${e === f.event ? " selected" : ""}>${h.esc(h.t(`ops.ev.${e}`))}</option>`).join(""));
      form.user.insertAdjacentHTML("beforeend", data.users.map((u) => `<option value="${u.id}"${String(u.id) === f.user ? " selected" : ""}>${h.esc(u.username)}</option>`).join(""));
      if (f.user === "system") form.user.value = "system";
    }
    const pager = data.pages > 1 ? `<nav class="ops-pager" aria-label="${h.esc(h.t("ops.h.pages"))}">
        <button class="btn btn-secondary btn-small" type="button" data-page="${data.page - 1}"${data.page <= 1 ? " disabled" : ""}>${ICON.prev}<span>${h.esc(h.t("ops.h.prev"))}</span></button>
        <span class="tnum">${h.esc(h.t("ops.h.page", { page: data.page, pages: data.pages }))}</span>
        <button class="btn btn-secondary btn-small" type="button" data-page="${data.page + 1}"${data.page >= data.pages ? " disabled" : ""}><span>${h.esc(h.t("ops.h.next"))}</span>${ICON.next}</button></nav>` : "";
    out.innerHTML = data.items.length
      ? `<p class="hint ops-count">${h.esc(h.tn(data.total, "ops.n.event"))}</p><div class="list">${data.items.map(historyRow).join("")}</div>${pager}`
      : h.stateHtml({ icon: ICON.history, title: h.t("ops.h.empty"), body: h.t("ops.h.emptyHint"), compact: true });
  }

  let timer = null;
  const apply = () => {
    Object.assign(f, Object.fromEntries(new FormData(form)), { page: 1 });
    setParams({ ...f, page: "" });
    load();
  };
  form.addEventListener("change", apply);
  form.addEventListener("input", (event) => {
    if (event.target.name !== "series") return;
    clearTimeout(timer);
    timer = setTimeout(apply, 300);
  });
  form.addEventListener("submit", (event) => { event.preventDefault(); apply(); });
  out.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-page]");
    if (!btn) return;
    f.page = Number(btn.dataset.page);
    setParams({ page: f.page > 1 ? String(f.page) : "" });
    load().then(() => out.querySelector(".list")?.scrollIntoView({ block: "start" }));
  });
  await load();
}

/* ---------- Blocklist ---------- */

async function renderBlocklist(token) {
  const box = page({ title: activityTitle(), tabsHtml: activityTabs("blocklist"), nav: "activity" });

  async function load() {
    const data = await h.api("/api/admin/blocklist");
    if (token !== h.token()) return;
    const head = `<div class="ops-bar"><p class="hint">${h.esc(h.t("ops.b.hint", { days: Math.round(data.days) }))}</p>${data.items.length ? `<button class="btn btn-secondary btn-small" type="button" data-clear>${ICON.trash}<span>${h.esc(h.t("ops.b.clear"))}</span></button>` : ""}</div>`;
    box.innerHTML = head + (data.items.length ? `<div class="list">${data.items.map((b) => `
      <div class="row" data-tone="bad">
        <span class="row-lead" aria-hidden="true">${ICON.block}</span>
        <div class="row-main">
          <div class="row-title">${h.esc(b.series || b.release)}${volsTag(b)}</div>
          <div class="row-meta"><span>${h.esc(h.t("ops.b.since", { when: fmtDate(b.created_at) }))}</span><span>${h.esc(h.t("ops.b.until", { when: fmtDate(b.expires_at, { time: false }) }))}</span></div>
          ${b.series ? `<div class="rel-raw" title="${h.esc(b.release)}">${h.esc(b.release)}</div>` : ""}
        </div>
        <div class="row-actions"><button class="btn btn-secondary btn-small" type="button" data-unblock="${h.esc(b.hash)}" aria-label="${h.esc(h.t("ops.b.removeLabel", { name: b.release }))}">${ICON.x}<span>${h.esc(h.t("ops.b.remove"))}</span></button></div>
      </div>`).join("")}</div>` : h.stateHtml({ icon: ICON.block, title: h.t("ops.b.empty"), body: h.t("ops.b.emptyHint") }));
  }

  box.addEventListener("click", async (event) => {
    const one = event.target.closest("[data-unblock]");
    const clear = event.target.closest("[data-clear]");
    if (one && await busy(one, () => h.api(`/api/admin/blocklist/${one.dataset.unblock}`, { method: "DELETE" }))) {
      h.toast(h.t("ops.b.removed"));
      await load();
    }
    if (clear && await h.confirmDialog({ title: h.t("ops.b.clearTitle"), body: h.t("ops.b.clearBody"), confirm: h.t("ops.b.clear"), danger: true })) {
      const res = await busy(clear, () => h.api("/api/admin/blocklist", { method: "DELETE" }));
      if (res) h.toast(h.tn(res.removed, "ops.n.unblocked"));
      await load();
    }
  });
  try { await load(); } catch (err) { if (!(err instanceof h.AuthError)) h.showError(box, err, () => load()); }
}
