// The frame of Settings: six groups on the left, one page on the right. On a phone the list comes first, then the
// page. Sections, profiles, accounts and system pages keep their addresses; this file only says where each one lives.
import { h, ICON } from "./ops-core.js?v=40";
import { waiting } from "./update.js?v=40";

const BELL = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 20.5h4"/></svg>';
const GROUPS = [
  ["library", ICON.books, [["media", "#/reglages/gestion-medias"], ["lists", "#/reglages/listes"]]],
  ["search", ICON.search, [["indexers", "#/reglages/indexeurs"], ["profiles", "#/profils"]]],
  ["download", ICON.get, [["download", "#/reglages/client"], ["tags", "#/reglages/etiquettes"]]],
  ["notify", BELL, [["connect", "#/reglages/notifications"]]],
  ["accounts", ICON.users, [["accounts", "#/comptes"]]],
  ["system", ICON.system, [["status", "#/systeme"], ["tasks", "#/systeme/taches"], ["backups", "#/systeme/sauvegardes"], ["events", "#/systeme/evenements"],
    ["logs", "#/systeme/journaux"], ["general", "#/reglages/general"], ["ui", "#/reglages/interface"]]],
];
const SYSTEM = ["status", "tasks", "backups", "events", "logs"];
const name = (section) => h.t(SYSTEM.includes(section) ? `ops.sys.${section}` : `ops.sec.${section}`);

/** Draw the frame around a section and return the box of its content. `list`: only the groups were asked for, which
 *  a phone shows alone and a wide screen shows with the first section open. */
export function settingsPage(section, { cls = "", list = false } = {}) {
  const [group, , sections] = GROUPS.find(([, , all]) => all.some(([id]) => id === section));
  const chips = sections.length < 2 ? "" : `<nav class="chips set-sub" aria-label="${h.esc(h.t(`ops.set.g.${group}`))}">${sections.map(([id, href]) =>
    `<a class="chip" href="${href}"${id === section ? ' aria-current="page"' : ""}>${h.esc(name(id))}</a>`).join("")}</nav>`;
  h.setView(`<div class="page ops-page ops-settings ${cls}">
    <div class="page-head"><h1 class="page-title">${h.esc(h.t("ops.set.title"))}</h1></div>
    <div class="set"${list ? "" : " data-open"}>
      <nav class="set-list" aria-label="${h.esc(h.t("ops.set.sections"))}">${GROUPS.map(([id, icon, all]) => `<a href="${all[0][1]}"${id === group ? ' aria-current="page"' : ""}>${icon}<span><b>${h.esc(h.t(`ops.set.g.${id}`))}</b><small>${h.esc(h.t(`ops.set.g.${id}.hint`))}</small></span>${id === "system" ? `<span class="badge" data-upd-dot title="${h.esc(h.t("upd.badge"))}"${waiting() ? "" : " hidden"}>1</span>` : ""}${ICON.next}</a>`).join("")}</nav>
      <section class="set-pane" aria-labelledby="set-title">
        <a class="back set-back" href="#/reglages">${ICON.prev}${h.esc(h.t("ops.set.title"))}</a>
        <h2 class="set-title" id="set-title">${h.esc(h.t(`ops.set.g.${group}`))}</h2>${chips}
        <div id="ops-body">${h.loadingLine()}</div>
      </section>
    </div></div>`, { nav: "settings" });
  document.querySelector('.set-sub [aria-current="page"]')?.scrollIntoView({ block: "nearest", inline: "center" });
  return document.getElementById("ops-body");
}
