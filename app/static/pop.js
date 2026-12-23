// One menu for the whole app: a button hands over its actions, the menu opens next to it. Keyboard: arrows, Home,
// End, Escape (the popover gives the focus back to the button by itself).
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const CHECK = '<svg class="menu-tick" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>';
let box = null;
let current = [];
let owner = null;
let closedAt = 0;

function make() {
  box = document.createElement("div");
  box.className = "menu pop";
  box.popover = "auto";
  box.setAttribute("role", "menu");
  document.body.append(box);
  box.addEventListener("toggle", (e) => {
    owner?.setAttribute("aria-expanded", String(e.newState === "open"));
    if (e.newState !== "open") closedAt = performance.now();
  });
  box.addEventListener("click", (e) => {
    const el = e.target.closest("[data-n]");
    if (!el) return;
    box.hidePopover();
    current[el.dataset.n].run?.(owner);
  });
  box.addEventListener("keydown", (e) => {
    const all = [...box.querySelectorAll("[data-n]")], i = all.indexOf(document.activeElement);
    const to = { ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: all.length - 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    all[(to + all.length) % all.length].focus();
  });
}

/** head: lines said above the actions, first one the name of the thing. items: { label, note, icon, run, href, external, on (a choice, ticked or not), danger }; null for a separator. */
export function menu(anchor, items, { head = [] } = {}) {
  if (!box) make();
  if (owner === anchor && performance.now() - closedAt < 250) return; // the tap that closed it does not open it again
  owner = anchor;
  current = items.filter(Boolean);
  let n = 0;
  box.innerHTML = (head.length ? `<p class="menu-facts">${head.filter(Boolean).map((x) => `<span>${esc(x)}</span>`).join("")}</p>` : "") + items.map((x) => {
    if (!x) return '<hr role="separator">';
    const role = x.on === undefined ? "menuitem" : "menuitemradio";
    const attrs = `class="menu-item${x.danger ? " menu-danger" : ""}" role="${role}" tabindex="-1" data-n="${n++}"${x.on === undefined ? "" : ` aria-checked="${Boolean(x.on)}"`}`;
    const body = `${x.icon || ""}<span>${esc(x.label)}${x.note ? `<small>${esc(x.note)}</small>` : ""}</span>${x.on ? CHECK : ""}`;
    return x.href ? `<a ${attrs} href="${esc(x.href)}"${x.external ? ' target="_blank" rel="noopener"' : ""}>${body}</a>` : `<button type="button" ${attrs}>${body}</button>`;
  }).join("");
  box.showPopover();
  const r = anchor.getBoundingClientRect(), w = box.offsetWidth, h = box.offsetHeight, m = 12;
  box.style.left = `${Math.max(m, Math.min(r.right - w, innerWidth - w - m))}px`;
  box.style.top = `${r.bottom + 8 + h > innerHeight - m ? Math.max(m, r.top - h - 8) : r.bottom + 8}px`;
  (box.querySelector('[aria-checked="true"]') || box.querySelector("[data-n]"))?.focus({ preventScroll: true });
}

export const closeMenu = () => { if (box?.matches(":popover-open")) box.hidePopover(); };
