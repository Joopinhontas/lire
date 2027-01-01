// The reader's year in review (#/bilan): a few full-screen cards to swipe, then a summary card saved as a PNG.
// Loaded on demand by features.js, which hands over the app helpers. Swipe = native scroll snapping; arrows,
// Home/End and Escape drive it from a keyboard; off-screen cards are inert so Tab stays on the visible one.

import { locale } from "./i18n.js?v=41";

let c = null;
const MOTION = () => !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const monthName = (m, style = "long") => new Intl.DateTimeFormat(locale(), { month: style, timeZone: "UTC" }).format(Date.UTC(2000, m - 1, 1));
const dayName = (iso) => new Intl.DateTimeFormat(locale(), { day: "numeric", month: "long", timeZone: "UTC" }).format(new Date(`${iso}T00:00:00Z`));
const svg = (path) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
const ICON = {
  prev: svg('<path d="M15 5l-7 7 7 7"/>'),
  next: svg('<path d="m9 5 7 7-7 7"/>'),
  close: svg('<path d="M6 6l12 12M18 6 6 18"/>'),
  save: svg('<path d="M12 4v11m0 0 4.5-4.5M12 15l-4.5-4.5M5 19h14"/>'),
  share: svg('<path d="M12 3v12M8 7l4-4 4 4M6 11H5a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-8a1 1 0 0 0-1-1h-1"/>'),
  again: svg('<path d="M4 11a8 8 0 1 1 2.3 5.7M4 5v6h6"/>'),
};

const cover = (s, cls = "wr-cover") => `<span class="cover ${cls}"><img src="${c.esc(s.cover)}" alt="" decoding="async"></span>`;
const count = (n, key) => `${c.num(n)} ${c.tn(n, key, false)}`; // tn alone leaves 4120 unseparated
const volumeOf = (m) => (m.volume ? c.t("wr.volume", { n: m.volume }) : "");

/** One card: a kicker, then its content. */
const card = (kind, kicker, body) => ({ kind, html: `<p class="wr-kicker">${c.esc(kicker)}</p>${body}` });

function cards(d) {
  const out = [];
  out.push(card("intro", c.t("wr.intro.kicker", { year: d.year }), `
    <h2 class="wr-title">${c.esc(c.t("wr.intro.title", { year: d.year }))}</h2>
    <p class="wr-big tnum">${c.esc(c.num(d.pages))}</p>
    <p class="wr-line">${c.esc(c.tn(d.pages, "wr.n.page", false))}</p>
    <p class="wr-note">${c.esc(c.t("wr.intro.note", { series: c.tn(d.series, "wr.n.series") }))}</p>`));

  const figure = (n, key) => `<div class="wr-fig"><dt>${c.esc(c.tn(n, key, false))}</dt><dd class="tnum">${c.esc(c.num(n))}</dd></div>`;
  out.push(card("figures", c.t("wr.figures.kicker"), `
    <h2 class="wr-title">${c.esc(c.t("wr.figures.title"))}</h2>
    <dl class="wr-figs">
      ${figure(d.volumes, "wr.n.volume")}
      ${d.chapters ? figure(d.chapters, "wr.n.chapter") : ""}
      ${figure(d.series, "wr.n.series")}
      ${figure(d.started, "wr.n.started")}
      ${figure(d.finished, "wr.n.finished")}
    </dl>`));

  const top = d.top;
  out.push(card("top", c.t("wr.top.kicker"), `
    <div class="wr-feature">
      ${cover(top, "wr-cover wr-cover-lg")}
      <div class="wr-feature-text">
        <h2 class="wr-title">${c.esc(top.name)}</h2>
        <p class="wr-line tnum">${c.esc([count(top.pages, "wr.n.page"), top.volumes ? count(top.volumes, "wr.n.volumeRead") : ""].filter(Boolean).join(" · "))}</p>
        ${d.longest ? `<p class="wr-note"><strong>${c.esc(c.t("wr.top.longest"))}</strong> ${c.esc(c.t("wr.top.longestLine", { name: d.longest.name, n: d.longest.owned }))}</p>` : ""}
      </div>
    </div>`));

  if (d.genres.length) {
    out.push(card("genres", c.t("wr.genres.kicker"), `
      <h2 class="wr-title">${c.esc(c.t("wr.genres.title", { genre: d.genres[0].name }))}</h2>
      <ol class="wr-genres">${d.genres.map((g, i) => `
        <li><span class="wr-rank tnum" aria-hidden="true">${i + 1}</span><span class="wr-genre">${c.esc(g.name)}</span>
          <span class="wr-share tnum">${c.esc(c.t("wr.genres.share", { pct: c.percent(g.share) }))}</span>
          <span class="wr-gbar" aria-hidden="true"><span data-p="${g.share / 100}"></span></span></li>`).join("")}</ol>`));
  }

  const peak = Math.max(...d.months, 1);
  const busiest = monthName(d.busiest.month);
  out.push(card("months", c.t("wr.months.kicker"), `
    <h2 class="wr-title">${c.esc(c.t("wr.months.title", { month: busiest }))}</h2>
    <p class="wr-line tnum">${c.esc(count(d.busiest.pages, "wr.n.page"))}</p>
    <div class="wr-chart" role="img" aria-label="${c.esc(c.t("wr.months.chart", { month: busiest, pages: c.num(d.busiest.pages) }))}">
      ${d.months.map((p, i) => `<div class="wr-col${i + 1 === d.busiest.month ? " is-peak" : ""}">
        ${i + 1 === d.busiest.month ? `<span class="wr-peak tnum">${c.esc(c.num(p))}</span>` : ""}
        <span class="wr-barv" data-p="${p / peak}"></span><span class="wr-m">${c.esc(monthName(i + 1, "narrow"))}</span></div>`).join("")}
    </div>`));

  const moment = (label, m) => `<li class="wr-moment">${cover(m)}<div><p class="wr-moment-label">${c.esc(label)}</p>
    <p class="wr-moment-name">${c.esc(m.name)}</p><p class="wr-moment-meta">${c.esc([volumeOf(m), dayName(m.date)].filter(Boolean).join(" · "))}</p></div></li>`;
  out.push(card("moments", c.t("wr.moments.kicker"), `
    <h2 class="wr-title">${c.esc(c.t("wr.moments.title"))}</h2>
    <ul class="wr-moments">${moment(c.t("wr.moments.first"), d.first)}${moment(c.t("wr.moments.last"), d.last)}</ul>`));

  out.push(card("summary", c.t("wr.summary.kicker"), `
    <h2 class="visually-hidden">${c.esc(c.t("wr.summary.title", { year: d.year }))}</h2>
    <figure class="wr-shot"><img alt="${c.esc(summaryText(d))}" hidden><span class="wr-shot-wait">${c.spinner}</span></figure>
    <div class="wr-actions">
      <button class="btn btn-primary" type="button" data-wr-save>${ICON.save}<span>${c.esc(c.t("wr.summary.save"))}</span></button>
      <button class="btn btn-secondary" type="button" data-wr-share hidden>${ICON.share}<span>${c.esc(c.t("wr.summary.share"))}</span></button>
      <button class="btn btn-quiet" type="button" data-wr-again>${ICON.again}<span>${c.esc(c.t("wr.summary.again"))}</span></button>
    </div>`));
  return out;
}

function summaryText(d) {
  return [c.t("wr.summary.title", { year: d.year }), count(d.pages, "wr.n.page"), count(d.volumes, "wr.n.volume"),
    c.t("wr.png.top", { name: d.top.name }), d.genres.length ? c.t("wr.png.genres", { list: d.genres.map((g) => g.name).join(", ") }) : "",
    c.t("wr.png.month", { month: monthName(d.busiest.month) })].filter(Boolean).join(". ");
}

/* ---------- PNG summary, drawn on a canvas (no dependency) ---------- */

const PAL = { bg: "#080808", raised: "#141414", line: "#2b2b2b", ink: "#f5f5f5", ink2: "#c4c4c4", ink3: "#9e9e9e", paper: "#eee7d9", signal: "#fd6940" };

function fit(ctx, text, weight, size, max) {
  let s = size;
  do { ctx.font = `${weight} ${s}px Archivo, system-ui, sans-serif`; s -= 2; } while (ctx.measureText(text).width > max && s > 18);
}

function clip(ctx, text, max) {
  if (ctx.measureText(text).width <= max) return text;
  let t = text;
  while (t.length > 1 && ctx.measureText(`${t}…`).width > max) t = t.slice(0, -1);
  return `${t.trimEnd()}…`;
}

const loadImage = (src) => new Promise((resolve) => {
  const img = new Image();
  img.onload = () => resolve(img);
  img.onerror = () => resolve(null);
  img.src = src;
});

async function drawSummary(d) {
  const W = 1080, H = 1350, P = 80;
  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext("2d");
  try { await Promise.all([document.fonts.load("800 64px Archivo"), document.fonts.load("500 32px Archivo")]); } catch { /* system font then */ }
  ctx.fillStyle = PAL.bg;
  ctx.fillRect(0, 0, W, H);
  ctx.textBaseline = "alphabetic";
  if ("fontStretch" in ctx) ctx.fontStretch = "expanded";
  // wordmark and year
  ctx.fillStyle = PAL.ink;
  ctx.font = "860 50px Archivo, system-ui, sans-serif";
  ctx.fillText("LIRE", P, P + 40);
  const markW = ctx.measureText("LIRE").width;
  ctx.fillStyle = PAL.signal;
  ctx.beginPath();
  ctx.arc(P + markW + 14, P + 32, 9, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = PAL.ink2;
  ctx.font = "600 34px Archivo, system-ui, sans-serif";
  ctx.textAlign = "right";
  ctx.fillText(c.t("wr.png.kicker", { year: d.year }), W - P, P + 38);
  ctx.textAlign = "left";
  // pages, the headline
  ctx.fillStyle = PAL.paper;
  fit(ctx, c.num(d.pages), 850, 210, W - 2 * P);
  ctx.fillText(c.num(d.pages), P - 6, 380);
  ctx.fillStyle = PAL.ink;
  ctx.font = "600 44px Archivo, system-ui, sans-serif";
  ctx.fillText(c.tn(d.pages, "wr.n.page", false), P, 446);
  // four figures
  const figs = [[d.volumes, "wr.n.volume"], [d.series, "wr.n.series"], [d.started, "wr.n.started"], [d.finished, "wr.n.finished"]];
  const colW = (W - 2 * P) / 2;
  figs.forEach(([n, key], i) => {
    const x = P + (i % 2) * colW, y = 560 + Math.floor(i / 2) * 150;
    ctx.fillStyle = PAL.line;
    ctx.fillRect(x, y - 78, colW - 24, 2);
    ctx.fillStyle = PAL.ink;
    ctx.font = "800 76px Archivo, system-ui, sans-serif";
    ctx.fillText(c.num(n), x, y + 10);
    ctx.fillStyle = PAL.ink2;
    ctx.font = "500 30px Archivo, system-ui, sans-serif";
    ctx.fillText(clip(ctx, c.tn(n, key, false), colW - 40), x, y + 52);
  });
  // series of the year, with its cover when it loads (same origin: the canvas stays exportable)
  const top = d.top;
  const img = await loadImage(top.cover);
  const y0 = 900, cw = 160, ch = 240;
  let tx = P;
  if (img) {
    const scale = Math.max(cw / img.width, ch / img.height);
    ctx.save();
    ctx.beginPath();
    ctx.roundRect ? ctx.roundRect(P, y0, cw, ch, 6) : ctx.rect(P, y0, cw, ch);
    ctx.clip();
    ctx.drawImage(img, P + (cw - img.width * scale) / 2, y0 + (ch - img.height * scale) / 2, img.width * scale, img.height * scale);
    ctx.restore();
    tx = P + cw + 40;
  }
  ctx.fillStyle = PAL.signal;
  ctx.font = "700 28px Archivo, system-ui, sans-serif";
  ctx.fillText(c.t("wr.top.kicker").toUpperCase(), tx, y0 + 40);
  ctx.fillStyle = PAL.ink;
  fit(ctx, top.name, 800, 56, W - P - tx);
  ctx.fillText(clip(ctx, top.name, W - P - tx), tx, y0 + 108);
  ctx.fillStyle = PAL.ink2;
  ctx.font = "500 32px Archivo, system-ui, sans-serif";
  ctx.fillText(count(top.pages, "wr.n.page"), tx, y0 + 158);
  // genres and busiest month
  ctx.font = "500 32px Archivo, system-ui, sans-serif";
  const lines = [d.genres.length ? c.t("wr.png.genres", { list: d.genres.map((g) => g.name).join(" · ") }) : "",
    c.t("wr.png.month", { month: monthName(d.busiest.month) })].filter(Boolean);
  lines.forEach((line, i) => {
    ctx.fillStyle = i ? PAL.ink2 : PAL.ink;
    ctx.fillText(clip(ctx, line, W - 2 * P), P, 1210 + i * 50);
  });
  return new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
}

/* ---------- The deck ---------- */

const yearLinks = (span, year) => `<nav class="seg wr-years" aria-label="${c.esc(c.t("wr.years"))}">${span.allowed.slice().reverse().map((y) =>
  `<a href="#/bilan?y=${y}"${y === year ? ' aria-current="page"' : ""}>${y}</a>`).join("")}</nav>`;

function shell(year, span, inner) {
  return `<div class="page wr-page"><section class="wr" id="wr" tabindex="-1" aria-label="${c.esc(c.t("wr.title", { year }))}">
    <header class="wr-head">
      <span class="wordmark wr-mark" aria-hidden="true">lire<span class="wordmark-dot"></span></span>
      ${span ? yearLinks(span, year) : ""}
      <a class="btn btn-icon btn-quiet wr-close" href="#/" data-back aria-label="${c.esc(c.t("common.close"))}">${ICON.close}</a>
    </header>${inner}</section></div>`;
}

const view = (html) => {
  c.setView(html, { nav: "library" });
  document.getElementById("topbar").hidden = true; // full screen: setView shows the bars again on the next route
  document.getElementById("tabbar").hidden = true;
};

export async function render(token, params, helpers) {
  c = helpers;
  const asked = Number(params.get("y")) || 0;
  view(shell(asked || new Date().getFullYear(), null, `<div class="wr-solo">${c.loadingLine()}</div>`));
  let d;
  try {
    d = await c.api(`/api/wrapped${asked ? `?year=${asked}` : ""}`);
  } catch (err) {
    if (err instanceof c.AuthError || token !== c.token()) return;
    view(shell(asked, null, `<div class="wr-solo">${c.esc(c.errText(err))}</div>`));
    return;
  }
  if (token !== c.token()) return;
  const year = d.year || asked || d.years.default;
  if (!d.available || d.empty) {
    const silent = /komga/.test(d.reason) ? "Komga" : /kavita/.test(d.reason) ? "Kavita" : "";
    const why = !d.available ? (/^no_(kavita|komga)$/.test(d.reason) ? "wr.noKavita" : "wr.down") : "wr.empty";
    view(shell(year, d.years, `<div class="wr-solo">${c.stateHtml({ title: c.t(`${why}.title`, { year }), body: c.t(`${why}.body`, { year, ...(silent && { reader: silent }) }),
      actions: `<a class="btn btn-secondary" href="#/">${c.esc(c.t("wr.toLibrary"))}</a>` })}</div>`));
    document.getElementById("wr").focus();
    return;
  }
  const list = cards(d);
  view(shell(year, d.years, `
    <div class="wr-progress" aria-hidden="true">${list.map(() => "<span></span>").join("")}</div>
    <div class="wr-track" id="wr-track">${list.map((k, i) => `
      <section class="wr-card" data-kind="${k.kind}" role="group" aria-roledescription="${c.esc(c.t("wr.slide"))}" aria-label="${c.esc(c.t("wr.slideOf", { n: i + 1, total: list.length }))}">
        <div class="wr-card-in">${k.html}</div></section>`).join("")}</div>
    <footer class="wr-foot">
      <button class="btn btn-icon btn-secondary" type="button" data-wr-prev aria-label="${c.esc(c.t("wr.prev"))}">${ICON.prev}</button>
      <p class="wr-count tnum" aria-live="polite"></p>
      <button class="btn btn-icon btn-secondary" type="button" data-wr-next aria-label="${c.esc(c.t("wr.next"))}">${ICON.next}</button>
    </footer>`));
  c.applyStagger(document.getElementById("wr")); // --p from data-p: the CSP refuses inline styles
  deck(d, list.length);
}

function deck(d, total) {
  const root = document.getElementById("wr");
  const track = document.getElementById("wr-track");
  const slides = [...track.children];
  const bars = [...root.querySelectorAll(".wr-progress span")];
  const count = root.querySelector(".wr-count");
  const prev = root.querySelector("[data-wr-prev]");
  const next = root.querySelector("[data-wr-next]");
  let at = -1;
  let png = null;

  function show(i) {
    if (i === at) return;
    at = i;
    slides.forEach((s, j) => { s.inert = j !== i; s.classList.toggle("is-on", j === i); });
    bars.forEach((b, j) => b.toggleAttribute("data-done", j <= i));
    count.textContent = c.t("wr.slideOf", { n: i + 1, total });
    prev.disabled = i === 0;
    next.disabled = i === total - 1;
    if (slides[i].dataset.kind === "summary") summary();
  }

  const go = (i) => {
    const j = Math.max(0, Math.min(total - 1, i));
    track.scrollTo({ left: j * track.clientWidth, behavior: MOTION() ? "smooth" : "auto" });
    show(j);
  };

  async function summary() {
    if (png) return;
    png = drawSummary(d);
    const blob = await png;
    const fig = root.querySelector(".wr-shot");
    const img = fig?.querySelector("img");
    if (!img || !blob) return;
    img.src = await new Promise((ok) => { const r = new FileReader(); r.onload = () => ok(r.result); r.readAsDataURL(blob); }); // data: passes the CSP, blob: does not
    img.hidden = false;
    fig.querySelector(".wr-shot-wait")?.remove();
    const file = new File([blob], `lire-${d.year}.png`, { type: "image/png" });
    const share = root.querySelector("[data-wr-share]");
    if (navigator.canShare?.({ files: [file] })) share.hidden = false;
    share.onclick = () => navigator.share({ files: [file], title: c.t("wr.summary.title", { year: d.year }) }).catch(() => {});
    root.querySelector("[data-wr-save]").onclick = () => {
      const a = document.createElement("a");
      a.href = img.src;
      a.download = file.name;
      document.body.append(a);
      a.click();
      a.remove();
    };
  }

  let ticking = false;
  track.addEventListener("scroll", () => {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(() => { ticking = false; show(Math.round(track.scrollLeft / Math.max(1, track.clientWidth))); });
  }, { passive: true });
  const onResize = () => (track.isConnected ? track.scrollTo({ left: at * track.clientWidth }) : window.removeEventListener("resize", onResize));
  window.addEventListener("resize", onResize, { passive: true });
  prev.addEventListener("click", () => go(at - 1));
  next.addEventListener("click", () => go(at + 1));
  root.querySelector("[data-wr-again]")?.addEventListener("click", () => { go(0); root.focus(); });
  root.addEventListener("keydown", (event) => {
    if (event.target.closest("input, textarea, select")) return;
    const step = { ArrowRight: 1, ArrowDown: 1, PageDown: 1, ArrowLeft: -1, ArrowUp: -1, PageUp: -1 }[event.key];
    if (step) { event.preventDefault(); go(at + step); }
    else if (event.key === "Home") { event.preventDefault(); go(0); }
    else if (event.key === "End") { event.preventDefault(); go(total - 1); }
    else if (event.key === "Escape") root.querySelector(".wr-close").click();
  });
  show(0);
  root.focus();
}
