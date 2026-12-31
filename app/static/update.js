// The notice of a new version of Lire, for admins: a count on Settings until it was seen once, and a card at the top of
// System > Status with what changed and the command to copy. Lire never updates itself (app/updates.py).
import { h, ICON, busy, fmtDate } from "./ops-core.js?v=40";
import { setCount } from "./nav.js?v=40";

const COMMAND = "docker compose pull lire && docker compose up -d lire";
const GUIDE = "https://github.com/Joopinhontas/lire/blob/main/docs/";
const SEEN = "lire:update"; // the version whose card was already shown in this browser
let found = null;

const seen = () => { try { return localStorage.getItem(SEEN) || ""; } catch { return ""; } };
/** Whether a version waits that this admin has not looked at yet. */
export const waiting = () => Boolean(found?.update) && seen() !== found.update.version;
function drawCount() { // on Settings in the navigation, and on System in the list of Settings
  setCount("upd", waiting() ? 1 : 0, h.t("upd.badge"));
  const dot = document.querySelector("[data-upd-dot]");
  if (dot) dot.hidden = !waiting();
}

/** Ask the server (never GitHub: the browser stays on Lire). Best effort: every page works without it. */
export async function look() {
  if (h.me?.role !== "admin") { found = null; drawCount(); return null; }
  try { found = await h.api("/api/admin/system/update"); } catch { return null; }
  drawCount();
  return found;
}

/** The text of a release: titles, lists, bold, code, blocks of code and https links. Everything is escaped first. */
export function notesHtml(text) {
  const inline = (s) => h.esc(s.replace(/!\[[^\]]*\]\([^)]*\)/g, ""))
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/\[([^\]]+)\]\((https:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  const blocks = [];
  let code = false;
  for (const line of text.split("\n")) {
    const last = blocks.at(-1);
    if (/^\s*```/.test(line)) { code = !code; if (code) blocks.push(["pre", ""]); continue; }
    if (code) { last[1] += `${last[1] ? "\n" : ""}${line}`; continue; }
    const title = /^#{1,6}\s+(.*)/.exec(line), item = /^\s*(?:[-*]|\d+\.)\s+(.*)/.exec(line);
    if (title) blocks.push(["h", title[1]]);
    else if (item) blocks.push(["li", item[1]]);
    else if (!line.trim()) blocks.push(["", ""]);
    else if (last?.[0] === "p" || last?.[0] === "li") last[1] += ` ${line.trim()}`;
    else blocks.push(["p", line.trim()]);
  }
  let html = "", open = false;
  for (const [kind, body] of blocks) {
    if (!kind) continue;
    if (open !== (kind === "li")) { open = !open; html += open ? "<ul>" : "</ul>"; }
    if (kind === "pre") html += `<pre class="ops-code">${h.esc(body)}</pre>`;
    else html += kind === "h" ? `<h5>${inline(body)}</h5>` : `<${kind}>${inline(body)}</${kind}>`;
  }
  return html + (open ? "</ul>" : "");
}

/** The card, "" when Lire is up to date. */
export function card(state) {
  const u = state?.update;
  if (!u) return "";
  const guide = document.documentElement.lang === "fr" ? "guide.fr.md#mettre-à-jour" : "guide.md#updating";
  return `<section class="upd" aria-labelledby="h-upd">
    <div class="upd-head"><span class="upd-icon" aria-hidden="true">${ICON.get}</span>
      <div><h2 id="h-upd">${h.esc(h.t("upd.title", { version: u.version }))}</h2>
        <p class="hint">${h.esc(h.t("upd.installed", { installed: state.installed, date: fmtDate(u.at, { time: false }) }))}</p></div></div>
    <p class="upd-how" id="upd-how">${h.esc(h.t("upd.how"))}</p>
    <div class="upd-cmd"><code class="ops-code" tabindex="0" role="textbox" aria-readonly="true" aria-labelledby="upd-how">${h.esc(COMMAND)}</code>
      <button class="btn btn-primary btn-small" type="button" data-upd="copy">${ICON.copy}<span>${h.esc(h.t("ops.key.copy"))}</span></button></div>
    <p class="hint">${h.esc(h.t("upd.nas"))} <a href="${GUIDE}${guide}" target="_blank" rel="noopener noreferrer">${h.esc(h.t("upd.guide"))}</a></p>
    <div class="ops-row-btns"><button class="btn btn-secondary btn-small" type="button" data-upd="backup">${ICON.disk}<span>${h.esc(h.t("upd.backup"))}</span></button>
      <a class="btn btn-quiet btn-small" href="${h.esc(u.url)}" target="_blank" rel="noopener noreferrer">${ICON.next}<span>${h.esc(h.t("upd.github"))}</span></a></div>
    <details class="more"><summary><span>${h.esc(h.t("upd.notes", { count: h.tn(u.behind, "upd.n.version") }))}</span>${ICON.down}</summary>
      <div class="upd-notes" lang="en">${u.notes.map((n) => `<h4>Lire ${h.esc(n.version)}</h4>${notesHtml(n.text)}`).join("")}</div></details>
  </section>`;
}

/** Wire the card once it is on the page, and count it as seen. */
export function wire(box, state) {
  const el = box.querySelector(".upd");
  if (!el) return;
  try { localStorage.setItem(SEEN, state.update.version); } catch { /* private mode: the count stays */ }
  drawCount();
  el.addEventListener("click", async ({ target }) => {
    const btn = target.closest("[data-upd]");
    if (btn?.dataset.upd === "copy") {
      const line = el.querySelector(".upd-cmd code");
      try { await navigator.clipboard.writeText(COMMAND); h.toast(h.t("upd.copied")); } catch { getSelection().selectAllChildren(line); } // no clipboard over plain http: selected, ready to copy
    } else if (btn && await busy(btn, () => h.api("/api/admin/system/backups", { method: "POST" }))) h.toast(h.t("ops.bk.made"));
  });
}
