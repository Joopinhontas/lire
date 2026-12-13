// Magazines (2.6.0): the Magazines search tab and the magazine page (#/magazine/<ref>). The server side is
// app/magazines.py. One obvious path: type the name, pick the magazine, Follow. What Lire inferred (numbering,
// cadence, language) can be corrected under Advanced; a free magazine can be added by its feed address.
import { lang as uiLang } from "./i18n.js?v=22";
import * as kinds from "./kinds.js?v=22";

let c; // helpers handed by app.js (init)

export function init(helpers) {
  c = helpers;
  // Every list that shows a volume number (series, wanted, activity, queue, approvals) reads an issue as
  // "#130", "03/2026" or "Hors-série 24", the same as the calendar, never "T202603".
  kinds.LABELERS.magazine = (n, ref) => (n >= 100000 ? `${String(n % 100).padStart(2, "0")}/${Math.floor(n / 100)}`
    : ref.endsWith(":hs") ? c.t("mag.hsN", { n }) : `#${n}`);
}

const esc = (v) => c.esc(v);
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

/** "#130", or "March 2026" for a dated issue. */
export function issueText(numbering, key) {
  return numbering === "date" || key >= 100000 ? monthText(key) : c.t("mag.issue", { n: key });
}

/** The one line: "38 issues found, #92 to #140, about every 2 months, in French". */
function summaryLine(s, numbering, noun = "mag.n.issue") {
  if (!s || !s.count) return "";
  const parts = [c.t("mag.found", { issues: c.tn(s.count, noun) })];
  if (s.count > 1) {
    parts.push(numbering === "date"
      ? c.t("mag.rangeDate", { a: monthText(s.first), b: monthText(s.last) })
      : c.t("mag.rangeNum", { a: s.first, b: s.last }));
  }
  if (s.cadence_days) parts.push(c.t("mag.about", { cadence: cadenceText(s.cadence_days) }));
  if (s.lang) parts.push(c.has(`mag.in.${s.lang}`) ? c.t(`mag.in.${s.lang}`) : s.lang.toUpperCase());
  if (s.hs) parts.push(c.t("mag.plusHs", { hs: c.tn(s.hs, "mag.n.hs") }));
  return parts.join(", ");
}

function coverBox(title, logo) {
  return logo
    ? `<div class="cover mag-cover"><img src="${esc(logo)}" alt="" loading="lazy" decoding="async"></div>`
    : `<div class="cover mag-cover" aria-hidden="true"><span class="mag-mast">${esc(title)}</span></div>`;
}

function freeCard(p) {
  return `<a class="cover-link mag-card" href="${esc(pageHash(p.ref, p.title, p.lang))}">
      ${coverBox(p.title)}
      <div class="cover-title">${esc(p.title)}</div>
      <div class="cover-meta">${esc(c.t(p.about))}</div>
      <div class="cover-meta mag-tags"><span class="tag">${esc(c.t("mag.free"))}</span>${p.followed ? `<span class="tag state">${c.ICON.check}${esc(c.t("mag.following"))}</span>` : ""}</div>
    </a>`;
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
      <div class="list">${home.followed.map((f) => `<a class="row row-go" href="${esc(pageHash(f.ref, f.title, f.lang))}">
        <span class="row-lead" aria-hidden="true">${c.ICON.book}</span>
        <div class="row-main"><div class="row-title">${esc(f.title)}</div><div class="row-meta">${esc(f.free ? c.t("mag.src.free") : c.t("mag.src.indexers"))}</div></div>
        <div class="row-side">${c.ICON.arrow}</div></a>`).join("")}</div></section>` : ""}
    <section class="section" aria-labelledby="h-mag-free">
      <div class="section-head"><h2 id="h-mag-free">${esc(c.t("mag.freeTitle"))}</h2></div>
      <p class="hint mag-lead">${esc(c.t("mag.freeHint"))}</p>
      <div class="rail">${home.free.map(freeCard).join("")}</div>
    </section>
    ${home.can_add_feed ? feedFold() : ""}`;
  c.applyStagger(extra);
  wireFeedFold(extra);
}

function searchResults(data) {
  const line = data.summary ? summaryLine(data.summary, data.summary.numbering) : "";
  const rows = data.candidates.map((m) => `<a class="row row-go" href="${esc(pageHash(m.ref, data.query, m.lang))}">
      <span class="row-lead" aria-hidden="true">${c.ICON.book}</span>
      <div class="row-main"><div class="row-title">${esc(m.title)}</div>
        <div class="row-meta">${esc([m.publisher, m.cadence_days ? cadenceText(m.cadence_days) : "", (m.issn || [])[0] ? `ISSN ${m.issn[0]}` : ""].filter(Boolean).join(" · "))}</div></div>
      <div class="row-side">${c.ICON.arrow}</div></a>`);
  const free = data.free.map((p) => `<a class="row row-go" href="${esc(pageHash(p.ref, p.title))}">
      <span class="row-lead" aria-hidden="true">${c.ICON.book}</span>
      <div class="row-main"><div class="row-title">${esc(p.title)}</div><div class="row-meta"><span class="tag">${esc(c.t("mag.free"))}</span></div></div>
      <div class="row-side">${c.ICON.arrow}</div></a>`);
  const asIs = `<a class="row row-go" href="${esc(pageHash(data.slug, data.query))}">
      <span class="row-lead" aria-hidden="true">${c.ICON.search}</span>
      <div class="row-main"><div class="row-title">${esc(c.t("mag.asIs", { q: data.query }))}</div><div class="row-meta">${esc(c.t("mag.asIsHint"))}</div></div>
      <div class="row-side">${c.ICON.arrow}</div></a>`;
  const notes = [data.wikidata_down ? c.t("mag.wikidataDown") : "", data.indexers_down ? c.t("mag.indexersDown") : ""].filter(Boolean);
  return `<section class="section" aria-label="${esc(c.t("home.results"))}">
      ${line ? `<p class="mag-summary">${c.ICON.check}<span>${esc(c.t("mag.onIndexers", { line }))}</span></p>` : ""}
      ${notes.map((n) => `<p class="hint">${esc(n)}</p>`).join("")}
      <div class="list">${[...free, ...rows, asIs].join("")}</div>
      ${rows.length ? `<p class="hint">${esc(c.t("mag.pickHint"))}</p>` : ""}
    </section>`;
}

function feedFold() {
  return `<section class="section"><details class="more mag-feed">
      <summary><span>${esc(c.t("mag.feed.title"))}</span>${c.ICON.chevron}</summary>
      <p class="note">${esc(c.t("mag.feed.hint"))}</p>
      <form class="mag-feed-form" novalidate>
        <label class="visually-hidden" for="mag-feed-url">${esc(c.t("mag.feed.label"))}</label>
        <input class="input" id="mag-feed-url" type="url" inputmode="url" placeholder="https://…" autocomplete="off" spellcheck="false" required>
        <button class="btn" type="submit">${esc(c.t("mag.feed.check"))}</button>
      </form>
      <div class="mag-feed-out" aria-live="polite"></div>
    </details></section>`;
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
      const range = p.count > 1 ? `, ${p.numbering === "date" ? c.t("mag.rangeDate", { a: monthText(p.first), b: monthText(p.last) }) : c.t("mag.rangeNum", { a: p.first, b: p.last })}` : "";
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
  const dated = numbering === "date" || i.key >= 100000;
  const short = dated ? new Date(Math.floor(i.key / 100), (i.key % 100) - 1, 1).toLocaleDateString(locale(), { month: "short" }) : String(i.key);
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
  if (!e) return "";
  const when = new Date(`${e.date}T12:00:00`).toLocaleDateString(locale(), { day: "numeric", month: "long", year: "numeric" });
  const d = new Date();
  const late = e.date < `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const key = late ? "mag.nextLate" : data.card.numbering === "date" ? "mag.nextDated" : "mag.next";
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
          <select class="input" name="numbering"><option value="number"${card.numbering !== "date" ? " selected" : ""}>${esc(c.t("mag.adv.byNumber"))}</option><option value="date"${card.numbering === "date" ? " selected" : ""}>${esc(c.t("mag.adv.byDate"))}</option></select></label>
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
  const data = await c.api(`/api/magazines/${enc(ref)}?${qs}`);
  if (token !== c.token()) return;
  draw(token, ref, q, data);
}

function draw(token, ref, q, data) {
  const card = data.card;
  const facts = [card.publisher, card.cadence_days ? cadenceText(card.cadence_days) : "", c.t(`mag.numbering.${card.numbering === "date" ? "date" : "number"}`)].filter(Boolean).map(esc); // HTML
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
          ${coverBox(card.title, card.logo)}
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
