// Shared pieces of the operations pages (Activity, Settings, System): the helpers app.js hands over, icons,
// dates in the chosen format, tab strips. ops.js wires them; the ops-*.js pages use them.

export const h = {}; // helpers from app.js (api, esc, t, tn, toast, setView, poll, ...), filled by ops.init()
export const ui = { date_format: "short", first_day: "monday", language: "" }; // Settings > UI

const svg = (body, width = 1.8) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
export const ICON = {
  activity: svg('<path d="M3 12h4l3-7 4 14 3-7h4"/>'),
  settings: svg('<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>'),
  system: svg('<rect x="3.5" y="4" width="17" height="7" rx="1.5"/><rect x="3.5" y="13" width="17" height="7" rx="1.5"/><path d="M7 7.5h.01M7 16.5h.01"/>', 2),
  more: svg('<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>', 2),
  history: svg('<path d="M4 12a8 8 0 1 0 2.3-5.7M4 4v4h4"/><path d="M12 8v4l3 2"/>'),
  block: svg('<circle cx="12" cy="12" r="8.5"/><path d="m6 6 12 12"/>'),
  play: svg('<path d="M7 5v14l11-7z"/>'),
  pause: svg('<path d="M9 5v14M15 5v14"/>', 2.4),
  recheck: svg('<path d="M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6"/>'),
  up: svg('<path d="m6 14 6-6 6 6"/>'),
  down: svg('<path d="m6 10 6 6 6-6"/>'),
  top: svg('<path d="M5 5h14M7 15l5-5 5 5M12 10v10"/>'),
  bottom: svg('<path d="M5 19h14M7 9l5 5 5-5M12 14V4"/>'),
  swap: svg('<path d="M4 8h13l-3-3M20 16H7l3 3"/>'),
  trash: svg('<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-12M9 7V4h6v3"/>'),
  get: svg('<path d="M12 4v11m0 0 4.5-4.5M12 15l-4.5-4.5M5 19h14"/>'),
  check: svg('<path d="m5 12.5 4.5 4.5L19 7.5"/>', 2.4),
  x: svg('<path d="M6 6l12 12M18 6 6 18"/>', 2.2),
  alert: svg('<path d="M12 3.5 2.5 20h19z"/><path d="M12 10v4.5M12 17.2v.1"/>', 2),
  info: svg('<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 8v.01"/>', 2),
  key: svg('<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9M17 6l3 3M14 9l2 2"/>'),
  copy: svg('<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3"/>'),
  bookmark: svg('<path d="M6.5 4h11v16.5L12 16.6l-5.5 3.9z"/>'),
  calendar: svg('<rect x="4" y="5.5" width="16" height="14.5" rx="1.5"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4"/>'),
  books: svg('<path d="M5 4h3v16H5zM10 4h3v16h-3zM15.2 4.8l2.9-.8 3.4 15.5-2.9.7z"/>'),
  search: svg('<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/>'),
  shield: svg('<path d="M12 3 5 6v5c0 4.5 3 8 7 10 4-2 7-5.5 7-10V6z"/><path d="m9 12 2 2 4-4"/>'),
  users: svg('<circle cx="9" cy="8.5" r="3.5"/><path d="M2.5 19.5c.8-3.3 3.4-5 6.5-5s5.7 1.7 6.5 5M16 5.2a3.5 3.5 0 0 1 0 6.6M18 14.8c1.8.6 3 2.2 3.5 4.7"/>'),
  edit: svg('<path d="M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4"/>'),
  prev: svg('<path d="M15 5l-7 7 7 7"/>'),
  next: svg('<path d="m9 5 7 7-7 7"/>'),
  arrowUp: svg('<path d="M12 19V5M6 11l6-6 6 6"/>'),
  disk: svg('<ellipse cx="12" cy="6" rx="7.5" ry="2.5"/><path d="M4.5 6v12c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5V6M4.5 12c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5"/>'),
  play2: svg('<circle cx="12" cy="12" r="8.5"/><path d="m10 8.5 5 3.5-5 3.5z"/>'),
};

const locale = () => (document.documentElement.lang === "en" ? "en-GB" : "fr-FR");
const pad = (n) => String(n).padStart(2, "0");

/** Date and time in the format chosen in Settings > UI (short, long or iso). ts in seconds. */
export function fmtDate(ts, { time = true } = {}) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  if (ui.date_format === "iso") return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}${time ? ` ${pad(d.getHours())}:${pad(d.getMinutes())}` : ""}`;
  const opts = ui.date_format === "long" ? { weekday: "long", day: "numeric", month: "long", year: "numeric" } : { day: "numeric", month: "short", year: "numeric" };
  if (time) Object.assign(opts, { hour: "2-digit", minute: "2-digit" });
  return d.toLocaleString(locale(), opts);
}

/** "in 5 min" / "3 h ago" from seconds. */
export function fromNow(ts) {
  const diff = Math.round(ts - Date.now() / 1000);
  const abs = Math.abs(diff);
  const rtf = new Intl.RelativeTimeFormat(document.documentElement.lang === "en" ? "en" : "fr", { numeric: "auto" });
  if (abs < 60) return rtf.format(Math.round(diff), "second");
  if (abs < 3600) return rtf.format(Math.round(diff / 60), "minute");
  if (abs < 86400) return rtf.format(Math.round(diff / 3600), "hour");
  return rtf.format(Math.round(diff / 86400), "day");
}

export function fmtDuration(seconds) {
  if (seconds == null) return "";
  if (seconds < 1) return h.t("ops.unit.ms", { n: Math.max(1, Math.round(seconds * 1000)) });
  if (seconds < 120) return h.t("ops.unit.s", { n: Math.round(seconds) });
  if (seconds < 7200) return h.t("ops.unit.min", { n: Math.round(seconds / 60) });
  if (seconds < 172800) return h.t("ops.unit.h", { n: Math.round(seconds / 3600) });
  return h.t("ops.unit.d", { n: Math.round(seconds / 86400) });
}

/** Tab strip of links (the .seg component), current one marked with aria-current. */
export function tabs(label, items, current) {
  const many = items.length > 4; // the segmented control is for 2 to 4 choices; more wrap as chips
  return `<nav class="${many ? "chips" : "seg"} ops-tabs" aria-label="${h.esc(label)}">${items.map(([id, href, text, count]) =>
    `<a${many ? ' class="chip"' : ""} href="${h.esc(href)}"${id === current ? ' aria-current="page"' : ""}>${h.esc(text)}${count != null ? `<small>${h.esc(String(count))}</small>` : ""}</a>`).join("")}</nav>`;
}

/** Page skeleton: title, optional subtitle and tabs, then a body box. */
export function page({ title, sub = "", tabsHtml = "", nav, cls = "", back = "" }) {
  h.setView(`<div class="page ops-page ${cls}">${back}
    <div class="page-head"><div><h1 class="page-title">${h.esc(title)}</h1>${sub ? `<p class="page-sub" id="ops-sub">${sub}</p>` : '<p class="page-sub" id="ops-sub" hidden></p>'}</div></div>
    ${tabsHtml}<div id="ops-body">${h.loadingLine()}</div></div>`, { nav });
  return document.getElementById("ops-body");
}

/** Icon + word, never colour alone. tone: live, done, bad, idle. */
export const badge = (icon, text, tone = "idle") => `<span class="status ops-status" data-tone="${tone}">${icon}${h.esc(text)}</span>`;

/** Run an async action from a button: spinner while busy, error toast on failure. Returns the result or null. */
export async function busy(btn, fn) {
  const html = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `${h.spinner}<span>${h.esc(h.t("ops.busy"))}</span>`;
  try {
    return await fn();
  } catch (err) {
    if (!(err instanceof h.AuthError)) h.toast(h.errText(err), true);
    return null;
  } finally {
    if (btn.isConnected) {
      btn.disabled = false;
      btn.innerHTML = html;
    }
  }
}

/** Dialog with a form body; resolves to the FormData on confirm, null on cancel. */
export function formDialog({ title, body, fields = "", confirm, danger = false }) {
  return new Promise((resolve) => {
    const dialog = document.createElement("dialog");
    dialog.className = "sheet";
    dialog.setAttribute("aria-labelledby", "ops-dlg-title");
    dialog.innerHTML = `<form method="dialog" class="sheet-body">
      <h2 id="ops-dlg-title">${h.esc(title)}</h2>${body ? `<p>${h.esc(body)}</p>` : ""}${fields}
      <div class="sheet-actions">
        <button class="btn btn-secondary" value="cancel" type="submit">${h.esc(h.t("common.cancel"))}</button>
        <button class="btn ${danger ? "btn-danger" : "btn-primary"}" value="ok" type="submit">${h.esc(confirm)}</button>
      </div></form>`;
    document.body.append(dialog);
    dialog.addEventListener("close", () => {
      resolve(dialog.returnValue === "ok" ? new FormData(dialog.querySelector("form")) : null);
      dialog.remove();
    }, { once: true });
    dialog.showModal();
    dialog.querySelector('[value="cancel"]').focus();
  });
}

const hashParams = () => new URLSearchParams(location.hash.split("?")[1] || "");
export const params = hashParams;

/** Change the address' query without a re-render (filters kept in the URL). */
export function setParams(updates) {
  const [path] = (location.hash || "#/").split("?");
  const p = hashParams();
  for (const [k, v] of Object.entries(updates)) {
    if (v) p.set(k, v);
    else p.delete(k);
  }
  const qs = p.toString();
  history.replaceState(history.state, "", `${path}${qs ? `?${qs}` : ""}`);
}
