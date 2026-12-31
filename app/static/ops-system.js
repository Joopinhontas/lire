// System: status and health, background tasks, database backups, recent events, the app log.
import { h, ICON, badge, busy, fmtDate, fmtDuration, fromNow, params, setParams } from "./ops-core.js?v=40";
import { settingsPage } from "./settings-frame.js?v=40";
import * as update from "./update.js?v=40";

const TABS = { "": "status", taches: "tasks", sauvegardes: "backups", evenements: "events", journaux: "logs" };
const LEVEL = { ERROR: [ICON.x, "bad"], CRITICAL: [ICON.x, "bad"], WARNING: [ICON.alert, "bad"], INFO: [ICON.info, "idle"], DEBUG: [ICON.info, "idle"] };
const SERVICE_PAGE = { prowlarr: "indexeurs", downloads: "client" }; // the others are readers, set in Libraries
const FIX_LINK = { library_missing: "#/reglages/gestion-medias", backup_old: "#/systeme/sauvegardes", tags_left: "#/reglages/client", not_filed: "#/activite",
  loop_dead: "#/systeme/taches", loop_stalled: "#/systeme/taches" };

export async function render(token, parts) {
  const tab = TABS[parts[1] || ""] || "status";
  const box = settingsPage(tab);
  const run = { status, tasks, backups, events, logs }[tab];
  try {
    await run(token, box);
  } catch (err) {
    if (!(err instanceof h.AuthError) && token === h.token()) h.showError(box, err, () => render(token, parts));
  }
}

function healthItem(i) {
  const p = { ...i.params, service: i.params.service ? h.t(`ops.svc.${i.params.service}`) : "", task: i.params.task ? h.t(`ops.task.${i.params.task}`) : "", free: i.params.free ? h.fmtSize(i.params.free) : "" };
  const [icon] = i.level === "error" ? [ICON.x] : [ICON.alert];
  const fix = FIX_LINK[i.code] || (["service_down", "key_refused", "not_admin", "library_unnamed", "library_root"].includes(i.code) ? `#/reglages/${SERVICE_PAGE[i.params.service] || "gestion-medias"}` : "");
  return `<div class="row ops-health" data-tone="bad">
    <span class="row-lead" aria-hidden="true">${icon}</span>
    <div class="row-main"><div class="row-title">${badge(icon, h.t(`ops.level.${i.level}`), "bad")}<span>${h.esc(h.t(`ops.health.${i.code}`, p))}</span></div>
      <div class="row-meta">${h.esc(h.t(i.params.reason ? `ops.q.problem.${i.params.reason}` : `ops.health.${i.code}.fix`, p))}</div></div>
    ${i.params.accept ? `<div class="row-actions"><button class="btn btn-secondary btn-small" type="button" data-empty="${h.esc(`${i.params.kind}/${i.params.lang}`)}" data-path="${h.esc(i.params.path)}" data-files="${h.esc(i.params.files)}">${h.esc(h.t("ops.health.empty"))}</button></div>` : ""}
    ${fix ? `<div class="row-actions"><a class="btn btn-secondary btn-small" href="${fix}">${h.esc(h.t("ops.health.go"))}</a></div>` : ""}</div>`;
}

async function status(token, box, fresh = false) {
  const [upd, s, health] = await Promise.all([update.look(), h.api(`/api/admin/system/status${fresh ? "?fresh=true" : ""}`), h.api(`/api/admin/system/health${fresh ? "?fresh=true" : ""}`)]);
  if (token !== h.token()) return;
  const svcState = { ok: [ICON.check, "done"], key_refused: [ICON.key, "bad"], down: [ICON.x, "bad"], off: [ICON.x, "idle"] };
  const about = [["ops.st.version", upd?.enabled && upd.checked && !upd.update ? h.t("upd.current", { version: s.version }) : s.version], ["ops.st.uptime", fmtDuration(s.uptime)], ["ops.st.started", fmtDate(s.started)],
    ["ops.st.db", h.fmtSize(s.db_size)], ["ops.st.backups", String(s.backups)], ["ops.st.python", s.python], ["ops.st.state", s.state_dir]];
  box.innerHTML = `${update.card(upd)}
    <section class="ops-section" aria-labelledby="h-health"><div class="section-head"><h2 id="h-health">${h.esc(h.t("ops.st.health"))}</h2>
      <button class="btn btn-quiet btn-small" type="button" data-fresh>${ICON.recheck}<span>${h.esc(h.t("ops.st.check"))}</span></button></div>
      ${health.items.length ? `<div class="list">${health.items.map(healthItem).join("")}</div>` : `<div class="banner" role="status">${ICON.check}<p>${h.esc(h.t("ops.st.healthy"))}</p></div>`}</section>
    <div class="ops-grid">
      <section class="ops-section" aria-labelledby="h-svc"><div class="section-head"><h2 id="h-svc">${h.esc(h.t("ops.st.services"))}</h2></div>
        <div class="list">${Object.entries(s.services).map(([name, v]) => {
          const [icon, tone] = svcState[v.state] || svcState.down;
          return `<div class="row" data-tone="${tone}"><span class="row-lead" aria-hidden="true">${icon}</span><div class="row-main"><div class="row-title">${h.esc(h.t(`ops.svc.${name}`))}</div>
            <div class="row-meta">${badge(icon, h.t(`ops.svcState.${v.state}`), tone)}${v.version ? `<span>${h.esc(v.version)}</span>` : ""}${v.error ? `<span>${h.esc(v.error)}</span>` : ""}</div></div></div>`;
        }).join("")}</div></section>
      <section class="ops-section" aria-labelledby="h-about"><div class="section-head"><h2 id="h-about">${h.esc(h.t("ops.st.about"))}</h2></div>
        <dl class="ops-dl">${about.map(([k, v]) => `<div><dt>${h.esc(h.t(k))}</dt><dd class="tnum">${h.esc(v)}</dd></div>`).join("")}</dl></section>
    </div>
    <section class="ops-section" aria-labelledby="h-disk"><div class="section-head"><h2 id="h-disk">${h.esc(h.t("ops.st.disks"))}</h2></div>
      <div class="list">${s.disks.map((d) => {
        const used = d.total ? 1 - d.free / d.total : 0;
        const low = d.free < 5e9 || d.free < 0.05 * d.total;
        return `<div class="row" data-tone="${low ? "bad" : "idle"}"><span class="row-lead" aria-hidden="true">${low ? ICON.alert : ICON.disk}</span>
          <div class="row-main"><div class="row-title"><code>${h.esc(d.path)}</code></div><div class="row-meta tnum">${h.esc(h.t("ops.st.free", { free: h.fmtSize(d.free), total: h.fmtSize(d.total) }))}${low ? badge(ICON.alert, h.t("ops.st.low"), "bad") : ""}</div></div>
          <div class="bar" data-tone="${low ? "bad" : "idle"}" role="progressbar" aria-label="${h.esc(h.t("ops.st.used", { path: d.path }))}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(used * 100)}"><span data-p="${used.toFixed(3)}"></span></div></div>`;
      }).join("")}</div></section>`;
  update.wire(box, upd);
  box.querySelectorAll("[data-p]").forEach((el) => el.style.setProperty("--p", el.dataset.p));
  box.querySelector("[data-fresh]").addEventListener("click", async (event) => {
    await busy(event.currentTarget, () => status(token, box, true));
  });
  box.querySelectorAll("[data-empty]").forEach((btn) => btn.addEventListener("click", async () => {
    if (!await h.confirmDialog({ title: h.t("ops.health.emptyTitle"), body: h.t("ops.health.emptyBody", btn.dataset), confirm: h.t("ops.health.emptyYes"), danger: true })) return;
    if (await busy(btn, () => h.api(`/api/admin/system/shelves/${btn.dataset.empty}/empty`, { method: "POST" }))) await status(token, box);
  }));
}

async function tasks(token, box) {
  async function load() {
    const data = await h.api("/api/admin/system/tasks");
    if (token !== h.token()) return null;
    box.innerHTML = `<div class="ops-table-wrap"><table class="ops-table ops-tasks"><caption class="visually-hidden">${h.esc(h.t("ops.sys.tasks"))}</caption>
      <thead><tr><th scope="col">${h.esc(h.t("ops.tk.name"))}</th><th scope="col">${h.esc(h.t("ops.tk.every"))}</th><th scope="col">${h.esc(h.t("ops.tk.last"))}</th><th scope="col">${h.esc(h.t("ops.tk.duration"))}</th><th scope="col">${h.esc(h.t("ops.tk.next"))}</th><th scope="col">${h.esc(h.t("ops.tk.state"))}</th><th scope="col"><span class="visually-hidden">${h.esc(h.t("ops.r.action"))}</span></th></tr></thead>
      <tbody>${data.items.map((tk) => {
        const state = tk.running ? badge(h.spinner, h.t("ops.tk.running"), "live") : tk.problem ? badge(ICON.x, h.t(`ops.tk.${tk.problem}`), "bad")
          : tk.error ? badge(ICON.alert, h.t("ops.tk.failed"), "bad") : tk.last ? badge(ICON.check, h.t("ops.tk.ok"), "done") : badge(ICON.info, h.t("ops.tk.waiting"), "idle");
        return `<tr><th scope="row" data-label="${h.esc(h.t("ops.tk.name"))}">${h.esc(h.t(`ops.task.${tk.name}`))}${tk.error ? `<span class="rel-raw" title="${h.esc(tk.error)}">${h.esc(tk.error)}</span>` : ""}</th>
          <td data-label="${h.esc(h.t("ops.tk.every"))}">${h.esc(fmtDuration(tk.every))}</td>
          <td data-label="${h.esc(h.t("ops.tk.last"))}">${tk.last ? `<time title="${h.esc(fmtDate(tk.last))}">${h.esc(fromNow(tk.last))}</time>` : "-"}</td>
          <td data-label="${h.esc(h.t("ops.tk.duration"))}" class="tnum">${h.esc(fmtDuration(tk.duration) || "-")}</td>
          <td data-label="${h.esc(h.t("ops.tk.next"))}">${tk.next && !tk.running ? `<time title="${h.esc(fmtDate(tk.next))}">${h.esc(fromNow(tk.next))}</time>` : "-"}</td>
          <td data-label="${h.esc(h.t("ops.tk.state"))}">${state}</td>
          <td class="ops-rel-act"><button class="btn btn-secondary btn-small" type="button" data-run="${h.esc(tk.name)}"${tk.running || !tk.alive ? " disabled" : ""} aria-label="${h.esc(h.t("ops.tk.runLabel", { name: h.t(`ops.task.${tk.name}`) }))}">${ICON.play}<span>${h.esc(h.t("ops.tk.run"))}</span></button></td></tr>`;
      }).join("")}</tbody></table></div>`;
    return data.items.some((x) => x.running) ? 2000 : 15000;
  }
  box.addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-run]");
    if (btn && await busy(btn, () => h.api(`/api/admin/system/tasks/${btn.dataset.run}/run`, { method: "POST" }))) {
      h.toast(h.t("ops.tk.started", { name: h.t(`ops.task.${btn.dataset.run}`) }));
      setTimeout(load, 600);
    }
  });
  const next = await load();
  if (next) h.poll(token, next, load);
}

async function backups(token, box) {
  async function load() {
    const data = await h.api("/api/admin/system/backups");
    if (token !== h.token()) return;
    box.innerHTML = `<div class="ops-bar"><p class="hint">${h.esc(data.every_hours ? h.t("ops.bk.schedule", { hours: data.every_hours, keep: data.keep }) : h.t("ops.bk.off"))} <a href="#/reglages/general">${h.esc(h.t("ops.bk.change"))}</a></p>
      <button class="btn btn-primary btn-small" type="button" data-backup>${ICON.disk}<span>${h.esc(h.t("ops.bk.now"))}</span></button></div>
      ${data.items.length ? `<div class="list">${data.items.map((b) => `<div class="row" data-name="${h.esc(b.name)}"><span class="row-lead" aria-hidden="true">${ICON.disk}</span>
        <div class="row-main"><div class="row-title">${h.esc(fmtDate(b.at))}${b.name.endsWith("-prerestore.db") ? `<span class="tag">${h.esc(h.t("ops.bk.prerestore"))}</span>` : b.name.endsWith("-auto.db") ? `<span class="tag">${h.esc(h.t("ops.bk.auto"))}</span>` : ""}</div>
          <div class="row-meta"><span class="tnum">${h.esc(h.fmtSize(b.size))}</span><code>${h.esc(b.name)}</code></div></div>
        <div class="row-actions"><a class="btn btn-secondary btn-small" href="/api/admin/system/backups/${encodeURIComponent(b.name)}" download>${ICON.get}<span>${h.esc(h.t("ops.bk.download"))}</span></a>
          <button class="btn btn-secondary btn-small" type="button" data-restore="${h.esc(b.name)}">${ICON.history}<span>${h.esc(h.t("ops.bk.restore"))}</span></button>
          <button class="btn btn-quiet btn-small" type="button" data-drop="${h.esc(b.name)}" aria-label="${h.esc(h.t("ops.bk.deleteLabel", { name: b.name }))}">${ICON.trash}</button></div></div>`).join("")}</div>`
        : h.stateHtml({ icon: ICON.disk, title: h.t("ops.bk.none"), body: h.t("ops.bk.noneHint"), compact: true })}`;
  }
  box.addEventListener("click", async (event) => {
    const make = event.target.closest("[data-backup]");
    const restore = event.target.closest("[data-restore]");
    const drop = event.target.closest("[data-drop]");
    if (make && await busy(make, () => h.api("/api/admin/system/backups", { method: "POST" }))) { h.toast(h.t("ops.bk.made")); await load(); }
    if (restore && await h.confirmDialog({ title: h.t("ops.bk.restoreTitle"), body: h.t("ops.bk.restoreBody", { name: restore.dataset.restore }), confirm: h.t("ops.bk.restore"), danger: true })) {
      const res = await busy(restore, () => h.api(`/api/admin/system/backups/${encodeURIComponent(restore.dataset.restore)}/restore`, { method: "POST" }));
      if (res) { h.toast(h.t("ops.bk.restored", { name: res.saved_as })); await load(); }
    }
    if (drop && await h.confirmDialog({ title: h.t("ops.bk.deleteTitle"), body: drop.dataset.drop, confirm: h.t("common.delete"), danger: true })
      && await busy(drop, () => h.api(`/api/admin/system/backups/${encodeURIComponent(drop.dataset.drop)}`, { method: "DELETE" }))) await load();
  });
  await load();
}

const logRow = (r) => {
  const [icon, tone] = LEVEL[r.level] || LEVEL.INFO;
  return `<li class="ops-log" data-tone="${tone}"><time class="tnum" title="${h.esc(fmtDate(r.at))}">${h.esc(fmtDate(r.at))}</time>${badge(icon, h.t(`ops.level.${r.level.toLowerCase()}`), tone)}<span class="ops-log-msg">${h.esc(r.message)}</span></li>`;
};

async function events(token, box) {
  const data = await h.api("/api/admin/system/events");
  if (token !== h.token()) return;
  box.innerHTML = data.items.length ? `<p class="hint">${h.esc(h.t("ops.ev.hint"))}</p><ol class="ops-logs" reversed>${data.items.map(logRow).join("")}</ol>`
    : h.stateHtml({ icon: ICON.check, title: h.t("ops.ev.none"), body: h.t("ops.ev.noneHint"), compact: true });
}

async function logs(token, box) {
  const p = params();
  const f = { level: p.get("level") || "INFO", q: p.get("q") || "" };
  box.innerHTML = `<form class="ops-filters" id="ops-lf">
      <div class="field"><label for="lf-level">${h.esc(h.t("ops.lg.level"))}</label><select class="input" id="lf-level" name="level">${["DEBUG", "INFO", "WARNING", "ERROR"].map((l) => `<option value="${l}"${l === f.level ? " selected" : ""}>${h.esc(h.t(`ops.level.${l.toLowerCase()}`))}</option>`).join("")}</select></div>
      <div class="field"><label for="lf-q">${h.esc(h.t("ops.lg.filter"))}</label><input class="input" id="lf-q" name="q" type="search" value="${h.esc(f.q)}" maxlength="80" autocomplete="off"></div>
      <div class="ops-row-btns"><button class="btn btn-secondary btn-small" type="button" data-reload>${ICON.recheck}<span>${h.esc(h.t("ops.lg.reload"))}</span></button>
        <a class="btn btn-quiet btn-small" href="/api/admin/system/logs.txt" download>${ICON.get}<span>${h.esc(h.t("ops.lg.download"))}</span></a></div>
    </form><p class="hint" id="ops-lg-note"></p><div id="ops-lg"></div>`;
  const form = box.querySelector("#ops-lf");
  const out = box.querySelector("#ops-lg");
  async function load() {
    const data = await h.api(`/api/admin/system/logs?${new URLSearchParams({ level: f.level, q: f.q, limit: "400" })}`);
    if (token !== h.token()) return;
    box.querySelector("#ops-lg-note").textContent = h.t("ops.lg.note", { level: h.t(`ops.level.${data.level.toLowerCase()}`) });
    out.innerHTML = data.items.length ? `<ol class="ops-logs" reversed>${data.items.map(logRow).join("")}</ol>` : h.stateHtml({ icon: ICON.info, title: h.t("ops.lg.none"), compact: true });
  }
  let timer = null;
  const apply = () => { Object.assign(f, Object.fromEntries(new FormData(form))); setParams(f); load(); };
  form.addEventListener("change", apply);
  form.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(apply, 300); });
  form.addEventListener("submit", (event) => { event.preventDefault(); apply(); });
  box.querySelector("[data-reload]").addEventListener("click", (event) => busy(event.currentTarget, load));
  await load();
}
