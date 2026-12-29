// The shelf: books in volume, stood on their spine. The one in the middle is pulled out and turned to the reader.
// One gesture everywhere (drag, arrows, tap): resume a book on the library page, pick a volume on a series page.
//   items: { front, strip, slice, label, title, num, plate, state, p, mark, read }
//     front   cover of the book; strip: its spine, drawn by the server (both optional). A strip is an address, or its
//             place on a sheet shared by the whole series: { src, w, x, real } (background size and position, in %).
//             real: the spine of the printed book, shown as it is; the title and the number are already on it
//     slice   the series cover: the small picture of a spine without a strip, on a plain colour
//     title, num   written on every drawn spine, always at the same place
//     plate   number written on the front of a volume shown with the cover of its series
//     state   own, wait (not known yet), dl (on the way, p from 0 to 1), plan, soon, miss, dead, paper (owned as a real book)
//   mode: "loop" (the book pulled out on the left, the others follow) or "clamp" (the whole shelf, edge to edge)
// Pictures and custom properties go through the CSSOM: the page's CSP refuses inline style attributes.
const REDUCED = matchMedia("(prefers-reduced-motion: reduce)");
const FACE = 24; // angle of the book pulled out, in degrees
const lerp = (a, b, k) => a + (b - a) * k;
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const smooth = (k) => k * k * (3 - 2 * k);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const url = (src) => `url("${String(src).replace(/["\\\n]/g, encodeURIComponent)}")`;
const layers = (...list) => list.filter(Boolean).map(url).join(", ");

export class Rayon {
  constructor(root, items, { mode = "clamp", start = 0, spread = true, onFocus, onOpen } = {}) {
    Object.assign(this, { root, mode, onFocus, onOpen });
    this.v = 0;
    this.spread = spread && !REDUCED.matches ? 0 : 1; // 0: books stacked, 1: spread along the shelf
    root.classList.add("rayon");
    root.dataset.mode = mode;
    root.innerHTML = '<div class="rayon-stage"></div><div class="plank" aria-hidden="true"></div>';
    this.stage = root.firstElementChild;
    this.gestures = new AbortController();
    this.bind();
    this.ro = new ResizeObserver(() => this.measure());
    this.ro.observe(root);
    document.fonts?.ready.then(() => { if (root.isConnected && this.items) this.measure(); }); // titles were measured with another font
    this.replace(items, start);
  }

  /** Put other books on the same shelf (volumes just discovered). `spread`: they slide out from the one in front. */
  replace(items, start = this.p, { spread = false } = {}) {
    if (spread && !REDUCED.matches) this.spread = 0;
    const inside = this.stage.contains(document.activeElement);
    this.items = items;
    this.p = this.target = this.mode === "loop" ? start : clamp(start, 0, Math.max(0, items.length - 1));
    this.v = 0;
    this.focus = -1;
    this.stage.innerHTML = items.map((it, i) => this.html(it, i)).join("");
    this.els = [...this.stage.children];
    items.forEach((it, i) => {
      this.els[i].style.setProperty("--p", it.p ?? 1);
      this.els[i].style.setProperty("--len", String(it.num ?? "").length || 1);
    });
    this.measure();
    this.setFocus(this.index(Math.round(this.p)));
    if (inside) this.els[this.focus]?.focus({ preventScroll: true });
    if (this.spread < 1) this.wake();
  }

  html(it, i) {
    return `<div role="button" class="bk" data-i="${i}" data-state="${esc(it.state || "own")}"${it.read ? " data-read" : ""} tabindex="-1" aria-label="${esc(it.label)}">
      <span class="bx"><span class="ba"></span><span class="pg"></span><span class="sp"><i class="art gh"></i><i class="art"></i>${it.title && !it.strip?.real ? `<b>${esc(it.title)}</b>` : ""}${it.num && !it.strip?.real ? `<em>${esc(it.num)}</em>` : ""}</span><span class="fr"><i class="in"></i>${it.front || it.slice ? "" : `<b>${esc(it.title || it.label)}</b>`}${it.plate ? `<em>${esc(it.plate)}</em>` : ""}</span><span class="en"></span>${it.mark ? '<span class="mark" aria-hidden="true"></span>' : ""}</span></div>`;
  }

  /** The spine's picture, asked for the first time the book is on screen. */
  paint(i) {
    const el = this.els[i], it = this.items[i];
    if (el.dataset.painted) return;
    el.dataset.painted = "1";
    const strip = typeof it.strip === "string" ? it.strip && { src: it.strip, w: 100, x: 0 } : it.strip;
    for (const art of el.querySelectorAll(".art")) {
      if (!strip) {
        art.classList.add("plain");
        if (it.slice) art.style.setProperty("--slice", url(it.slice));
      } else if (strip.real) {
        Object.assign(art.style, { backgroundImage: url(strip.src), backgroundSize: `${strip.w}% 100%`, backgroundPosition: `${strip.x}% 0` });
      } else { // the picture keeps its shape whatever the size of the book, the colour under it is stretched to the foot
        Object.assign(art.style, { backgroundImage: layers(strip.src, strip.src), backgroundSize: `${strip.w}% auto, ${strip.w}% 3000%`, backgroundPosition: `${strip.x}% 0, ${strip.x}% 100%` });
      }
    }
  }

  paintFront(i) {
    const el = this.els[i], it = this.items[i];
    if (el.dataset.lit) return;
    el.dataset.lit = "1";
    if (it.front || it.slice) el.querySelector(".fr").style.backgroundImage = layers(it.front, it.slice !== it.front && it.slice);
  }

  measure() {
    const W = this.root.clientWidth, H = this.root.clientHeight;
    if (!W || !H || !this.items.length) return;
    this.W = W;
    this.H = H;
    this.h = Math.round(Math.min(H - 58, W * 0.95));
    this.w = Math.round(this.h * 0.677);
    const css = getComputedStyle(this.root);
    const min = parseFloat(css.getPropertyValue("--t-min")) || 24, thick = parseFloat(css.getPropertyValue("--t-max")) || 46;
    const max = this.items.some((it) => it.strip?.real) ? Math.min(thick, this.h * 0.085) : thick; // printed letters are not stretched
    this.pad = parseFloat(css.getPropertyValue("--rayon-pad")) || 24;
    const a = (FACE * Math.PI) / 180, face = this.w * Math.cos(a), sides = this.mode === "loop" ? 1 : 2;
    this.gap = Math.round(clamp(W * 0.022, 12, 30));
    this.t = clamp((W - face - this.gap * 3 - this.pad * sides) / Math.max(1, this.items.length - 1), min, max);
    this.open = face + this.t * Math.sin(a) + this.gap * 2;
    for (const [k, v] of [["--w", this.w], ["--h", this.h], ["--t", this.t]]) this.root.style.setProperty(k, `${v}px`);
    this.fitTitles();
    this.draw();
  }

  /** Titles as large as their spine allows, the same size for the same title: a shelf reads as one collection. */
  fitTitles() {
    const above = this.t * 3, sizes = new Map(), probe = document.createElement("span");
    probe.className = "sp-probe";
    this.root.append(probe);
    this.items.forEach((it, i) => {
      const b = it.title && this.els[i].querySelector(".sp > b");
      if (!b) return;
      if (!sizes.has(it.title)) {
        probe.textContent = it.title;
        sizes.set(it.title, clamp(((this.h - above - (this.items.some((x) => x.num) ? 52 : 24)) / probe.offsetWidth) * 100, 11, Math.min(28, this.t * 0.72)));
      }
      b.style.fontSize = `${sizes.get(it.title).toFixed(1)}px`;
    });
    probe.remove();
  }

  /** Distance to the book pulled out; on a loop, a book passed goes back to the end of the shelf. */
  delta(i) {
    const d = i - this.p, n = this.items.length;
    return this.mode === "loop" ? ((((d + 0.5) % n) + n) % n) - 0.5 : d;
  }

  draw() {
    const n = this.items.length, loop = this.mode === "loop", s = this.spread;
    if (!n || !this.W) return;
    const ds = this.els.map((_, i) => [i, this.delta(i)]);
    if (loop) ds.sort((a, b) => a[1] - b[1]);
    const foot = ds.map(([, d]) => {
      const o = smooth(clamp(1 - Math.abs(d), 0, 1));
      if (loop && d < 0) return [o, this.open * smooth(1 + 2 * d)]; // it fades out on the left before coming back at the end
      return [o, lerp(this.t * s, this.open, o)];
    });
    let x = 0, fc = 0;
    const pos = foot.map(([, f]) => { const c = x + f / 2; x += f; return c; });
    if (!loop) {
      const a = clamp(Math.floor(this.p), 0, n - 1), b = clamp(a + 1, 0, n - 1);
      fc = lerp(pos[a], pos[b], clamp(this.p - a, 0, 1));
    }
    const base = loop ? this.pad * 0.4 : x > this.W - this.pad * 2 ? clamp(this.W / 2 - fc, this.W - this.pad - x, this.pad) : (this.W - x) / 2;
    let lit = base + fc;
    ds.forEach(([i, d], k) => {
      const el = this.els[i], o = foot[k][0], cx = base + pos[k] - this.W / 2;
      if (loop && Math.abs(d) <= 0.5) lit = base + pos[k];
      const shown = Math.abs(cx) < this.W / 2 + this.w;
      el.hidden = !shown;
      if (!shown) return;
      this.paint(i);
      const near = Math.abs(d) < 1.7;
      if (near) this.paintFront(i);
      el.classList.toggle("shut", !near);
      el.classList.toggle("flat", o < 0.02);
      el.cx = cx;
      const fade = loop && n > 1 ? (d < 0 ? smooth(1 + 2 * d) : clamp(1 - 2 * (d - n + 1), 0, 1)) : 1;
      el.style.opacity = fade * (o > 0.5 ? 1 : s);
      const angle = lerp(90, FACE, o), z = lerp(-this.w / 2, 46, o);
      el.style.transform = `translate3d(${cx.toFixed(2)}px,0,${z.toFixed(2)}px) rotateY(${angle.toFixed(2)}deg)`;
      el.style.setProperty("--o", o.toFixed(3));
    });
    this.root.style.setProperty("--lit", `${lit.toFixed(1)}px`);
  }

  tick = (now) => {
    const dt = Math.min(0.032, (now - (this.last || now)) / 1000 || 0.016);
    this.last = now;
    if (!this.drag) { // a spring, barely damped
      this.v += (-120 * (this.p - this.target) - 21 * this.v) * dt;
      this.p += this.v * dt;
    }
    this.spread += (1 - this.spread) * (1 - Math.exp(-dt * 7));
    const still = !this.drag && Math.abs(this.p - this.target) < 0.001 && Math.abs(this.v) < 0.01 && this.spread > 0.998;
    if (still) {
      this.p = this.target;
      this.v = 0;
      this.spread = 1;
    }
    this.draw();
    this.setFocus(this.index(Math.round(this.p)));
    this.raf = still || !this.root.isConnected ? 0 : requestAnimationFrame(this.tick);
    if (!this.raf) this.last = 0;
  };

  wake() { if (!this.raf) this.raf = requestAnimationFrame(this.tick); }

  index(i) {
    const n = this.items.length;
    return this.mode === "loop" ? ((i % n) + n) % n : clamp(i, 0, n - 1);
  }

  go(target) {
    if (!this.items.length) return;
    this.target = this.mode === "loop" ? target : clamp(target, 0, this.items.length - 1);
    if (REDUCED.matches) {
      this.p = this.target;
      this.draw();
      this.setFocus(this.index(this.target));
    } else this.wake();
  }

  /** Go to book i by the shortest way round. */
  to(i) {
    const d = this.delta(i), n = this.items.length;
    this.go(Math.round(this.p + (this.mode === "loop" && d > n / 2 ? d - n : d)));
  }

  setFocus(i) {
    if (i === this.focus || !this.els[i]) return;
    const inside = this.stage.contains(document.activeElement);
    this.els[this.focus]?.classList.remove("on");
    this.els[this.focus]?.setAttribute("tabindex", "-1");
    this.focus = i;
    this.els[i].classList.add("on");
    this.els[i].tabIndex = 0;
    if (inside) this.els[i].focus({ preventScroll: true });
    this.onFocus?.(i, this.items[i]);
  }

  bind() {
    const r = this.root, on = (type, fn, opts = {}) => r.addEventListener(type, fn, { ...opts, signal: this.gestures.signal });
    let moved = 0, lastX = 0, lastT = 0, vel = 0, id = null;
    on("pointerdown", (e) => {
      if (e.button) return;
      id = e.pointerId;
      moved = vel = 0;
      lastX = e.clientX;
      lastT = e.timeStamp;
    });
    on("pointermove", (e) => {
      if (e.pointerId !== id) return;
      const dx = e.clientX - lastX;
      moved += Math.abs(dx);
      if (moved < 7) return;
      if (!this.drag) {
        this.drag = true;
        r.setPointerCapture(id);
        r.classList.add("dragging");
        this.v = 0;
        this.wake();
      }
      const pitch = this.mode === "loop" ? this.open * 0.62 : Math.max(26, this.t * 1.35), dp = -dx / pitch;
      this.p += dp;
      if (this.mode !== "loop") this.p = clamp(this.p, -0.35, this.items.length - 0.65);
      vel = lerp(vel, (dp / Math.max(1, e.timeStamp - lastT)) * 1000, 0.35);
      lastX = e.clientX;
      lastT = e.timeStamp;
    });
    const end = (e) => {
      if (e.pointerId !== id) return;
      id = null;
      if (!this.drag) return;
      this.drag = false;
      r.classList.remove("dragging");
      this.v = clamp(vel, -30, 30);
      this.dropped = performance.now();
      this.go(Math.round(this.p + vel * 0.14));
    };
    on("pointerup", end);
    on("pointercancel", end);
    on("click", (e) => {
      const book = e.target.closest(".bk");
      if (!book || performance.now() - (this.dropped ?? -999) < 80) return;
      const i = Number(book.dataset.i);
      if (i === this.focus) this.onOpen?.(i, this.items[i]);
      else this.to(i);
    });
    on("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && e.target.closest(".bk")) {
        e.preventDefault();
        if (!e.repeat) this.onOpen?.(this.focus, this.items[this.focus]);
        return;
      }
      const step = { ArrowRight: 1, ArrowLeft: -1, PageDown: 5, PageUp: -5 }[e.key];
      if (step) {
        e.preventDefault();
        this.go(Math.round(this.target) + step);
      } else if (e.key === "Home" || e.key === "End") {
        e.preventDefault();
        this.to(e.key === "Home" ? 0 : this.items.length - 1);
      }
    });
    on("wheel", (e) => {
      if (Math.abs(e.deltaX) <= Math.abs(e.deltaY)) return;
      e.preventDefault();
      this.p += e.deltaX / 160;
      if (this.mode !== "loop") this.p = clamp(this.p, 0, this.items.length - 1);
      this.target = this.p;
      clearTimeout(this.settle);
      this.settle = setTimeout(() => this.go(Math.round(this.p)), 90);
      this.wake();
    }, { passive: false });
  }

  /** A volume changed state (it is on the way, it arrived): the book stays where it is. */
  setState(i, state, p, label) {
    const el = this.els[i];
    if (!el) return;
    Object.assign(this.items[i], { state, p });
    if (label) {
      this.items[i].label = label;
      el.setAttribute("aria-label", label);
    }
    el.dataset.state = state;
    el.style.setProperty("--p", p ?? 1);
  }

  /** The book opens: it turns to face the reader, comes to the middle, and its cover folds back on its binding. */
  openBook(i) {
    const el = this.els[i];
    if (!el || REDUCED.matches || document.hidden) return Promise.resolve();
    const r = this.root.getBoundingClientRect(), vw = document.documentElement.clientWidth, m = Math.min(1.28, (0.47 * vw) / this.w);
    el.style.setProperty("--dx", `${((vw / 2 - r.left - r.width / 2) / m - el.cx + this.w / 2).toFixed(1)}px`);
    el.style.setProperty("--dz", `${(1500 * (1 - 1 / m) - 46 - this.t / 2).toFixed(1)}px`);
    el.classList.add("opening");
    this.root.classList.add("has-open");
    return new Promise((done) => setTimeout(done, 700));
  }

  closeBook() {
    this.root.classList.remove("has-open");
    this.els.forEach((el) => el.classList.remove("opening"));
  }

  destroy() {
    this.gestures.abort();
    this.ro.disconnect();
    clearTimeout(this.settle);
    cancelAnimationFrame(this.raf);
    this.raf = 0;
  }
}

/* ---------- The room: the cover of the book pulled out lights the wall ---------- */

let lamp = 0;
let lampSrc = "";

/** Light the room with a picture (already a small blurred swatch, or a small cover); nothing turns it off. */
export function light(src) {
  const room = document.getElementById("room");
  if (!room) return;
  room.classList.toggle("quiet", !src);
  if (!src || src === lampSrc) return;
  lampSrc = src;
  const off = room.children[lamp], on = room.children[1 - lamp];
  on.style.backgroundImage = url(src);
  on.classList.add("on");
  off.classList.remove("on");
  lamp = 1 - lamp;
}

/** The small file that lights the room for a cover: the reader's own swatch, or AniList's small artwork. */
export function glowOf(src) {
  if (!src) return "";
  if (/^\/api\/cover\/.*[?&]v=/.test(src)) return `${src}&s=glow`;
  return src.replace("/cover/large/", "/cover/medium/");
}

/** The spine drawn from one cover served by the reader (a whole series has its spines on a sheet: volume.strip). `k`
    is only there to leave behind the spines browsers kept from before 3.3.0. */
export const stripOf = (src) => (src && /^\/api\/cover\/.*[?&]v=/.test(src) ? `${src}&s=spine&k=2` : "");

/* ---------- From a cover in a grid to the book on its shelf ---------- */

let flight = null;

/** The cover just touched leaves its grid and waits for the next page's shelf. */
export function takeOff(cover) {
  flight?.el.remove();
  flight = null;
  const img = cover?.querySelector("img");
  if (!img?.complete || !img.naturalWidth || REDUCED.matches) return;
  const r = img.getBoundingClientRect(), el = document.createElement("div");
  if (r.bottom < 0 || r.top > innerHeight) return;
  el.className = "fly";
  Object.assign(el.style, { left: `${r.left}px`, top: `${r.top}px`, width: `${r.width}px`, height: `${r.height}px`, backgroundImage: url(img.currentSrc || img.src) });
  document.body.append(el);
  flight = { el, r, timer: setTimeout(() => land(null), 2500) };
}

/** Land it on the book pulled out of this shelf (null: nowhere to land, it fades). */
export function land(rayon) {
  if (!flight) return;
  const { el, r, timer } = flight;
  flight = null;
  clearTimeout(timer);
  const fade = () => el.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 160, fill: "forwards" }).finished.finally(() => el.remove());
  const book = rayon?.els[rayon.focus], to = book?.querySelector(".fr")?.getBoundingClientRect();
  if (!to?.width) return void fade();
  book.classList.add("landing");
  const at = `translate(${to.left - r.left}px, ${to.top - r.top}px) scale(${to.width / r.width}, ${to.height / r.height})`;
  el.animate([{ transform: "none" }, { transform: at }], { duration: 520, easing: "cubic-bezier(0.16, 1, 0.3, 1)", fill: "forwards" })
    .finished.finally(() => { book.classList.remove("landing"); fade(); });
}
