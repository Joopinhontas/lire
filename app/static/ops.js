// Operations side for admins, Sonarr style: Activity (queue, history, blocklist), interactive search, Settings
// and System. app.js hands over its helpers through init() and calls owns()/render().
import { h, fmtDate, ui } from "./ops-core.js?v=28";
import { listen } from "./activity-tabs.js?v=28";
import * as activity from "./ops-activity.js?v=28";
import * as search from "./ops-search.js?v=28";
import * as settingsPage from "./ops-settings.js?v=28";
import * as systemPage from "./ops-system.js?v=28";
import * as connectPage from "./ops-connect.js?v=28";
import * as manualImport from "./manual-import.js?v=28";
import * as bring from "./import.js?v=28";
import * as kinds from "./kinds.js?v=28";

export { fmtDate, ui }; // for other pages: dates in the chosen format, first day of the week
export const approvalSwitch = settingsPage.approvalSwitch;

const ROUTES = { activite: activity, manuel: search, reglages: settingsPage, systeme: systemPage, alertes: connectPage,
  "import-manuel": manualImport, importer: bring };
const OPEN = ["manuel", "alertes", "importer"]; // open to every reader: interactive search, own notifications, own list
export function init(helpers) {
  Object.assign(h, helpers);
  listen();
}

/** Routes this module draws. The interactive search is open to everyone (members' grabs become requests), and so
 * is #/alertes (each reader's own notification connections). */
export const owns = (first) => Boolean(ROUTES[first]) && (OPEN.includes(first) || h.me.role === "admin");

export function render(token, parts, params) {
  return ROUTES[parts[0]].render(token, parts, params);
}

/** The interactive search of a series ("Recherche manuelle"). */
export const manualHref = (data, query) => `#/manuel?${new URLSearchParams({ kind: data.kind,
  ref: kinds.byQuery(data.kind) ? data.slug : data.card.id, q: query || "", rlang: data.lang })}`;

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
