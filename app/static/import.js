// "Bring my library" (#/importer): what a newcomer already has, brought to Lire. Two ways, one page:
//   files  (admins) books dropped from this device, sent in pieces, sorted by Lire, filed after one look;
//   list   (everyone) an export of another tool or plain titles, turned into followed series and wanted books.
// Uploads and the reader's ticks live in this module, not in the page: moving around Lire loses neither.
// Server side: uploads.py, list_import.py. Strings live in import-i18n.js.
import { h, ICON, badge, busy, params } from "./ops-core.js?v=35";
import * as kinds from "./kinds.js?v=35";

const esc = (v) => h.esc(v);
const t = (key, values) => esc(h.t(key, values));
const shelfName = (id) => {
  const [kind, lang] = String(id || "").split(":");
  return h.t("mi.shelfOf", { kind: h.t(`mi.kind.${kinds.kindOf(kind)}`), lang: lang === "ja" ? "JP" : String(lang || "").toUpperCase() });
};
const chevron = ICON.down;
let token = 0;
const here = () => token === h.token() && document.getElementById("imp-body");

export async function render(viewToken) {
  token = viewToken;
  const admin = h.me.role === "admin";
  const tab = admin && params().get("quoi") !== "liste" ? "files" : "list";
  const tabs = admin ? `<nav class="seg imp-tabs" aria-label="${t("imp.tabs")}">
    <a href="#/importer"${tab === "files" ? ' aria-current="page"' : ""}>${t("imp.tab.files")}</a>
    <a href="#/importer?quoi=liste"${tab === "list" ? ' aria-current="page"' : ""}>${t("imp.tab.list")}</a></nav>` : "";
  h.setView(`<div class="page imp-page"><div class="page-head"><div><h1 class="page-title">${t("imp.title")}</h1>
    <p class="page-sub">${t(admin ? "imp.sub" : "imp.subMember")}</p></div></div>${tabs}
    <div id="imp-body">${h.loadingLine()}</div></div>`, { nav: "import" });
  await (tab === "files" ? renderFiles() : renderList());
}

/** The bytes go out as they are: h.api only speaks JSON. */
async function sendRaw(path, method, body) {
  const r = await fetch(path, { method, body, credentials: "same-origin",
    headers: { "X-Lire": "1", "X-Lire-Lang": document.documentElement.lang, "Content-Type": (method === "POST" && body.type) || "application/octet-stream" } });
  let data = null;
  try { data = await r.json(); } catch { /* a proxy's own page */ }
  return { status: r.status, data };
}

/* ---------- Files: receiving ---------- */

const PARALLEL = 3;
const PIECE = 8 * 1024 * 1024;
const PIECE_MIN = 256 * 1024;
const up = { waiting: [], active: new Map(), total: 0, done: 0, bytes: 0, sent: 0, failed: [], ignored: 0, piece: PIECE, stopped: false };
const sending = () => up.active.size > 0 || up.waiting.length > 0;
let depot = null; // GET /api/admin/upload
let filing = false;

window.addEventListener("beforeunload", (e) => { if (sending()) e.preventDefault(); });

const extOf = (name) => (/\.[^.]+$/.exec(name)?.[0] || "").toLowerCase();

/** The shelf of a file: the one chosen, else by format (an ebook goes to the books, the rest to the manga). */
function shelfFor(name, kind, lang) {
  const ext = extOf(name);
  const has = (k) => depot.shelves.some((s) => s.kind === k && s.lang === lang) && depot.formats[k]?.includes(ext);
  const wanted = kind ? [kind] : [".epub", ".mobi", ".azw3", ".azw"].includes(ext) ? ["book", "manga"] : ["manga", "comics"];
  const found = wanted.find(has);
  return found ? `${found}:${lang}` : null;
}

/** Files of a drop, folders included, each with its path inside what was dropped. */
async function droppedFiles(transfer) {
  const out = [];
  const entries = [...transfer.items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
  if (!entries.length) return [...transfer.files].map((file) => ({ file, path: file.name }));
  const walk = async (entry, base) => {
    const path = base ? `${base}/${entry.name}` : entry.name;
    if (entry.isFile) {
      const file = await new Promise((ok, no) => entry.file(ok, no)).catch(() => null);
      if (file) out.push({ file, path });
      return;
    }
    const reader = entry.createReader();
    for (;;) { // a reader gives a hundred entries at a time
      const some = await new Promise((ok, no) => reader.readEntries(ok, no)).catch(() => []);
      if (!some.length) break;
      for (const e of some) await walk(e, path);
    }
  };
  for (const e of entries) await walk(e, "");
  return out;
}

function addFiles(files) {
  const kind = document.getElementById("imp-kind")?.value || "";
  const lang = document.getElementById("imp-lang")?.value || depot.shelves[0]?.lang || "fr";
  if (!sending()) Object.assign(up, { total: 0, done: 0, bytes: 0, sent: 0, failed: [], ignored: 0 });
  up.stopped = false;
  let added = 0;
  for (const { file, path } of files) {
    const root = file.name.startsWith(".") || !file.size ? null : shelfFor(file.name, kind, lang);
    if (!root) { up.ignored += 1; continue; }
    up.waiting.push({ file, path, root });
    up.total += 1;
    up.bytes += file.size;
    added += 1;
  }
  if (!added) h.toast(h.t("imp.nothingUsable"), true);
  drawFiles();
  pump();
}

function pump() {
  while (up.active.size < PARALLEL && up.waiting.length) {
    const job = up.waiting.shift();
    const id = Symbol(job.path);
    up.active.set(id, 0);
    sendFile(job, id).catch((err) => {
      if (!up.stopped) up.failed.push({ path: job.path, why: err.message || h.t("err.offline") });
    }).finally(() => {
      up.sent += job.file.size;
      up.done += 1;
      up.active.delete(id);
      if (sending()) { pump(); drawProgress(); } else finished();
    });
  }
}

const pause = (ms) => new Promise((ok) => { setTimeout(ok, ms); });

async function sendFile(job, id) {
  const { file } = job;
  const announce = () => sendRaw("/api/admin/upload", "POST", new Blob([JSON.stringify({ root: job.root, path: job.path, size: file.size })], { type: "application/json" }));
  let offset = 0;
  let uid = null;
  let tries = 0;
  while (!up.stopped) {
    let r;
    try {
      r = uid ? await sendRaw(`/api/admin/upload/${uid}?offset=${offset}`, "PUT", file.slice(offset, offset + up.piece)) : await announce();
    } catch { r = { status: 0, data: null }; } // the connection dropped: wait, ask where we were, go on
    if (r.status === 200) {
      tries = 0;
      uid = r.data.id || uid;
      offset = r.data.offset;
      up.active.set(id, offset);
      drawProgress();
      if (r.data.done) return;
    } else if (r.status === 409 && typeof r.data?.offset === "number") offset = r.data.offset;
    else if (r.status === 413 && uid && up.piece > PIECE_MIN) up.piece = Math.max(PIECE_MIN, Math.floor(up.piece / 4)); // a proxy with a small limit
    else if (r.status === 404 && uid && tries < 3) { uid = null; tries += 1; } // Lire restarted
    else if ((r.status === 0 || r.status >= 502) && tries < 6) { tries += 1; uid = null; await pause(1000 * tries); }
    else throw new Error(typeof r.data?.detail === "string" ? r.data.detail : h.t(r.status === 413 ? "imp.proxyLimit" : r.status ? "err.status" : "err.offline", { status: r.status }));
  }
}

function finished() {
  const kept = up.done - up.failed.length;
  if (!here() && !up.stopped) h.toast(kept ? h.t("imp.sentToast", { n: kept }) : h.tn(up.failed.length, "imp.failed"), !kept);
  if (here() && document.getElementById("imp-drop")) loadDepot();
}

/* ---------- Files: the page ---------- */

async function renderFiles() {
  await loadDepot(true);
}

async function loadDepot(first = false) {
  const data = await h.api("/api/admin/upload");
  depot = data;
  if (!here() || (!first && !document.getElementById("imp-drop"))) return;
  drawFiles();
}

function options() {
  const kindsHere = [...new Set(depot.shelves.map((s) => s.kind))];
  const langs = [...new Set(depot.shelves.map((s) => s.lang))];
  return `<details class="more imp-options"><summary>${t("imp.options")} ${chevron}</summary><div class="imp-fields">
    <div class="field"><label for="imp-kind">${t("imp.kind")}</label><select class="input" id="imp-kind"><option value="">${t("imp.kind.auto")}</option>
      ${kindsHere.map((k) => `<option value="${esc(k)}">${t(`mi.kind.${k}`)}</option>`).join("")}</select></div>
    <div class="field"><label for="imp-lang">${t("imp.lang")}</label><select class="input" id="imp-lang">${langs.map((l) => `<option value="${esc(l)}">${t(`lang.${l}`)}</option>`).join("")}</select></div>
  </div></details>`;
}

/** Deposited files by what happens to them: series ready to file, already owned, and the ones nothing names. */
function sorted() {
  const groups = new Map();
  const owned = [];
  const unclear = [];
  for (const it of depot.items) {
    const p = it.plan;
    if (p.blocked || !p.to) unclear.push(it);
    else if (p.warnings.includes("owned")) owned.push(it);
    else {
      const key = `${p.target_root}|${p.folder}`;
      if (!groups.has(key)) groups.set(key, { title: p.folder, root: p.target_root, items: [] });
      groups.get(key).items.push(it);
    }
  }
  return { groups: [...groups.values()].sort((a, b) => a.title.localeCompare(b.title)), owned, unclear };
}

function groupRow(g) {
  const kind = g.root.split(":")[0];
  const [author, ...rest] = g.title.split("/");
  const name = kinds.isSingle(kind) && rest.length ? rest[rest.length - 1] : g.title;
  const vols = g.items.map((i) => i.plan.volume).filter(Boolean);
  const what = kinds.isSingle(kind) ? author : [h.humanVolumes(vols, true, kind), g.items.some((i) => i.plan.special) ? h.t("mi.special") : ""].filter(Boolean).join(" · ");
  return `<div class="row imp-row"><div class="row-main"><div class="row-title">${esc(name)}</div>
    <div class="row-meta"><span>${esc(what)}</span><span class="tag">${esc(shelfName(g.root))}</span></div></div>
    <div class="row-side tnum">${esc(h.fmtSize(g.items.reduce((n, i) => n + i.size, 0)))}</div></div>`;
}

function drawFiles() {
  const box = here();
  if (!box) return;
  const kept = { kind: document.getElementById("imp-kind")?.value, lang: document.getElementById("imp-lang")?.value, open: box.querySelector(".imp-options")?.open };
  if (!depot.shelves.length) {
    box.innerHTML = h.stateHtml({ icon: ICON.alert, title: h.t("imp.noShelf"), body: h.t("imp.noShelfHint") });
    return;
  }
  const { groups, owned, unclear } = sorted();
  const ready = groups.reduce((n, g) => n + g.items.length, 0);
  const folder = "webkitdirectory" in document.createElement("input") && !matchMedia("(pointer: coarse)").matches;
  box.innerHTML = `
    <section class="imp-drop" id="imp-drop"${depot.items.length || sending() ? " data-small" : ""} aria-label="${t("imp.tab.files")}">
      <span class="imp-drop-icon">${ICON.arrowUp}</span>
      <h2>${t(folder ? "imp.drop" : "imp.dropTouch")}</h2>
      <p class="hint">${t("imp.dropHint")}</p>
      <div class="imp-pick"><label class="btn btn-secondary"><input class="visually-hidden" type="file" multiple data-files>${t("imp.pickFiles")}</label>
      ${folder ? `<label class="btn btn-secondary"><input class="visually-hidden" type="file" webkitdirectory multiple data-files>${t("imp.pickFolder")}</label>` : ""}</div>
      ${options()}
    </section>
    <div id="imp-progress"></div>
    ${ready && !sending() ? `<section class="section" aria-labelledby="imp-h-ready"><div class="section-head"><h2 id="imp-h-ready">${t("imp.ready")}</h2><span class="count">${esc(h.tn(ready, "n.file"))}</span></div>
      <p class="hint">${t("imp.readyHint")}</p>
      <div class="list">${groups.map(groupRow).join("")}</div>
      <div class="imp-bar"><a class="btn btn-quiet" href="#/import-manuel">${ICON.edit}<span>${t("imp.fix")}</span></a>
        <button class="btn btn-primary" type="button" data-file-all>${ICON.check}<span>${esc(h.t("imp.fileAll", { what: h.tn(ready, "n.file") }))}</span></button></div></section>` : ""}
    ${unclear.length && !sending() ? `<div class="banner banner-warn">${ICON.alert}<p>${esc(h.tn(unclear.length, "imp.unclear"))}</p><a class="btn btn-small btn-secondary" href="#/import-manuel">${t("imp.sortOut")}</a></div>` : ""}
    ${owned.length && !sending() ? `<details class="more"><summary>${esc(h.tn(owned.length, "imp.owned"))} ${chevron}</summary>
      <p class="note">${t("imp.ownedHint")}</p><ul class="imp-names">${owned.map((i) => `<li>${esc(i.name)}</li>`).join("")}</ul>
      <button class="btn btn-small btn-secondary" type="button" data-discard>${ICON.trash}<span>${t("imp.discard")}</span></button></details>` : ""}
    ${depot.items.length || sending() ? "" : `<div class="banner imp-known">${ICON.info}<p><b>${t("imp.reader")}</b> ${t("imp.readerHint")}</p><a class="btn btn-small btn-secondary" href="#/series">${t("imp.readerLink")}</a></div>`}`;
  if (kept.kind !== undefined) {
    document.getElementById("imp-kind").value = kept.kind;
    document.getElementById("imp-lang").value = kept.lang;
    box.querySelector(".imp-options").open = kept.open;
  }
  wireFiles(box, owned, groups);
  drawProgress();
}

function drawProgress() {
  const box = here() && document.getElementById("imp-progress");
  if (!box) return;
  const live = sending();
  if (!live && !up.failed.length && !up.ignored) { box.innerHTML = ""; return; }
  const sent = Math.min(up.bytes, up.sent + [...up.active.values()].reduce((a, b) => a + b, 0));
  const share = up.bytes ? sent / up.bytes : 1;
  const failed = up.failed.length ? `<div class="banner banner-warn" role="status">${ICON.alert}<div><p><b>${esc(h.tn(up.failed.length, "imp.failed"))}</b></p>
    <ul class="imp-names">${up.failed.slice(0, 20).map((f) => `<li>${esc(f.path)}<br><span class="hint">${esc(f.why)}</span></li>`).join("")}</ul></div></div>` : "";
  const ignored = !live && up.ignored ? `<p class="hint">${esc(h.tn(up.ignored, "imp.ignored"))}</p>` : "";
  if (live && box.querySelector("[data-stop]")) {
    box.querySelector("[data-count]").textContent = h.t("imp.sending", { done: up.done, total: up.total });
    box.querySelector("[data-size]").textContent = h.t("imp.of", { a: h.fmtSize(sent), b: h.fmtSize(up.bytes) });
  } else {
    box.innerHTML = live ? `<div class="live-progress imp-live"><div class="row-meta">${h.spinner}<b data-count>${esc(h.t("imp.sending", { done: up.done, total: up.total }))}</b>
      <span class="tnum" data-size>${esc(h.t("imp.of", { a: h.fmtSize(sent), b: h.fmtSize(up.bytes) }))}</span>
      <button class="btn btn-small btn-quiet" type="button" data-stop>${ICON.x}<span>${t("imp.stop")}</span></button></div>
      <div class="bar" role="progressbar" aria-label="${t("imp.tab.files")}" aria-valuemin="0" aria-valuemax="100"><span></span></div>
      <p class="hint">${t("imp.keepOpen")}</p></div>` : failed + ignored;
    box.querySelector("[data-stop]")?.addEventListener("click", () => { up.stopped = true; up.waiting = []; });
  }
  const bar = box.querySelector(".bar");
  if (bar) {
    bar.setAttribute("aria-valuenow", String(Math.round(share * 100)));
    bar.firstElementChild.style.setProperty("--p", String(share));
  }
}

const choice = (it) => ({ root: it.root, path: it.path, target: it.guess.target, volume: it.guess.volume || null, special: it.guess.special });

function wireFiles(box, owned, groups) {
  const zone = box.querySelector("#imp-drop");
  let depth = 0;
  const over = (on) => zone.toggleAttribute("data-over", on);
  zone.addEventListener("dragenter", (e) => { e.preventDefault(); depth += 1; over(true); });
  zone.addEventListener("dragover", (e) => e.preventDefault());
  zone.addEventListener("dragleave", () => { depth -= 1; if (depth <= 0) over(false); });
  zone.addEventListener("drop", async (e) => {
    e.preventDefault();
    depth = 0;
    over(false);
    addFiles(await droppedFiles(e.dataTransfer));
  });
  for (const input of box.querySelectorAll("[data-files]")) {
    input.addEventListener("change", () => {
      const files = [...input.files].map((file) => ({ file, path: file.webkitRelativePath || file.name }));
      if (files.length) addFiles(files);
    });
  }
  box.querySelector("[data-discard]")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    if (!await h.confirmDialog({ title: h.t("imp.discardTitle"), body: h.t("imp.discardBody"), confirm: h.t("imp.discard"), danger: true })) return;
    if (await busy(btn, () => h.api("/api/admin/upload/discard", { method: "POST", body: { items: owned.map(choice) } }))) await loadDepot();
  });
  box.querySelector("[data-file-all]")?.addEventListener("click", async (e) => {
    if (filing) return;
    filing = true;
    const items = groups.flatMap((g) => g.items);
    const res = await busy(e.currentTarget, async () => {
      const sum = { moved: 0, skipped: 0 };
      for (let i = 0; i < items.length; i += 100) { // the server files two hundred at most in one go
        const r = await h.api("/api/admin/manual-import", { method: "POST", body: { items: items.slice(i, i + 100).map(choice), remember: false } });
        sum.moved += r.moved;
        sum.skipped += r.skipped.length;
      }
      return sum;
    });
    filing = false;
    if (res) h.toast(res.skipped ? h.t("mi.done", { moved: res.moved, skipped: res.skipped }) : h.t("imp.filed", { what: h.tn(res.moved, "n.file") }), res.skipped > 0 && !res.moved);
    Object.assign(up, { failed: [], ignored: 0 });
    await loadDepot();
  });
}

/* ---------- List ---------- */

let list = null; // the last answer, its items merged by id
const picks = new Map(); // id -> { on, upto }: what the reader changed
let shownRows = "";

const isDone = (i) => ["followed", "requested"].includes(i.done);
const whole = (i) => i.kind === "manga" && i.total && i.upto >= i.total;

/** Where a line goes: to follow, already owned, known by Lire, to check, or unknown. */
function bucket(i) {
  if (!i.found) return "wait";
  if (i.found === "none" || i.found === "down") return "none";
  if (isDone(i) || (i.state && i.state !== "missing")) return "known";
  if (i.status === "have" && (i.kind === "book" || whole(i))) return "have";
  return i.found === "maybe" ? "maybe" : "todo";
}

function pickOf(i) {
  if (!picks.has(i.id)) {
    const on = bucket(i) === "todo" && i.status !== "dropped" && (i.status === "wish" || i.upto > 0);
    picks.set(i.id, { on, upto: i.upto });
  }
  return picks.get(i.id);
}

async function renderList() {
  const data = await h.api("/api/list-import");
  if (!here()) return;
  if (!data.list) { list = null; drawListForm(); return; }
  if (list?.id !== data.id) { picks.clear(); }
  list = { ...data, items: new Map(data.items.map((i) => [i.id, i])) };
  drawList();
  follow();
}

function follow() {
  if (!list?.running) return;
  h.poll(token, 1500, async () => {
    const data = await h.api(`/api/list-import?since=${list.rev}`);
    if (!here() || !data.list || data.id !== list.id) return null;
    for (const i of data.items) list.items.set(i.id, i);
    list = { ...data, items: list.items };
    drawList();
    return data.running ? 1500 : null;
  });
}

function drawListForm() {
  const box = here();
  const radio = (value, key, on) => `<label class="ops-check"><input type="radio" name="imp-means" value="${value}"${on ? " checked" : ""}><span><b>${t(`imp.means.${key}`)}</b><small>${t(`imp.means.${key}Hint`)}</small></span></label>`;
  box.innerHTML = `<form class="imp-form" id="imp-form" novalidate>
    <div class="imp-drop imp-drop-list" id="imp-drop-list"><h2>${t("imp.listDrop")}</h2><p class="hint">${t("imp.listHint")}</p>
      <div class="imp-pick"><label class="btn btn-secondary"><input class="visually-hidden" type="file" accept=".csv,.tsv,.txt,.xml,.gz,.json,text/csv,text/plain,application/json,text/xml" data-list-file><span data-file-name>${t("imp.pickList")}</span></label></div></div>
    <div class="field"><label for="imp-text">${t("imp.paste")}</label><textarea class="input imp-text" id="imp-text" rows="5" spellcheck="false" placeholder="${t("imp.pastePlaceholder")}"></textarea></div>
    <fieldset class="imp-means"><legend>${t("imp.means")}</legend>${radio("have", "have", true)}${radio("wish", "wish", false)}</fieldset>
    <details class="more imp-options"><summary>${t("imp.options")} ${chevron}</summary><div class="imp-fields">
      <div class="field"><label for="imp-kind">${t("imp.kind")}</label><select class="input" id="imp-kind"><option value="">${t("imp.kind.auto")}</option>${["manga", "comics", "book"].map((k) => `<option value="${k}">${t(`mi.kind.${k}`)}</option>`).join("")}</select></div>
      <div class="field"><label for="imp-lang">${t("imp.lang")}</label><select class="input" id="imp-lang">${["", "fr", "en", "ja", "es", "it", "de"].map((l) => `<option value="${l}">${l ? t(`lang.${l}`) : t("imp.lang.default")}</option>`).join("")}</select></div></div></details>
    <details class="more"><summary>${t("imp.where")} ${chevron}</summary><ul class="note imp-where">${["Goodreads", "MyAnimeList", "Babelio", "Calibre"].map((n) => `<li><b>${n}</b> : ${t(`imp.where.${n.toLowerCase()}`)}</li>`).join("")}<li><b>${t("imp.where.sheetName")}</b> : ${t("imp.where.sheet")}</li><li><b>AniList</b> : <a href="#/anilist">${t("imp.where.anilist")}</a></li></ul></details>
    <div><button class="btn btn-primary" type="submit">${t("imp.read")}</button></div></form>`;
  const form = box.querySelector("#imp-form");
  let file = null;
  const take = (f) => {
    file = f || null;
    box.querySelector("[data-file-name]").textContent = file ? file.name : h.t("imp.pickList");
  };
  box.querySelector("[data-list-file]").addEventListener("change", (e) => take(e.target.files[0]));
  const zone = box.querySelector("#imp-drop-list");
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.toggleAttribute("data-over", true); });
  zone.addEventListener("dragleave", () => zone.toggleAttribute("data-over", false));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.toggleAttribute("data-over", false); take(e.dataTransfer.files[0]); });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = box.querySelector("#imp-text").value;
    if (!file && !text.trim()) { box.querySelector("#imp-text").focus(); h.toast(h.t("imp.nothingGiven"), true); return; }
    const qs = new URLSearchParams({ name: file?.name || "", kind: form.querySelector("#imp-kind").value, lang: form.querySelector("#imp-lang").value,
      wish: form.elements["imp-means"].value === "wish" ? "true" : "false" });
    await busy(form.querySelector("[type=submit]"), async () => {
      const r = await sendRaw(`/api/list-import?${qs}`, "POST", file || new Blob([text]));
      if (r.status !== 200) throw new Error(typeof r.data?.detail === "string" ? r.data.detail : h.t(r.status === 413 ? "imp.proxyLimit" : "err.status", { status: r.status }));
      await renderList();
    });
  });
}

function itemRow(i, tick) {
  const p = pickOf(i);
  const link = i.ref ? kinds.seriesHref(i.kind, i.ref, { q: i.kind === "comics" ? i.title : "" }, i.title) : null;
  const cover = i.cover ? `<img class="imp-cover" src="${esc(i.cover)}" alt="" loading="lazy" width="44" height="64">` : '<span class="imp-cover" aria-hidden="true"></span>';
  const state = i.done === "followed" ? badge(ICON.check, h.t(i.kind === "book" ? "imp.st.wanted" : "imp.st.followed"), "done")
    : i.done === "requested" ? badge(ICON.check, h.t("imp.st.requested"), "done")
      : i.done ? badge(ICON.alert, h.t(`imp.st.${i.done}`), "bad")
        : i.todo ? badge(h.spinner, h.t("imp.st.todo"), "live")
          : i.found === "down" ? badge(ICON.alert, h.t("imp.st.down"), "bad")
            : i.state && i.state !== "missing" ? badge(ICON.check, h.t(`imp.st.${i.state === "followed" && i.kind === "book" ? "wanted" : i.state}`), "done") : "";
  const asked = i.found === "maybe" ? `<span class="hint">${t("imp.asked", { name: i.asked })}</span>` : "";
  const upto = tick && i.kind !== "book" ? `<label class="imp-upto">${t("imp.upto")}<input class="input tnum" type="number" inputmode="numeric" min="0" max="999" value="${p.upto || ""}" placeholder="0" data-upto="${i.id}"></label>` : "";
  return `<div class="row imp-item" data-id="${i.id}">
    ${tick ? `<label class="mi-pick"><input type="checkbox" data-tick="${i.id}"${p.on ? " checked" : ""} aria-label="${esc(i.title)}"></label>` : ""}
    ${i.ref ? cover : ""}<div class="row-main"><div class="row-title">${link ? `<a href="${esc(link)}">${esc(i.title)}</a>` : esc(i.title)}</div>
    <div class="row-meta">${i.kind ? `<span class="tag">${t(`mi.kind.${i.kind}`)}</span>` : ""}${i.author ? `<span>${esc(i.author)}</span>` : ""}${i.total && i.kind === "manga" ? `<span>${esc(h.tn(i.total, "n.volume"))}</span>` : ""}${state}${asked}</div></div>
    ${upto}</div>`;
}

const fold = (key, items, tick) => (items.length ? `<details class="more" data-fold="${key}"><summary>${esc(h.tn(items.length, `imp.b.${key}`))} ${chevron}</summary>
  <p class="note">${t(`imp.b.${key}Hint`)}</p><div class="list">${items.map((i) => itemRow(i, tick)).join("")}</div></details>` : "");

function drawList() {
  const box = here();
  if (!box) return;
  const b = { wait: [], todo: [], maybe: [], have: [], known: [], none: [] };
  for (const i of list.items.values()) b[bucket(i)].push(i);
  const rows = JSON.stringify([...list.items.values()].map((i) => [i.id, bucket(i), i.done, i.todo, i.state]));
  if (rows !== shownRows || !box.querySelector("#imp-list")) { // the rows are left alone while nothing in them changes: a number being typed stays
    shownRows = rows;
    const typing = document.activeElement?.dataset?.upto;
    const open = [...box.querySelectorAll("details[open]")].map((d) => d.dataset.fold);
    box.innerHTML = `<div id="imp-state"></div><div id="imp-list">
      ${b.todo.length ? `<section class="section" aria-labelledby="imp-h-todo"><div class="section-head"><h2 id="imp-h-todo">${t("imp.todo")}</h2><span class="count">${esc(String(b.todo.length))}</span></div>
        <p class="hint">${t("imp.todoHint")}</p><div class="list">${b.todo.map((i) => itemRow(i, true)).join("")}</div></section>` : ""}
      ${fold("maybe", b.maybe, true)}${fold("have", b.have, true)}${fold("known", b.known, false)}${fold("none", b.none, false)}</div>
      <div class="imp-bar" id="imp-bar"></div>`;
    for (const d of box.querySelectorAll("details[data-fold]")) d.open = open.includes(d.dataset.fold);
    if (typing) box.querySelector(`[data-upto="${typing}"]`)?.focus();
    wireList(box);
  }
  drawState(b);
  drawBar();
}

function drawState(b) {
  const box = document.getElementById("imp-state");
  const share = list.total ? list.named / list.total : 1;
  const naming = list.named < list.total;
  const warn = !list.books_ready && b.todo.some((i) => i.kind === "book") ? `<div class="banner banner-warn">${ICON.alert}<p>${t("imp.noBooks")}</p></div>` : "";
  const left = list.left ? `<div class="banner banner-warn">${ICON.alert}<p>${esc(h.tn(list.left, "imp.n.left"))}</p></div>` : "";
  box.innerHTML = naming ? `<div class="live-progress imp-live"><div class="row-meta">${h.spinner}<b>${esc(h.t("imp.naming", { done: list.named, total: list.total }))}</b></div>
      <div class="bar" role="progressbar" aria-label="${t("imp.tab.list")}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(share * 100)}"><span></span></div><p class="hint">${t("imp.leave")}</p></div>${left}${warn}`
    : `<div class="imp-sum"><p>${list.name ? `<b>${esc(list.name)}</b> · ` : ""}${esc(h.tn(list.total, "imp.n.line"))}</p><button class="btn btn-small btn-quiet" type="button" data-again>${t("imp.again")}</button></div>${left}${warn}`;
  box.querySelector(".bar span")?.style.setProperty("--p", String(share));
  box.querySelector("[data-again]")?.addEventListener("click", async (e) => {
    if (!await h.confirmDialog({ title: h.t("imp.againTitle"), body: h.t("imp.againBody"), confirm: h.t("imp.again") })) return;
    if (await busy(e.target, () => h.api("/api/list-import", { method: "DELETE" }))) { list = null; picks.clear(); shownRows = ""; drawListForm(); }
  });
}

const chosen = () => [...list.items.values()].filter((i) => ["todo", "maybe", "have"].includes(bucket(i)) && !i.todo && pickOf(i).on);

function drawBar() {
  const bar = document.getElementById("imp-bar");
  const n = chosen().length;
  const over = list.approval && n > list.member_max;
  bar.hidden = !n;
  bar.innerHTML = `<span class="hint">${over ? t("imp.tooMany", { n: list.member_max }) : t(list.approval ? "imp.barAsk" : "imp.barFollow")}</span>
    <button class="btn btn-primary" type="button" data-apply${over ? " disabled" : ""}>${ICON.check}<span>${esc(h.tn(n, list.approval ? "imp.ask" : "imp.follow"))}</span></button>`;
}

function wireList(box) {
  const root = box.querySelector("#imp-list");
  root.addEventListener("change", (e) => {
    const id = Number(e.target.dataset.tick);
    if (id) { picks.get(id).on = e.target.checked; drawBar(); }
  });
  root.addEventListener("input", (e) => {
    const id = Number(e.target.dataset.upto);
    if (!id) return;
    const p = picks.get(id);
    p.upto = Math.max(0, Math.min(999, Math.trunc(Number(e.target.value)) || 0));
    if (p.upto && !p.on) { // giving the number is the answer Lire was waiting for
      p.on = true;
      root.querySelector(`[data-tick="${id}"]`).checked = true;
    }
    drawBar();
  });
  box.querySelector("#imp-bar").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-apply]");
    if (!btn) return;
    const items = chosen().map((i) => ({ id: i.id, upto: pickOf(i).upto }));
    if (!await busy(btn, () => h.api("/api/list-import/apply", { method: "POST", body: { list_id: list.id, items } }))) return;
    h.toast(h.tn(items.length, list.approval ? "imp.asking" : "imp.following"));
    await renderList();
  });
}
