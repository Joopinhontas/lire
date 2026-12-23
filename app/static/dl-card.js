// A download as a cover that fills from the bottom: the reader's downloads, the search page, the admin's queue.
// Cards are patched in place, a slot only when its content changed: focus, menus and details survive polling.
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const url = (src) => `url("${String(src).replace(/["\\\n]/g, encodeURIComponent)}")`;

function build() {
  const el = document.createElement("li");
  el.className = "dl";
  el.innerHTML = `<div class="dl-im" role="progressbar" aria-valuemin="0" aria-valuemax="100"><i></i><i></i><span class="dl-none"></span><b class="tnum" aria-hidden="true"></b><em aria-hidden="true"></em></div>
    <div class="dl-foot"><div class="dl-name"></div><div class="dl-more"></div></div><div class="dl-sub"></div><div class="dl-extra"></div>`;
  el.slots = {};
  return el;
}

function put(el, name, html) {
  if (el.slots[name] === html) return;
  el.slots[name] = html;
  el.querySelector(`.${name}`).innerHTML = html;
}

/** d: { key, title, cover, plate (what the volume is, written on the cover), p (0 to 1), pct, tone, href, tag, sub,
 *  more, extra }: the last four are html. */
function draw(el, d) {
  el.dataset.key = d.key;
  el.dataset.tone = d.tone || "live";
  el.style.setProperty("--p", d.p);
  const im = el.querySelector(".dl-im");
  if (el.slots.cover !== d.cover) {
    el.slots.cover = d.cover;
    for (const i of im.querySelectorAll("i")) i.style.backgroundImage = d.cover ? url(d.cover) : "";
  }
  im.setAttribute("aria-label", [d.title, d.plate].filter(Boolean).join(" "));
  im.setAttribute("aria-valuenow", String(Math.floor(d.p * 100)));
  put(el, "dl-none", d.cover ? "" : esc(d.title));
  const b = im.querySelector("b");
  if (b.textContent !== d.pct) b.textContent = d.pct;
  const em = im.querySelector("em");
  if (em.textContent !== (d.plate || "")) em.textContent = d.plate || "";
  put(el, "dl-name", `${d.href ? `<a href="${esc(d.href)}">${esc(d.title)}</a>` : `<span>${esc(d.title)}</span>`}${d.tag || ""}`);
  put(el, "dl-more", d.more || "");
  put(el, "dl-sub", d.sub || "");
  put(el, "dl-extra", d.extra || "");
}

/** Make the list show exactly these downloads, in this order. */
export function sync(list, downloads) {
  const old = new Map([...list.children].map((el) => [el.dataset.key, el]));
  downloads.forEach((d, i) => {
    const el = old.get(d.key) || build();
    old.delete(d.key);
    draw(el, d);
    if (list.children[i] !== el) list.insertBefore(el, list.children[i] || null);
  });
  old.forEach((el) => el.remove());
}
