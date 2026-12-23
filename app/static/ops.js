// Operations side for admins, Sonarr style: Activity (queue, history, blocklist), interactive search, Settings
// and System. app.js hands over its helpers through init() and calls owns()/render()/seriesDrawn().
import { h, ICON, fmtDate, ui } from "./ops-core.js?v=25";
import * as activity from "./ops-activity.js?v=25";
import * as search from "./ops-search.js?v=25";
import * as settingsPage from "./ops-settings.js?v=25";
import * as systemPage from "./ops-system.js?v=25";
import * as connectPage from "./ops-connect.js?v=25";
import * as manualImport from "./manual-import.js?v=25";
import * as bring from "./import.js?v=25";
import * as kinds from "./kinds.js?v=25";

export { fmtDate, ui }; // for other pages: dates in the chosen format, first day of the week
export const settingsTabs = settingsPage.settingsTabs;

const ROUTES = { activite: activity, manuel: search, reglages: settingsPage, systeme: systemPage, alertes: connectPage,
  "import-manuel": manualImport, importer: bring };
const OPEN = ["manuel", "alertes", "importer"]; // open to every reader: interactive search, own notifications, own list
export function init(helpers) {
  Object.assign(h, helpers);
}

/** Routes this module draws. The interactive search is open to everyone (members' grabs become requests), and so
 * is #/alertes (each reader's own notification connections). */
export const owns = (first) => Boolean(ROUTES[first]) && (OPEN.includes(first) || h.me.role === "admin");

export function render(token, parts, params) {
  return ROUTES[parts[0]].render(token, parts, params);
}

/** Hook: the series page is drawn. Adds "Recherche manuelle" next to the other series actions. */
export function seriesDrawn(token, data, query) {
  const actions = document.querySelector(".series-actions");
  if (!actions || actions.querySelector("[data-manual]")) return;
  const qs = new URLSearchParams({ kind: data.kind, ref: kinds.byQuery(data.kind) ? data.slug : data.card.id, q: query || "", rlang: data.lang });
  actions.querySelector("[data-refresh]")?.insertAdjacentHTML("beforebegin",
    `<a class="btn btn-quiet" href="#/manuel?${h.esc(qs)}" data-manual>${ICON.search} ${h.esc(h.t("ops.r.open"))}</a>`);
}

/** Display preferences from Settings > UI: date format, first day of week, default language. */
export async function loadUi(setLang) {
  try {
    Object.assign(ui, await h.api("/api/ui-settings"));
  } catch { return false; }
  let saved = "";
  try { saved = localStorage.getItem("lire:lang") || ""; } catch { /* private mode */ }
  if (!saved && ui.language && ui.language !== document.documentElement.lang) {
    setLang(ui.language);
    return true; // the caller redraws in the new language
  }
  return false;
}
