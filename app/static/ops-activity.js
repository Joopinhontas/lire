// Activity: Queue (live view of every download client, with the actions each one can do), History (filtered, paged), Blocklist.
import { h, ICON, badge, busy, fmtDate, fromNow, formDialog, page, params, setParams, tabs } from "./ops-core.js?v=23";
import * as kinds from "./kinds.js?v=23";

/** The volumes tag of a queue, history or blocklist row: "T1-3", a magazine issue "#130" / "03/2026" (2.6.0), or
 *  for a book (one volume per work) its kind instead of "V1". */
const volsTag = (x) => (kinds.isSingle(x.kind) ? `<span class="tag">${h.esc(h.t(`mi.kind.${x.kind}`))}</span>`
  : x.volumes ? `<span class="tag">${h.esc(kinds.volumesLabel(x.kind, x.volumes, x.ref) ?? h.t("ops.vols", { v: x.volumes }))}</span>` : "");

const STATE = {
  downloading: [ICON.get, "live"], importing: [ICON.books, "live"], moving: [ICON.books, "live"],
  checking: [ICON.recheck, "idle"], searching: [ICON.search, "idle"], waiting: [ICON.pause, "idle"],
  queued: [ICON.top, "idle"], paused: [ICON.pause, "idle"], set_aside: [ICON.block, "bad"],
  error: [ICON.alert, "bad"], missing: [ICON.alert, "bad"], done: [ICON.check, "done"],
};

export function activityTabs(current) {
  return tabs(h.t("ops.act.tabs"), [
    ["queue", "#/activite", h.t("ops.act.queue")],
    ["history", "#/activite/historique", h.t("ops.act.history")],
    ["blocklist", "#/activite/liste-noire", h.t("ops.act.blocklist")],
    ["manual", "#/import-manuel", h.t("mi.tab")], // manual-import.js, Sonarr's Wanted > Manual Import
  ], current);
}

export async function render(token, parts) {
  if (parts[1] === "historique") return renderHistory(token);
  if (parts[1] === "liste-noire") return renderBlocklist(token);
  return renderQueue(token);
}

/* ---------- Queue ---------- */

function stateBadge(state) {
  const [icon, tone] = STATE[state] || STATE.waiting;
  return badge(state === "importing" ? h.spinner : icon, h.t(`ops.q.state.${state}`), tone);
}

function queueInfo(i) {
  const meta = [
    stateBadge(i.state),
    `<span class="tnum">${h.esc(h.percent(Math.floor(i.progress * 1000) / 10))}</span>`,
    `<span class="tnum">${h.esc(h.fmtSize(i.size))}</span>`,
    i.dlspeed ? `<span class="tnum">${h.esc(h.fmtSpeed(i.dlspeed))}</span>` : "",
    i.eta ? `<span>${h.esc(h.fmtEta(i.eta))}</span>` : "",
    i.progress < 1 && i.seeds_total ? `<span class="tnum">${h.esc(h.t("ops.q.seeds", { n: i.seeds, total: i.seeds_total }))}</span>` : "",
    i.priority > 0 ? `<span class="tnum">${h.esc(h.t("ops.q.position", { n: i.priority }))}</span>` : "",
    i.user ? `<span>${h.esc(i.user)}</span>` : "",
    i.client ? `<span>${h.esc(i.client)}${i.protocol === "usenet" ? ` · ${h.esc(h.t("ops.cl.proto.usenet"))}` : ""}</span>` : "",
  ].filter(Boolean).join("");
  return `<div class="row-title">${h.esc(i.series)}${volsTag(i)}${i.lang && i.lang !== "fr" ? `<span class="tag">${h.esc(i.lang.toUpperCase())}</span>` : ""}</div>
    <div class="row-meta">${meta}</div>
    <div class="rel-raw" title="${h.esc(i.name)}">${h.esc(i.name)}</div>`;
}

function queueMenu(i) {
  const paused = ["paused", "set_aside"].includes(i.state);
  const can = (action) => !i.can || i.can.includes(action); // what this item's client knows how to do
  const item = (action, icon, label) => `<button type="button" class="menu-item" data-act="${action}">${icon}<span>${h.esc(h.t(label))}</span></button>`;
  return `<details class="ops-menu">
    <summary class="btn btn-secondary btn-small" aria-label="${h.esc(h.t("ops.q.actionsFor", { name: i.series }))}">${ICON.more}<span>${h.esc(h.t("ops.q.actions"))}</span></summary>
    <div class="ops-menu-list" role="group">
      ${!can("pause") ? "" : paused ? item("resume", ICON.play, "ops.q.resume") : item("pause", ICON.pause, "ops.q.pause")}
      ${can("recheck") ? item("recheck", ICON.recheck, "ops.q.recheck") : ""}
      ${i.progress < 1 && can("queue") ? item("top", ICON.top, "ops.q.top") + item("up", ICON.up, "ops.q.up") + item("down", ICON.down, "ops.q.down") + item("bottom", ICON.bottom, "ops.q.bottom") : ""}
      ${i.lire && i.progress < 1 && i.state !== "set_aside" ? item("replace", ICON.swap, "ops.q.replace") : ""}
      ${i.ref ? `<a class="menu-item" href="#/manuel?${h.esc(new URLSearchParams({ kind: i.kind, ref: i.ref, rlang: i.lang }))}">${ICON.search}<span>${h.esc(h.t("ops.q.manual"))}</span></a>` : ""}
      ${item("remove", ICON.trash, "ops.q.remove")}
    </div></details>`;
}

async function removeDialog(i) {
  const data = await formDialog({
    title: h.t("ops.q.removeTitle", { name: i.series }), body: h.t("ops.q.removeBody"), confirm: h.t("ops.q.remove"), danger: true,
    fields: `<div class="ops-checks">
      <label class="ops-check"><input type="checkbox" name="blocklist"><span><b>${h.esc(h.t("ops.q.removeBlock"))}</b><small>${h.esc(h.t("ops.q.removeBlockHint"))}</small></span></label>
      ${!i.can || i.can.includes("delete_files") ? `<label class="ops-check"><input type="checkbox" name="delete_files"><span><b>${h.esc(h.t("ops.q.removeFiles"))}</b><small>${h.esc(h.t("ops.q.removeFilesHint"))}</small></span></label>`
        : `<p>${badge(ICON.info, h.t("ops.q.keepsFiles", { client: i.client || "" }), "idle")}</p>`}
    </div>`,
  });
  return data && { blocklist: data.has("blocklist"), delete_files: data.has("delete_files") };
}

async function renderQueue(token) {
  const box = page({ title: h.t("ops.act.title"), sub: "", tabsHtml: activityTabs("queue"), nav: "activity" });
  const sub = document.getElementById("ops-sub");
  let all = params().get("all") === "1";
  box.innerHTML = `<div class="ops-bar"><button class="chip" type="button" data-all aria-pressed="${all}">${h.esc(h.t("ops.q.showDone"))}</button></div><div id="ops-q-err"></div><div class="list" id="ops-q"></div>`;
  const list = box.querySelector("#ops-q");
  let items = [];

  async function load() {
    let data;
    try {
      data = await h.api(`/api/admin/queue${all ? "?all=true" : ""}`);
    } catch (err) {
      if (err instanceof h.AuthError || token !== h.token()) return null;
      h.showError(box.querySelector("#ops-q-err"), err, load, { compact: true });
      return 15000;
    }
    if (token !== h.token()) return null;
    box.querySelector("#ops-q-err").innerHTML = "";
    items = data.items;
    sub.hidden = false;
    sub.textContent = items.length ? [h.tn(items.filter((i) => i.state !== "done").length, "ops.n.download"), data.total_speed ? h.fmtSpeed(data.total_speed) : ""].filter(Boolean).join(" · ") : "";
    if (!items.length) {
      list.innerHTML = h.stateHtml({ icon: ICON.activity, title: h.t("ops.q.empty"), body: h.t("ops.q.emptyHint") });
      return 15000;
    }
    list.querySelector(".state")?.remove();
    const keep = new Set(items.map((i) => i.hash));
    list.querySelectorAll("[data-hash]").forEach((el) => { if (!keep.has(el.dataset.hash)) el.remove(); });
    items.forEach((i, n) => {
      let el = list.querySelector(`[data-hash="${i.hash}"]`);
      if (!el) {
        el = document.createElement("div");
        el.className = "row ops-q";
        el.dataset.hash = i.hash;
        el.innerHTML = `<span class="row-lead" aria-hidden="true"></span><div class="row-main"></div><div class="row-actions"></div><div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100"><span></span></div>`;
      }
      if (list.children[n] !== el) list.insertBefore(el, list.children[n] || null);
      const [icon, tone] = STATE[i.state] || STATE.waiting;
      el.dataset.tone = tone;
      el.querySelector(".row-lead").innerHTML = icon;
      el.querySelector(".row-main").innerHTML = queueInfo(i);
      const actions = el.querySelector(".row-actions");
      if (!actions.querySelector("details[open]") && actions.dataset.state !== `${i.state}|${i.progress >= 1}`) {
        actions.innerHTML = queueMenu(i);
        actions.dataset.state = `${i.state}|${i.progress >= 1}`;
      }
      const bar = el.querySelector(".bar");
      bar.dataset.tone = tone === "bad" ? "bad" : i.progress >= 1 ? "done" : tone === "idle" ? "idle" : "";
      bar.setAttribute("aria-valuenow", String(Math.round(i.progress * 100)));
      bar.setAttribute("aria-label", i.series);
      bar.querySelector("span").style.setProperty("--p", String(i.progress));
    });
    return items.some((i) => ["downloading", "checking", "moving", "importing"].includes(i.state)) ? 3000 : 10000;
  }

  box.addEventListener("click", async (event) => {
    const allBtn = event.target.closest("[data-all]");
    if (allBtn) {
      all = !all;
      allBtn.setAttribute("aria-pressed", String(all));
      setParams({ all: all ? "1" : "" });
      await load();
      return;
    }
    const btn = event.target.closest("[data-act]");
    if (!btn) return;
    const row = btn.closest("[data-hash]");
    const i = items.find((x) => x.hash === row.dataset.hash);
    btn.closest("details").open = false;
    const act = btn.dataset.act;
    const base = `/api/admin/queue/${i.hash}`;
    if (act === "remove") {
      const body = await removeDialog(i);
      if (!body) return;
      if (await busy(btn, () => h.api(`${base}/remove`, { method: "POST", body }))) h.toast(h.t(body.delete_files ? "ops.q.removedFiles" : "ops.q.removed", { name: i.series }));
    } else if (act === "replace") {
      const ok = await h.confirmDialog({ title: h.t("ops.q.replaceTitle", { name: i.series }), body: h.t("ops.q.replaceBody"), confirm: h.t("ops.q.replace") });
      if (!ok) return;
      const res = await busy(btn, () => h.api(`${base}/replace`, { method: "POST" }));
      if (res) h.toast(h.t("ops.q.replaced", { name: i.series, n: res.added.length }));
    } else if (await busy(btn, () => h.api(`${base}/action`, { method: "POST", body: { action: act } }))) {
      h.toast(h.t(`ops.q.done.${act}`, { name: i.series }));
    }
    row.querySelector(".row-actions").dataset.state = "";
    await load();
  });
  // Escape closes an open actions menu and gives focus back to its button.
  box.addEventListener("keydown", (event) => {
    const open = event.target.closest("details[open]");
    if (event.key === "Escape" && open) {
      open.open = false;
      open.querySelector("summary").focus();
    }
  });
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
  const box = page({ title: h.t("ops.act.title"), tabsHtml: activityTabs("history"), nav: "activity" });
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
  const box = page({ title: h.t("ops.act.title"), tabsHtml: activityTabs("blocklist"), nav: "activity" });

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
