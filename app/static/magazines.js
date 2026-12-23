// Magazines (2.6.0): the Magazines search tab and the magazine page (#/magazine/<ref>). The server side is
// app/magazines.py. One obvious path: type the name, pick the magazine, Follow. What Lire inferred (numbering,
// cadence, language) can be corrected under Advanced; a free magazine can be added by its feed address.
import { lang as uiLang } from "./i18n.js?v=31";
import * as kinds from "./kinds.js?v=31";

let c; // helpers handed by app.js (init)

export function init(helpers) {
  c = helpers;
  // Every list that shows a volume number (series, wanted, activity, queue, approvals) reads an issue as
  // "#130", "03/2026", "17/12/2026" or "Hors-série 24", the same as the calendar, never "T202603".
  kinds.LABELERS.magazine = (n, ref) => (n >= DAY_KEY
    ? `${String(n % 100).padStart(2, "0")}/${String(Math.floor(n / 100) % 100).padStart(2, "0")}/${Math.floor(n / 10000)}`
    : n >= MONTH_KEY ? `${String(n % 100).padStart(2, "0")}/${Math.floor(n / 100)}`
    : ref.endsWith(":hs") ? c.t("mag.hsN", { n }) : `#${n}`);
}

const esc = (v) => c.esc(v);
const DAY_KEY = 10000000; // issue keys from here on are days (YYYYMMDD), from MONTH_KEY on months (parse_mag.py)
const MONTH_KEY = 100000;
const SHELVES = ["tech", "science", "news", "culture", "auto", "sport", "home", "style", "kids", "other"];
let chosenShelf = ""; // the shelf picked in this session: going back from a magazine finds it again
const locale = () => (uiLang === "en" ? "en-GB" : "fr-FR");
const CADENCES = [7, 14, 30, 61, 91, 182, 365];
const enc = (ref) => encodeURIComponent(ref);
const pageHash = (ref, q, lang) => `#/magazine/${enc(ref)}?${new URLSearchParams({ q: q || "", ...(lang ? { rlang: lang } : {}) })}`;

/** "every two months": the usual cadence closest to a number of days (within 20 %), else "every 40 days". */
export function cadenceText(days) {
  if (!days) return "";
  const near = CADENCES.reduce((a, b) => (Math.abs(b - days) < Math.abs(a - days) ? b : a));
  return Math.abs(near - days) <= near * 0.2 ? c.t(`mag.cad.${near}`) : c.t("mag.cad.days", { n: days });
}

function monthText(key, style = "long") {
  return new Date(Math.floor(key / 100), (key % 100) - 1, 1).toLocaleDateString(locale(), { month: style, year: "numeric" });
}

/** "March 2026", or "17 December 2026" for the issue of a weekly. */
function dateText(key, style = "long") {
  if (key < DAY_KEY) return monthText(key, style);
  return new Date(Math.floor(key / 10000), (Math.floor(key / 100) % 100) - 1, key % 100)
    .toLocaleDateString(locale(), { day: "numeric", month: style, year: "numeric" });
}

/** "#130", or the date of a dated issue. */
export function issueText(numbering, key) {
  return key >= MONTH_KEY ? dateText(key) : c.t("mag.issue", { n: key });
}

/** The one line: "38 issues found, #92 to #140, about every 2 months, in French". */
function summaryLine(s, numbering, noun = "mag.n.issue") {
  if (!s || !s.count) return "";
  const parts = [c.t("mag.found", { issues: c.tn(s.count, noun) })];
  if (s.count > 1) {
    parts.push(numbering !== "number"
      ? c.t(numbering === "day" ? "mag.rangeDay" : "mag.rangeDate", { a: dateText(s.first), b: dateText(s.last) })
      : c.t("mag.rangeNum", { a: s.first, b: s.last }));
  }
  if (s.cadence_days) parts.push(c.t("mag.about", { cadence: cadenceText(s.cadence_days) }));
  if (s.lang) parts.push(c.has(`mag.in.${s.lang}`) ? c.t(`mag.in.${s.lang}`) : s.lang.toUpperCase());
  if (s.hs) parts.push(c.t("mag.plusHs", { hs: c.tn(s.hs, "mag.n.hs") }));
  return parts.join(", ");
}

/** The cover of the latest issue on sale, else the logo, else the title as a masthead. The masthead is always under
 * the picture: one that does not load leaves it in view. */
function coverBox(title, cover, logo) {
  const img = cover ? `<img src="${esc(cover)}" alt="" loading="lazy" decoding="async">`
    : logo ? `<img class="mag-logo" src="${esc(logo)}" alt="" loading="lazy" decoding="async">` : "";
  return `<div class="cover mag-cover" aria-hidden="true"><span class="mag-mast">${esc(title)}</span>${img}</div>`;
}

/** One magazine as a card: its cover, its title and a line about it. */
function magCard(m, meta, q = m.title) {
  return `<a class="cover-link mag-card" href="${esc(pageHash(m.ref, q, m.lang))}">
      ${coverBox(m.title, m.cover, m.logo)}
      <div class="cover-title">${esc(m.title)}</div>
      ${meta ? `<div class="cover-meta">${esc(meta)}</div>` : ""}
      ${m.followed ? `<div class="cover-meta mag-tags"><span class="tag state">${c.ICON.check}${esc(c.t("mag.following"))}</span></div>` : ""}
    </a>`;
}

/** "n°63, sept. 2026", "17 déc. 2026": the latest issue of a trending magazine. */
function issueMeta(issue) {
  const parts = [];
  if (issue.n) parts.push(c.t("mag.issue", { n: issue.n }));
  if (issue.date) parts.push(dateText(issue.date, "short"));
  return parts.join(", ");
}

/* ---------- Search tab ---------- */

/** The Magazines tab of the search page: app.js has drawn the search box, this fills the rest. */
export async function wireHome(token, { input, spin, clear, results, extra, keepQuery, initial }) {
  extra.innerHTML = `<div class="section">${c.loadingLine()}</div>`;
  let searchToken = 0;
  let timer = null;

  async function runSearch(q) {
    keepQuery(q);
    clear.hidden = !q;
    const mine = ++searchToken;
    if (q.trim().length < 2) {
      results.innerHTML = "";
      extra.hidden = false;
      return;
    }
    spin.hidden = false;
    clear.hidden = true;
    try {
      const data = await c.api(`/api/magazines/search?${new URLSearchParams({ q: q.trim(), lang: uiLang })}`);
      if (mine !== searchToken || token !== c.token()) return;
      extra.hidden = true;
      results.innerHTML = searchResults(data);
    } catch (err) {
      if (err instanceof c.AuthError || mine !== searchToken) return;
      results.innerHTML = '<div class="section"></div>';
      c.showError(results.firstElementChild, err, () => runSearch(input.value));
    } finally {
      if (mine === searchToken) {
        spin.hidden = true;
        clear.hidden = !input.value;
      }
    }
  }
  input.addEventListener("input", () => {
    clearTimeout(timer);
    clear.hidden = !input.value;
    timer = setTimeout(() => runSearch(input.value), 450);
  });
  input.form.addEventListener("submit", (event) => {
    event.preventDefault();
    clearTimeout(timer);
    input.blur();
    runSearch(input.value);
  });
  if (initial.trim().length >= 2) runSearch(initial);

  let home;
  try {
    home = await c.api("/api/magazines/home");
  } catch (err) {
    if (err instanceof c.AuthError) return;
    extra.innerHTML = '<div class="section"></div>';
    c.showError(extra.firstElementChild, err, () => wireHome(token, { input, spin, clear, results, extra, keepQuery, initial: "" }));
    return;
  }
  if (token !== c.token()) return;
  extra.innerHTML = `
    ${home.followed.length ? `<section class="section" aria-labelledby="h-mag-mine">
      <div class="section-head"><h2 id="h-mag-mine">${esc(c.t("mag.followed"))}</h2></div>
      <div class="rail">${home.followed.map((f) => magCard(f, f.free ? c.t("mag.free") : "")).join("")}</div></section>` : ""}
    <section class="section" id="mag-trends" aria-labelledby="h-mag-trends"></section>
    ${freeFold(home)}`;
  drawTrends(extra.querySelector("#mag-trends"), home);
  c.applyStagger(extra);
  wireFeedFold(extra);
  for (let tries = 0; home.building && !home.trends.length && tries < 40; tries += 1) { // the very first list: a minute or so
    await new Promise((done) => { setTimeout(done, 4000); });
    if (token !== c.token() || !extra.isConnected) return;
    try {
      home = await c.api("/api/magazines/home");
    } catch {
      continue;
    }
    if (token !== c.token()) return;
    if (home.trends.length || !home.building) drawTrends(extra.querySelector("#mag-trends"), home);
  }
}

const FIRST = 24; // cards shown before "see all"

/** Trending: what the indexers share the most among this month's issues, by shelf. */
function drawTrends(box, home) {
  const all = home.trends;
  const head = `<div class="section-head"><h2 id="h-mag-trends">${esc(c.t("mag.trends"))}</h2></div>`;
  if (!all.length) {
    box.innerHTML = head + (home.building ? `${c.loadingLine()}<p class="hint">${esc(c.t("mag.trendsBuilding"))}</p>` : `<p class="hint">${esc(c.t("mag.trendsNone"))}</p>`);
    return;
  }
  const count = {};
  for (const m of all) count[m.shelf] = (count[m.shelf] || 0) + 1;
  const shelves = SHELVES.filter((x) => count[x] >= 2);
  let shelf = shelves.includes(chosenShelf) ? chosenShelf : "";
  let whole = false;
  const draw = () => {
    const list = shelf ? all.filter((m) => m.shelf === shelf) : all;
    const shown = whole ? list : list.slice(0, FIRST);
    box.innerHTML = `${head}
      ${shelves.length > 1 ? `<div class="chips mag-shelves" role="group" aria-label="${esc(c.t("mag.shelves"))}">${["", ...shelves].map((x) => `<button class="chip" type="button" data-shelf="${x}" aria-pressed="${x === shelf}">${esc(c.t(`mag.shelf.${x || "all"}`))}</button>`).join("")}</div>` : ""}
      <div class="covers">${shown.map((m) => magCard(m, issueMeta(m.issue))).join("")}</div>
      ${shown.length < list.length ? `<button class="btn btn-secondary mag-all" type="button" data-all>${esc(c.t("mag.seeAll", { n: list.length }))}</button>` : ""}`;
  };
  draw();
  box.onclick = (event) => {
    const chip = event.target.closest("[data-shelf]");
    if (chip) {
      shelf = chosenShelf = chip.dataset.shelf;
      whole = false;
      draw();
      box.querySelector(`[data-shelf="${shelf}"]`).focus({ preventScroll: true });
    } else if (event.target.closest("[data-all]")) {
      whole = true;
      draw();
      box.querySelectorAll(".mag-card")[FIRST]?.focus({ preventScroll: true });
    }
  };
}

function searchResults(data) {
  const line = data.summary ? summaryLine(data.summary, data.summary.numbering) : "";
  const plain = (m) => m.title.toLowerCase();
  const twin = (m) => data.candidates.some((o) => o !== m && plain(o) === plain(m)); // same name: the language tells them apart
  const about = (m) => [twin(m) && m.lang ? (c.has(`mag.in.${m.lang}`) ? c.t(`mag.in.${m.lang}`) : m.lang.toUpperCase()) : "", m.publisher, m.cadence_days ? cadenceText(m.cadence_days) : ""];
  const cards = data.candidates.map((m) => magCard(m, about(m).filter(Boolean).join(" · "), m.ref.startsWith("m:") ? m.title : data.query));
  const free = data.free.map((p) => magCard(p, c.t("mag.free")));
  const asIs = `<a class="row row-go" href="${esc(pageHash(data.slug, data.query))}">
      <span class="row-lead" aria-hidden="true">${c.ICON.search}</span>
      <div class="row-main"><div class="row-title">${esc(c.t("mag.asIs", { q: data.query }))}</div><div class="row-meta">${esc(c.t("mag.asIsHint"))}</div></div>
      <div class="row-side">${c.ICON.arrow}</div></a>`;
  const notes = [data.wikidata_down ? c.t("mag.wikidataDown") : "", data.indexers_down ? c.t("mag.indexersDown") : ""].filter(Boolean);
  return `<section class="section" aria-label="${esc(c.t("home.results"))}">
      ${line ? `<p class="mag-summary">${c.ICON.check}<span>${esc(c.t("mag.onIndexers", { line }))}</span></p>` : ""}
      ${notes.map((n) => `<p class="hint">${esc(n)}</p>`).join("")}
      ${cards.length || free.length ? `<div class="covers mag-found">${[...cards, ...free].join("")}</div>` : ""}
      <div class="list mag-asis">${asIs}</div>
    </section>`;
}

/** Free magazines, folded: the three Lire knows and, for an admin, any other by its feed address. */
function freeFold(home) {
  return `<section class="section"><details class="more mag-feed">
      <summary><span>${esc(c.t("mag.freeTitle"))}</span>${c.ICON.chevron}</summary>
      <p class="note">${esc(c.t("mag.freeHint"))}</p>
      <div class="list">${home.free.map((p) => `<a class="row row-go" href="${esc(pageHash(p.ref, p.title, p.lang))}">
        <span class="row-lead" aria-hidden="true">${c.ICON.book}</span>
        <div class="row-main"><div class="row-title">${esc(p.title)}</div><div class="row-meta">${esc(c.t(p.about))}</div></div>
        <div class="row-side">${p.followed ? `<span class="tag state">${c.ICON.check}${esc(c.t("mag.following"))}</span>` : c.ICON.arrow}</div></a>`).join("")}</div>
      ${home.can_add_feed ? feedForm() : ""}
    </details></section>`;
}

function feedForm() {
  return `<h3 class="mag-feed-title">${esc(c.t("mag.feed.title"))}</h3>
      <p class="note">${esc(c.t("mag.feed.hint"))}</p>
      <form class="mag-feed-form" novalidate>
        <label class="visually-hidden" for="mag-feed-url">${esc(c.t("mag.feed.label"))}</label>
        <input class="input" id="mag-feed-url" type="url" inputmode="url" placeholder="https://…" autocomplete="off" spellcheck="false" required>
        <button class="btn" type="submit">${esc(c.t("mag.feed.check"))}</button>
      </form>
      <div class="mag-feed-out" aria-live="polite"></div>`;
}

function wireFeedFold(root) {
  const form = root.querySelector(".mag-feed-form");
  if (!form) return;
  const out = root.querySelector(".mag-feed-out");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const url = form.querySelector("input").value.trim();
    if (!url) return;
    out.innerHTML = c.loadingLine();
    try {
      const p = await c.api("/api/admin/magazines/feed/preview", { method: "POST", body: { url } });
      const range = p.count > 1 ? `, ${p.numbering !== "number" ? c.t("mag.rangeDate", { a: dateText(p.first), b: dateText(p.last) }) : c.t("mag.rangeNum", { a: p.first, b: p.last })}` : "";
      out.innerHTML = `<p class="mag-summary">${c.ICON.check}<span><strong>${esc(p.title || url)}</strong> : ${esc(c.tn(p.count, "mag.n.issue"))}${esc(range)}${p.size ? ` · ${esc(c.t("mag.about", { cadence: c.fmtSize(p.size) }))}` : ""}</span></p>
        <button class="btn btn-primary" type="button" data-feed-add ${p.count ? "" : "disabled"}>${c.ICON.down} ${esc(c.t("mag.feed.add"))}</button>`;
      out.querySelector("[data-feed-add]").addEventListener("click", async (e) => {
        e.currentTarget.disabled = true;
        try {
          const res = await c.api("/api/admin/magazines/feed", { method: "POST", body: { url, title: p.title || "" } });
          c.toast(c.t("mag.followedToast"));
          location.hash = pageHash(res.ref, p.title, res.lang);
        } catch (err) {
          if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
          e.currentTarget.disabled = false;
        }
      });
    } catch (err) {
      if (!(err instanceof c.AuthError)) out.innerHTML = `<p class="form-error">${esc(c.errText(err))}</p>`;
    }
  });
}

/* ---------- Magazine page ---------- */

const STATES = ["owned", "downloading", "planned", "expected", "missing", "dead"];

function spine(numbering, i, n) {
  const short = i.key >= DAY_KEY ? `${i.key % 100}/${Math.floor(i.key / 100) % 100}`
    : i.key >= MONTH_KEY ? new Date(Math.floor(i.key / 100), (i.key % 100) - 1, 1).toLocaleDateString(locale(), { month: "short" }) : String(i.key);
  const label = c.t("mag.spine", { issue: issueText(numbering, i.key), state: c.t(`mag.state.${i.state}`) });
  return `<li><span class="spine mag-spine" role="img" aria-label="${esc(label)}" data-state="${i.state}" data-i="${Math.min(n, 90)}" title="${esc(label)}"><span aria-hidden="true">${esc(short)}</span></span></li>`;
}

function legend(issues) {
  const n = Object.fromEntries(STATES.map((s) => [s, 0]));
  for (const i of issues) n[i.state] += 1;
  return `<div class="legend">${STATES.filter((s) => n[s]).map((s) => `<span><i data-state="${s}" aria-hidden="true"></i><b>${n[s]}</b> ${esc(c.t(`mag.state.${s}`))}</span>`).join("")}</div>`;
}

function shelf(numbering, issues, title) {
  return `<div class="shelf-wrap"><ol class="shelf mag-shelf" aria-label="${esc(title)}">${issues.map((i, n) => spine(numbering, i, n)).join("")}</ol></div>`;
}

function issuesHtml(data) {
  const numbering = data.card.numbering;
  if (!data.years.length) return c.stateHtml({ title: c.t("mag.none"), body: c.t(data.source === "free" ? "mag.noneFree" : "mag.noneHint") });
  return data.years.map((y) => `<section class="mag-year" aria-label="${esc(y.year ? String(y.year) : c.t("mag.undated"))}">
      <h3 class="mag-year-title">${esc(y.year ? String(y.year) : c.t("mag.undated"))} <small>${esc(c.tn(y.issues.length, data.parent ? "mag.n.hs" : "mag.n.issue"))}</small></h3>
      ${shelf(numbering, y.issues, y.year ? String(y.year) : c.t("mag.undated"))}</section>`).join("")
    + legend(data.years.flatMap((y) => y.issues));
}

function expectedHtml(data) {
  const e = data.expected;
  if (data.unshared) return `<p class="mag-next">${esc(c.t("mag.unshared"))}</p>`;
  if (data.quiet) return `<p class="mag-next">${esc(c.t("mag.quiet", { issue: issueText(data.card.numbering, data.quiet.key) + (data.quiet.key < MONTH_KEY && data.quiet.date ? `, ${monthText(Number(data.quiet.date.slice(0, 7).replace("-", "")))}` : "") }))}</p>`;
  if (!e) return "";
  const when = new Date(`${e.date}T12:00:00`).toLocaleDateString(locale(), { day: "numeric", month: "long", year: "numeric" });
  const d = new Date();
  const late = e.date < `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const key = late ? "mag.nextLate" : data.card.numbering === "day" ? "mag.nextDay" : data.card.numbering === "date" ? "mag.nextDated" : "mag.next";
  return `<p class="mag-next"><span class="mag-next-mark" aria-hidden="true"></span><span>${esc(c.t(key, { issue: issueText(data.card.numbering, e.key), date: when }))}</span></p>`;
}

function advancedHtml(data) {
  if (!data.can_edit) return "";
  const card = data.card;
  const cad = [0, ...CADENCES].map((d) => `<option value="${d}"${d && Math.abs(d - (card.cadence_days || 0)) <= d * 0.2 ? " selected" : ""}>${esc(d ? cadenceText(d) : c.t("mag.adv.auto"))}</option>`).join("");
  return `<details class="more mag-adv">
      <summary><span>${esc(c.t("mag.adv.title"))}</span>${c.ICON.chevron}</summary>
      <p class="note">${esc(c.t("mag.adv.hint"))}</p>
      <form class="mag-adv-form">
        <label>${esc(c.t("mag.adv.numbering"))}
          <select class="input" name="numbering"><option value="number"${card.numbering === "number" ? " selected" : ""}>${esc(c.t("mag.adv.byNumber"))}</option><option value="date"${card.numbering === "date" ? " selected" : ""}>${esc(c.t("mag.adv.byDate"))}</option><option value="day"${card.numbering === "day" ? " selected" : ""}>${esc(c.t("mag.adv.byDay"))}</option></select></label>
        <label>${esc(c.t("mag.adv.cadence"))}<select class="input" name="cadence">${cad}</select></label>
        <label>${esc(c.t("mag.adv.lang"))}
          <select class="input" name="lang">${["fr", "en"].map((l) => `<option value="${l}"${card.lang === l ? " selected" : ""}>${esc(c.t(`lang.${l}`))}</option>`).join("")}</select></label>
        <button class="btn" type="submit">${esc(c.t("mag.adv.save"))}</button>
      </form>
      ${data.feed ? `<p class="hint mag-feed-url">${esc(c.t("mag.adv.feed"))} <code>${esc(data.feed)}</code></p>` : ""}
      <p class="hint">${esc(c.t("mag.adv.folder", { folder: data.folder, library: data.shelf }))}</p>
    </details>`;
}

export async function renderMagazine(token, ref, params) {
  const q = params.get("q") || "";
  const rlang = params.get("rlang") || "";
  const refresh = params.get("refresh") === "1";
  c.setView(`<div class="page">${c.backLink()}<div class="section">${c.loadingLine()}<p class="hint">${esc(c.t("mag.loading"))}</p></div></div>`, { nav: "series" });
  const qs = new URLSearchParams({ q, rlang });
  if (refresh) qs.set("refresh", "true");
  c.keepKind("magazine");
  const data = await c.api(`/api/magazines/${enc(ref)}?${qs}`);
  if (token !== c.token()) return;
  draw(token, ref, q, data);
}

function draw(token, ref, q, data) {
  const card = data.card;
  const facts = [card.publisher, card.cadence_days ? cadenceText(card.cadence_days) : "", c.t(`mag.numbering.${card.numbering || "number"}`)].filter(Boolean).map(esc); // HTML
  const source = data.source === "free" ? c.t("mag.src.free") : c.t("mag.src.indexers");
  const follow = data.follow;
  const parent = data.parent; // the hors-série page: its magazine
  // "Récupérer les anciens (21 numéros) · 1,1 Go": this page's track only, the hors-série have their own page.
  const back = data.back.count
    ? `<button class="btn btn-secondary" type="button" data-back-issues>${c.ICON.down} <span>${esc(c.t("mag.back", { issues: c.tn(data.back.count, parent ? "mag.n.hs" : "mag.n.issue") }))}${data.back.size ? ` · ${esc(c.fmtSize(data.back.size))}` : ""}</span></button>`
    : "";
  if (parent) facts.unshift(`<a class="mag-link" href="${esc(pageHash(parent.ref, q, data.lang))}">${esc(c.t("mag.hsOf", { title: parent.title }))}</a>`);
  if (data.hs_link) { // a quiet link to the hors-série page, never a second main button
    const hs = c.tn(data.hs_link.count, "mag.n.hs");
    facts.push(`<a class="mag-link" href="${esc(pageHash(data.hs_link.ref, q, data.lang))}" aria-label="${esc(c.t("mag.hsLinkLabel", { hs }))}">${esc(hs)}</a>`);
  }
  const line = summaryLine(data.summary, card.numbering, parent ? "mag.n.hs" : "mag.n.issue");
  c.setView(`
    <div class="page">
      ${c.backLink(parent ? pageHash(parent.ref, q, data.lang) : "#/chercher?type=magazines")}
      <div class="series mag-page">
        <aside class="series-cover">
          ${coverBox(card.title, card.cover, card.logo)}
          <div class="series-actions">
            ${data.can_edit ? `<button class="btn ${follow ? "btn-follow" : "btn-primary"}" type="button" data-mag-follow aria-pressed="${Boolean(follow)}">${follow ? c.ICON.check : c.ICON.bell} <span>${esc(c.t(follow ? "mag.followingBtn" : "mag.follow"))}</span></button>` : ""}
            ${back}
            <p class="hint">${esc(c.t(follow ? "mag.followOnHint" : data.source === "free" ? "mag.followFreeHint" : "mag.followHint"))}</p>
          </div>
        </aside>
        <article>
          <header class="series-head">
            <h1 class="series-title">${esc(card.title)}</h1>
            <p class="facts">${facts.map((f) => `<span>${f}</span>`).join("")}<span class="tag">${esc(source)}</span></p>
          </header>
          ${card.about ? `<p class="series-sub">${esc(c.t(card.about))}</p>` : ""}
          ${line ? `<p class="mag-summary">${c.ICON.check}<span>${esc(line)}</span></p>` : ""}
          ${data.feed_error ? `<p class="form-error">${esc(c.t("mag.feedError"))}</p>` : ""}
          ${expectedHtml(data)}
          <section class="block" aria-labelledby="h-issues">
            <h2 class="block-title" id="h-issues">${esc(c.t("mag.issues"))}</h2>
            ${issuesHtml(data)}
          </section>
          ${parent ? "" : advancedHtml(data)}
        </article>
      </div>
    </div>`, { nav: "series" });
  c.applyStagger(c.main());
  const root = c.main();
  const reload = () => { if (token === c.token()) renderMagazine(token, ref, new URLSearchParams({ q, rlang: data.lang })).catch(() => {}); };
  root.querySelector("[data-mag-follow]")?.addEventListener("click", async (event) => {
    const btn = event.currentTarget;
    btn.disabled = true;
    try {
      if (follow) {
        await c.api(`/api/magazines/${enc(ref)}/unfollow`, { method: "POST", body: { lang: data.lang } });
        c.toast(c.t("mag.unfollowedToast"));
      } else {
        const res = await c.api(`/api/magazines/${enc(ref)}/follow`, { method: "POST", body: { lang: data.lang, query: q } });
        c.toast(c.t(res.back ? "mag.followedAllToast" : "mag.followedToast"));
      }
      reload();
    } catch (err) {
      btn.disabled = false;
      if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
    }
  });
  root.querySelector("[data-back-issues]")?.addEventListener("click", async (event) => {
    const btn = event.currentTarget;
    btn.disabled = true;
    try {
      const res = await c.api(`/api/magazines/${enc(ref)}/back`, { method: "POST", body: { lang: data.lang } });
      c.toast(c.t(res.request ? "mag.askedToast" : parent ? "mag.hsBackToast" : "mag.backToast"));
      reload();
    } catch (err) {
      btn.disabled = false;
      if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
    }
  });
  root.querySelector(".mag-adv-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const f = new FormData(event.currentTarget);
    try {
      await c.api(`/api/magazines/${enc(ref)}/corrections`, { method: "POST", body: {
        lang: data.lang, numbering: f.get("numbering"), cadence_days: Number(f.get("cadence")), magazine_lang: f.get("lang"),
      } });
      c.toast(c.t("mag.adv.saved"));
      reload();
    } catch (err) {
      if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
    }
  });
}
