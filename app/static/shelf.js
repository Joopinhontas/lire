// The three places where books stand on a shelf (rayon.js draws it):
//   drawNow      the library page, "Continue": what this person is reading or listening to
//   render       #/etagere/<id>: a series of the library, its real volumes, what is missing around them
//   SeriesShelf  the volumes of a series page, while indexers answer and downloads move
import * as kinds from "./kinds.js?v=41";
import { menu } from "./pop.js?v=41";
import { Rayon, glowOf, land, light, stripOf, takeOff } from "./rayon.js?v=41";

let c = null; // helpers from app.js: api, esc, t, tn, toast, ...
let shown = null; // the shelf on screen, stopped when the page changes

const svg = (body, width = 1.8) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
export const ICON = {
  more: svg('<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>', 2),
  page: svg('<path d="M6 3.5h8.5L19 8v12.5H6zM14 3.5V8.5h5"/><path d="M9.5 13h6M9.5 16.5h4"/>'),
  first: svg('<path d="M6 5v14M19 5l-9 7 9 7z"/>'),
  sliders: svg('<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>'),
  undo: svg('<path d="M4 12a8 8 0 1 0 2.3-5.7M4 4v4h4"/>'),
};

export function init(helpers) {
  c = helpers;
  // Back from the reader with the browser's own copy of the page: the book opened on the way out is closed again.
  window.addEventListener("pageshow", (e) => { if (e.persisted) shown?.closeBook(); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) shown?.closeBook(); });
  document.addEventListener("click", (e) => { // a card of the library: its cover flies to the shelf
    const card = e.target.closest("a[data-fly]");
    if (card && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.button) takeOff(card.querySelector(".cover") || card);
  }, true);
}

/** The page changes: the shelf on screen stops, the lights go out unless the next page turns them on. */
export function leave() {
  shown?.destroy();
  shown = null;
}

const put = (root, items, opts) => {
  shown?.destroy();
  shown = new Rayon(root, items, opts);
  return shown;
};

export const href = (id, kind) => `#/etagere/${encodeURIComponent(id)}${kind && kind !== kinds.DEFAULT ? `?kind=${encodeURIComponent(kind)}` : ""}`;

/** The book opens while the server says where to go; a refusal closes it again. */
async function read(rayon, i, goTo) {
  if (rayon.reading) return;
  rayon.reading = true;
  try {
    const opened = rayon.openBook(i);
    const url = await goTo();
    await opened;
    if (url) await c.goReader(url);
  } catch (err) {
    rayon.closeBook();
    if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
  } finally {
    rayon.reading = false;
  }
}

const openAt = (id, volumeId, page) => async () => (await c.api(`/api/library/${encodeURIComponent(id)}/open`, { method: "POST", body: { volumeId, page } })).url;

/* ---------- Library: what is being read ---------- */

const when = (v) => (typeof v === "number" ? v * 1000 : Date.parse(v || "") || 0);
let lastDeck = null; // kept for this visit: coming back to the library shows it at once

/** One list from the two answers: what is under way, and the series whose last volume is finished. */
function deckOf(reading, finished) {
  const by = new Map(reading.map((s) => [`${s.listen ? "a" : ""}${s.id}`, { ...s }]));
  for (const s of finished) by.set(String(s.id), { ...by.get(String(s.id)), ...s });
  return [...by.values()].sort((a, b) => when(b.at) - when(a.at));
}

function deckItem(s) {
  const pr = s.progress || {};
  if (s.listen) {
    const left = s.seconds_left ? c.t("bk.listenLeft", { time: c.listenTime(s.seconds_left) }) : "";
    return { s, where: [c.t("bk.audiobook"), left].filter(Boolean).join(" · "), p: s.ratio || 0, verb: c.t("bk.listen"), icon: c.ICON.headphones, front: s.cover };
  }
  const front = s.next?.cover || pr.cover || s.cover;
  const numbered = !kinds.isSingle(s.kind) && !kinds.LABELERS[s.kind];
  if (s.next) {
    return { s, front, where: s.finished && numbered ? c.t("sh.ended", { n: s.finished }) : c.t("progress.done"), p: null, verb: numbered ? c.t("feat.next.open", { n: s.next.number }) : c.t("sh.readThis") };
  }
  if (s.finished !== undefined) { // everything here is read, something is missing
    const gone = s.missing?.length ? c.tn(s.missing.length, "feat.n.missing") : "";
    const done = s.finished && numbered ? c.t("sh.ended", { n: s.finished }) : c.t("progress.done");
    return { s, front, where: [done, gone].filter(Boolean).join(" · "), p: null, verb: s.complete ? c.t("feat.next.complete") : c.t("sh.all"), icon: s.complete ? c.ICON.search : c.ICON.books, quiet: true };
  }
  if (!pr.page) return { s, front, where: pr.volume && numbered ? c.t("detail.volumeN", { n: pr.volume }) : c.t("progress.new"), p: null, verb: pr.volume && numbered ? c.t("sh.start", { n: pr.volume }) : c.t("detail.start") };
  return { s, front, where: pr.volume && numbered ? c.t("sh.pageVol", { v: pr.volume, page: pr.page, pages: pr.pages }) : c.t("sh.page", { page: pr.page, pages: pr.pages }),
    p: pr.pages ? Math.min(1, pr.page / pr.pages) : 0, verb: c.t("sh.resume") };
}

/** Fill the library's "Continue" shelf. `box` is hidden when there is nothing to pick up; onSize(n) is told. */
export async function drawNow(token, box, onSize = () => {}) {
  let deck = [];
  let first = true;
  let rayon = null;
  const text = box.querySelector(".now-text");
  const ray = box.querySelector(".now-ray");
  const same = (a, b) => a.length === b.length && a.every((x, i) => x.s.id === b[i].s.id && x.where === b[i].where && x.front === b[i].front);

  function go(i) {
    const { s } = deck[i];
    if (s.listen) return window.open(s.url, "_blank", "noopener");
    if (s.next) return read(rayon, i, openAt(s.id, s.next.volumeId, 1));
    if (s.finished !== undefined) return void (location.hash = s.complete || href(s.id, s.kind));
    if (s.progress?.read_url) return read(rayon, i, async () => s.progress.read_url);
    location.hash = href(s.id, s.kind);
  }

  function more(i, anchor) {
    const { s } = deck[i];
    menu(anchor, [
      s.listen ? null : { label: c.t("sh.all"), icon: c.ICON.books, href: href(s.id, s.kind) },
      s.complete ? { label: c.t("feat.next.complete"), note: s.missing?.length ? c.tn(s.missing.length, "feat.n.missing") : "", icon: c.ICON.search, href: s.complete } : null,
      { label: c.t("sh.remove"), icon: c.ICON.x, run: async () => {
        if (!(await c.resetProgress(s.id, s.name))) return;
        lastDeck = (lastDeck || []).filter((x) => x.s.id !== s.id);
        show(lastDeck);
      } },
    ].filter(Boolean));
  }

  function tell(i) {
    const it = deck[i];
    light(glowOf(it.front) || it.front);
    text.innerHTML = `<div class="swap">
      <h2 class="now-title" id="h-now">${c.esc(it.s.name)}</h2>
      <p class="where tnum">${c.esc(it.where)}</p>
      ${it.p == null ? "" : `<div class="line" aria-hidden="true"><i data-p="${it.p.toFixed(3)}"></i></div>`}
      <div class="now-acts"><button class="btn ${it.quiet ? "btn-secondary" : "btn-primary"}" type="button" data-now-go>${it.icon || ""}<span>${c.esc(it.verb)}</span></button>
        ${it.s.listen ? "" : `<button class="btn btn-icon round" type="button" data-now-more aria-haspopup="menu" aria-label="${c.esc(c.t("sh.more"))}">${ICON.more}</button>`}</div></div>`;
    c.applyStagger(text);
    text.querySelector("[data-now-go]").addEventListener("click", () => go(i));
    text.querySelector("[data-now-more]")?.addEventListener("click", (e) => more(i, e.currentTarget));
  }

  function show(items) {
    if (token !== c.token()) return;
    const keep = deck[rayon?.focus]?.s.id;
    if (!first && same(items, deck)) return;
    deck = items;
    box.hidden = !items.length;
    onSize(items.length);
    if (!items.length) return light("");
    const books = items.map((it) => ({ front: it.front, strip: stripOf(it.front), slice: it.s.cover, title: it.s.name, label: `${it.s.name}, ${it.where}` }));
    const at = Math.max(0, items.findIndex((it) => it.s.id === keep));
    rayon = put(ray, books, { mode: items.length > 1 ? "loop" : "clamp", start: at, spread: first, onFocus: tell, onOpen: go });
    first = false;
  }

  if (lastDeck?.length) show(lastDeck);
  const [reading, finished] = [c.api("/api/continue"), c.api("/api/resume")];
  finished.catch(() => {});
  let mine = [];
  try { mine = (await reading).series; } catch { /* a bonus: the library below reports its own errors */ }
  if (token !== c.token()) return;
  if (mine.length && !lastDeck?.length) show(deckOf(mine, []).map(deckItem));
  let ended = [];
  try { ended = (await finished).series; } catch { /* same */ }
  if (token !== c.token()) return;
  lastDeck = deckOf(mine, ended).map(deckItem);
  show(lastDeck);
}

/** Another reader, another account: what was being read is not this person's any more. */
export const forget = () => { lastDeck = null; };

/* ---------- A series of the library: #/etagere/<id>?kind=... ---------- */

const known = new Map(); // cards of the library just seen: the page shows the cover and the title at once
export const remember = (series, kind) => series.forEach((s) => known.set(String(s.id), { name: s.name, cover: s.cover, kind, lang: s.lang, volume: s.progress?.volume }));

const isRead = (v) => Boolean(v.pages) && v.read >= v.pages;
const isOpen = (v) => v.read > 0 && !isRead(v);

export function volumeName(v) {
  // Kavita files loose chapters and specials under negative or zero volume numbers (-100000): call them specials.
  const special = !v.name || (/^-?\d+$/.test(v.name) && Number(v.name) <= 0);
  return v.number !== null && v.number > 0 ? c.t("detail.volumeN", { n: v.number }) : special ? c.t("detail.special") : v.name;
}

const nameOf = (v, kind, title) => (kinds.isSingle(kind) ? title : kinds.volumeLabel(kind, v.number) ?? volumeName(v));
const GAP = { missing: "miss", unmonitored: "miss", unreleased: "soon", downloading: "dl", paper: "paper" };

function gapText(g, followed) {
  if (g.state === "unreleased" && g.date) return c.t("sh.gap.unreleasedOn", { date: c.fmtDay(g.date) });
  return c.t(`sh.gap.${g.state === "missing" && followed ? "missingFollowed" : g.state}`);
}

/** The key under a shelf, with how many books of each: only the states on it. */
function legend(states) {
  const list = ["own", "read", "paper", "dl", "plan", "miss", "soon", "dead"].map((s) => [s, states.filter((x) => x === s).length]).filter(([, n]) => n);
  return states.length < 2 ? "" : list.map(([s, n]) => `<li><i data-state="${s}" aria-hidden="true"></i><span><b>${n}</b> ${c.esc(c.t(`sh.legend.${s}`))}</span></li>`).join("");
}

export async function render(token, id, params) {
  const card = known.get(String(id));
  const kind = kinds.kindOf(params.get("kind") || card?.kind);
  c.setView(`<div class="page serie-page">
      ${c.backLink(`#/${kinds.get(kind).type ? `?type=${kinds.get(kind).type}` : ""}`)}
      <header class="serie-head"><h1 class="series-title" id="et-title">${c.esc(card?.name || c.t("common.loading"))}</h1><p class="facts" id="et-facts"></p></header>
      <div class="serie-ray" id="et-ray" role="group" aria-label="${c.esc(c.t("sh.shelfOf", { name: card?.name || "" }))}"></div>
      <div id="et-error"></div>
      <div class="tome"><div class="tome-text" id="et-tome"></div><div class="tome-acts" id="et-acts"></div></div>
      <div id="et-pages" hidden></div>
      <ul class="legend-books" id="et-legend" aria-label="${c.esc(c.t("sh.legend"))}"></ul>
      <div class="serie-synopsis" id="et-synopsis"></div>
    </div>`, { nav: "library" });
  const $ = (name) => document.getElementById(`et-${name}`);
  let details = null;
  let books = []; // one per volume, owned or not: { v } or { gap }
  let cur = -1;
  let moved = false;
  light(glowOf(card?.cover));
  const rayon = put($("ray"), [{ state: card ? "own" : "wait", front: card?.cover, slice: card?.cover, label: card?.name || "", title: card?.name }],
    { spread: false, onFocus: (i) => { cur = i; if (books.length) tell(); }, onOpen: () => primary() });
  land(rayon);

  const missing = () => books.filter((b) => b.gap && ["missing", "unmonitored"].includes(b.gap.state));
  const sources = () => (details?.find ? kinds.seriesHref(kind, details.find.ref, { q: details.find.q || details.name, rlang: details.lang }, details.name) : "");
  const title = () => details?.name || card?.name || "";

  function item(b, i, all) {
    const slice = card?.cover || details?.cover;
    if (b.gap) {
      const n = kinds.volumeLabel(kind, b.gap.n) ?? b.gap.n;
      return { state: GAP[b.gap.state] || "miss", p: 0.35, slice, num: n, title: title(), plate: n, label: `${c.t("detail.volumeN", { n })}, ${gapText(b.gap, details?.follow)}` };
    }
    const { v } = b;
    const alone = kinds.isSingle(kind) || (all.length === 1 && !(v.number > 0));
    const num = alone ? "" : kinds.LABELERS[kind] ? kinds.volumeLabel(kind, v.number) : v.number > 0 ? v.number : "HS";
    return { state: "own", front: v.cover, strip: v.strip || stripOf(v.cover), slice, num, title: title(), read: isRead(v), mark: isOpen(v), label: `${nameOf(v, kind, title())}, ${stateText(v)}` };
  }

  const stateText = (v) => (isRead(v) ? c.t("sh.read") : isOpen(v) ? c.t("sh.page", { page: v.read, pages: v.pages }) : `${c.t("sh.unread")}${v.pages ? ` · ${c.tn(v.pages, "n.page")}` : ""}`);

  /** The volume this person is at: the one under way, else the first not read after the last one read, else the first. */
  function here(vols) {
    const open = vols.findLastIndex?.((v) => isOpen(v)) ?? -1;
    if (open >= 0) return open;
    const last = vols.reduce((k, v, i) => (isRead(v) ? i : k), -1);
    return last + 1 < vols.length ? last + 1 : 0;
  }

  function primary() {
    const b = books[cur];
    if (!b) return;
    if (b.v) return read(rayon, cur, openAt(id, b.v.volumeId, isOpen(b.v) ? b.v.read + 1 : 1));
    if (sources()) location.hash = sources();
    else c.toast(c.t("sh.notHere"));
  }

  function tell() {
    const b = books[cur];
    $("pages").hidden = true;
    const name = b.v ? nameOf(b.v, kind, title()) : kinds.volumeLabel(kind, b.gap.n) ?? c.t("detail.volumeN", { n: b.gap.n });
    $("tome").innerHTML = `<div class="swap"><h2>${c.esc(name)}</h2><p class="tnum">${c.esc(b.v ? stateText(b.v) : gapText(b.gap, details?.follow))}</p></div>`;
    const lost = missing().length;
    const verb = b.v ? c.t(isOpen(b.v) ? "sh.resume" : isRead(b.v) ? "sh.again" : "sh.readThis") : lost && sources() ? (lost === 1 ? c.t("sh.find1") : c.t("sh.find", { n: lost })) : "";
    $("acts").innerHTML = `${verb ? `<button class="btn btn-primary" type="button" data-go>${b.v ? c.ICON.book : c.ICON.search}<span>${c.esc(verb)}</span></button>` : ""}
      <button class="btn btn-icon round" type="button" data-more aria-haspopup="menu" aria-label="${c.esc(c.t("sh.more"))}">${ICON.more}</button>`;
    $("acts").querySelector("[data-go]")?.addEventListener("click", primary);
    $("acts").querySelector("[data-more]").addEventListener("click", (e) => more(e.currentTarget));
  }

  function more(anchor) {
    const { v } = books[cur], d = details;
    const list = [
      v && v.pages > 1 ? { label: c.t("sh.pick"), icon: ICON.page, run: () => pick(v) } : null,
      v && isOpen(v) ? { label: c.t("sh.fromStart"), icon: ICON.first, run: () => read(rayon, cur, openAt(id, v.volumeId, 1)) } : null,
      d?.listen ? { label: c.t("bk.listenAudio"), icon: c.ICON.headphones, href: d.listen.url, external: true } : null,
      sources() ? { label: c.t(kinds.isSingle(kind) ? "sh.sourcesOne" : "sh.sources"), icon: c.ICON.search, href: sources() } : null,
      d?.follow ? { label: c.t("sh.follow"), icon: ICON.sliders, href: `#/series/${d.follow.id}` } : null,
      d?.url ? { label: c.t("detail.kavita", c.inReader(kind)), icon: c.ICON.open, href: d.url } : null,
      d && d.progress.status !== "new" ? { label: c.t("progress.resetShort"), icon: ICON.undo, run: async () => { if (await c.resetProgress(id, d.name)) { forget(); c.route(); } } } : null,
      d && c.me.role === "admin" ? { label: c.t("sh.delete"), icon: c.ICON.trash, danger: true, run: remove } : null,
    ].filter(Boolean);
    if (list.length) menu(anchor, list);
  }

  async function remove() {
    if (!(await c.deleteSeries({ id, kind, lang: card?.lang || details.lang || "", name: details.name }))) return;
    forget();
    location.hash = `#/${kinds.get(kind).type ? `?type=${kinds.get(kind).type}` : ""}`;
  }

  /** Start at any page: a slider under the volume, only when asked for. */
  function pick(v) {
    const box = $("pages"), start = isOpen(v) ? v.read + 1 : 1;
    box.innerHTML = `<div class="stepper">
        <button class="btn btn-icon btn-secondary" type="button" data-step="-1" aria-label="${c.esc(c.t("detail.prevPage"))}">${c.ICON.minus}</button>
        <input type="range" min="1" max="${v.pages}" value="${start}" step="1" aria-label="${c.esc(c.t("sh.pickHint"))}">
        <button class="btn btn-icon btn-secondary" type="button" data-step="1" aria-label="${c.esc(c.t("detail.nextPage"))}">${c.ICON.plus}</button></div>
      <button class="btn btn-secondary" type="button" data-from>${c.ICON.book}<span></span></button>`;
    box.hidden = false;
    const range = box.querySelector("input");
    const sync = () => { box.querySelector("[data-from] span").textContent = c.t("detail.readFrom", { n: range.value }); };
    sync();
    range.addEventListener("input", sync);
    box.querySelectorAll("[data-step]").forEach((b) => b.addEventListener("click", () => { range.value = String(Number(range.value) + Number(b.dataset.step)); sync(); }));
    box.querySelector("[data-from]").addEventListener("click", () => read(rayon, cur, openAt(id, v.volumeId, Number(range.value))));
    range.focus();
  }

  function draw(spread) {
    const keep = moved || !spread ? books[cur] : null;
    const all = [...vols.map((v) => ({ v })), ...(details?.gaps || []).map((gap) => ({ gap }))];
    const rank = (b) => (b.gap ? b.gap.n : b.v.number > 0 ? b.v.number : 1e9);
    all.sort((a, b) => rank(a) - rank(b)); // stable: specials keep the reader's order, after the volumes
    const at = keep ? all.findIndex((b) => (keep.v ? b.v === keep.v : b.gap?.n === keep.gap.n)) : all.findIndex((b) => b.v === vols[here(vols)]);
    books = all;
    cur = Math.max(0, at);
    rayon.replace(all.map(item), cur, { spread });
    tell();
    $("legend").innerHTML = legend(all.map((b) => (b.gap ? GAP[b.gap.state] || "miss" : isRead(b.v) ? "read" : "own")));
  }

  function describe() {
    const d = details;
    $("title").textContent = d.title;
    $("ray").setAttribute("aria-label", c.t("sh.shelfOf", { name: d.title }));
    const count = kinds.isSingle(kind) ? null : c.tn(vols.length, kinds.LABELERS[kind] ? "mag.n.issue" : "n.volume");
    const facts = [d.title !== d.name ? d.name : null, d.authors?.join(", "), d.year, d.status ? c.t(`status.${d.status}`) : null, count].filter(Boolean);
    $("facts").innerHTML = facts.map((f) => `<span>${c.esc(f)}</span>`).join("");
    if (d.synopsis) {
      $("synopsis").innerHTML = c.synopsisHtml(d.synopsis, d.synopsis_lang, d.translating);
      c.wireSynopsis($("synopsis"));
      if (d.translating) c.followTranslation(token, $("synopsis"), fetchDetails);
    }
  }

  /** The server is looking for the printed spines in the files (once per series): they replace the drawn ones. */
  async function spines(tries = 20) {
    await new Promise((done) => setTimeout(done, 3000));
    if (token !== c.token() || !tries) return;
    let data;
    try { data = await c.api(`/api/library/${encodeURIComponent(id)}/volumes`); } catch { return; }
    if (token !== c.token()) return;
    if (data.looking) return spines(tries - 1);
    if (!data.volumes[0]?.strip?.real || rayon.drag || rayon.reading) return;
    const found = new Map(data.volumes.map((v) => [v.volumeId, v.strip]));
    vols.forEach((v) => { v.strip = found.get(v.volumeId); });
    draw(false);
  }

  let vols = [];
  const fetchDetails = () => c.api(`/api/library/${encodeURIComponent(id)}/details?kind=${encodeURIComponent(kind)}`);
  const about = fetchDetails();
  about.catch(() => {});
  try {
    const got = await c.api(`/api/library/${encodeURIComponent(id)}/volumes`);
    vols = got.volumes;
    if (got.looking) spines();
  } catch (err) {
    if (err instanceof c.AuthError || token !== c.token()) return;
    c.showError($("error"), err, () => c.route());
    return;
  }
  if (token !== c.token()) return;
  if (vols.length) {
    draw(true);
    rayon.root.addEventListener("pointerdown", () => { moved = true; }, { once: true });
    rayon.root.addEventListener("keydown", () => { moved = true; }, { once: true });
  }
  try {
    details = await about;
  } catch (err) {
    if (err instanceof c.AuthError || token !== c.token()) return;
    if (!card) c.showError($("error"), err, () => c.route(), { compact: true });
    return;
  }
  if (token !== c.token()) return;
  if (!card) light(glowOf(details.cover));
  describe();
  if (details.anilist_id) c.related($("title").closest(".page"), details.anilist_id);
  if (!books.length || details.gaps.length || !card) { if (vols.length || details.gaps.length) draw(!books.length); }
  else tell();
}

/* ---------- The volumes of a series page ---------- */

const STATE = { owned: "own", paper: "paper", downloading: "dl", planned: "plan", missing: "miss", dead: "dead" };
const TEXT = { own: "sh.on", paper: "sh.gap.paper", dl: "sh.gap.downloading", plan: "sh.planned", miss: "sh.missing", dead: "sh.dead", wait: "sh.wait" };

export class SeriesShelf {
  /** Blank volumes while the server answers. root: the shelf's box; title: written on the spines; label(n, state, p): what a book is called;
   * awaits(n): whether it is downloaded and waits for its files. */
  constructor(token, root, { cover, title, count, label, awaits }) {
    Object.assign(this, { token, cover, title, count, label, awaits, box: null });
    this.covers = new Map(); // number -> the reader's volume, once the series is known to the library
    this.library = null;
    this.waiting = true;
    this.rayon = put(root, this.ghosts(), { onFocus: () => this.tell(), onOpen: () => this.open() });
    light(glowOf(cover));
    land(this.rayon);
  }

  ghosts() {
    const n = Math.min(Math.max(this.count || 12, 1), 40);
    return Array.from({ length: n }, (_, i) => this.item({ n: i + 1, state: "wait" }, i, n));
  }

  /** The page around the shelf is drawn. box: { tome, legend }, the elements that speak for the book pulled out. */
  ready(cover, title, box) {
    this.box = box;
    if (cover === this.cover && title === this.title) return;
    Object.assign(this, { cover, title });
    light(glowOf(cover));
    if (this.waiting) this.rayon.replace(this.ghosts(), this.rayon.focus);
  }

  item(s, i, n, p = 1) {
    const state = STATE[s.state] || "wait", v = this.covers.get(s.n);
    const small = this.cover?.replace("/cover/large/", "/cover/medium/");
    return { n: s.n, state, p, front: v?.cover || this.cover, strip: v && (v.strip || stripOf(v.cover)), slice: small, num: s.n, title: state === "wait" ? "" : this.title, plate: v || state === "wait" || n < 2 ? "" : s.n,
      read: v && isRead(v), mark: v && isOpen(v), label: state === "wait" ? c.t("sh.wait") : this.name(s, p), was: s.state, both: this.both(s) };
  }

  /** Owned on paper as well as here, or on its way here: words say so, the book keeps the look of its file. */
  both(s) {
    return Boolean(s.paper) && s.state !== "paper";
  }

  name(s, p) {
    return `${this.label(s.n, s.state, p)}${this.both(s) ? `, ${c.t("sh.alsoPaper")}` : ""}`;
  }

  /** New results: only what changed moves. Books are put back only when their number changes. */
  update(shelf, progress, running) {
    this.shelf = shelf;
    const p = (s) => (s.state === "downloading" ? progress.get(s.n) ?? 0 : 1);
    if (!shelf.length) {
      if (!running && this.waiting) {
        this.waiting = false;
        this.rayon.replace([{ state: "own", front: this.cover, slice: this.cover, label: "", title: this.title }], 0);
        this.tell();
      }
      return this.legend();
    }
    const now = this.rayon.items;
    if (this.waiting || now.length !== shelf.length) {
      const first = this.waiting && !this.touched ? Math.max(0, shelf.findIndex((s) => s.state !== "owned")) : this.rayon.focus;
      this.waiting = false;
      this.rayon.replace(shelf.map((s, i) => this.item(s, i, shelf.length, p(s))), first);
    } else {
      shelf.forEach((s, i) => { if (now[i].was !== s.state || now[i].both !== this.both(s) || s.state === "downloading") this.set(i, s, p(s)); });
    }
    this.tell();
    this.legend();
  }

  set(i, s, p) {
    Object.assign(this.rayon.items[i], { was: s.state, both: this.both(s) });
    this.rayon.setState(i, STATE[s.state], p, this.name(s, p));
  }

  /** Live progress of the volumes on the way. */
  progress(of) {
    this.rayon.items.forEach((it, i) => { if (it.was === "downloading") this.set(i, this.shelf[i], of(it.n)); });
    this.tell();
  }

  /** The series is in the library: its volumes get their own covers, and can be read from here. */
  async fromLibrary(id) {
    let data;
    try { data = await c.api(`/api/library/${encodeURIComponent(id)}/volumes`); } catch { return; }
    if (this.token !== c.token() || !data.volumes.length) return;
    this.library = id;
    this.covers = new Map(data.volumes.filter((v) => v.number > 0).map((v) => [v.number, v]));
    if (this.waiting || !this.shelf?.length) return;
    const keep = this.rayon.items;
    this.rayon.replace(this.shelf.map((s, i) => this.item(s, i, this.shelf.length, keep[i]?.p)), this.rayon.focus);
    this.tell();
  }

  volume() {
    const it = this.rayon?.items[this.rayon.focus];
    return it?.state === "own" ? this.covers.get(it.n) : null;
  }

  open() {
    const v = this.volume();
    if (v) read(this.rayon, this.rayon.focus, openAt(this.library, v.volumeId, isOpen(v) ? v.read + 1 : 1));
  }

  tell() {
    if (!this.rayon || !this.box) return;
    const it = this.rayon.items[this.rayon.focus];
    if (!it?.n || this.waiting) { this.box.tome.innerHTML = ""; this.said = ""; return; }
    const v = this.volume();
    const awaited = it.state === "dl" && this.awaits?.(it.n);
    const sub = awaited ? c.t("dl.status.awaiting") : v ? (isRead(v) ? c.t("sh.read") : isOpen(v) ? c.t("sh.page", { page: v.read, pages: v.pages }) : c.t("sh.on")) : `${c.t(TEXT[it.state])}${it.state === "dl" ? ` · ${c.percent(Math.floor(it.p * 100))}` : ""}`;
    const also = it.both ? ` · ${c.t("sh.alsoPaper")}` : "";
    const said = `${it.n}|${sub}${also}|${Boolean(v)}`;
    if (said === this.said) return;
    const swap = !this.said?.startsWith(`${it.n}|`);
    this.said = said;
    this.box.tome.innerHTML = `<div class="${swap ? "swap" : ""}"><h2>${c.esc(c.t("detail.volumeN", { n: it.n }))}</h2><p class="tnum">${c.esc(sub + also)}</p>
      ${v ? `<button class="btn btn-secondary btn-small" type="button" data-read>${c.ICON.book}<span>${c.esc(c.t(isOpen(v) ? "sh.resume" : isRead(v) ? "sh.again" : "sh.readVol"))}</span></button>` : ""}</div>`;
    this.box.tome.querySelector("[data-read]")?.addEventListener("click", () => this.open());
  }

  legend() {
    this.box.legend.innerHTML = legend((this.shelf || []).map((s) => STATE[s.state]));
  }
}
