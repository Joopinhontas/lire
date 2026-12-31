// Interactive (manual) search: every release the indexers return for a series or one volume, the reasons a
// release would be skipped in plain words, and a grab per row (forcing a skipped one needs an explicit OK).
import { h, ICON, busy, fmtDate, fromNow, page, params, setParams } from "./ops-core.js?v=39";
import * as kinds from "./kinds.js?v=39";

const SORTS = { seeders: (r) => -r.seeders, size: (r) => -r.size, age: (r) => -(Date.parse(r.published || "") || 0), title: (r) => r.title.toLowerCase() };

const reasonText = (code) => (h.has(`reject.${code}`) ? h.t(`reject.${code}`) : h.t("ops.r.other", { code }));

function relRow(r, data) {
  const skipped = r.reasons.length > 0;
  const age = r.published ? Date.parse(r.published) / 1000 : 0;
  const tags = [r.format ? r.format.toUpperCase() : "", r.edition !== "Standard" ? r.edition : "", r.official ? h.t("ops.r.official") : "",
    r.unofficial ? h.t("ops.r.unofficial") : "", r.protocol === "usenet" ? h.t("ops.cl.proto.usenet") : "", ...r.langs.map((l) => (l === "ja" ? "JP" : l.toUpperCase()))].filter(Boolean);
  const action = skipped
    ? (data.can_override ? `<button class="btn btn-secondary btn-small" type="button" data-force="${h.esc(r.key)}">${ICON.alert}<span>${h.esc(h.t("ops.r.force"))}</span></button>` : "")
    : `<button class="btn ${data.approval ? "btn-secondary" : "btn-primary"} btn-small" type="button" data-grab="${h.esc(r.key)}">${ICON.get}<span>${h.esc(h.t(data.approval ? "ops.r.ask" : "ops.r.grab"))}</span></button>`;
  return `<tr data-key="${h.esc(r.key)}"${skipped ? ' class="ops-skipped"' : ""}>
    <th scope="row" data-label="${h.esc(h.t("ops.r.release"))}"><span class="ops-rel-title">${h.esc(r.title)}</span>
      <span class="ops-rel-tags">${tags.map((x) => `<span class="tag">${h.esc(x)}</span>`).join("")}${r.indexer ? `<span class="ops-rel-src">${h.esc(r.indexer)}</span>` : ""}</span>
      ${skipped ? `<span class="ops-reasons">${ICON.alert}<span>${h.esc(r.reasons.map(reasonText).join(" · "))}</span></span>` : ""}</th>
    <td data-label="${h.esc(h.t("ops.r.volumes"))}" class="tnum">${h.esc(r.label || "?")}</td>
    <td data-label="${h.esc(h.t("ops.r.size"))}" class="tnum">${h.esc(r.size ? h.fmtSize(r.size) : "?")}</td>
    <td data-label="${h.esc(h.t("ops.r.peers"))}" class="tnum">${r.protocol === "usenet" ? h.esc(h.t("ops.r.noPeers")) : `${r.seeders} / ${r.leechers}`}</td>
    <td data-label="${h.esc(h.t("ops.r.age"))}">${age ? `<time title="${h.esc(fmtDate(age))}">${h.esc(fromNow(age))}</time>` : "?"}</td>
    <td class="ops-rel-act">${action}</td></tr>`;
}

export async function render(token) {
  const p = params();
  const q = { kind: kinds.kindOf(p.get("kind")), ref: p.get("ref") || "", q: p.get("q") || "", lang: p.get("rlang") || "", volume: Number(p.get("volume")) || 0 };
  const seriesHref = kinds.seriesHref(q.kind, q.ref, { q: q.q, rlang: q.lang }, q.ref);
  const box = page({ title: h.t("ops.r.title"), nav: "series", back: h.backLink(seriesHref), cls: "ops-manual" });
  const sub = document.getElementById("ops-sub");
  let data = null;
  let sort = p.get("sort") || "seeders";
  let show = p.get("show") || "all";

  async function load(refresh = false) {
    box.innerHTML = `<p class="loading-line">${h.spinner}${h.esc(h.t("ops.r.searching"))}</p>`;
    const qs = new URLSearchParams({ kind: q.kind, ref: q.ref, q: q.q, lang: q.lang, ...(q.volume ? { volume: q.volume } : {}), ...(refresh ? { refresh: "true" } : {}) });
    try {
      data = await h.api(`/api/releases?${qs}`);
    } catch (err) {
      if (!(err instanceof h.AuthError) && token === h.token()) h.showError(box, err, () => load());
      return;
    }
    if (token !== h.token()) return;
    sub.hidden = false;
    sub.textContent = [data.title, q.volume ? (kinds.volumeLabel(q.kind, q.volume, q.ref) ?? h.t("ops.r.volume", { n: q.volume })) : h.t("ops.r.allVolumes"), (data.lang || "fr").toUpperCase()].join(" · ");
    draw();
  }

  function draw() {
    const rows = data.releases.filter((r) => show === "all" || (show === "ok" ? !r.reasons.length : r.reasons.length));
    rows.sort((a, b) => (a.reasons.length > 0) - (b.reasons.length > 0) || (SORTS[sort](a) < SORTS[sort](b) ? -1 : SORTS[sort](a) > SORTS[sort](b) ? 1 : 0));
    const ok = data.releases.filter((r) => !r.reasons.length).length;
    const chip = (id, label, n) => `<button class="chip" type="button" data-show="${id}" aria-pressed="${show === id}">${h.esc(label)} <small>${n}</small></button>`;
    const vol = (n, label) => `<button type="button" data-vol="${n}" aria-pressed="${q.volume === n}">${h.esc(label)}</button>`;
    const th = (id, label) => `<th scope="col" aria-sort="${sort === id ? (id === "title" ? "ascending" : "descending") : "none"}"><button type="button" data-sort="${id}">${h.esc(label)}</button></th>`;
    box.innerHTML = `
      ${data.partial ? `<div class="banner banner-warn" role="status">${ICON.alert}<p>${h.esc(h.t("err.partialSources"))}</p></div>` : ""}
      ${data.cut && !data.partial ? `<div class="banner banner-warn" role="status">${ICON.alert}<p>${h.esc(h.t("err.cutSources"))}</p></div>` : ""}
      ${data.approval ? `<div class="banner" role="note">${ICON.shield}<p>${h.esc(h.t("ops.r.approvalHint"))}</p></div>` : ""}
      <div class="ops-bar ops-bar-wrap">
        ${data.volumes.length ? `<div class="seg ops-vols" role="group" aria-label="${h.esc(h.t("ops.r.volumeFilter"))}">${vol(0, h.t("ops.r.allVolumes"))}${data.volumes.map((n) => vol(n, kinds.volumeLabel(q.kind, n, q.ref) ?? `T${n}`)).join("")}</div>` : ""}
      </div>
      <div class="ops-bar">
        <div class="chips" role="group" aria-label="${h.esc(h.t("ops.r.showLabel"))}">${chip("all", h.t("ops.r.showAll"), data.releases.length)}${chip("ok", h.t("ops.r.showOk"), ok)}${chip("skipped", h.t("ops.r.showSkipped"), data.releases.length - ok)}</div>
        <button class="btn btn-quiet btn-small" type="button" data-refresh>${ICON.recheck}<span>${h.esc(h.t("ops.r.refresh"))}</span></button>
      </div>
      ${rows.length ? `<div class="ops-table-wrap"><table class="ops-table ops-rel">
        <caption class="visually-hidden">${h.esc(h.t("ops.r.caption", { n: rows.length }))}</caption>
        <thead><tr>${th("title", h.t("ops.r.release"))}<th scope="col">${h.esc(h.t("ops.r.volumes"))}</th>${th("size", h.t("ops.r.size"))}${th("seeders", h.t("ops.r.peers"))}${th("age", h.t("ops.r.age"))}<th scope="col"><span class="visually-hidden">${h.esc(h.t("ops.r.action"))}</span></th></tr></thead>
        <tbody>${rows.map((r) => relRow(r, data)).join("")}</tbody></table></div>`
        : h.stateHtml({ icon: ICON.search, title: h.t("ops.r.none"), body: h.t("ops.r.noneHint"), compact: true })}`;
  }

  box.addEventListener("click", async (event) => {
    const t = event.target;
    const showBtn = t.closest("[data-show]");
    const sortBtn = t.closest("[data-sort]");
    const volBtn = t.closest("[data-vol]");
    if (showBtn) { show = showBtn.dataset.show; setParams({ show: show === "all" ? "" : show }); return draw(); }
    if (sortBtn) { sort = sortBtn.dataset.sort; setParams({ sort }); draw(); return box.querySelector(`[data-sort="${sort}"]`)?.focus(); }
    if (volBtn) { q.volume = Number(volBtn.dataset.vol); setParams({ volume: q.volume ? String(q.volume) : "" }); return load(); }
    if (t.closest("[data-refresh]")) return load(true);
    const grabBtn = t.closest("[data-grab]");
    const forceBtn = t.closest("[data-force]");
    const btn = grabBtn || forceBtn;
    if (!btn) return;
    const r = data.releases.find((x) => x.key === (btn.dataset.grab || btn.dataset.force));
    if (forceBtn && !await h.confirmDialog({ title: h.t("ops.r.forceTitle"), body: h.t("ops.r.forceBody", { title: r.title, reasons: r.reasons.map(reasonText).join(", ") }), confirm: h.t("ops.r.force"), danger: true })) return;
    const res = await busy(btn, () => h.api("/api/releases/grab", { method: "POST", body: { kind: data.kind, ref: data.ref, keys: [r.key], lang: data.lang, override: Boolean(forceBtn) } }));
    if (!res) return;
    if (res.request) h.toast(h.t("feat.req.sent", { vols: res.request.label ? h.humanVolumes(res.request.volumes, true, res.request.kind, res.request.ref) : "" }));
    else if (res.added?.length) h.toast(h.t("ops.r.grabbed", { title: r.title }));
    else if (res.skipped?.length) h.toast(h.t("ops.r.already"));
    for (const e of res.errors || []) h.toast(h.t("grab.error", { title: e.title || r.title, error: e.error }), true);
    h.refreshBadge();
    load();
  });
  await load();
}
