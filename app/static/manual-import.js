// Manual import, Sonarr style (#/import-manuel, admins): the files Lire could not place, or every book of a folder
// the admin browses to, each with Lire's guess (series, volume or special, shelf). The admin corrects a file or
// a selection, sees the name it will get and what is in the way, then imports. The server plans again on apply.
// Strings live in manual-import-i18n.js.
import { h, ICON, badge, busy, page, params } from "./ops-core.js?v=27";
import { activityTabs, activityTitle } from "./activity-tabs.js?v=27";
import * as kinds from "./kinds.js?v=27";

const SRC = { unmapped: ICON.alert, download: ICON.get, loose: ICON.books, browse: ICON.books, upload: ICON.arrowUp };
let state = null; // { data, items, mode, root, path }

const esc = (v) => h.esc(v);
const langLabel = (l) => (l === "ja" ? "JP" : String(l || "").toUpperCase());
const shelfName = (id) => {
  const [kind, lang] = String(id || "").split(":");
  return h.t("mi.shelfOf", { kind: h.t(`mi.kind.${kinds.kindOf(kind)}`), lang: langLabel(lang) });
};
/** A file sent from the browser waits in a hidden folder under a neutral suffix: people see the name they sent. */
const shownPath = (it) => (it.source === "upload" ? it.path.replace(/^\.lire-depot\//, "").replace(/\.depot$/, "") : it.path);
const keyOf = (it) => `${it.root}|${it.path}`;
const choiceBody = (it) => ({ root: it.root, path: it.path, target: it.choice.target, volume: it.choice.volume || null,
  special: Boolean(it.choice.special), replace: Boolean(it.choice.replace) });
const hrefFor = (root, path) => `#/import-manuel?${new URLSearchParams({ racine: root, chemin: path || "" })}`;

/** Route #/import-manuel: pending files, or ?racine=<kind:lang>&chemin=<folder> to browse one folder. */
export async function render(token) {
  const p = params();
  const root = p.get("racine") || "";
  const path = p.get("chemin") || "";
  const box = page({ title: activityTitle(), sub: esc(h.t("mi.hint")), tabsHtml: activityTabs("manual"), nav: "activity", cls: "mi" });
  const query = root ? `?${new URLSearchParams({ root, path })}` : "";
  const data = await h.api(`/api/admin/manual-import${query}`);
  if (token !== h.token()) return;
  state = { data, mode: root ? "browse" : "pending", root, path: data.path,
    items: data.items.map((it) => ({ ...it, choice: { ...it.guess }, label: it.guess.title, selected: false })) };
  draw(box);
}

function modeBar() {
  const shelves = state.data.shelves.filter((s) => s.exists);
  const root = state.root || shelves[0]?.id || "manga:fr";
  return `<div class="ops-bar mi-bar">
    <div class="seg" role="group" aria-label="${esc(h.t("mi.mode"))}">
      <a href="#/import-manuel"${state.mode === "pending" ? ' aria-current="page"' : ""}>${esc(h.t("mi.mode.pending"))}</a>
      <a href="${esc(hrefFor(root, ""))}"${state.mode === "browse" ? ' aria-current="page"' : ""}>${esc(h.t("mi.mode.browse"))}</a>
    </div>
    ${state.mode === "browse" ? `<label class="mi-shelf"><span>${esc(h.t("mi.shelf"))}</span>
      <select class="input" data-shelf>${shelves.map((s) => `<option value="${esc(s.id)}"${s.id === state.root ? " selected" : ""}>${esc(shelfName(s.id))} · ${esc(s.library)}</option>`).join("")}</select></label>` : ""}
  </div>`;
}

function browseNav() {
  if (state.mode !== "browse") return "";
  const parts = state.path ? state.path.split("/") : [];
  const crumbs = [`<a href="${esc(hrefFor(state.root, ""))}">${esc(h.t("mi.root"))}</a>`,
    ...parts.map((part, i) => `<a href="${esc(hrefFor(state.root, parts.slice(0, i + 1).join("/")))}"${i === parts.length - 1 ? ' aria-current="page"' : ""}>${esc(part)}</a>`)];
  const up = parts.length ? `<a class="btn btn-quiet btn-small" href="${esc(hrefFor(state.root, parts.slice(0, -1).join("/")))}">${ICON.prev}<span>${esc(h.t("mi.up"))}</span></a>` : "";
  const dirs = state.data.dirs.map((d) => `<a class="chip" href="${esc(hrefFor(state.root, [...parts, d].join("/")))}">${esc(d)}</a>`).join("");
  return `<nav class="mi-crumbs" aria-label="${esc(h.t("mi.crumbs"))}"><ol>${crumbs.map((c) => `<li>${c}</li>`).join("")}</ol>${up}</nav>
    ${dirs ? `<section class="mi-dirs" aria-label="${esc(h.t("mi.folders"))}"><h2 class="block-title">${esc(h.t("mi.folders"))}</h2><div class="chips">${dirs}</div></section>` : ""}`;
}

function warningsHtml(p) {
  const out = [];
  if (p.blocked) {
    out.push(badge(ICON.alert, h.t(`mi.block.${p.blocked}`), "bad"));
    if (p.blocked === "torrent_elsewhere") out.push(`<span class="hint">${esc(h.t("mi.block.torrent_elsewhereHint"))}</span>`);
    return out.join("");
  }
  if (p.clean) return badge(ICON.check, h.t("mi.clean"), "done");
  if (p.replace) for (const name of p.owned) out.push(badge(ICON.swap, h.t("mi.warn.replace", { name }), "live"));
  if (p.warnings.includes("owned")) out.push(badge(ICON.info, p.owned.length ? h.t("mi.warn.ownedFile", { name: p.owned.join(", ") }) : h.t("mi.warn.owned"), "idle"));
  if (p.warnings.includes("duplicate")) out.push(badge(ICON.copy, h.t("mi.warn.duplicate"), "idle"));
  if (p.warnings.includes("other_shelf")) out.push(badge(ICON.next, h.t("mi.warn.other_shelf"), "idle"));
  return out.join("");
}

function guessHtml(it) {
  const p = it.plan;
  const bits = [];
  if (it.choice.target) bits.push(`<span class="mi-series">${esc(p.title || it.label || h.t("mi.noSeries"))}</span>`);
  else if (it.guess.title) bits.push(`<span class="hint">${esc(it.guess.title)} ?</span>`); // only a search hint
  const single = kinds.isSingle((p.target_root || "").split(":")[0]); // a book is one file: no "Volume 1"
  if (p.volume && !single) bits.push(`<span class="tag">${esc(p.label || h.t("mi.volume", { n: p.volume }))}</span>`); // a magazine: "#130"
  if (p.special) bits.push(`<span class="tag">${esc(h.t("mi.special"))}</span>`);
  if (p.target_root) bits.push(`<span class="tag">${esc(shelfName(p.target_root))}</span>`);
  if (it.guess.variant && it.guess.variant !== "Standard") bits.push(`<span class="tag">${esc(h.t("mi.edition", { name: it.guess.variant }))}</span>`);
  if (it.guess.why && JSON.stringify(it.choice.target) === JSON.stringify(it.guess.target)) bits.push(`<span class="hint">${esc(h.t(`mi.why.${it.guess.why}`))}</span>`);
  return bits.join("");
}

function rowHtml(it, i) {
  const p = it.plan;
  const dest = p.to && !p.clean ? `<div class="mi-to"><span aria-hidden="true">→ </span><span class="visually-hidden">${esc(h.t("mi.becomes"))} </span><b>${esc(p.to)}</b></div>` : "";
  return `<div class="row mi-row" data-i="${i}">
    <label class="mi-pick"><input type="checkbox" data-pick="${i}"${it.selected ? " checked" : ""} aria-label="${esc(h.t("mi.select", { name: it.name }))}"></label>
    <div class="row-main">
      <div class="mi-name" title="${esc(shownPath(it))}">${esc(shownPath(it))}</div>
      <div class="row-meta">${badge(SRC[it.source] || ICON.books, h.t(`mi.source.${it.source}`), it.source === "unmapped" ? "bad" : "idle")}${it.torrent ? `<span class="tag">${esc(h.t("mi.torrent"))}</span>` : ""}<span class="tnum">${esc(h.fmtSize(it.size))}</span></div>
      <div class="mi-guess">${guessHtml(it)}</div>
      ${dest}
      <div class="mi-warn">${warningsHtml(p)}</div>
    </div>
    <div class="row-actions"><button class="btn btn-secondary btn-small" type="button" data-edit="${i}" aria-label="${esc(h.t("mi.editFor", { name: it.name }))}">${ICON.edit}<span>${esc(h.t("mi.edit"))}</span></button></div>
  </div>`;
}

function bulkBar() {
  const picked = state.items.filter((it) => it.selected);
  const ready = picked.filter((it) => !it.plan.blocked && !it.plan.clean);
  const blocked = !state.data.qbit || state.data.running;
  return `<div class="mi-bulk" id="mi-bulk"${picked.length ? "" : " hidden"}>
    <span class="tnum" aria-live="polite">${esc(h.t("mi.selected", { n: picked.length }))}</span>
    <button class="btn btn-secondary btn-small" type="button" data-bulk="series">${ICON.edit}<span>${esc(h.t("mi.bulkSeries"))}</span></button>
    <button class="btn btn-primary btn-small" type="button" data-bulk="import"${ready.length && !blocked ? "" : " disabled"}>${ICON.get}<span>${esc(h.t("mi.import"))} (${ready.length})</span></button>
  </div>`;
}

function draw(box) {
  const d = state.data;
  const banners = [
    !d.qbit ? `<div class="banner banner-warn" role="status">${ICON.alert}<p>${esc(h.t("mi.qbitDown"))}</p></div>` : "",
    d.running ? `<div class="banner" role="status">${h.spinner}<p>${esc(h.t("mi.running"))}</p></div>` : "",
    d.truncated ? `<div class="banner">${ICON.info}<p>${esc(h.t("mi.truncated"))}</p></div>` : "",
  ].join("");
  const empty = state.mode === "browse"
    ? h.stateHtml({ icon: ICON.books, title: h.t("mi.emptyBrowse"), body: h.t("mi.emptyBrowseHint"), compact: true })
    : h.stateHtml({ icon: ICON.check, title: h.t("mi.empty"), body: h.t("mi.emptyHint") });
  const all = state.items.length && state.items.every((it) => it.selected);
  box.innerHTML = `${modeBar()}${banners}${browseNav()}
    ${state.items.length ? `<div class="mi-head"><label class="ops-check mi-all"><input type="checkbox" data-all${all ? " checked" : ""}><span><b>${esc(h.t("mi.selectAll"))}</b><small class="tnum">${esc(String(state.items.length))}</small></span></label></div>
      <div class="list mi-list">${state.items.map(rowHtml).join("")}</div>` : empty}
    ${bulkBar()}`;
  wire(box);
}

function redrawRows(box) {
  const list = box.querySelector(".mi-list");
  if (list) list.innerHTML = state.items.map(rowHtml).join("");
  box.querySelector("#mi-bulk").outerHTML = bulkBar();
  const all = box.querySelector("[data-all]");
  if (all) all.checked = state.items.every((it) => it.selected);
}

async function replan(items) {
  const res = await h.api("/api/admin/manual-import/plan", { method: "POST", body: { items: items.map(choiceBody) } });
  res.items.forEach((p, i) => { items[i].plan = p; });
}

function wire(box) {
  box.querySelector("[data-shelf]")?.addEventListener("change", (e) => { location.hash = hrefFor(e.target.value, ""); });
  box.addEventListener("change", (e) => {
    const pick = e.target.closest("[data-pick]");
    if (pick) {
      state.items[Number(pick.dataset.pick)].selected = pick.checked;
      box.querySelector("#mi-bulk").outerHTML = bulkBar();
      const all = box.querySelector("[data-all]");
      if (all) all.checked = state.items.every((it) => it.selected);
    }
    if (e.target.matches("[data-all]")) {
      for (const it of state.items) it.selected = e.target.checked;
      redrawRows(box);
    }
  });
  box.addEventListener("click", async (e) => {
    const edit = e.target.closest("[data-edit]");
    const bulk = e.target.closest("[data-bulk]");
    if (edit) {
      const it = state.items[Number(edit.dataset.edit)];
      if (await editDialog([it], false)) redrawRows(box);
      box.querySelector(`[data-edit="${edit.dataset.edit}"]`)?.focus();
    }
    if (bulk?.dataset.bulk === "series") {
      const picked = state.items.filter((it) => it.selected);
      if (picked.length && await editDialog(picked, true)) redrawRows(box);
    }
    if (bulk?.dataset.bulk === "import") await importSelected(box, bulk);
  });
}

async function importSelected(box, btn) {
  const ready = state.items.filter((it) => it.selected && !it.plan.blocked && !it.plan.clean);
  if (!ready.length) return h.toast(h.t("mi.nothing"));
  if (!await h.confirmDialog({ title: h.t("mi.confirmTitle", { n: ready.length }), body: h.t("mi.confirmBody"), confirm: h.t("mi.import") })) return;
  const report = await busy(btn, () => h.api("/api/admin/manual-import", { method: "POST", body: { items: ready.map(choiceBody), remember: true } }));
  if (!report) return;
  const left = report.skipped.length;
  h.toast([h.t("mi.done", { moved: report.moved, skipped: left }), report.replaced ? h.t("mi.doneReplaced", { n: report.replaced }) : ""].filter(Boolean).join(" "), left > 0 && !report.moved);
  const keep = new Map(report.skipped.map((s) => [s.path, s.reason]));
  await render(h.token());
  if (keep.size) {
    const main = document.getElementById("ops-body");
    main?.insertAdjacentHTML("afterbegin", `<section class="banner banner-warn mi-report" role="status">${ICON.alert}<div><p><b>${esc(h.t("mi.report"))}</b></p><ul>${[...keep].map(([path, reason]) => `<li><span class="mi-name">${esc(path)}</span> : ${esc(h.has(`mi.reason.${reason}`) ? h.t(`mi.reason.${reason}`) : h.has(`mi.block.${reason}`) ? h.t(`mi.block.${reason}`) : reason)}</li>`).join("")}</ul></div></section>`);
  }
}

/* ---------- Edit dialog: one file, or the series of a selection ---------- */

function shelfOptions(current) {
  return state.data.shelves.filter((s) => s.exists).map((s) => `<option value="${esc(s.id)}"${s.id === current ? " selected" : ""}>${esc(shelfName(s.id))} · ${esc(s.library)}</option>`).join("");
}

function editDialog(items, bulk) {
  const it = items[0];
  const draft = { target: it.choice.target, label: it.plan.title || it.label, volume: bulk ? null : it.plan.volume,
    special: bulk ? false : it.plan.special, replace: bulk ? false : it.plan.replace,
    shelf: it.plan.target_root || it.root, locked: Boolean(it.choice.target?.series_id) };
  return new Promise((resolve) => {
    const dialog = document.createElement("dialog");
    dialog.className = "sheet sheet-detail mi-dialog";
    dialog.setAttribute("aria-labelledby", "mi-dlg-title");
    dialog.innerHTML = `<form method="dialog" class="sheet-body">
      <h2 id="mi-dlg-title">${esc(bulk ? h.t("mi.dlg.bulkTitle", { n: items.length }) : h.t("mi.dlg.title", { name: it.name }))}</h2>
      ${bulk ? `<p>${esc(h.t("mi.dlg.bulkHint"))}</p>` : `<p class="mi-name">${esc(shownPath(it))}</p>`}
      <div class="field"><span class="mi-label">${esc(h.t("mi.dlg.current"))}</span><p class="mi-current" id="mi-current"></p></div>
      <div class="field"><label for="mi-find">${esc(h.t("mi.dlg.find"))}</label>
        <input class="input" id="mi-find" type="search" autocomplete="off" spellcheck="false" placeholder="${esc(h.t("mi.dlg.findPlaceholder"))}" value="${esc(it.guess.title || "")}">
        <div class="mi-results" id="mi-results" role="group" aria-label="${esc(h.t("mi.dlg.find"))}"></div></div>
      <div class="field"><label for="mi-shelf">${esc(h.t("mi.shelf"))}</label><select class="input" id="mi-shelf">${shelfOptions(draft.shelf)}</select>
        <p class="hint" id="mi-shelf-hint" hidden>${esc(h.t("mi.dlg.shelfLocked"))}</p></div>
      ${bulk ? "" : `<div class="mi-vol">
        <div class="field"><label for="mi-volume">${esc(h.t("mi.dlg.volume"))}</label><input class="input tnum" id="mi-volume" type="number" inputmode="numeric" min="1" max="999999" value="${draft.volume || ""}" aria-describedby="mi-volume-hint"><p class="hint" id="mi-volume-hint">${esc(h.t("mi.dlg.volumeHint"))}</p></div>
        <label class="ops-check"><input type="checkbox" id="mi-special"${draft.special ? " checked" : ""}><span><b>${esc(h.t("mi.dlg.special"))}</b><small>${esc(h.t("mi.dlg.specialHint"))}</small></span></label>
        <label class="ops-check" id="mi-replace-box" hidden><input type="checkbox" id="mi-replace"${draft.replace ? " checked" : ""}><span><b>${esc(h.t("mi.dlg.replace"))}</b><small>${esc(h.t("mi.dlg.replaceHint"))}</small></span></label>
      </div>
      <section class="mi-preview" aria-labelledby="mi-prev-h"><h3 id="mi-prev-h">${esc(h.t("mi.dlg.preview"))}</h3><div id="mi-preview" role="status"></div></section>`}
      <div class="sheet-actions">
        <button class="btn btn-secondary" value="cancel" type="submit">${esc(h.t("common.cancel"))}</button>
        <button class="btn btn-primary" value="ok" type="submit">${ICON.check}<span>${esc(h.t("mi.dlg.save"))}</span></button>
      </div></form>`;
    document.body.append(dialog);
    const $ = (sel) => dialog.querySelector(sel);
    let seq = 0;
    let preview = null;

    // The number field speaks the shelf's kind: "Volume number" for manga and comics, "Issue number" for a
    // magazine (no special box: a hors-série is its own track), nothing for a book (one file per work).
    const volumeUi = () => {
      if (bulk) return;
      const kind = draft.shelf.split(":")[0];
      const single = kinds.isSingle(kind);
      const issue = Boolean(kinds.LABELERS[kind]);
      $("#mi-volume").closest(".field").hidden = single;
      $("#mi-special").closest("label").hidden = single || issue;
      $("label[for='mi-volume']").textContent = h.t(issue ? "mi.dlg.issue" : "mi.dlg.volume");
      $("#mi-volume-hint").textContent = h.t(issue ? "mi.dlg.issueHint" : "mi.dlg.volumeHint");
      if (single || issue) {
        draft.special = false;
        $("#mi-special").checked = false;
      }
    };
    const showCurrent = () => {
      $("#mi-current").innerHTML = draft.target ? `${badge(ICON.check, draft.label || "?", "done")}` : badge(ICON.alert, h.t("mi.noSeries"), "bad");
      $("#mi-shelf").disabled = draft.locked;
      $("#mi-shelf-hint").hidden = !draft.locked;
      volumeUi();
    };
    const choice = () => {
      const target = draft.target && !draft.target.series_id ? { ...draft.target, kind: draft.shelf.split(":")[0], lang: draft.shelf.split(":")[1] } : draft.target;
      return { ...it.choice, target, volume: draft.volume || null, special: draft.special, replace: draft.replace };
    };
    const refreshPreview = async () => {
      if (bulk) return;
      const mine = ++seq;
      try {
        const res = await h.api("/api/admin/manual-import/plan", { method: "POST", body: { items: [choiceBody({ ...it, choice: choice() })] } });
        if (mine !== seq || !dialog.open) return;
        preview = res.items[0];
        $("#mi-replace-box").hidden = !preview.owned.length;
        $("#mi-preview").innerHTML = `${preview.to && !preview.clean ? `<p class="mi-to"><span aria-hidden="true">→ </span><span class="visually-hidden">${esc(h.t("mi.becomes"))} </span><b>${esc(preview.to)}</b></p>` : ""}<div class="mi-warn">${warningsHtml(preview)}</div>`;
      } catch (err) {
        if (!(err instanceof h.AuthError)) $("#mi-preview").textContent = h.errText(err);
      }
    };
    const pickTarget = (target, label, locked, shelf) => {
      draft.target = target;
      draft.label = label;
      draft.locked = locked;
      if (shelf) {
        draft.shelf = shelf;
        $("#mi-shelf").value = shelf;
      }
      showCurrent();
      refreshPreview();
    };

    let findSeq = 0;
    const find = async () => {
      const q = $("#mi-find").value.trim();
      const mine = ++findSeq;
      const box = $("#mi-results");
      if (q.length < 2) { box.innerHTML = ""; return; }
      box.innerHTML = `<p class="hint">${esc(h.t("mi.dlg.searching"))}</p>`;
      const kind = draft.shelf.split(":")[0];
      const [known, ani] = await Promise.all([
        h.api(`/api/admin/manual-import/series?${new URLSearchParams({ q })}`).catch(() => ({ series: [] })),
        kinds.isAniList(kind) ? h.api(`/api/search?${new URLSearchParams({ q })}`).catch(() => ({ results: [] })) : { results: [] },
      ]);
      if (mine !== findSeq || !dialog.open) return;
      const knownIds = new Set(known.series.filter((s) => kinds.isAniList(s.kind)).map((s) => s.ref));
      const opt = (attrs, title, sub) => `<button type="button" class="mi-opt" ${attrs}><b>${esc(title)}</b>${sub ? `<small>${esc(sub)}</small>` : ""}</button>`;
      const rows = [];
      if (known.series.length) rows.push(`<p class="mi-group">${esc(h.t("mi.dlg.known"))}</p>`, ...known.series.slice(0, 8).map((s) =>
        opt(`data-sid="${s.id}" data-label="${esc(s.title)}" data-shelf="${esc(`${s.kind}:${s.lang}`)}"`, s.title, `${shelfName(`${s.kind}:${s.lang}`)}${s.folder ? ` · ${s.folder}` : ""}`)));
      const fresh = (ani.results || []).filter((c) => !knownIds.has(String(c.id))).slice(0, 6);
      if (fresh.length) rows.push(`<p class="mi-group">${esc(h.t("mi.dlg.anilist"))}</p>`, ...fresh.map((c) =>
        opt(`data-aid="${c.id}" data-label="${esc(c.title)}"`, c.title, [c.year, c.authors?.[0]].filter(Boolean).join(" · "))));
      rows.push(opt(`data-folder="${esc(q)}"`, h.t("mi.dlg.newFolder", { name: q }), h.t("mi.dlg.newFolderHint")));
      box.innerHTML = rows.join("");
      const t = draft.target || {};
      const mine2 = t.series_id ? `[data-sid="${t.series_id}"]` : t.anilist_id ? `[data-aid="${t.anilist_id}"]` : null;
      if (mine2) box.querySelector(mine2)?.setAttribute("aria-pressed", "true");
    };
    let timer = 0;
    $("#mi-find").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(find, 300); });
    $("#mi-find").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(timer); find(); } });
    $("#mi-results").addEventListener("click", (e) => {
      const o = e.target.closest(".mi-opt");
      if (!o) return;
      for (const b of $("#mi-results").querySelectorAll(".mi-opt")) b.removeAttribute("aria-pressed");
      o.setAttribute("aria-pressed", "true");
      if (o.dataset.sid) pickTarget({ series_id: Number(o.dataset.sid) }, o.dataset.label, true, o.dataset.shelf);
      else if (o.dataset.aid) pickTarget({ anilist_id: Number(o.dataset.aid), title: o.dataset.label }, o.dataset.label, false);
      else pickTarget({ folder: o.dataset.folder }, o.dataset.folder, false);
    });
    $("#mi-shelf").addEventListener("change", (e) => { draft.shelf = e.target.value; volumeUi(); refreshPreview(); });
    if (!bulk) {
      $("#mi-volume").addEventListener("input", (e) => { draft.volume = Number(e.target.value) || null; clearTimeout(timer); timer = setTimeout(refreshPreview, 250); });
      $("#mi-special").addEventListener("change", (e) => { draft.special = e.target.checked; refreshPreview(); });
      $("#mi-replace").addEventListener("change", (e) => { draft.replace = e.target.checked; refreshPreview(); });
    }
    dialog.addEventListener("close", async () => {
      const ok = dialog.returnValue === "ok";
      dialog.remove();
      if (!ok) return resolve(false);
      for (const x of items) {
        x.choice = bulk ? { ...x.choice, target: choice().target, volume: null, special: false, replace: false } : choice();
        x.label = draft.label;
      }
      try {
        await replan(items);
      } catch (err) {
        if (!(err instanceof h.AuthError)) h.toast(h.errText(err), true);
      }
      resolve(true);
    }, { once: true });
    showCurrent();
    dialog.showModal();
    refreshPreview();
    if ($("#mi-find").value.trim().length >= 2) find();
    $("#mi-find").focus();
  });
}
