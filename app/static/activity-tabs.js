// The strip of Activity: now, calendar, history, and one button for what is needed less often. Shared by the pages
// of three modules (ops-activity.js, servarr.js, features.js) and by manual-import.js.
import { h, ICON } from "./ops-core.js?v=26";
import { menu } from "./pop.js?v=26";

const admin = () => h.me.role === "admin";
const TABS = () => (admin()
  ? [["now", "#/activite", "ops.act.now"], ["calendar", "#/calendrier", "nav.calendar"], ["history", "#/activite/historique", "ops.act.history"]]
  : [["now", "#/telechargements", "ops.act.now"], ["calendar", "#/calendrier", "nav.calendar"], ["wanted", "#/manquants", "nav.wanted"]]);
const MORE = [["wanted", "#/manquants", "nav.wanted", ICON.alert], ["approvals", "#/approbations", "ops.act.requests", ICON.shield],
  ["blocklist", "#/activite/liste-noire", "ops.act.blocklist", ICON.block], ["manual", "#/import-manuel", "mi.tab", ICON.books]];

export const activityTitle = () => h.t(admin() ? "nav.activity" : "nav.requests");

export function activityTabs(current) {
  const extra = admin() ? MORE.find(([id]) => id === current) : null;
  const more = admin() ? `<button class="btn btn-secondary act-more${extra ? " act-on" : ""}" type="button" data-act-more="${current}" aria-haspopup="menu" aria-expanded="false" aria-label="${h.esc(h.t(extra ? "ops.act.moreOn" : "ops.act.more", { page: extra ? h.t(extra[2]) : "" }))}">${extra ? `<span>${h.esc(h.t(extra[2]))}</span>` : ""}${ICON.more}</button>` : "";
  return `<div class="act-nav"><nav class="seg" aria-label="${h.esc(activityTitle())}">${TABS().map(([id, href, key]) =>
    `<a href="${href}"${id === current ? ' aria-current="page"' : ""}>${h.esc(h.t(key))}</a>`).join("")}</nav>${more}</div>`;
}

/** One listener for the whole app: the strip is drawn by several modules. */
export const listen = () => document.addEventListener("click", (event) => {
  const btn = event.target.closest("[data-act-more]");
  if (btn) menu(btn, MORE.map(([id, href, key, icon]) => ({ label: h.t(key), icon, href, on: id === btn.dataset.actMore })));
});
