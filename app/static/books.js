// Books (2.6): the Books search tab, the book page "#/livre/<OL...W>", the author page "#/auteur/<OL...A>" with its
// Follow sheet, and the free books and free audiobooks rows. app.js hands over its helpers through init() and routes
// these two pages here.
//
// A book is one work: its page reuses the series page frame (cover column, title block) and shows one tile per
// format. Each tile says its state in words with an icon (never colour alone) and carries at most ONE primary
// button: Get, or Request for members whose grabs need approval. The audiobook tile (only once Audiobookshelf is set
// up) is built the same way; the page keeps ONE primary button: the audiobook's action turns secondary when the
// ebook tile already has the primary one. Its Listen link opens the Audiobookshelf page of the work.

import { locale } from "./i18n.js?v=37";

let c = null;

export function init(helpers) {
  c = helpers;
}

const esc = (v) => c.esc(v);
const ROUTES = ["livre", "auteur"];

/** True for the hash routes this module draws. */
export const owns = (part) => ROUTES.includes(part);

const rlangOf = (params) => params.get("rlang") || params.get("lang") || c.storageGet("lire:rlang") || "";
const bookHref = (ref, rlang) => `#/livre/${encodeURIComponent(ref)}${rlang ? `?${new URLSearchParams({ rlang })}` : ""}`;
const authorHref = (ref, rlang) => `#/auteur/${encodeURIComponent(ref)}${rlang ? `?${new URLSearchParams({ rlang })}` : ""}`;
const qs = (o) => new URLSearchParams(Object.fromEntries(Object.entries(o).filter(([, v]) => v !== "" && v != null)));

function dayText(value) {
  if (!value) return "";
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return new Date(`${value}T12:00:00`).toLocaleDateString(locale(), { day: "numeric", month: "long", year: "numeric" });
  if (/^\d{4}-\d{2}$/.test(value)) return new Date(`${value}-15T12:00:00`).toLocaleDateString(locale(), { month: "long", year: "numeric" });
  return value;
}

/* ---------- States: an icon and words for each, the tone only reinforces them ---------- */

const STATE = () => ({
  owned: { icon: c.ICON.check, tone: "done" },
  downloading: { icon: c.ICON.down, tone: "live" },
  awaiting: { icon: c.ICON.folder, tone: "idle" },
  requested: { icon: c.ICON.clock, tone: "idle" },
  unreleased: { icon: c.ICON.clock, tone: "idle" },
  wanted: { icon: c.ICON.search, tone: "live" },
  ready: { icon: c.ICON.down, tone: "idle" },
  none: { icon: c.ICON.alert, tone: "idle" },
});

function stateLine(state, dateValue) {
  const st = STATE()[state] || STATE().none;
  const words = state === "unreleased"
    ? (dateValue && dateValue.length >= 7 ? c.t("bk.state.unreleased", { date: dayText(dateValue) }) : c.t("bk.state.unreleasedSoon"))
    : c.t(state === "awaiting" ? "dl.status.awaiting" : `bk.state.${state}`);
  return `<p class="status bk-state" data-tone="${st.tone}" data-state="${esc(state)}">${st.icon}<span>${esc(words)}</span></p>`;
}

/** The small state mark on a cover (lists: search results, author page, series strip). */
function badge(state) {
  if (!state) return "";
  const st = STATE()[state] || STATE().none;
  return `<span class="bk-badge" data-state="${esc(state)}">${st.icon}<span>${esc(c.t(`bk.badge.${state}`))}</span></span>`;
}

function workCard(w, rlang, i = 0) {
  const meta = [w.authors?.slice(0, 2).join(", "), w.year].filter(Boolean).join(" · ");
  const note = w.in_lang === false ? `<div class="cover-meta bk-nolang">${esc(c.t("bk.notInLang"))}</div>` : "";
  return `
    <a class="cover-link bk-card${w.in_lang === false ? " bk-dim" : ""}" href="${esc(bookHref(w.ref, rlang))}" data-i="${Math.min(i, 24)}">
      <div class="cover">${c.coverHtml(w.cover, w.title)}${badge(w.state)}</div>
      <div class="cover-title">${esc(w.title)}</div>
      ${meta ? `<div class="cover-meta">${esc(meta)}</div>` : ""}${note}
    </a>`;
}

/* ---------- Search tab ---------- */

/** The Books tab of the search page: works and authors as you type, then the recent and free books rows. */
export function home(token, { input, spin, clear, results, extra, keepQuery }) {
  const rlang = c.storageGet("lire:rlang") || "";
  let timer = null;
  let mine = 0;

  async function run(q) {
    keepQuery(q);
    clear.hidden = !q;
    const n = ++mine;
    if (q.trim().length < 2) {
      results.innerHTML = "";
      extra.hidden = false;
      spin.hidden = true;
      return;
    }
    spin.hidden = false;
    clear.hidden = true;
    try {
      const data = await c.api(`/api/books/search?${qs({ q: q.trim(), lang: rlang })}`);
      if (n !== mine || token !== c.token()) return;
      extra.hidden = true;
      const authors = data.authors.length ? `
        <section class="section bk-authors" aria-labelledby="h-bk-authors">
          <div class="section-head"><h2 id="h-bk-authors">${esc(c.t("bk.authors"))}</h2></div>
          <div class="list">${data.authors.map((a) => `
            <a class="row row-go" href="${esc(authorHref(a.ref, rlang))}">
              <span class="row-lead" aria-hidden="true">${c.ICON.user}</span>
              <div class="row-main"><div class="row-title">${esc(a.name)}</div>
                <div class="row-meta">${esc([c.tn(a.works, "bk.nWorks"), a.top].filter(Boolean).join(" · "))}</div></div>
              <div class="row-side">${c.ICON.arrow}</div>
            </a>`).join("")}</div>
        </section>` : "";
      const works = data.works.length ? `
        <section class="section" aria-labelledby="h-bk-works">
          <div class="section-head"><h2 id="h-bk-works">${esc(c.t("bk.works"))}</h2></div>
          <div class="covers stagger">${data.works.map((w, i) => workCard(w, rlang, i)).join("")}</div>
        </section>` : "";
      results.innerHTML = authors || works ? authors + works
        : `<div class="section">${c.stateHtml({ icon: c.ICON.search, title: c.t("bk.noResult", { q: q.trim() }), body: c.t("bk.noResultHint") })}</div>`;
      c.applyStagger(results);
    } catch (err) {
      if (err instanceof c.AuthError || n !== mine) return;
      results.innerHTML = '<div class="section"></div>';
      c.showError(results.firstElementChild, err, () => run(input.value));
    } finally {
      if (n === mine) {
        spin.hidden = true;
        clear.hidden = !input.value;
      }
    }
  }

  input.addEventListener("input", () => {
    clearTimeout(timer);
    clear.hidden = !input.value;
    timer = setTimeout(() => run(input.value), 380);
  });
  input.form.addEventListener("submit", (event) => {
    event.preventDefault();
    clearTimeout(timer);
    input.blur();
    run(input.value);
  });
  if (input.value.trim().length >= 2) run(input.value);
  homeRows(token, extra, rlang);
}

async function homeRows(token, box, rlang) {
  box.innerHTML = `
    <section class="section" id="bk-recent" aria-labelledby="h-bk-recent" hidden></section>
    <section class="section bk-free" aria-labelledby="h-bk-free">
      <div class="section-head"><h2 id="h-bk-free">${esc(c.t("bk.free"))}</h2></div>
      <p class="hint bk-free-hint">${esc(c.t("bk.freeHint"))}</p>
      <div id="bk-free">${c.loadingLine().replace(c.t("common.loading"), c.t("bk.freeLoading"))}</div>
    </section>
    <section class="section bk-free" id="bk-free-audio-box" aria-labelledby="h-bk-free-audio" hidden>
      <div class="section-head"><h2 id="h-bk-free-audio">${esc(c.t("bk.freeAudio"))}</h2></div>
      <p class="hint bk-free-hint">${esc(c.t("bk.freeAudioHint"))}</p>
      <div id="bk-free-audio">${c.loadingLine().replace(c.t("common.loading"), c.t("bk.freeAudioLoading"))}</div>
    </section>`;
  c.api("/api/discover?kind=book").then((found) => {
    const recent = found.recent || [];
    const el = box.querySelector("#bk-recent");
    if (!el || token !== c.token() || !recent.length) return;
    el.innerHTML = `<div class="section-head"><h2 id="h-bk-recent">${esc(c.t("bk.recent"))}</h2></div>
      <div class="rail">${recent.map((r, i) => workCard({ ...r, state: "owned" }, r.lang || rlang, i)).join("")}</div>`;
    el.hidden = false;
  }).catch(() => { /* the row is a bonus: nothing to say when it fails */ });
  freeRow(token, box.querySelector("#bk-free"), rlang, 0);
  freeAudioRow(token, box.querySelector("#bk-free-audio-box"), rlang, 0);
}

/** LibriVox: shown only once Audiobookshelf is set up (the API says so); loads in the background like the free
 * books. The Add button starts a download that runs on the server: the item says so until it is done. */
async function freeAudioRow(token, box, rlang, tries) {
  let data;
  try {
    data = await c.api(`/api/books/free/audio?${qs({ lang: rlang })}`);
  } catch { return; /* a bonus row: the free books row above reports errors */ }
  if (token !== c.token() || !box || !data.shown) return;
  box.hidden = false;
  const el = box.querySelector("#bk-free-audio");
  if (data.loading) {
    if (tries < 8) setTimeout(() => freeAudioRow(token, box, rlang, tries + 1), 2500 + tries * 1500);
    else el.innerHTML = `<p class="hint">${esc(c.t("bk.freeAudioEmpty"))}</p>`;
    return;
  }
  if (!data.books.length) {
    el.innerHTML = `<p class="hint">${esc(c.t("bk.freeAudioEmpty"))}</p>`;
    return;
  }
  const busy = `<p class="status bk-free-busy" data-tone="live">${c.ICON.down}<span>${esc(c.t("bk.freeAudioBusy"))}</span></p>`;
  el.innerHTML = `<div class="rail bk-free-rail">${data.books.map((b) => `
    <div class="bk-free-item" data-free-audio="${b.id}">
      <div class="cover">${c.coverHtml(b.cover, b.title)}${b.owned ? badge("owned") : ""}</div>
      <div class="cover-title">${esc(b.title)}</div>
      <div class="cover-meta">${esc([(b.authors || []).slice(0, 2).join(", "), b.minutes ? duration(b.minutes) : ""].filter(Boolean).join(" · "))}</div>
      ${b.owned ? "" : b.state === "downloading" ? busy : `<button class="btn btn-secondary btn-small" type="button" data-free-audio-get="${b.id}" data-title="${esc(b.title)}" aria-label="${esc(c.t("bk.freeGetLabel", { title: b.title }))}">${c.ICON.plus}<span>${esc(c.t("bk.freeGet"))}</span></button>`}
    </div>`).join("")}</div>`;
  el.querySelectorAll("[data-free-audio-get]").forEach((btn) => btn.addEventListener("click", async () => {
    btn.disabled = true;
    btn.innerHTML = `${c.spinner}<span>${esc(c.t("bk.freeGet"))}</span>`;
    try {
      await c.api(`/api/books/free/audio/${btn.dataset.freeAudioGet}/get`, { method: "POST", body: { lang: rlang } });
      c.toast(c.t("bk.freeAudioStarted", { title: btn.dataset.title }));
      btn.outerHTML = busy;
    } catch (err) {
      if (err instanceof c.AuthError) return;
      c.toast(c.errText(err), true);
      btn.disabled = false;
      btn.innerHTML = `${c.ICON.plus}<span>${esc(c.t("bk.freeGet"))}</span>`;
    }
  }));
}

/** "9 h 12", "45 min": a length said in words, never a bare number. */
function duration(minutes) {
  const h = Math.floor(minutes / 60);
  const m = Math.round(minutes % 60);
  return h ? c.t("bk.hours", { h, m: String(m).padStart(2, "0") }) : c.t("bk.minutes", { m });
}

/** Gutendex is slow: the first call starts the fetch and answers "loading"; ask again a few times. */
async function freeRow(token, el, rlang, tries) {
  let data;
  try {
    data = await c.api(`/api/books/free?${qs({ lang: rlang })}`);
  } catch (err) {
    if (err instanceof c.AuthError || token !== c.token()) return;
    c.showError(el, err, () => freeRow(token, el, rlang, 0), { compact: true });
    return;
  }
  if (token !== c.token()) return;
  if (data.loading) {
    if (tries < 8) setTimeout(() => freeRow(token, el, rlang, tries + 1), 2500 + tries * 1500);
    else el.innerHTML = `<p class="hint">${esc(c.t("bk.freeEmpty"))}</p>`;
    return;
  }
  if (!data.books.length) {
    el.innerHTML = `<p class="hint">${esc(c.t("bk.freeEmpty"))}</p>`;
    return;
  }
  el.innerHTML = `<div class="rail bk-free-rail">${data.books.map((b) => `
    <div class="bk-free-item" data-free="${b.id}">
      <div class="cover">${c.coverHtml(b.cover, b.title)}${b.owned ? badge("owned") : ""}</div>
      <div class="cover-title">${esc(b.title)}</div>
      <div class="cover-meta">${esc((b.authors || []).slice(0, 2).join(", "))}</div>
      ${b.owned ? "" : `<button class="btn btn-secondary btn-small" type="button" data-free-get="${b.id}" data-title="${esc(b.title)}" aria-label="${esc(c.t("bk.freeGetLabel", { title: b.title }))}">${c.ICON.plus}<span>${esc(c.t("bk.freeGet"))}</span></button>`}
    </div>`).join("")}</div>`;
  el.querySelectorAll("[data-free-get]").forEach((btn) => btn.addEventListener("click", async () => {
    btn.disabled = true;
    btn.innerHTML = `${c.spinner}<span>${esc(c.t("bk.freeGet"))}</span>`;
    try {
      await c.api(`/api/books/free/${btn.dataset.freeGet}/get`, { method: "POST", body: { lang: rlang } });
      c.toast(c.t("bk.freeAdded", { title: btn.dataset.title }));
      const item = btn.closest(".bk-free-item");
      item.querySelector(".cover").insertAdjacentHTML("beforeend", badge("owned"));
      btn.remove();
    } catch (err) {
      if (err instanceof c.AuthError) return;
      c.toast(c.errText(err), true);
      btn.disabled = false;
      btn.innerHTML = `${c.ICON.plus}<span>${esc(c.t("bk.freeGet"))}</span>`;
    }
  }));
}

/* ---------- Pages ---------- */

export async function render(token, parts, params) {
  const ref = decodeURIComponent(parts[1] || "");
  if (parts[0] === "auteur") return renderAuthor(token, ref, params);
  return renderBook(token, ref, params);
}

function skeleton() {
  return `<div class="page">${c.backLink()}
    <div class="series">
      <div class="series-cover"><div class="cover skel"></div></div>
      <div><div class="skel skel-title"></div><div class="skel skel-sub"></div>
        <p class="loading-step">${c.spinner}<span>${esc(c.t("bk.loading"))}</span></p>
        <p class="hint" id="bk-slow" hidden>${esc(c.t("bk.loadingSlow"))}</p></div>
    </div></div>`;
}

async function renderBook(token, ref, params) {
  const rlang = rlangOf(params);
  c.setView(skeleton(), { nav: "series" });
  const slow = setTimeout(() => { const el = document.getElementById("bk-slow"); if (el) el.hidden = false; }, 12000);
  let data;
  try {
    data = await c.api(`/api/books/${encodeURIComponent(ref)}?${qs({ lang: rlang, refresh: params.get("refresh") === "1" ? "true" : "" })}`);
  } finally {
    clearTimeout(slow);
  }
  if (token !== c.token()) return;
  drawBook(token, data);
}

function factsOf(data) {
  const card = data.card;
  const facts = [];
  if (card.year) facts.push(`<span>${esc(card.year)}</span>`);
  if (data.series?.name) {
    const words = data.series.position ? c.t("bk.series", { n: data.series.position, series: data.series.name }) : c.t("bk.seriesNoNum", { series: data.series.name });
    facts.push(`<span><a class="bk-series-chip" href="#bk-series">${esc(words)}</a></span>`);
  }
  if (data.original) facts.push(`<span>${esc(c.t("bk.original", { title: data.original }))}</span>`);
  return facts;
}

/** The format tiles: the ebook, then the audiobook once Audiobookshelf is set up. One primary button per page:
 * the audiobook's action is secondary when the ebook tile already shows the primary one. */
function formatTiles(data, ebookNote = "") {
  const ebook = tileParts(data.ebook, data, "ebook");
  const audio = data.audiobook ? tileParts(data.audiobook, data, "audiobook") : null;
  ebook.note = data.ebook.state === "owned" ? "" : ebookNote; // nothing to look for once the ebook is here
  return `<div class="bk-tiles" data-formats>
    ${tileHtml("ebook", data.ebook, ebook, true)}
    ${audio ? tileHtml("audiobook", data.audiobook, audio, !ebook.primary) : ""}
  </div>`;
}

/** What a tile says and offers for its state: at most one main action, a quiet one, a hint. */
function tileParts(e, data, format) {
  const ask = !data.can_get;
  const out = { primary: null, quiet: "", hint: "", link: null };
  const listenFacts = format === "audiobook" ? [e.narrator ? c.t("bk.narrator", { name: e.narrator }) : "", e.minutes ? duration(e.minutes) : ""].filter(Boolean).join(" · ") : "";
  if (e.state === "owned") {
    // A book in several tracks reads "4 pistes, MP3", not the name of its first file; a single file keeps its name.
    const tracks = e.files > 1 ? [c.tn(e.files, "bk.nTracks"), ...(e.formats || [])].join(", ") : "";
    out.hint = format === "audiobook"
      ? [listenFacts, tracks || (e.file ? c.t("bk.file", { file: e.file }) : "")].filter(Boolean).join(" · ")
      : e.file ? c.t("bk.file", { file: e.file }) : "";
    if (format === "audiobook" && e.listen) out.link = { href: e.listen, icon: c.ICON.headphones, label: c.t("bk.listen") };
    else if (format === "audiobook") out.hint = [out.hint, c.t("bk.listenSoon")].filter(Boolean).join(" · ");
  } else if (e.state === "downloading") {
    out.hint = e.best ? c.t("bk.best", { what: releaseWhat(e.best) }) : "";
  } else if (e.state === "requested") {
    out.hint = c.t("bk.requestedHint");
  } else if (e.state === "unreleased") {
    if (e.monitored) out.hint = c.t("bk.watchHint");
    else out.primary = { action: "get", icon: c.ICON.bell, label: ask ? c.t("bk.request") : c.t("bk.notify") };
  } else if (e.state === "wanted") {
    out.hint = c.t("bk.watchHint");
  } else if (e.state === "ready") {
    out.primary = { action: "get", icon: c.ICON.down, label: ask ? c.t("bk.request") : c.t("bk.get") };
    out.hint = e.best ? c.t("bk.best", { what: releaseWhat(e.best) }) : "";
  } else {
    out.primary = { action: "get", icon: ask ? c.ICON.down : c.ICON.bell, label: ask ? c.t("bk.request") : c.t("bk.watch") };
    out.hint = ask ? "" : c.t("bk.watchHint");
  }
  if (format === "audiobook" && e.state !== "owned" && listenFacts) out.hint = [c.t("bk.audible", { what: listenFacts }), out.hint].filter(Boolean).join(" ");
  if (e.monitored && !ask && ["wanted", "unreleased"].includes(e.state)) {
    out.quiet = `<button class="btn btn-quiet btn-small" type="button" data-bk="stop" data-format="${format}">${c.ICON.x}<span>${esc(c.t("bk.stop"))}</span></button>`;
  }
  return out;
}

function tileHtml(format, e, parts, main) {
  const cls = main ? "btn-primary" : "btn-secondary";
  const primary = parts.link
    ? `<a class="btn ${cls}" href="${esc(parts.link.href)}" target="_blank" rel="noopener">${parts.link.icon}<span>${esc(parts.link.label)}</span></a>`
    : parts.primary ? `<button class="btn ${cls}" type="button" data-bk="${parts.primary.action}" data-format="${format}">${parts.primary.icon}<span>${esc(parts.primary.label)}</span></button>` : "";
  const icon = format === "audiobook" ? c.ICON.headphones : c.ICON.book;
  return `<div class="bk-tile" data-format="${format}" data-state="${esc(e.state)}">
      <div class="bk-tile-head"><span class="bk-tile-icon" aria-hidden="true">${icon}</span><h3>${esc(c.t(format === "audiobook" ? "bk.audiobook" : "bk.ebook"))}</h3></div>
      ${stateLine(e.state === "downloading" && e.awaiting ? "awaiting" : e.state, e.date)}
      ${parts.hint ? `<p class="hint bk-tile-hint">${esc(parts.hint)}</p>` : ""}
      ${parts.note ? `<p class="hint bk-tile-hint bk-rejected">${esc(parts.note)}</p>` : ""}
      ${primary || parts.quiet ? `<div class="bk-tile-actions">${primary}${parts.quiet}</div>` : ""}
    </div>`;
}

function releaseWhat(r) {
  return [r.format ? r.format.toUpperCase() : null, r.size ? c.fmtSize(r.size) : null, c.tn(r.seeders, "n.source")].filter(Boolean).join(" · ");
}

function releaseRows(data, releases = data.releases, format = "ebook") {
  const ask = !data.can_get;
  return releases.map((r) => `
    <div class="row bk-release">
      <span class="row-lead" aria-hidden="true">${r.state === "available" ? (format === "audiobook" ? c.ICON.headphones : c.ICON.book) : r.state === "done" ? c.ICON.check : r.state === "awaiting" ? c.ICON.folder : c.ICON.down}</span>
      <div class="row-main">
        <div class="row-title bk-release-title">${esc(r.title)}</div>
        <div class="row-meta">${r.format ? `<span class="tag">${esc(r.format.toUpperCase())}</span>` : ""}${r.collection ? `<span class="tag state">${esc(c.t("bk.collection"))}</span>` : ""}${r.doubt ? `<span class="tag state">${esc(c.t("bk.doubt"))}</span>` : ""}${r.official ? `<span class="tag good">${esc(c.t("release.official"))}</span>` : ""}<span>${esc([r.size ? c.fmtSize(r.size) : null, c.tn(r.seeders, "n.source")].filter(Boolean).join(" · "))}</span></div>
      </div>
      <div class="row-actions">${r.state === "available"
        ? `<button class="btn btn-secondary btn-small" type="button" data-bk="key" data-format="${format}" data-key="${esc(r.key)}">${esc(c.t(ask ? "bk.askThis" : "bk.getThis"))}</button>`
        : `<span class="status" data-tone="${r.state === "done" ? "done" : r.state === "awaiting" ? "idle" : "live"}">${r.state === "done" ? c.ICON.check : r.state === "awaiting" ? c.ICON.folder : c.ICON.down}${esc(c.t(r.state === "done" ? "bk.badge.owned" : r.state === "awaiting" ? "dl.status.awaiting" : "bk.badge.downloading"))}</span>`}</div>
    </div>`).join("");
}

function drawBook(token, data) {
  const card = data.card;
  const authors = data.authors.length
    ? data.authors.map((a) => `<a href="${esc(authorHref(a.ref, data.lang))}">${esc(a.name)}</a>`).join(", ")
    : esc((card.authors || []).join(", "));
  const langs = data.languages.length > 1 ? `
    <div class="block bk-langs"><h2 class="block-title">${esc(c.t("bk.lang"))}</h2>
      <nav class="seg" aria-label="${esc(c.t("bk.lang"))}">${data.languages.map((l) => `<a href="${esc(bookHref(data.ref, l.code))}"${l.code === data.lang ? ' aria-current="page"' : ""}>${esc(c.t(`lang.${l.code}`))}${l.releases ? ` <small>${l.releases}</small>` : ""}</a>`).join("")}</nav>
    </div>` : "";
  const noEdition = data.no_edition ? `
    <div class="banner bk-noedition" role="status">${c.ICON.alert}<p><strong>${esc(c.t("bk.noEdition", { adj: c.t(`bk.langAdj.${data.lang}`) }))}</strong><br>${esc(c.t("bk.noEditionHint"))}</p></div>` : "";
  const rejected = data.rejected.map(([code, n]) => `${c.t(`reject.${code}`)} (${n})`).join(", ");
  // The ebook search found nothing usable: its tile says why, not a line under every format.
  const noSource = !data.releases.length && rejected ? `${c.t("bk.noSource")} ${c.t("bk.rejected", { list: rejected })}` : "";
  c.setView(`
    <div class="page bk-page">
      ${c.backLink()}
      <div class="series">
        <aside class="series-cover">
          <div class="cover">${c.coverHtml(card.cover, data.title, "(max-width: 699px) 120px, (max-width: 900px) 160px, 300px")}</div>
          <div class="series-actions">
            <button class="btn btn-quiet" type="button" data-bk="refresh">${c.ICON.refresh} ${esc(c.t("series.refresh"))}</button>
          </div>
        </aside>
        <article>
          <header class="series-head">
            <h1 class="series-title">${esc(data.title)}</h1>
            ${authors ? `<p class="series-sub bk-by">${c.t("bk.by", { names: "\u0000" }).split("\u0000").map(esc).join(authors)}</p>` : ""}
            <p class="facts">${factsOf(data).join("")}</p>
          </header>
          ${data.synopsis ? `<div class="series-synopsis">${c.synopsisHtml(data.synopsis, "", false)}</div>` : ""}
          ${c.partialBanner(data)}
          ${noEdition}
          ${langs}
          <section class="block" aria-labelledby="h-bk-formats">
            <h2 class="block-title" id="h-bk-formats">${esc(c.t("bk.formats"))}</h2>
            ${formatTiles(data, noSource)}
          </section>
          <section class="block bk-series" id="bk-series" aria-labelledby="h-bk-series" hidden></section>
          ${data.releases.length ? `
            <details class="more">
              <summary><span>${esc(c.t("bk.others"))} <span class="hint">(${data.releases.length})</span></span>${c.ICON.chevron}</summary>
              <p class="note">${esc(c.t("bk.othersHint"))}${rejected ? ` ${esc(c.t("bk.rejected", { list: rejected }))}` : ""}</p>
              <div class="list">${releaseRows(data)}</div>
            </details>` : ""}
          ${data.audiobook?.releases?.length ? `
            <details class="more">
              <summary><span>${esc(c.t("bk.othersAudio"))} <span class="hint">(${data.audiobook.releases.length})</span></span>${c.ICON.chevron}</summary>
              <p class="note">${esc(c.t("bk.othersHint"))}</p>
              <div class="list">${releaseRows(data, data.audiobook.releases, "audiobook")}</div>
            </details>` : ""}
        </article>
      </div>
    </div>`, { nav: "series" });
  c.light(card.cover);
  c.applyStagger(c.main());
  c.wireSynopsis(c.main());
  wireBook(token, data);
  if (data.series) loadSeries(token, data);
}

function wireBook(token, data) {
  const root = c.main();
  root.querySelectorAll("[data-bk]").forEach((btn) => btn.addEventListener("click", async () => {
    const action = btn.dataset.bk;
    if (action === "refresh") {
      location.hash = `${bookHref(data.ref, data.lang)}${data.lang ? "&" : "?"}refresh=1`;
      return;
    }
    const label = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = `${c.spinner}<span>${btn.textContent.trim()}</span>`;
    try {
      const path = action === "stop" ? "stop" : "get";
      const format = btn.dataset.format || "ebook";
      const next = await c.api(`/api/books/${encodeURIComponent(data.ref)}/${path}`, { method: "POST", body: { lang: data.lang, key: btn.dataset.key || "", format } });
      if (token !== c.token()) return;
      const title = data.title;
      const e = next[format] || next.ebook;
      c.toast(c.t(action === "stop" ? "bk.stopped" : e.state === "requested" || e.request || (format === "ebook" && next.request) ? "bk.asked"
        : e.state === "unreleased" ? "bk.kept" : "bk.added", { title }));
      drawBook(token, next);
      c.refreshBadge?.();
    } catch (err) {
      if (err instanceof c.AuthError) return;
      c.toast(c.errText(err), true);
      btn.disabled = false;
      btn.innerHTML = label;
    }
  }));
}

async function loadSeries(token, data) {
  let strip;
  try {
    strip = await c.api(`/api/books/${encodeURIComponent(data.ref)}/series?${qs({ lang: data.lang })}`);
  } catch { return; }
  const box = document.getElementById("bk-series");
  if (!box || token !== c.token() || !strip.series || strip.books.length < 2) return;
  const n = strip.missing.length;
  const ask = !data.can_get;
  box.innerHTML = `
    <h2 class="block-title" id="h-bk-series">${esc(c.t("bk.seriesTitle"))} <small>${esc(strip.series.name)}</small></h2>
    <div class="rail bk-series-rail">${strip.books.map((b, i) => `
      <a class="cover-link bk-card${b.current ? " bk-current" : ""}${b.in_lang ? "" : " bk-dim"}" href="${esc(bookHref(b.ref, data.lang))}"${b.current ? ' aria-current="page"' : ""} data-i="${i}">
        <div class="cover">${c.coverHtml(b.cover, b.title)}${badge(b.state)}</div>
        <div class="cover-title">${b.position ? `<span class="bk-pos">${esc(b.position)}</span> ` : ""}${esc(b.title)}</div>
        <div class="cover-meta">${esc(b.current ? c.t("bk.thisOne") : b.in_lang ? (b.year || "") : c.t("bk.notInLang"))}</div>
      </a>`).join("")}</div>
    ${n ? `<div class="bk-series-actions"><button class="btn btn-secondary" type="button" id="bk-missing">${c.ICON.down}<span>${esc(c.t(ask ? "bk.askMissing" : "bk.getMissing", { n }))}</span></button></div>` : ""}`;
  box.hidden = false;
  box.querySelector("#bk-missing")?.addEventListener("click", async (event) => {
    const btn = event.currentTarget;
    btn.disabled = true;
    try {
      const res = await c.api(`/api/books/${encodeURIComponent(data.ref)}/series/get`, { method: "POST", body: { lang: data.lang } });
      c.toast(c.t(ask ? "bk.seriesAsked" : "bk.seriesQueued", { n: res.wanted.length }));
      if (token === c.token()) loadSeries(token, data);
    } catch (err) {
      if (err instanceof c.AuthError) return;
      c.toast(c.errText(err), true);
      btn.disabled = false;
    }
  });
}

/* ---------- Author page and Follow sheet ---------- */

async function renderAuthor(token, ref, params) {
  const rlang = rlangOf(params);
  c.setView(`<div class="page">${c.backLink()}<div class="section">${c.loadingLine()}</div></div>`, { nav: "series" });
  const data = await c.api(`/api/books/author/${encodeURIComponent(ref)}?${qs({ lang: rlang })}`);
  if (token !== c.token()) return;
  drawAuthor(token, ref, data);
}

function followButton(data) {
  const on = Boolean(data.follow);
  if (on && data.follow.can_edit === false) return `<span class="status" data-tone="done">${c.ICON.check}${esc(c.t("bk.followedByOther"))}</span>`;
  return `<button class="btn btn-follow" type="button" data-follow aria-pressed="${on}">${on ? c.ICON.check : c.ICON.bell}<span>${esc(c.t(on ? "bk.following" : "bk.follow"))}</span></button>`;
}

function drawAuthor(token, ref, data) {
  const a = data.author;
  const inLang = data.works.filter((w) => w.in_lang);
  const rest = data.works.filter((w) => !w.in_lang);
  const photo = a.photo ? `<img src="${esc(a.photo)}" alt="" loading="lazy" decoding="async">` : `<span aria-hidden="true">${c.ICON.user}</span>`;
  const since = data.follow?.since ? `<p class="hint bk-follow-since">${esc(c.t("bk.followSince", { date: dayText(data.follow.since) }))}</p>` : "";
  c.setView(`
    <div class="page bk-author">
      ${c.backLink()}
      <header class="bk-author-head">
        <div class="bk-photo">${photo}</div>
        <div class="bk-author-text">
          <h1 class="series-title">${esc(a.name || ref)}</h1>
          <p class="facts"><span>${esc(c.tn(data.works.length, "bk.nWorks"))}</span></p>
          <div class="bk-author-actions">${followButton(data)}${since}</div>
        </div>
      </header>
      ${a.bio ? `<div class="series-synopsis">${c.synopsisHtml(a.bio, "", false)}</div>` : ""}
      <section class="section" aria-labelledby="h-bk-biblio">
        <div class="section-head"><h2 id="h-bk-biblio">${esc(c.t("bk.author.bibliography"))}</h2><span class="count">${esc(c.tn(inLang.length, "bk.nWorks"))}</span></div>
        ${inLang.length ? `<div class="covers stagger">${inLang.map((w, i) => workCard(w, data.lang, i)).join("")}</div>`
          : c.stateHtml({ title: c.t("bk.author.empty"), compact: true })}
      </section>
      ${rest.length ? `
        <section class="section" aria-labelledby="h-bk-nolang">
          <div class="section-head"><h2 id="h-bk-nolang">${esc(c.t("bk.author.noLang"))}</h2><span class="count">${esc(c.tn(rest.length, "bk.nWorks"))}</span></div>
          <p class="hint">${esc(c.t("bk.author.noLangHint"))}</p>
          <div class="covers stagger bk-rest">${rest.map((w, i) => workCard(w, data.lang, i)).join("")}</div>
        </section>` : ""}
    </div>`, { nav: "series" });
  c.applyStagger(c.main());
  c.wireSynopsis(c.main());
  c.main().querySelector("[data-follow]")?.addEventListener("click", async () => {
    const next = await followSheet(ref, data);
    if (next !== undefined && token === c.token()) drawAuthor(token, ref, { ...data, follow: next });
  });
}

let sheetSeq = 0;

/** The Follow sheet. Resolves with the new follow (null when unfollowed), undefined when cancelled. */
function followSheet(ref, data) {
  const name = data.author.name || ref;
  const f = data.follow;
  const member = !data.can_get;
  return new Promise((resolve) => {
    const id = `bk-sheet-${++sheetSeq}`;
    const dialog = document.createElement("dialog");
    dialog.className = "sheet bk-follow-sheet";
    dialog.setAttribute("aria-labelledby", id);
    const langs = [...new Set([data.lang, "fr", "en"])];
    dialog.innerHTML = `
      <form method="dialog" class="sheet-body">
        <h2 id="${id}">${esc(c.t("bk.followTitle", { name }))}</h2>
        <p>${esc(c.t(member ? "bk.followCopyMember" : "bk.followCopy"))}</p>
        <fieldset class="bk-fieldset">
          <legend>${esc(c.t("bk.formats"))}</legend>
          <label class="bk-check"><input type="checkbox" name="ebook" ${!f || f.ebook ? "checked" : ""}><span>${c.ICON.book}${esc(c.t("bk.ebook"))}</span></label>
          <label class="bk-check"${data.audiobooks ? "" : " hidden"}><input type="checkbox" name="audiobook" ${f?.audiobook ? "checked" : ""}><span>${c.ICON.headphones}${esc(c.t("bk.audiobook"))}</span></label>
        </fieldset>
        <details class="bk-advanced">
          <summary>${esc(c.t("bk.lang"))} : ${esc(c.t(`lang.${data.lang}`))}</summary>
          <label class="bk-lang"><span class="visually-hidden">${esc(c.t("bk.lang"))}</span>
            <select class="input" name="lang">${langs.map((l) => `<option value="${l}"${l === data.lang ? " selected" : ""}>${esc(c.t(`lang.${l}`))}</option>`).join("")}</select></label>
        </details>
        <p class="hint bk-sheet-error" role="alert" hidden>${esc(c.t("bk.followNeedsFormat"))}</p>
        <div class="sheet-actions">
          ${f ? `<button class="btn btn-quiet" value="unfollow" type="submit">${esc(c.t("bk.unfollow"))}</button>` : ""}
          <button class="btn btn-secondary" value="cancel" type="submit">${esc(c.t("common.cancel"))}</button>
          <button class="btn btn-primary" value="ok" type="submit">${c.ICON.bell}<span>${esc(c.t(f ? "bk.followSave" : "bk.followGo"))}</span></button>
        </div>
      </form>`;
    document.body.append(dialog);
    const form = dialog.querySelector("form");
    let result;
    form.addEventListener("submit", async (event) => {
      const which = event.submitter?.value;
      if (which === "cancel") return;
      event.preventDefault();
      const ebook = form.elements.ebook.checked;
      const audiobook = data.audiobooks && form.elements.audiobook.checked;
      const lang = form.elements.lang.value;
      if (which === "ok" && !ebook && !audiobook) {
        form.querySelector(".bk-sheet-error").hidden = false;
        return;
      }
      event.submitter.disabled = true;
      try {
        if (which === "unfollow") {
          await c.api(`/api/books/author/${encodeURIComponent(ref)}/follow?${qs({ lang: data.lang })}`, { method: "DELETE" });
          result = null;
          c.toast(c.t("bk.unfollowed", { name }));
        } else {
          const res = await c.api(`/api/books/author/${encodeURIComponent(ref)}/follow`, { method: "POST", body: { lang, ebook, audiobook, edit: Boolean(f) && lang === data.lang } });
          result = lang === data.lang ? res.follow : data.follow;
          c.toast(c.t("bk.followed", { name }));
        }
        dialog.close();
      } catch (err) {
        if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
        event.submitter.disabled = false;
      }
    });
    const leave = () => dialog.close(); // the back button of a phone leaves the page: the sheet goes with it
    window.addEventListener("hashchange", leave, { once: true });
    dialog.addEventListener("close", () => {
      window.removeEventListener("hashchange", leave);
      resolve(result);
      dialog.remove();
    }, { once: true });
    dialog.showModal();
    form.querySelector('[value="ok"]').focus();
  });
}
