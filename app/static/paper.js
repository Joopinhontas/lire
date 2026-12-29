// Volumes owned on paper: the panel of a series page that ticks them, and "My paper collection" (#/papier).
// The marks are personal (paper.py). The shelf draws them (shelf.js); strings live in shelf-i18n.js.
let c = null; // helpers from app.js: api, esc, t, tn, toast, ...
const MAX = 400; // the highest volume number a series can hold (kinds.py)

export function init(helpers) {
  c = helpers;
}

const esc = (v) => c.esc(v);

/** The button of a series page: how many volumes are marked, or only what it is for. */
export function buttonHtml(data) {
  const n = data.paper.numbers.length;
  return `${c.ICON.book} <span>${esc(n ? c.tn(n, "pap.n.paper") : c.t("pap.button"))}</span>`;
}

/** "12 on paper, 8 digital, 3 still to get": only once something is marked. */
export function summary(data) {
  if (!data.paper?.numbers.length) return "";
  const left = data.shelf.filter((s) => !s.paper && !["owned", "downloading"].includes(s.state)).length;
  return [c.tn(data.counts.paper, "pap.n.paper"), c.tn(data.counts.owned, "pap.n.digital"),
    data.counts.downloading ? c.tn(data.counts.downloading, "pap.n.coming") : "", left ? c.tn(left, "pap.n.left") : ""].filter(Boolean).join(", ");
}

const tile = (n, on) => `<label class="pap-tile"><input type="checkbox" value="${n}"${on ? " checked" : ""} aria-label="${esc(c.t("detail.volumeN", { n }))}"><span aria-hidden="true">${n}</span></label>`;

/** The panel. save({ numbers, digital }) sends the marks: the panel stays open until it worked. */
export function openPanel(data, save) {
  const ticked = new Set(data.paper.numbers);
  const dialog = document.createElement("dialog");
  let last = Math.max(data.counts.horizon, ...ticked);
  dialog.className = "sheet pap-sheet";
  dialog.setAttribute("aria-labelledby", "pap-title");
  dialog.innerHTML = `
    <form method="dialog" class="sheet-body" novalidate>
      <div><h2 id="pap-title" tabindex="-1" autofocus>${esc(c.t("pap.title"))}</h2><p>${esc(c.t("pap.sub"))}</p></div>
      <div class="pap-range">
        <label for="pap-to">${esc(c.t("pap.upto"))}</label>
        <input class="input tnum" id="pap-to" type="number" inputmode="numeric" min="1" max="${MAX}" value="${last || ""}">
        <button class="btn btn-secondary btn-small" type="button" data-tick>${esc(c.t("pap.tick"))}</button>
        <button class="btn btn-quiet btn-small" type="button" data-clear>${esc(c.t("pap.clear"))}</button>
      </div>
      <div class="pap-tiles" role="group" aria-label="${esc(c.t("pap.title"))}"></div>
      <p class="pap-count" role="status"></p>
      <label class="pap-option"><input type="checkbox" name="digital"${data.paper.digital ? " checked" : ""} aria-describedby="pap-hint">
        <span>${esc(c.t("pap.digital"))}<small id="pap-hint">${esc(c.t("pap.digitalHint"))}</small></span></label>
      <p class="form-error" role="alert" hidden></p>
      <div class="sheet-actions">
        <button class="btn btn-secondary" value="cancel" type="button" data-cancel>${esc(c.t("common.cancel"))}</button>
        <button class="btn btn-primary" type="submit">${esc(c.t("srv.save"))}</button>
      </div>
    </form>`;
  document.body.append(dialog);
  const form = dialog.querySelector("form"), tiles = dialog.querySelector(".pap-tiles"), to = dialog.querySelector("#pap-to");
  const failed = dialog.querySelector(".form-error"), submit = form.querySelector("[type=submit]");
  const count = () => { dialog.querySelector(".pap-count").textContent = ticked.size ? c.tn(ticked.size, "pap.n.paper") : c.t("pap.none"); };
  const draw = () => {
    tiles.innerHTML = Array.from({ length: last }, (_, i) => tile(i + 1, ticked.has(i + 1))).join("");
    tiles.hidden = !last;
    count();
  };
  const tickRange = () => {
    const n = Math.min(MAX, Math.floor(Number(to.value)));
    if (!(n >= 1)) return to.focus();
    to.value = String(n);
    for (let i = 1; i <= n; i++) ticked.add(i);
    last = Math.max(last, n);
    draw();
  };
  tiles.addEventListener("change", (e) => {
    const n = Number(e.target.value);
    if (e.target.checked) ticked.add(n);
    else ticked.delete(n);
    count();
  });
  dialog.querySelector("[data-tick]").addEventListener("click", tickRange);
  dialog.querySelector("[data-clear]").addEventListener("click", () => { ticked.clear(); draw(); });
  dialog.querySelector("[data-cancel]").addEventListener("click", () => dialog.close());
  to.addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault(); // Enter ticks the range, it does not save yet
    tickRange();
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    submit.disabled = failed.hidden = true;
    try {
      await save({ numbers: [...ticked].sort((a, b) => a - b), digital: form.elements.digital.checked });
      dialog.close();
    } catch (err) {
      if (err instanceof c.AuthError) dialog.close();
      failed.textContent = c.errText(err); // in the panel: a toast would stay behind it
      failed.hidden = false;
    } finally {
      submit.disabled = false;
    }
  });
  dialog.addEventListener("close", () => dialog.remove(), { once: true });
  addEventListener("hashchange", () => dialog.close(), { once: true }); // the page changed under it
  draw();
  dialog.showModal();
}

/* ---------- My paper collection: #/papier ---------- */

function row(s) {
  const tag = s.lang !== "fr" ? ` <span class="tag">${esc(s.lang === "ja" ? "JP" : s.lang.toUpperCase())}</span>` : "";
  const left = s.missing.length ? c.t("pap.left", { vols: c.humanVolumes(s.missing, false) }) : c.t("pap.all");
  return `<li><a class="pap-row" href="${esc(s.link)}">
      <span class="cover">${c.coverHtml(s.cover, s.title, "72px")}</span>
      <span class="pap-text"><strong>${esc(s.title)}${tag}</strong>
        <span class="tnum">${esc(c.t("pap.owned", { owned: s.owned, total: s.total }))}</span>
        <span class="tnum pap-left">${s.missing.length ? "" : c.ICON.check}${esc(left)}</span></span></a></li>`;
}

export async function render(token) {
  c.setView(`<div class="page pap-page">
    <div class="page-head"><div><h1 class="page-title">${esc(c.t("pap.nav"))}</h1><p class="page-sub" id="pap-sum" hidden></p></div></div>
    <div id="pap-list">${c.loadingLine()}</div></div>`, { nav: "paper" });
  const box = document.getElementById("pap-list");
  let series;
  try {
    ({ series } = await c.api("/api/paper"));
  } catch (err) {
    if (err instanceof c.AuthError || token !== c.token()) return;
    return c.showError(box, err, () => c.route());
  }
  if (token !== c.token()) return;
  if (!series.length) {
    box.innerHTML = c.stateHtml({ icon: c.ICON.book, title: c.t("pap.empty"), body: c.t("pap.emptyBody"),
      actions: `<a class="btn btn-primary" href="#/chercher">${c.ICON.search} ${esc(c.t("pap.emptyGo"))}</a>` });
    return;
  }
  const sum = document.getElementById("pap-sum");
  sum.textContent = `${c.tn(series.length, "pap.n.series")}, ${c.tn(series.reduce((n, s) => n + s.owned, 0), "n.volume")}`;
  sum.hidden = false;
  box.innerHTML = `<ul class="pap-rows">${series.map(row).join("")}</ul>`;
}
