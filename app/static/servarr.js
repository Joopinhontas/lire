// Monitored series, Sonarr style: series index (posters or table, filters, bulk edit), series detail with one row
// per volume, Wanted (missing and cutoff unmet), calendar with an iCal feed, quality and release profiles.
// app.js hands over its helpers through init() and routes #/series, #/manquants, #/calendrier and #/profils here.
// Strings live in this file (DICT below, French and English with the same keys).
import { lang } from "./i18n.js?v=18";

let c = null; // helpers from app.js: api, esc, t, toast, setView, ...

export const ROUTES = ["series", "manquants", "calendrier", "profils"];

const DICT = {
  fr: {
    "srv.title": "Suivi",
    "srv.tabs": "Sections du suivi",
    "srv.tab.series": "Séries",
    "srv.tab.wanted": "Manquants",
    "srv.tab.calendar": "Calendrier",
    "srv.tab.profiles": "Profils",
    "srv.state.downloaded": "En bibliothèque",
    "srv.state.downloading": "En téléchargement",
    "srv.state.unreleased": "Pas encore sorti",
    "srv.state.unmonitored": "Non suivi",
    "srv.state.missing": "Manquant",
    "srv.monitored": "Suivie",
    "srv.unmonitored": "Non suivie",
    "srv.monitorOn": "Suivre la série",
    "srv.monitorOff": "Ne plus suivre",
    "srv.continuing": "En cours",
    "srv.ended": "Terminée",
    "srv.summary": "{series} · {missing}",
    "srv.filter.label": "Filtrer les séries",
    "srv.filter.all": "Toutes",
    "srv.filter.monitored": "Suivies",
    "srv.filter.unmonitored": "Non suivies",
    "srv.filter.missing": "Avec des manques",
    "srv.filter.continuing": "En cours",
    "srv.filter.ended": "Terminées",
    "srv.find": "Chercher dans le suivi",
    "srv.findPlaceholder": "Filtrer par titre",
    "srv.view": "Affichage",
    "srv.view.posters": "Affiches",
    "srv.view.table": "Tableau",
    "srv.col.monitor": "Suivi",
    "srv.col.title": "Titre",
    "srv.col.shelf": "Étagère",
    "srv.col.profile": "Profil",
    "srv.col.volumes": "Tomes",
    "srv.col.missing": "Manquants",
    "srv.col.next": "Prochain tome",
    "srv.col.status": "Statut",
    "srv.owned": "{owned} sur {total}",
    "srv.none": "Aucune série ne correspond",
    "srv.noneHint": "Change de filtre ou efface la recherche.",
    "srv.empty": "Rien n'est suivi pour l'instant",
    "srv.emptyHint": "Les séries de ta bibliothèque Kavita arrivent ici toutes seules ; suis une série depuis sa fiche pour que Lire récupère ses tomes.",
    "srv.bulk": "Modifier en lot",
    "srv.bulkDone": "Terminer",
    "srv.bulkPick": "Choisir {name}",
    "srv.bulkCount": "{n} sélectionnée(s)",
    "srv.bulkNone": "Coche des séries",
    "srv.bulkMonitor": "Suivre",
    "srv.bulkUnmonitor": "Ne plus suivre",
    "srv.bulkProfile": "Profil",
    "srv.bulkApply": "Appliquer",
    "srv.bulkSaved": "{n} série(s) modifiée(s).",
    "srv.next": "Tome {n} · {date}",
    "srv.nextNone": "Aucune date connue",
    "srv.searchMissing": "Chercher les manquants",
    "srv.searchVolume": "Chercher le tome {n}",
    "srv.searching": "Recherche en cours",
    "srv.refresh": "Actualiser",
    "srv.releases": "Voir les sorties",
    "srv.volumes": "Tomes",
    "srv.volume": "Tome {n}",
    "srv.monitorVolume": "Suivre le tome {n}",
    "srv.monitorAll": "Tout suivre",
    "srv.monitorNone": "Ne rien suivre",
    "srv.noVolumes": "Aucun tome connu pour l'instant",
    "srv.noVolumesHint": "Lire les découvre en actualisant la série ou en cherchant ses sorties.",
    "srv.settings": "Réglages de la série",
    "srv.profile": "Profil de qualité",
    "srv.edition": "Édition imposée",
    "srv.editionHint": "Standard, Perfect, Deluxe... : jamais deux éditions mélangées dans une série.",
    "srv.monitorNew": "Suivre les nouveaux tomes",
    "srv.save": "Enregistrer",
    "srv.saved": "Réglages enregistrés.",
    "srv.shelf": "Étagère {name}",
    "srv.lastSearch": "Dernière recherche {ago}",
    "srv.neverSearched": "Jamais cherchée",
    "srv.unmatched": "Pas reliée à une fiche : cherche-la une fois depuis « Chercher » pour la suivre.",
    "srv.cutoffUnmet": "Sous le seuil",
    "srv.upgrading": "Amélioration en cours",
    "srv.res.grabbed": "{name} : {vols} lancé(s).",
    "srv.res.upgraded": "{name} : meilleure version lancée pour {vols}.",
    "srv.res.requested": "{name} : demande envoyée, en attente de validation.",
    "srv.res.review": "{name} : seul un gros pack couvre ce qui manque, choisis-le depuis les sorties.",
    "srv.res.nothing": "{name} : rien trouvé pour l'instant, Lire réessaiera tout seul.",
    "srv.res.error": "{name} : la recherche a échoué ({err}).",
    "srv.stat.owned": "en bibliothèque",
    "srv.stat.missing": "manquants",
    "srv.stat.unreleased": "à paraître",
    "srv.stat.next": "prochain tome",
    "srv.wanted.title": "Manquants",
    "srv.wanted.missing": "Manquants",
    "srv.wanted.cutoff": "Sous le seuil",
    "srv.wanted.kind": "Type de manque",
    "srv.wanted.searchAll": "Tout chercher",
    "srv.wanted.searchAllStarted": "Recherche lancée pour toutes les séries suivies, une par une.",
    "srv.wanted.searchAllBusy": "Une recherche complète tourne déjà.",
    "srv.wanted.empty": "Rien ne manque",
    "srv.wanted.emptyHint": "Tous les tomes suivis et déjà sortis sont en bibliothèque ou en route.",
    "srv.wanted.cutoffEmpty": "Tout est au niveau",
    "srv.wanted.cutoffHint": "Aucun tome sous le seuil de son profil. Monte le seuil d'un profil pour améliorer des fichiers.",
    "srv.wanted.cutoffLine": "{vols} en {formats}, seuil {cutoff}",
    "srv.wanted.upgradesOff": "améliorations coupées dans le profil",
    "srv.wanted.auto": "Lire cherche chaque jour les tomes manquants des séries suivies, jusqu'à les trouver.",
    "srv.cal.title": "Calendrier",
    "srv.cal.view": "Vue du calendrier",
    "srv.cal.month": "Mois",
    "srv.cal.agenda": "Agenda",
    "srv.cal.prev": "Mois précédent",
    "srv.cal.next": "Mois suivant",
    "srv.cal.today": "Aujourd'hui",
    "srv.cal.todayMark": "aujourd'hui",
    "srv.cal.thisMonth": "Ce mois-ci",
    "srv.cal.upcoming": "À venir",
    "srv.cal.empty": "Aucune sortie datée",
    "srv.cal.emptyHint": "Les dates viennent des éditeurs quand elles sont connues ; une série suivie sans date n'apparaît pas ici.",
    "srv.cal.dayEvents": "{date} : {list}",
    "srv.ical.title": "Abonnement iCal",
    "srv.ical.body": "Ajoute les sorties des séries suivies à ton agenda (Calendrier d'Apple, Google Agenda...). Le lien est personnel.",
    "srv.ical.create": "Créer mon lien",
    "srv.ical.renew": "Nouveau lien",
    "srv.ical.revoke": "Révoquer",
    "srv.ical.active": "Un lien est actif depuis le {date}. Il ne s'affiche qu'une fois : crée un nouveau lien pour le recopier.",
    "srv.ical.copy": "Copier",
    "srv.ical.copied": "Lien copié.",
    "srv.ical.revoked": "Lien révoqué : les agendas abonnés ne reçoivent plus rien.",
    "srv.ical.url": "Lien de l'abonnement",
    "srv.prof.title": "Profils",
    "srv.prof.quality": "Profils de qualité",
    "srv.prof.qualityHint": "Formats acceptés du meilleur au moins bon, seuil à partir duquel un tome est jugé assez bon, et améliorations automatiques en dessous.",
    "srv.prof.release": "Profils de sortie",
    "srv.prof.releaseHint": "S'appliquent à toutes les recherches : termes exigés (au moins un), termes refusés, termes préférés avec un bonus.",
    "srv.prof.name": "Nom",
    "srv.prof.formats": "Formats, du meilleur au moins bon",
    "srv.prof.allowed": "Accepter {f}",
    "srv.prof.up": "Monter {f}",
    "srv.prof.down": "Descendre {f}",
    "srv.prof.cutoff": "Seuil",
    "srv.prof.upgrades": "Améliorer automatiquement les tomes sous le seuil",
    "srv.prof.source": "Origine",
    "srv.prof.source.any": "Peu importe",
    "srv.prof.source.digital": "Numérique officiel de préférence",
    "srv.prof.source.scan": "Scan de préférence",
    "srv.prof.source.digital_only": "Numérique officiel seulement",
    "srv.prof.seeders": "Sources minimum",
    "srv.prof.minMb": "Taille min. par tome (Mo, 0 = libre)",
    "srv.prof.maxMb": "Taille max. par tome (Mo, 0 = libre)",
    "srv.prof.new": "Nouveau profil",
    "srv.prof.delete": "Supprimer",
    "srv.prof.deleteTitle": "Supprimer le profil {name} ?",
    "srv.prof.deleteBody": "Les séries qui l'utilisent reprennent le premier profil.",
    "srv.prof.required": "Termes exigés (séparés par des virgules)",
    "srv.prof.ignored": "Termes refusés (séparés par des virgules)",
    "srv.prof.preferred": "Termes préférés, un par ligne : terme = bonus (de -100 à 100)",
    "srv.prof.enabled": "Actif",
    "srv.prof.newRelease": "Nouveau profil de sortie",
    "srv.prof.none": "Aucun profil de sortie : toutes les sorties passent.",
    "srv.prof.saved": "Profil enregistré.",
    "srv.n.series": { one: "série", other: "séries" },
    "srv.n.missing": { one: "tome manquant", other: "tomes manquants" },
  },
  en: {
    "srv.title": "Series",
    "srv.tabs": "Series sections",
    "srv.tab.series": "Series",
    "srv.tab.wanted": "Wanted",
    "srv.tab.calendar": "Calendar",
    "srv.tab.profiles": "Profiles",
    "srv.state.downloaded": "In the library",
    "srv.state.downloading": "Downloading",
    "srv.state.unreleased": "Not out yet",
    "srv.state.unmonitored": "Not monitored",
    "srv.state.missing": "Missing",
    "srv.monitored": "Monitored",
    "srv.unmonitored": "Not monitored",
    "srv.monitorOn": "Monitor series",
    "srv.monitorOff": "Stop monitoring",
    "srv.continuing": "Continuing",
    "srv.ended": "Ended",
    "srv.summary": "{series} · {missing}",
    "srv.filter.label": "Filter series",
    "srv.filter.all": "All",
    "srv.filter.monitored": "Monitored",
    "srv.filter.unmonitored": "Not monitored",
    "srv.filter.missing": "With gaps",
    "srv.filter.continuing": "Continuing",
    "srv.filter.ended": "Ended",
    "srv.find": "Search monitored series",
    "srv.findPlaceholder": "Filter by title",
    "srv.view": "View",
    "srv.view.posters": "Posters",
    "srv.view.table": "Table",
    "srv.col.monitor": "Monitor",
    "srv.col.title": "Title",
    "srv.col.shelf": "Shelf",
    "srv.col.profile": "Profile",
    "srv.col.volumes": "Volumes",
    "srv.col.missing": "Missing",
    "srv.col.next": "Next volume",
    "srv.col.status": "Status",
    "srv.owned": "{owned} of {total}",
    "srv.none": "No series match",
    "srv.noneHint": "Change the filter or clear the search.",
    "srv.empty": "Nothing is monitored yet",
    "srv.emptyHint": "Series of your Kavita library show up here by themselves; monitor a series from its page so Lire fetches its volumes.",
    "srv.bulk": "Edit several",
    "srv.bulkDone": "Done",
    "srv.bulkPick": "Select {name}",
    "srv.bulkCount": "{n} selected",
    "srv.bulkNone": "Tick some series",
    "srv.bulkMonitor": "Monitor",
    "srv.bulkUnmonitor": "Stop monitoring",
    "srv.bulkProfile": "Profile",
    "srv.bulkApply": "Apply",
    "srv.bulkSaved": "{n} series updated.",
    "srv.next": "Volume {n} · {date}",
    "srv.nextNone": "No known date",
    "srv.searchMissing": "Search missing",
    "srv.searchVolume": "Search volume {n}",
    "srv.searching": "Searching",
    "srv.refresh": "Refresh",
    "srv.releases": "See releases",
    "srv.volumes": "Volumes",
    "srv.volume": "Volume {n}",
    "srv.monitorVolume": "Monitor volume {n}",
    "srv.monitorAll": "Monitor all",
    "srv.monitorNone": "Monitor none",
    "srv.noVolumes": "No known volume yet",
    "srv.noVolumesHint": "Lire finds them when it refreshes the series or searches its releases.",
    "srv.settings": "Series settings",
    "srv.profile": "Quality profile",
    "srv.edition": "Locked edition",
    "srv.editionHint": "Standard, Perfect, Deluxe...: two editions are never mixed in one series.",
    "srv.monitorNew": "Monitor new volumes",
    "srv.save": "Save",
    "srv.saved": "Settings saved.",
    "srv.shelf": "Shelf {name}",
    "srv.lastSearch": "Last searched {ago}",
    "srv.neverSearched": "Never searched",
    "srv.unmatched": "Not linked to an entry: look it up once from Search to monitor it.",
    "srv.cutoffUnmet": "Below cutoff",
    "srv.upgrading": "Upgrade on its way",
    "srv.res.grabbed": "{name}: {vols} started.",
    "srv.res.upgraded": "{name}: a better version started for {vols}.",
    "srv.res.requested": "{name}: request sent, waiting for approval.",
    "srv.res.review": "{name}: only a big pack covers what is missing, pick it from the releases.",
    "srv.res.nothing": "{name}: nothing found yet, Lire will try again on its own.",
    "srv.res.error": "{name}: the search failed ({err}).",
    "srv.stat.owned": "in the library",
    "srv.stat.missing": "missing",
    "srv.stat.unreleased": "coming",
    "srv.stat.next": "next volume",
    "srv.wanted.title": "Wanted",
    "srv.wanted.missing": "Missing",
    "srv.wanted.cutoff": "Cutoff unmet",
    "srv.wanted.kind": "Kind of gap",
    "srv.wanted.searchAll": "Search all",
    "srv.wanted.searchAllStarted": "Search started for every monitored series, one at a time.",
    "srv.wanted.searchAllBusy": "A full search is already running.",
    "srv.wanted.empty": "Nothing is missing",
    "srv.wanted.emptyHint": "Every monitored volume already out is in the library or on its way.",
    "srv.wanted.cutoffEmpty": "Everything is good enough",
    "srv.wanted.cutoffHint": "No volume is below its profile's cutoff. Raise a profile's cutoff to upgrade files.",
    "srv.wanted.cutoffLine": "{vols} in {formats}, cutoff {cutoff}",
    "srv.wanted.upgradesOff": "upgrades off in the profile",
    "srv.wanted.auto": "Lire searches the missing volumes of monitored series every day until it finds them.",
    "srv.cal.title": "Calendar",
    "srv.cal.view": "Calendar view",
    "srv.cal.month": "Month",
    "srv.cal.agenda": "Agenda",
    "srv.cal.prev": "Previous month",
    "srv.cal.next": "Next month",
    "srv.cal.today": "Today",
    "srv.cal.todayMark": "today",
    "srv.cal.thisMonth": "This month",
    "srv.cal.upcoming": "Upcoming",
    "srv.cal.empty": "No dated release",
    "srv.cal.emptyHint": "Dates come from publishers when they are known; a monitored series without dates does not show here.",
    "srv.cal.dayEvents": "{date}: {list}",
    "srv.ical.title": "iCal subscription",
    "srv.ical.body": "Add the releases of monitored series to your calendar (Apple Calendar, Google Calendar...). The link is personal.",
    "srv.ical.create": "Create my link",
    "srv.ical.renew": "New link",
    "srv.ical.revoke": "Revoke",
    "srv.ical.active": "A link has been active since {date}. It is shown once only: create a new link to copy it again.",
    "srv.ical.copy": "Copy",
    "srv.ical.copied": "Link copied.",
    "srv.ical.revoked": "Link revoked: subscribed calendars get nothing more.",
    "srv.ical.url": "Subscription link",
    "srv.prof.title": "Profiles",
    "srv.prof.quality": "Quality profiles",
    "srv.prof.qualityHint": "Accepted formats from best to worst, the cutoff from which a volume is good enough, and automatic upgrades below it.",
    "srv.prof.release": "Release profiles",
    "srv.prof.releaseHint": "Apply to every search: required terms (at least one), refused terms, preferred terms with a bonus.",
    "srv.prof.name": "Name",
    "srv.prof.formats": "Formats, best first",
    "srv.prof.allowed": "Accept {f}",
    "srv.prof.up": "Move {f} up",
    "srv.prof.down": "Move {f} down",
    "srv.prof.cutoff": "Cutoff",
    "srv.prof.upgrades": "Upgrade volumes below the cutoff automatically",
    "srv.prof.source": "Source",
    "srv.prof.source.any": "Any",
    "srv.prof.source.digital": "Prefer official digital",
    "srv.prof.source.scan": "Prefer scans",
    "srv.prof.source.digital_only": "Official digital only",
    "srv.prof.seeders": "Minimum seeders",
    "srv.prof.minMb": "Min size per volume (MB, 0 = any)",
    "srv.prof.maxMb": "Max size per volume (MB, 0 = any)",
    "srv.prof.new": "New profile",
    "srv.prof.delete": "Delete",
    "srv.prof.deleteTitle": "Delete the profile {name}?",
    "srv.prof.deleteBody": "Series using it fall back to the first profile.",
    "srv.prof.required": "Required terms (comma separated)",
    "srv.prof.ignored": "Refused terms (comma separated)",
    "srv.prof.preferred": "Preferred terms, one per line: term = bonus (-100 to 100)",
    "srv.prof.enabled": "Enabled",
    "srv.prof.newRelease": "New release profile",
    "srv.prof.none": "No release profile: every release goes through.",
    "srv.prof.saved": "Profile saved.",
    "srv.n.series": { one: "series", other: "series" },
    "srv.n.missing": { one: "missing volume", other: "missing volumes" },
  },
};
export const KEYS = { fr: Object.keys(DICT.fr), en: Object.keys(DICT.en) };

const L = () => (lang === "en" ? "en" : "fr");
const locale = () => (L() === "fr" ? "fr-FR" : "en-GB");
function s(key, params = {}) {
  const value = DICT[L()][key] ?? DICT.fr[key];
  return typeof value === "string" ? value.replace(/\{(\w+)\}/g, (m, k) => (k in params ? String(params[k]) : m)) : key;
}
function sn(n, key) {
  const forms = DICT[L()][key] ?? DICT.fr[key];
  return `${n.toLocaleString(locale())} ${new Intl.PluralRules(L()).select(n) === "one" ? forms.one : forms.other}`;
}

const svg = (body, extra = "") => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"${extra}>${body}</svg>`;
const ICON = {
  bellOff: svg('<path d="M6 16V11a6 6 0 0 1 9.3-5M18 11v5l1.5 2H8M10 20a2 2 0 0 0 4 0M4 4l16 16"/>'),
  up: svg('<path d="M12 19V5m0 0-6 6m6-6 6 6"/>'),
  upgrade: svg('<path d="M12 20V9m0 0-4.5 4.5M12 9l4.5 4.5M5 4h14"/>'),
  grid: svg('<path d="M4 4h6v7H4zM14 4h6v7h-6zM4 15h6v5H4zM14 15h6v5h-6z"/>'),
  table: svg('<path d="M4 6h16M4 12h16M4 18h16"/>'),
  left: svg('<path d="M15 5l-7 7 7 7"/>'),
  right: svg('<path d="m9 5 7 7-7 7"/>'),
  cal: svg('<rect x="4" y="5.5" width="16" height="14.5" rx="1.5"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4"/>'),
  copy: svg('<rect x="8.5" y="8.5" width="11" height="11" rx="1.5"/><path d="M15.5 8.5V5.5a1 1 0 0 0-1-1h-9a1 1 0 0 0-1 1v9a1 1 0 0 0 1 1h3"/>'),
  sliders: svg('<path d="M5 7h9M18 7h1M5 17h3M12 17h7"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>'),
};
const VSTATE = () => ({
  downloaded: { icon: c.ICON.check, tone: "done" },
  downloading: { icon: c.ICON.down, tone: "live" },
  unreleased: { icon: c.ICON.clock, tone: "idle" },
  unmonitored: { icon: ICON.bellOff, tone: "idle" },
  missing: { icon: c.ICON.alert, tone: "bad" },
});

export function init(helpers) {
  c = helpers;
}

const esc = (v) => c.esc(v);
const fmtDate = (iso, opts = { day: "numeric", month: "long", year: "numeric" }) =>
  new Date(`${iso}T12:00:00`).toLocaleDateString(locale(), opts);
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const fold = (x) => String(x || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const langTag = (l) => (l && l !== "fr" ? `<span class="tag">${esc(l === "ja" ? "JP" : l.toUpperCase())}</span>` : "");
const isAdmin = () => c.me.role === "admin";

function stateHtml(state) {
  const st = VSTATE()[state] || VSTATE().missing;
  return `<span class="status" data-tone="${st.tone}">${st.icon}${esc(s(`srv.state.${state}`))}</span>`;
}

function monitorHtml(on) {
  return `<span class="status srv-mon" data-tone="${on ? "live" : "idle"}">${on ? c.ICON.bell : ICON.bellOff}${esc(s(on ? "srv.monitored" : "srv.unmonitored"))}</span>`;
}

function subnav(current) {
  const tabs = [["series", "#/series", "srv.tab.series"], ["wanted", "#/manquants", "srv.tab.wanted"],
    ["calendar", "#/calendrier", "srv.tab.calendar"]];
  if (isAdmin()) tabs.push(["profiles", "#/profils", "srv.tab.profiles"]);
  return `<nav class="seg srv-tabs" aria-label="${esc(s("srv.tabs"))}">${tabs.map(([id, href, key]) =>
    `<a href="${href}"${id === current ? ' aria-current="page"' : ""}>${esc(s(key))}</a>`).join("")}</nav>`;
}

function page(current, title, sub = "") {
  return `<div class="page srv">
    <div class="page-head srv-head"><div><h1 class="page-title">${esc(title)}</h1>${sub}</div>${subnav(current)}</div>
    <div id="srv-body">${c.loadingLine()}</div></div>`;
}

function fail(token, err, retry) {
  if (err instanceof c.AuthError || token !== c.token()) return;
  const box = document.getElementById("srv-body");
  if (box) c.showError(box, err, retry);
}

/** Toast describing what a search did. */
function reportSearch(name, res) {
  const r = res.result;
  if (r.grabbed.length) c.toast(s("srv.res.grabbed", { name, vols: c.humanVolumes(r.grabbed) }));
  else if (r.upgraded.length) c.toast(s("srv.res.upgraded", { name, vols: c.humanVolumes(r.upgraded) }));
  else if (r.requested) c.toast(s("srv.res.requested", { name }));
  else if (r.review.length) c.toast(s("srv.res.review", { name }));
  else c.toast(s("srv.res.nothing", { name }));
}

export async function render(token, parts, params) {
  if (parts[0] === "series" && parts[1]) return renderDetail(token, Number(parts[1]));
  if (parts[0] === "manquants") return renderWanted(token, params.get("type") === "cutoff" ? "cutoff" : "missing");
  if (parts[0] === "calendrier") return renderCalendar(token, params);
  if (parts[0] === "profils" && isAdmin()) return renderProfiles(token);
  return renderIndex(token, params);
}

/* ---------- Series index ---------- */

const FILTERS = {
  all: () => true,
  monitored: (x) => x.monitored,
  unmonitored: (x) => !x.monitored,
  missing: (x) => x.counts.missing > 0,
  continuing: (x) => !x.ended,
  ended: (x) => x.ended,
};

function owned(x) {
  return x.counts.downloaded;
}

function posterCard(x, i, picking, picked) {
  const total = x.counts.total;
  const pct = total ? owned(x) / total : 0;
  const inner = `
    <div class="cover">${c.coverHtml(x.cover, x.title)}${x.lang !== "fr" ? `<span class="lang-badge">${esc(x.lang === "ja" ? "JP" : x.lang.toUpperCase())}</span>` : ""}
      ${picking ? `<span class="srv-tick" aria-hidden="true">${c.ICON.check}</span>` : ""}</div>
    <div class="cover-title">${esc(x.title)}</div>
    <div class="cover-progress" aria-hidden="true"><span data-p="${pct.toFixed(3)}"></span></div>
    <div class="cover-meta srv-meta">${x.monitored ? c.ICON.bell : ICON.bellOff}<span class="visually-hidden">${esc(s(x.monitored ? "srv.monitored" : "srv.unmonitored"))}, </span>
      <span>${esc(s("srv.owned", { owned: owned(x), total }))}</span>
      ${x.counts.missing ? `<span class="srv-gap">${c.ICON.alert}${esc(sn(x.counts.missing, "srv.n.missing"))}</span>` : ""}</div>`;
  if (picking) {
    return `<label class="cover-link srv-card srv-pick" data-i="${Math.min(i, 24)}"><input type="checkbox" data-pick="${x.id}"${picked.has(x.id) ? " checked" : ""} aria-label="${esc(s("srv.bulkPick", { name: x.title }))}">${inner}</label>`;
  }
  return `<a class="cover-link srv-card" href="#/series/${x.id}" data-i="${Math.min(i, 24)}">${inner}</a>`;
}

function tableHtml(rows, picking, picked) {
  return `<div class="srv-table-wrap"><table class="srv-table">
    <thead><tr>${picking ? '<th scope="col"><span class="visually-hidden">✓</span></th>' : ""}
      <th scope="col">${esc(s("srv.col.monitor"))}</th><th scope="col">${esc(s("srv.col.title"))}</th>
      <th scope="col">${esc(s("srv.col.volumes"))}</th><th scope="col">${esc(s("srv.col.missing"))}</th>
      <th scope="col">${esc(s("srv.col.next"))}</th><th scope="col">${esc(s("srv.col.profile"))}</th>
      <th scope="col">${esc(s("srv.col.status"))}</th></tr></thead>
    <tbody>${rows.map((x) => `<tr>
      ${picking ? `<td><input type="checkbox" class="srv-check" data-pick="${x.id}"${picked.has(x.id) ? " checked" : ""} aria-label="${esc(s("srv.bulkPick", { name: x.title }))}"></td>` : ""}
      <td data-label="${esc(s("srv.col.monitor"))}">${monitorHtml(x.monitored)}</td>
      <th scope="row" data-label="${esc(s("srv.col.title"))}"><a href="#/series/${x.id}">${esc(x.title)}</a> ${langTag(x.lang)}</th>
      <td data-label="${esc(s("srv.col.volumes"))}" class="tnum"><span>${esc(s("srv.owned", { owned: owned(x), total: x.counts.total }))}</span>
        <span class="bar srv-bar" aria-hidden="true" data-tone="done"><span data-p="${(x.counts.total ? owned(x) / x.counts.total : 0).toFixed(3)}"></span></span></td>
      <td data-label="${esc(s("srv.col.missing"))}" class="tnum">${x.counts.missing ? `<span class="status" data-tone="bad">${c.ICON.alert}${x.counts.missing}</span>` : "0"}</td>
      <td data-label="${esc(s("srv.col.next"))}">${x.next ? esc(s("srv.next", { n: x.next.number, date: fmtDate(x.next.date, { day: "numeric", month: "short", year: "numeric" }) })) : `<span class="hint">${esc(s("srv.nextNone"))}</span>`}</td>
      <td data-label="${esc(s("srv.col.profile"))}">${esc(x.profile.name)}</td>
      <td data-label="${esc(s("srv.col.status"))}">${esc(s(x.ended ? "srv.ended" : "srv.continuing"))}</td></tr>`).join("")}</tbody></table></div>`;
}

async function renderIndex(token, params) {
  c.setView(page("series", s("srv.title"), '<p class="page-sub" id="srv-sum"></p>'), { nav: "servarr" });
  let data;
  try { data = await c.api("/api/servarr/series"); } catch (err) { return fail(token, err, () => renderIndex(token, params)); }
  if (token !== c.token()) return;
  const ui = { filter: FILTERS[params.get("f")] ? params.get("f") : "all", q: "", picking: false, picked: new Set(),
    view: (() => { try { return localStorage.getItem("lire:srv-view") || "posters"; } catch { return "posters"; } })() };
  const all = data.series;
  const missing = all.reduce((n, x) => n + (x.monitored ? x.counts.missing : 0), 0);
  document.getElementById("srv-sum").textContent = s("srv.summary", { series: sn(all.length, "srv.n.series"), missing: sn(missing, "srv.n.missing") });
  const box = document.getElementById("srv-body");
  if (!all.length) {
    box.innerHTML = c.stateHtml({ icon: c.ICON.bell, title: s("srv.empty"), body: s("srv.emptyHint") });
    return;
  }
  box.innerHTML = `
    <div class="srv-bar-top">
      <div class="chips" role="group" aria-label="${esc(s("srv.filter.label"))}">${Object.keys(FILTERS).map((f) =>
        `<button class="chip" type="button" data-filter="${f}" aria-pressed="${f === ui.filter}">${esc(s(`srv.filter.${f}`))} <small>${all.filter(FILTERS[f]).length}</small></button>`).join("")}</div>
      <div class="srv-tools">
        <div class="search-box search-box-compact srv-find">${c.ICON.search}<input class="input" type="search" id="srv-q" aria-label="${esc(s("srv.find"))}" placeholder="${esc(s("srv.findPlaceholder"))}" autocomplete="off"></div>
        <div class="seg srv-view" role="group" aria-label="${esc(s("srv.view"))}">
          <button type="button" data-view="posters" aria-pressed="${ui.view === "posters"}">${ICON.grid}<span>${esc(s("srv.view.posters"))}</span></button>
          <button type="button" data-view="table" aria-pressed="${ui.view === "table"}">${ICON.table}<span>${esc(s("srv.view.table"))}</span></button>
        </div>
        ${isAdmin() ? `<button class="btn btn-secondary btn-small" type="button" id="srv-bulk" aria-pressed="false">${ICON.sliders}<span>${esc(s("srv.bulk"))}</span></button>` : ""}
      </div>
    </div>
    <div id="srv-list"></div>
    <div class="actionbar srv-actionbar" id="srv-actions" hidden>
      <div class="actionbar-text" aria-live="polite"><strong id="srv-count"></strong></div>
      <div class="srv-bulk-actions">
        <button class="btn btn-secondary btn-small" type="button" data-bulk="on">${c.ICON.bell} ${esc(s("srv.bulkMonitor"))}</button>
        <button class="btn btn-secondary btn-small" type="button" data-bulk="off">${ICON.bellOff} ${esc(s("srv.bulkUnmonitor"))}</button>
        <label class="visually-hidden" for="srv-bulk-profile">${esc(s("srv.bulkProfile"))}</label>
        <select class="input srv-select" id="srv-bulk-profile">${data.profiles.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("")}</select>
        <button class="btn btn-secondary btn-small" type="button" data-bulk="profile">${esc(s("srv.bulkApply"))}</button>
      </div>
    </div>`;
  const list = box.querySelector("#srv-list");
  const draw = () => {
    const rows = all.filter(FILTERS[ui.filter]).filter((x) => !ui.q || fold(x.title).includes(fold(ui.q)));
    if (!rows.length) list.innerHTML = c.stateHtml({ icon: c.ICON.search, title: s("srv.none"), body: s("srv.noneHint"), compact: true });
    else if (ui.view === "table") list.innerHTML = tableHtml(rows, ui.picking, ui.picked);
    else list.innerHTML = `<div class="covers srv-covers">${rows.map((x, i) => posterCard(x, i, ui.picking, ui.picked)).join("")}</div>`;
    c.applyStagger(list);
    const bar = box.querySelector("#srv-actions");
    bar.hidden = !ui.picking;
    document.body.classList.toggle("has-actionbar", ui.picking);
    box.querySelector("#srv-count").textContent = ui.picked.size ? s("srv.bulkCount", { n: ui.picked.size }) : s("srv.bulkNone");
    bar.querySelectorAll("button").forEach((b) => { b.disabled = !ui.picked.size; });
  };
  draw();
  box.querySelectorAll("[data-filter]").forEach((b) => b.addEventListener("click", () => {
    ui.filter = b.dataset.filter;
    box.querySelectorAll("[data-filter]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    draw();
  }));
  box.querySelectorAll("[data-view]").forEach((b) => b.addEventListener("click", () => {
    ui.view = b.dataset.view;
    try { localStorage.setItem("lire:srv-view", ui.view); } catch { /* private mode */ }
    box.querySelectorAll("[data-view]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    draw();
  }));
  box.querySelector("#srv-q").addEventListener("input", (e) => { ui.q = e.target.value.trim(); draw(); });
  box.querySelector("#srv-bulk")?.addEventListener("click", (e) => {
    ui.picking = !ui.picking;
    ui.picked.clear();
    e.currentTarget.setAttribute("aria-pressed", String(ui.picking));
    e.currentTarget.querySelector("span").textContent = s(ui.picking ? "srv.bulkDone" : "srv.bulk");
    draw();
  });
  list.addEventListener("change", (e) => {
    const box2 = e.target.closest("[data-pick]");
    if (!box2) return;
    const id = Number(box2.dataset.pick);
    if (box2.checked) ui.picked.add(id); else ui.picked.delete(id);
    draw();
    list.querySelector(`[data-pick="${id}"]`)?.focus();
  });
  box.querySelectorAll("[data-bulk]").forEach((b) => b.addEventListener("click", async () => {
    const body = { ids: [...ui.picked] };
    if (b.dataset.bulk === "profile") body.profile_id = Number(box.querySelector("#srv-bulk-profile").value);
    else body.monitored = b.dataset.bulk === "on";
    b.disabled = true;
    try {
      await c.api("/api/admin/servarr/bulk", { method: "POST", body });
      c.toast(s("srv.bulkSaved", { n: body.ids.length }));
      document.body.classList.remove("has-actionbar");
      renderIndex(token, new URLSearchParams({ f: ui.filter }));
    } catch (err) {
      b.disabled = false;
      if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
    }
  }));
}

/* ---------- Series detail ---------- */

function volRow(v, data) {
  const name = s("srv.volume", { n: v.number });
  const tags = [v.format ? `<span class="tag">${esc(v.format.toUpperCase())}</span>` : "",
    v.cutoff_unmet ? `<span class="tag state">${ICON.upgrade}${esc(s("srv.cutoffUnmet"))}</span>` : "",
    v.upgrading ? `<span class="tag state">${c.ICON.down}${esc(s("srv.upgrading"))}</span>` : ""].join("");
  const canSearch = data.searchable && v.state !== "downloaded" && v.state !== "downloading" && v.state !== "unreleased";
  return `<li class="srv-vol" data-state="${v.state}">
    <span class="srv-vol-n tnum" aria-hidden="true">${v.number}</span>
    <div class="srv-vol-main"><strong class="visually-hidden">${esc(name)}</strong>${stateHtml(v.state)}
      <span class="srv-vol-meta">${v.date ? `<span>${c.ICON.clock}${esc(fmtDate(v.date))}</span>` : ""}${tags}${v.file ? `<span class="srv-file" title="${esc(v.file)}">${esc(v.file)}</span>` : ""}</span></div>
    <div class="srv-vol-actions">
      ${canSearch ? `<button class="btn btn-icon btn-quiet" type="button" data-vsearch="${v.number}" aria-label="${esc(s("srv.searchVolume", { n: v.number }))}">${c.ICON.search}</button>` : ""}
      ${data.can_edit ? `<button class="btn btn-icon btn-quiet srv-vmon" type="button" data-vmon="${v.number}" aria-pressed="${v.monitored}" aria-label="${esc(s("srv.monitorVolume", { n: v.number }))}">${v.monitored ? c.ICON.bell : ICON.bellOff}</button>` : ""}
    </div></li>`;
}

async function renderDetail(token, id) {
  c.setView(`<div class="page srv">${c.backLink("#/series")}<div id="srv-body">${c.loadingLine()}</div></div>`, { nav: "servarr" });
  let data;
  try { data = await c.api(`/api/servarr/series/${id}`); } catch (err) { return fail(token, err, () => renderDetail(token, id)); }
  if (token !== c.token()) return;
  drawDetail(token, id, data);
}

function drawDetail(token, id, data) {
  const box = document.getElementById("srv-body");
  if (!box) return;
  const cnt = data.counts;
  const last = data.last_result;
  const lastLine = !data.searchable ? s("srv.unmatched")
    : data.searched_at ? s("srv.lastSearch", { ago: c.relTime(data.searched_at) }) : s("srv.neverSearched");
  const facts = [s(data.ended ? "srv.ended" : "srv.continuing"), s("srv.shelf", { name: data.shelf }), data.profile.name,
    data.variant !== "Standard" ? data.variant : null].filter(Boolean);
  box.innerHTML = `
    <div class="series srv-detail">
      <aside class="series-cover">
        <div class="cover">${c.coverHtml(data.cover, data.title, "(max-width: 699px) 120px, (max-width: 900px) 160px, 300px")}</div>
        <div class="series-actions">
          ${data.searchable ? `<button class="btn btn-primary" type="button" id="srv-search"${cnt.missing ? "" : " disabled"}>${c.ICON.search} ${esc(s("srv.searchMissing"))}</button>` : ""}
          ${data.can_edit ? `<button class="btn btn-follow" type="button" id="srv-monitor" aria-pressed="${data.monitored}">${data.monitored ? c.ICON.bell : ICON.bellOff} <span>${esc(s(data.monitored ? "srv.monitored" : "srv.monitorOn"))}</span></button>` : monitorHtml(data.monitored)}
          ${data.releases_link ? `<a class="btn btn-secondary" href="${esc(data.releases_link)}">${c.ICON.books} ${esc(s("srv.releases"))}</a>` : ""}
          <button class="btn btn-quiet" type="button" id="srv-refresh">${c.ICON.refresh} ${esc(s("srv.refresh"))}</button>
        </div>
      </aside>
      <article>
        <header class="series-head">
          <h1 class="series-title">${esc(data.title)} ${langTag(data.lang)}</h1>
          <p class="facts">${facts.map((f) => `<span>${esc(f)}</span>`).join("")}</p>
        </header>
        <dl class="srv-stats">
          <div class="stat"><dd class="tnum">${esc(s("srv.owned", { owned: cnt.downloaded, total: cnt.total }))}</dd><dt>${esc(s("srv.stat.owned"))}</dt></div>
          <div class="stat"><dd class="tnum">${cnt.missing}</dd><dt>${esc(s("srv.stat.missing"))}</dt></div>
          <div class="stat"><dd class="tnum">${cnt.unreleased}</dd><dt>${esc(s("srv.stat.unreleased"))}</dt></div>
          <div class="stat">${data.next ? `<dd>${esc(s("srv.next", { n: data.next.number, date: fmtDate(data.next.date, { day: "numeric", month: "short" }) }))}</dd>` : `<dd class="srv-dd-quiet">${esc(s("srv.nextNone"))}</dd>`}<dt>${esc(s("srv.stat.next"))}</dt></div>
        </dl>
        <p class="hint srv-last"${last?.error ? ' data-tone="bad"' : ""}>${esc(lastLine)}${last?.error ? ` · ${esc(s("srv.res.error", { name: data.title, err: last.error }))}` : ""}${!last?.error && last?.review?.length ? ` · ${esc(s("srv.res.review", { name: data.title }))}` : ""}</p>
        ${data.can_edit ? `
        <details class="more srv-settings">
          <summary><span>${ICON.sliders} ${esc(s("srv.settings"))}</span>${c.ICON.chevron}</summary>
          <form class="srv-form" id="srv-settings">
            <div class="field"><label for="srv-profile">${esc(s("srv.profile"))}</label>
              <select class="input" id="srv-profile">${data.profiles.map((p) => `<option value="${p.id}"${p.id === data.profile.id ? " selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>
            <div class="field"><label for="srv-variant">${esc(s("srv.edition"))}</label>
              <input class="input" id="srv-variant" maxlength="40" value="${esc(data.variant)}" aria-describedby="srv-variant-hint"><p class="hint" id="srv-variant-hint">${esc(s("srv.editionHint"))}</p></div>
            <label class="srv-check-line"><input type="checkbox" id="srv-new"${data.monitor_new ? " checked" : ""}> ${esc(s("srv.monitorNew"))}</label>
            <div><button class="btn btn-secondary btn-small" type="submit">${esc(s("srv.save"))}</button></div>
          </form>
        </details>` : ""}
        <section class="block" aria-labelledby="h-srv-vols">
          <div class="srv-vols-head"><h2 class="block-title" id="h-srv-vols">${esc(s("srv.volumes"))} <small>${cnt.total}</small></h2>
            ${data.can_edit && data.volumes.length ? `<div class="srv-vols-tools"><button class="btn btn-quiet btn-small" type="button" data-all="1">${c.ICON.bell} ${esc(s("srv.monitorAll"))}</button><button class="btn btn-quiet btn-small" type="button" data-all="0">${ICON.bellOff} ${esc(s("srv.monitorNone"))}</button></div>` : ""}</div>
          ${data.volumes.length ? `<ol class="srv-vols">${data.volumes.map((v) => volRow(v, data)).join("")}</ol>`
            : c.stateHtml({ title: s("srv.noVolumes"), body: s("srv.noVolumesHint"), compact: true })}
        </section>
      </article>
    </div>`;
  c.applyStagger(box);
  const redraw = (next) => { if (token === c.token()) drawDetail(token, id, next); };
  const busy = async (btn, fn) => {
    if (btn) btn.disabled = true;
    try { await fn(); } catch (err) {
      if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
      if (btn) btn.disabled = false;
    }
  };
  box.querySelector("#srv-search")?.addEventListener("click", (e) => busy(e.currentTarget, async () => {
    const btn = e.currentTarget;
    btn.innerHTML = `${c.spinner} ${esc(s("srv.searching"))}`;
    const res = await c.api(`/api/servarr/series/${id}/search`, { method: "POST", body: {} });
    reportSearch(data.title, res);
    redraw(res.series);
  }));
  box.querySelector("#srv-monitor")?.addEventListener("click", (e) => busy(e.currentTarget, async () => {
    redraw(await c.api(`/api/servarr/series/${id}`, { method: "POST", body: { monitored: !data.monitored } }));
    document.getElementById("srv-monitor")?.focus();
  }));
  box.querySelector("#srv-refresh").addEventListener("click", (e) => busy(e.currentTarget, async () => {
    e.currentTarget.innerHTML = `${c.spinner} ${esc(s("srv.refresh"))}`;
    redraw(await c.api(`/api/servarr/series/${id}/refresh`, { method: "POST" }));
  }));
  box.querySelector("#srv-settings")?.addEventListener("submit", (e) => {
    e.preventDefault();
    busy(e.submitter, async () => {
      redraw(await c.api(`/api/servarr/series/${id}`, { method: "POST", body: {
        profile_id: Number(box.querySelector("#srv-profile").value), variant: box.querySelector("#srv-variant").value.trim() || "Standard",
        monitor_new: box.querySelector("#srv-new").checked } }));
      c.toast(s("srv.saved"));
    });
  });
  box.querySelectorAll("[data-all]").forEach((b) => b.addEventListener("click", () => busy(b, async () => {
    redraw(await c.api(`/api/servarr/series/${id}/volumes`, { method: "POST", body: {
      numbers: data.volumes.map((v) => v.number), monitored: b.dataset.all === "1" } }));
  })));
  box.querySelector(".srv-vols")?.addEventListener("click", (e) => {
    const mon = e.target.closest("[data-vmon]");
    const find = e.target.closest("[data-vsearch]");
    if (mon) {
      const n = Number(mon.dataset.vmon);
      busy(mon, async () => {
        redraw(await c.api(`/api/servarr/series/${id}/volumes`, { method: "POST", body: { numbers: [n], monitored: mon.getAttribute("aria-pressed") !== "true" } }));
        document.querySelector(`[data-vmon="${n}"]`)?.focus();
      });
    } else if (find) {
      const n = Number(find.dataset.vsearch);
      find.innerHTML = c.spinner;
      busy(find, async () => {
        const res = await c.api(`/api/servarr/series/${id}/search`, { method: "POST", body: { numbers: [n] } });
        reportSearch(`${data.title} T${n}`, res);
        redraw(res.series);
      });
    }
  });
}

/* ---------- Wanted ---------- */

function groupBySeries(items) {
  const out = new Map();
  for (const it of items) {
    const g = out.get(it.series_id) || { ...it, numbers: [], formats: new Set() };
    g.numbers.push(it.number);
    if (it.format) g.formats.add(it.format.toUpperCase());
    out.set(it.series_id, g);
  }
  return [...out.values()];
}

async function renderWanted(token, kind) {
  c.setView(page("wanted", s("srv.wanted.title"), `<p class="page-sub">${esc(s("srv.wanted.auto"))}</p>`), { nav: "servarr" });
  let missing, cutoff;
  try {
    [missing, cutoff] = await Promise.all([c.api("/api/servarr/wanted?kind=missing"), c.api("/api/servarr/wanted?kind=cutoff")]);
  } catch (err) { return fail(token, err, () => renderWanted(token, kind)); }
  if (token !== c.token()) return;
  const data = kind === "cutoff" ? cutoff : missing;
  const groups = groupBySeries(data.items);
  const box = document.getElementById("srv-body");
  const empty = kind === "cutoff"
    ? c.stateHtml({ icon: c.ICON.check, title: s("srv.wanted.cutoffEmpty"), body: s("srv.wanted.cutoffHint") })
    : c.stateHtml({ icon: c.ICON.check, title: s("srv.wanted.empty"), body: s("srv.wanted.emptyHint") });
  box.innerHTML = `
    <div class="srv-bar-top">
      <div class="seg" role="group" aria-label="${esc(s("srv.wanted.kind"))}">
        <a href="#/manquants"${kind === "missing" ? ' aria-current="page"' : ""}>${esc(s("srv.wanted.missing"))} <small>${missing.total}</small></a>
        <a href="#/manquants?type=cutoff"${kind === "cutoff" ? ' aria-current="page"' : ""}>${esc(s("srv.wanted.cutoff"))} <small>${cutoff.total}</small></a>
      </div>
      ${isAdmin() && kind === "missing" && missing.total ? `<button class="btn btn-secondary btn-small" type="button" id="srv-all">${c.ICON.search} ${esc(s("srv.wanted.searchAll"))}</button>` : ""}
    </div>
    ${groups.length ? `<div class="list srv-wanted">${groups.map((g) => {
      const line = kind === "cutoff"
        ? s("srv.wanted.cutoffLine", { vols: c.humanVolumes(g.numbers), formats: [...g.formats].join(", "), cutoff: g.cutoff.toUpperCase() }) + (g.upgrades ? "" : ` · ${s("srv.wanted.upgradesOff")}`)
        : c.humanVolumes(g.numbers);
      const when = g.searched_at ? s("srv.lastSearch", { ago: c.relTime(g.searched_at) }) : s("srv.neverSearched");
      return `<div class="row" data-tone="${kind === "cutoff" ? "idle" : "bad"}">
        <span class="row-lead" aria-hidden="true">${kind === "cutoff" ? ICON.upgrade : c.ICON.alert}</span>
        <div class="row-main">
          <div class="row-title"><a href="#/series/${g.series_id}">${esc(g.title)}</a>${langTag(g.lang)}</div>
          <div class="row-meta"><span>${esc(line)}</span><span class="hint">${esc(g.searchable ? when : s("srv.unmatched"))}</span></div>
        </div>
        <div class="row-actions">${g.searchable ? `<button class="btn btn-secondary btn-small" type="button" data-search="${g.series_id}" data-numbers="${g.numbers.join(",")}" data-name="${esc(g.title)}">${c.ICON.search} ${esc(s("srv.searchMissing"))}</button>` : ""}</div>
      </div>`;
    }).join("")}</div>` : empty}`;
  box.querySelector("#srv-all")?.addEventListener("click", async (e) => {
    e.currentTarget.disabled = true;
    try {
      const res = await c.api("/api/admin/servarr/search-all", { method: "POST" });
      c.toast(s(res.started ? "srv.wanted.searchAllStarted" : "srv.wanted.searchAllBusy"));
    } catch (err) { if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true); }
  });
  box.querySelectorAll("[data-search]").forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    b.innerHTML = `${c.spinner} ${esc(s("srv.searching"))}`;
    try {
      const res = await c.api(`/api/servarr/series/${b.dataset.search}/search`, { method: "POST", body: { numbers: b.dataset.numbers.split(",").map(Number) } });
      reportSearch(b.dataset.name, res);
      if (token === c.token()) renderWanted(token, kind);
    } catch (err) {
      if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
      b.disabled = false;
      b.innerHTML = `${c.ICON.search} ${esc(s("srv.searchMissing"))}`;
    }
  }));
}

/* ---------- Calendar ---------- */

function monthStart(param) {
  const m = /^(\d{4})-(\d{2})$/.exec(param || "");
  const now = new Date();
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, 1) : new Date(now.getFullYear(), now.getMonth(), 1);
}

const monthParam = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;

function eventLine(e) {
  return `<a class="row srv-event" href="#/series/${e.series_id}">
    <span class="row-lead" aria-hidden="true">${VSTATE()[e.state]?.icon || c.ICON.clock}</span>
    <div class="row-main"><div class="row-title">${esc(e.title)} <span class="srv-tnum tnum">${esc(s("srv.volume", { n: e.number }))}</span>${langTag(e.lang)}</div>
      <div class="row-meta">${stateHtml(e.state)}</div></div>
    <div class="row-side">${esc(fmtDate(e.date, { weekday: "short", day: "numeric", month: "short" }))}</div></a>`;
}

function agendaHtml(events) {
  const days = new Map();
  for (const e of events) days.set(e.date, [...(days.get(e.date) || []), e]);
  return [...days.entries()].map(([d, evts]) => `<section class="srv-day" aria-label="${esc(fmtDate(d))}">
    <h3 class="srv-day-title">${esc(fmtDate(d, { weekday: "long", day: "numeric", month: "long" }))}</h3>
    <div class="list">${evts.map(eventLine).join("")}</div></section>`).join("");
}

function monthGrid(first, events, today) {
  const start = new Date(first);
  start.setDate(1 - ((first.getDay() + 6) % 7)); // weeks start on Monday
  const byDay = new Map();
  for (const e of events) byDay.set(e.date, [...(byDay.get(e.date) || []), e]);
  const heads = [...Array(7)].map((_, i) => new Date(2024, 0, 1 + i).toLocaleDateString(locale(), { weekday: "short" }));
  const cells = [];
  for (let i = 0; i < 42; i++) {
    const d = new Date(start);
    d.setDate(start.getDate() + i);
    if (i === 35 && d.getMonth() !== first.getMonth()) break;
    const iso = isoDay(d);
    const evts = byDay.get(iso) || [];
    const label = evts.length ? s("srv.cal.dayEvents", { date: fmtDate(iso), list: evts.map((e) => `${e.title} T${e.number}`).join(", ") }) : fmtDate(iso);
    cells.push(`<li class="srv-cell${d.getMonth() !== first.getMonth() ? " srv-out" : ""}${iso === today ? " srv-today" : ""}" aria-label="${esc(label)}${iso === today ? `, ${esc(s("srv.cal.todayMark"))}` : ""}">
      <span class="srv-daynum tnum" aria-hidden="true">${d.getDate()}</span>
      ${evts.length ? `<span class="srv-count tnum" aria-hidden="true">${evts.length}</span><ul class="srv-chips" aria-hidden="true">${evts.slice(0, 3).map((e) =>
        `<li class="srv-chip" data-state="${e.state}">${VSTATE()[e.state]?.icon || ""}<span>${esc(e.title)} T${e.number}</span></li>`).join("")}${evts.length > 3 ? `<li class="srv-more">+${evts.length - 3}</li>` : ""}</ul>` : ""}</li>`);
  }
  return `<div class="srv-month"><ol class="srv-heads" aria-hidden="true">${heads.map((h) => `<li>${esc(h)}</li>`).join("")}</ol><ol class="srv-grid">${cells.join("")}</ol></div>`;
}

async function renderCalendar(token, params) {
  const view = params.get("vue") === "agenda" ? "agenda" : "mois";
  const first = monthStart(params.get("m"));
  c.setView(page("calendar", s("srv.cal.title")), { nav: "servarr" });
  const today = isoDay(new Date());
  const start = view === "agenda" ? today : isoDay(new Date(first.getFullYear(), first.getMonth(), 1 - 7));
  const endDate = view === "agenda" ? new Date(Date.now() + 183 * 86400000) : new Date(first.getFullYear(), first.getMonth() + 1, 7);
  let data;
  let ical;
  try {
    [data, ical] = await Promise.all([c.api(`/api/calendar?start=${start}&end=${isoDay(endDate)}`), c.api("/api/me/ical")]);
  } catch (err) { return fail(token, err, () => renderCalendar(token, params)); }
  if (token !== c.token()) return;
  const prev = new Date(first.getFullYear(), first.getMonth() - 1, 1);
  const next = new Date(first.getFullYear(), first.getMonth() + 1, 1);
  const inMonth = data.events.filter((e) => e.date.startsWith(monthParam(first)));
  const listed = view === "agenda" ? data.events : inMonth;
  const box = document.getElementById("srv-body");
  box.innerHTML = `
    <div class="srv-bar-top">
      <div class="seg" role="group" aria-label="${esc(s("srv.cal.view"))}">
        <a href="#/calendrier?vue=mois&m=${monthParam(first)}"${view === "mois" ? ' aria-current="page"' : ""}>${esc(s("srv.cal.month"))}</a>
        <a href="#/calendrier?vue=agenda"${view === "agenda" ? ' aria-current="page"' : ""}>${esc(s("srv.cal.agenda"))}</a>
      </div>
      ${view === "mois" ? `<div class="srv-monthnav">
        <a class="btn btn-icon btn-secondary" href="#/calendrier?vue=mois&m=${monthParam(prev)}" aria-label="${esc(s("srv.cal.prev"))}">${ICON.left}</a>
        <h2 class="srv-monthname" aria-live="polite">${esc(first.toLocaleDateString(locale(), { month: "long", year: "numeric" }))}</h2>
        <a class="btn btn-icon btn-secondary" href="#/calendrier?vue=mois&m=${monthParam(next)}" aria-label="${esc(s("srv.cal.next"))}">${ICON.right}</a>
        <a class="btn btn-quiet btn-small" href="#/calendrier?vue=mois">${esc(s("srv.cal.today"))}</a></div>` : ""}
    </div>
    ${view === "mois" ? monthGrid(first, data.events, today) : ""}
    <section class="section srv-agenda" aria-labelledby="h-srv-agenda">
      <h2 class="block-title" id="h-srv-agenda">${esc(s(view === "mois" ? "srv.cal.thisMonth" : "srv.cal.upcoming"))} <small>${listed.length}</small></h2>
      ${listed.length ? agendaHtml(listed) : c.stateHtml({ icon: ICON.cal, title: s("srv.cal.empty"), body: s("srv.cal.emptyHint"), compact: true })}
    </section>
    <section class="section srv-ical" aria-labelledby="h-srv-ical" id="srv-ical"></section>`;
  drawIcal(box.querySelector("#srv-ical"), ical);
}

function drawIcal(box, status, url = "") {
  box.innerHTML = `<h2 class="block-title" id="h-srv-ical">${ICON.cal} ${esc(s("srv.ical.title"))}</h2>
    <p class="hint">${esc(s("srv.ical.body"))}</p>
    ${url ? `<div class="srv-ical-url"><label class="visually-hidden" for="srv-ical-url">${esc(s("srv.ical.url"))}</label><input class="input" id="srv-ical-url" readonly value="${esc(url)}">
      <button class="btn btn-secondary btn-small" type="button" data-ical="copy">${ICON.copy} ${esc(s("srv.ical.copy"))}</button></div>`
      : status.active ? `<p>${esc(s("srv.ical.active", { date: new Date(status.created_at * 1000).toLocaleDateString(locale()) }))}</p>` : ""}
    <div class="state-actions">
      <button class="btn btn-secondary btn-small" type="button" data-ical="new">${esc(s(status.active || url ? "srv.ical.renew" : "srv.ical.create"))}</button>
      ${status.active || url ? `<button class="btn btn-quiet btn-small" type="button" data-ical="revoke">${esc(s("srv.ical.revoke"))}</button>` : ""}
    </div>`;
  box.querySelectorAll("[data-ical]").forEach((b) => b.addEventListener("click", async () => {
    const what = b.dataset.ical;
    if (what === "copy") {
      const input = box.querySelector("#srv-ical-url");
      try { await navigator.clipboard.writeText(input.value); c.toast(s("srv.ical.copied")); } catch { input.select(); }
      return;
    }
    b.disabled = true;
    try {
      if (what === "new") {
        const res = await c.api("/api/me/ical", { method: "POST" });
        drawIcal(box, { active: true, created_at: Date.now() / 1000 }, res.url);
        box.querySelector("#srv-ical-url")?.focus();
      } else {
        await c.api("/api/me/ical", { method: "DELETE" });
        c.toast(s("srv.ical.revoked"));
        drawIcal(box, { active: false });
      }
    } catch (err) {
      b.disabled = false;
      if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true);
    }
  }));
}

/* ---------- Profiles (admin) ---------- */

function qualityForm(p, formats, sources) {
  const order = [...p.formats, ...formats.filter((f) => !p.formats.includes(f))];
  return `<form class="srv-prof" data-pid="${p.id || ""}">
    <div class="field"><label for="qp-name-${p.id || "new"}">${esc(s("srv.prof.name"))}</label><input class="input" id="qp-name-${p.id || "new"}" name="name" maxlength="40" required value="${esc(p.name)}"></div>
    <fieldset class="srv-fieldset"><legend>${esc(s("srv.prof.formats"))}</legend>
      <ol class="srv-formats">${order.map((f) => `<li data-format="${f}">
        <label class="srv-check-line"><input type="checkbox" name="fmt" value="${f}"${p.formats.includes(f) ? " checked" : ""} aria-label="${esc(s("srv.prof.allowed", { f: f.toUpperCase() }))}"> <span class="tag">${f.toUpperCase()}</span></label>
        <button class="btn btn-icon btn-quiet" type="button" data-move="-1" aria-label="${esc(s("srv.prof.up", { f: f.toUpperCase() }))}">${ICON.up}</button>
        <button class="btn btn-icon btn-quiet srv-down" type="button" data-move="1" aria-label="${esc(s("srv.prof.down", { f: f.toUpperCase() }))}">${ICON.up}</button></li>`).join("")}</ol>
    </fieldset>
    <div class="srv-form-grid">
      <div class="field"><label for="qp-cut-${p.id || "new"}">${esc(s("srv.prof.cutoff"))}</label><select class="input" id="qp-cut-${p.id || "new"}" name="cutoff">${formats.map((f) => `<option value="${f}"${f === p.cutoff ? " selected" : ""}>${f.toUpperCase()}</option>`).join("")}</select></div>
      <div class="field"><label for="qp-src-${p.id || "new"}">${esc(s("srv.prof.source"))}</label><select class="input" id="qp-src-${p.id || "new"}" name="source">${sources.map((x) => `<option value="${x}"${x === p.source ? " selected" : ""}>${esc(s(`srv.prof.source.${x}`))}</option>`).join("")}</select></div>
      <div class="field"><label for="qp-seed-${p.id || "new"}">${esc(s("srv.prof.seeders"))}</label><input class="input" type="number" min="0" max="1000" id="qp-seed-${p.id || "new"}" name="min_seeders" value="${p.min_seeders}"></div>
      <div class="field"><label for="qp-min-${p.id || "new"}">${esc(s("srv.prof.minMb"))}</label><input class="input" type="number" min="0" step="1" id="qp-min-${p.id || "new"}" name="min_mb" value="${p.min_mb}"></div>
      <div class="field"><label for="qp-max-${p.id || "new"}">${esc(s("srv.prof.maxMb"))}</label><input class="input" type="number" min="0" step="1" id="qp-max-${p.id || "new"}" name="max_mb" value="${p.max_mb}"></div>
    </div>
    <label class="srv-check-line"><input type="checkbox" name="upgrades"${p.upgrades ? " checked" : ""}> ${esc(s("srv.prof.upgrades"))}</label>
    <div class="state-actions"><button class="btn btn-secondary btn-small" type="submit">${esc(s("srv.save"))}</button>
      ${p.id ? `<button class="btn btn-quiet btn-small" type="button" data-delete>${c.ICON.trash} ${esc(s("srv.prof.delete"))}</button>` : ""}</div>
  </form>`;
}

function releaseForm(rp) {
  const id = rp.id || "new";
  return `<form class="srv-prof" data-rid="${rp.id || ""}">
    <div class="srv-form-grid">
      <div class="field"><label for="rp-name-${id}">${esc(s("srv.prof.name"))}</label><input class="input" id="rp-name-${id}" name="name" maxlength="40" required value="${esc(rp.name)}"></div>
      <div class="field"><label for="rp-req-${id}">${esc(s("srv.prof.required"))}</label><input class="input" id="rp-req-${id}" name="required" value="${esc(rp.required.join(", "))}"></div>
      <div class="field"><label for="rp-ign-${id}">${esc(s("srv.prof.ignored"))}</label><input class="input" id="rp-ign-${id}" name="ignored" value="${esc(rp.ignored.join(", "))}"></div>
    </div>
    <div class="field"><label for="rp-pref-${id}">${esc(s("srv.prof.preferred"))}</label><textarea class="input srv-textarea" id="rp-pref-${id}" name="preferred" rows="3">${esc(rp.preferred.map(([term, score]) => `${term} = ${score}`).join("\n"))}</textarea></div>
    <label class="srv-check-line"><input type="checkbox" name="enabled"${rp.enabled ? " checked" : ""}> ${esc(s("srv.prof.enabled"))}</label>
    <div class="state-actions"><button class="btn btn-secondary btn-small" type="submit">${esc(s("srv.save"))}</button>
      ${rp.id ? `<button class="btn btn-quiet btn-small" type="button" data-delete>${c.ICON.trash} ${esc(s("srv.prof.delete"))}</button>` : ""}</div>
  </form>`;
}

const terms = (text) => text.split(",").map((x) => x.trim()).filter(Boolean);

async function renderProfiles(token) {
  c.setView(page("profiles", s("srv.prof.title")), { nav: "servarr" });
  let data;
  try { data = await c.api("/api/profiles"); } catch (err) { return fail(token, err, () => renderProfiles(token)); }
  if (token !== c.token()) return;
  const box = document.getElementById("srv-body");
  const blankQ = { name: "", formats: ["cbz", "cbr", "pdf", "epub"], cutoff: "cbz", upgrades: false, source: "digital", min_seeders: 1, min_mb: 0, max_mb: 0 };
  const blankR = { name: "", required: [], ignored: [], preferred: [], enabled: true };
  box.innerHTML = `
    <section class="block" aria-labelledby="h-qp"><h2 class="block-title" id="h-qp">${esc(s("srv.prof.quality"))}</h2><p class="hint">${esc(s("srv.prof.qualityHint"))}</p>
      <div class="srv-profs" id="srv-qps">${data.profiles.map((p) => qualityForm(p, data.formats, data.sources)).join("")}</div>
      <button class="btn btn-quiet btn-small" type="button" id="srv-new-qp">${c.ICON.plus} ${esc(s("srv.prof.new"))}</button></section>
    <section class="block" aria-labelledby="h-rp"><h2 class="block-title" id="h-rp">${esc(s("srv.prof.release"))}</h2><p class="hint">${esc(s("srv.prof.releaseHint"))}</p>
      <div class="srv-profs" id="srv-rps">${data.release_profiles.length ? data.release_profiles.map(releaseForm).join("") : `<p class="hint">${esc(s("srv.prof.none"))}</p>`}</div>
      <button class="btn btn-quiet btn-small" type="button" id="srv-new-rp">${c.ICON.plus} ${esc(s("srv.prof.newRelease"))}</button></section>`;
  box.querySelector("#srv-new-qp").addEventListener("click", (e) => {
    box.querySelector("#srv-qps").insertAdjacentHTML("beforeend", qualityForm(blankQ, data.formats, data.sources));
    e.currentTarget.hidden = true;
    box.querySelector("#srv-qps form:last-child input").focus();
  });
  box.querySelector("#srv-new-rp").addEventListener("click", (e) => {
    const list = box.querySelector("#srv-rps");
    if (!data.release_profiles.length) list.innerHTML = "";
    list.insertAdjacentHTML("beforeend", releaseForm(blankR));
    e.currentTarget.hidden = true;
    list.querySelector("form:last-child input").focus();
  });
  box.addEventListener("click", async (e) => {
    const move = e.target.closest("[data-move]");
    if (move) {
      const li = move.closest("li");
      const sibling = move.dataset.move === "-1" ? li.previousElementSibling : li.nextElementSibling;
      if (sibling) {
        if (move.dataset.move === "-1") sibling.before(li); else sibling.after(li);
        move.focus();
      }
      return;
    }
    const del = e.target.closest("[data-delete]");
    if (!del) return;
    const form = del.closest("form");
    const name = form.elements.name.value;
    if (!(await c.confirmDialog({ title: s("srv.prof.deleteTitle", { name }), body: s("srv.prof.deleteBody"), confirm: s("srv.prof.delete"), danger: true }))) return;
    try {
      await c.api(form.dataset.pid ? `/api/admin/profiles/${form.dataset.pid}` : `/api/admin/release-profiles/${form.dataset.rid}`, { method: "DELETE" });
      renderProfiles(token);
    } catch (err) { if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true); }
  });
  box.addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target;
    const f = form.elements;
    let path;
    let body;
    if ("pid" in form.dataset) {
      body = { name: f.name.value.trim(), formats: [...form.querySelectorAll('[name="fmt"]')].filter((x) => x.checked).map((x) => x.value),
        cutoff: f.cutoff.value, upgrades: f.upgrades.checked, source: f.source.value, min_seeders: Number(f.min_seeders.value) || 0,
        min_mb: Number(f.min_mb.value) || 0, max_mb: Number(f.max_mb.value) || 0 };
      path = form.dataset.pid ? `/api/admin/profiles/${form.dataset.pid}` : "/api/admin/profiles";
    } else {
      body = { name: f.name.value.trim(), required: terms(f.required.value), ignored: terms(f.ignored.value), enabled: f.enabled.checked,
        preferred: f.preferred.value.split("\n").map((l) => l.split("=")).filter((p) => p[0].trim()).map(([term, score]) => [term.trim(), Math.round(Number(score) || 0)]) };
      path = form.dataset.rid ? `/api/admin/release-profiles/${form.dataset.rid}` : "/api/admin/release-profiles";
    }
    const isNew = !(form.dataset.pid || form.dataset.rid);
    try {
      await c.api(path, { method: isNew ? "POST" : "PUT", body });
      c.toast(s("srv.prof.saved"));
      if (isNew) renderProfiles(token);
    } catch (err) { if (!(err instanceof c.AuthError)) c.toast(c.errText(err), true); }
  });
}
