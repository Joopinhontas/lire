// Settings: one page per section, fields built from /api/admin/settings. What people change stands first; the rest
// (addresses, keys, folders, categories) is folded. A field says where its value comes from when it is not the
// default (saved here, environment); secrets are write-only ("set" / "not set").
import { h, ICON, badge, busy, fmtDate, ui } from "./ops-core.js?v=40";
import { settingsPage } from "./settings-frame.js?v=40";
import * as connections from "./ops-connect.js?v=40";
import * as kinds from "./kinds.js?v=40";

// [section, slug, groups]; group: [name, keys, service to test, advanced keys].
const SECTIONS = [
  ["media", "gestion-medias", [["naming", ["media.rename", "media.pack_images", "media.default_reader", "media.book_reader"]],
    ["shelfState", []],
    ["shelves", ["media.manga_save_root", "media.comics_save_root", "media.manga_kavita_root", "media.comics_kavita_root", "media.manga_library", "media.comics_library"]],
    ["bookShelf", ["media.book_save_root", "media.book_kavita_root", "media.book_library"]],
    ["magazineShelf", ["media.magazine_save_root", "media.magazine_kavita_root", "media.magazine_library"]],
    ["kavita", ["media.kavita_url", "media.kavita_key"], "kavita"],
    ["komga", ["media.komga_url", "media.komga_key", "media.komga_user", "media.komga_password", "media.manga_komga_root",
      "media.comics_komga_root", "media.manga_komga_library", "media.comics_komga_library", "media.book_komga_root",
      "media.book_komga_library", "media.magazine_komga_root", "media.magazine_komga_library"], "komga"],
    ["abs", ["media.abs_url", "media.abs_key"], "audiobookshelf", ["media.abs_public_url", "media.abs_library", "media.abs_root"]]]],
  ["indexers", "indexeurs", [["search", ["indexers.search_hours", "indexers.rss_minutes"], "", ["indexers.search_max"]],
    ["prowlarr", ["indexers.prowlarr_url", "indexers.prowlarr_key"], "prowlarr"],
    ["categories", ["indexers.search_categories", "indexers.manga_categories", "indexers.comics_categories",
      "indexers.book_categories", "indexers.book_search_categories", "indexers.audiobook_categories",
      "indexers.audiobook_search_categories", "indexers.magazine_categories", "indexers.magazine_search_categories"]]]],
  ["download", "client", [["clients", []],
    ["watchdog", ["download.top_priority", "download.stall_hours"], "", ["download.grab_max", "download.blocklist_days"]],
    ["categories", ["download.manga_category", "download.comics_category", "download.book_category",
      "download.audiobook_category", "download.magazine_category"]]]],
  ["lists", "listes", [["anilist", ["lists.anilist_sync_hours"], "", ["lists.anilist_client_id"]], ["books", ["lists.google_books_key"]]]],
  ["connect", "notifications", [["connections", []], ["events", ["connect.grabbed", "connect.failed", "connect.upgraded", "connect.request_created"], "", ["connect.blocklisted"]],
    ["readers", ["connect.readers", "connect.reader_ntfy_server"]]]],
  ["tags", "etiquettes", [["extra", ["download.extra_tags"]]]],
  ["general", "general", [["update", ["general.update_check"]], ["backup", ["general.backup_every_hours"], "", ["general.backup_keep"]], ["logs", ["general.log_level"]], ["apikey", []]]],
  ["ui", "interface", [["display", ["ui.language", "ui.date_format", "ui.first_day"]]]],
];
/** Groups set once, when Lire is installed: folded, open by themselves when they still have to be filled in. */
const FOLDED = ["shelves", "bookShelf", "magazineShelf", "kavita", "komga", "abs", "prowlarr", "categories", "readers", "apikey"];
const REQUIRED = { kavita: ["media.kavita_url", "media.komga_url"], prowlarr: ["indexers.prowlarr_url"] }; // one of them has to be there
const TEST_KEYS = { kavita: ["media.kavita_url", null, "media.kavita_key"], komga: ["media.komga_url", "media.komga_user", "media.komga_key"],
  prowlarr: ["indexers.prowlarr_url", null, "indexers.prowlarr_key"],
  audiobookshelf: ["media.abs_url", null, "media.abs_key"] };
const LIRE_TAGS = ["lire", ...kinds.LIST.map((k) => `${k.tag}${k.tagRef}`), "lire-lang-<xx>", "lire-scanned", "lire-placed", "lire-apart", "lire-stalled"];

const label = (key) => h.t(`ops.set.${key}`);
const help = (key) => (h.has(`ops.set.${key}.help`) ? h.t(`ops.set.${key}.help`) : "");

function source(f) {
  if (f.source === "db") return `<span class="ops-src">${h.esc(h.t("ops.src.db"))}</span><button class="btn btn-quiet btn-small" type="button" data-reset="${h.esc(f.key)}">${h.esc(h.t("ops.src.reset"))}</button>`;
  if (f.source === "env") return `<span class="ops-src">${h.esc(h.t("ops.src.env", { env: f.env }))}</span>`;
  return "";
}

function input(f) {
  const id = `set-${f.key.replace(/\W/g, "-")}`;
  const described = help(f.key) ? ` aria-describedby="${id}-help"` : "";
  if (f.type === "bool") {
    return `<label class="ops-switch" for="${id}"><input type="checkbox" role="switch" id="${id}" name="${f.key}"${f.value ? " checked" : ""}${described}><span>${h.esc(label(f.key))}</span></label>`;
  }
  let control;
  if (f.type === "choice") {
    control = `<select class="input" id="${id}" name="${f.key}"${described}>${f.options.map((o) => `<option value="${h.esc(o)}"${o === f.value ? " selected" : ""}>${h.esc(h.t(`ops.opt.${f.key}.${o || "auto"}`))}</option>`).join("")}</select>`;
  } else if (f.type === "secret") {
    control = `<div class="ops-secret"><input class="input" type="password" id="${id}" name="${f.key}" autocomplete="new-password" placeholder="${h.esc(h.t(f.set ? "ops.secret.keep" : "ops.secret.empty"))}"${described}>
      ${badge(f.set ? ICON.check : ICON.x, h.t(f.set ? "ops.secret.set" : "ops.secret.notSet"), f.set ? "done" : "bad")}</div>`;
  } else {
    const type = f.type === "int" || f.type === "float" ? "number" : f.type === "url" ? "url" : "text";
    const step = f.type === "float" ? ' step="0.5"' : f.type === "int" ? ' step="1"' : "";
    control = `<input class="input" type="${type}"${step} id="${id}" name="${f.key}" value="${h.esc(f.value ?? "")}" autocomplete="off" spellcheck="false"${described}>`;
  }
  return `<label for="${id}">${h.esc(label(f.key))}</label>${control}`;
}

function fieldHtml(f) {
  const id = `set-${f.key.replace(/\W/g, "-")}`;
  return `<div class="field ops-field" data-field="${h.esc(f.key)}">${input(f)}
    ${help(f.key) ? `<p class="hint" id="${id}-help">${h.esc(help(f.key))}</p>` : ""}
    ${source(f) ? `<div class="ops-field-src">${source(f)}</div>` : ""}</div>`;
}

function shelvesHtml(shelves, readers = []) {
  const rows = shelves.filter((s) => s.exists || s.lang === "fr");
  const komga = readers.includes("komga"); // a second column: Komga's library of each shelf
  return `<div class="ops-table-wrap"><table class="ops-table"><caption class="visually-hidden">${h.esc(h.t("ops.set.shelvesCaption"))}</caption>
    <thead><tr><th scope="col">${h.esc(h.t("ops.set.shelf"))}</th><th scope="col">${h.esc(h.t("ops.set.library"))}</th>${komga ? `<th scope="col">${h.esc(h.t("ops.set.komgaLibrary"))}</th>` : ""}<th scope="col">${h.esc(h.t("ops.set.folder"))}</th><th scope="col">${h.esc(h.t("ops.set.found"))}</th></tr></thead>
    <tbody>${rows.map((s) => `<tr><th scope="row">${h.esc(h.t(`ops.kind.${s.kind}`))} ${h.esc(s.lang.toUpperCase())}</th><td>${h.esc(s.library)}</td>${komga ? `<td>${h.esc(s.komga_library)}</td>` : ""}<td><code>${h.esc(s.local)}</code></td>
      <td>${s.exists ? badge(ICON.check, h.t("ops.set.present"), "done") : badge(ICON.alert, h.t("ops.set.missing"), "bad")}</td></tr>`).join("")}</tbody></table></div>`;
}

/** One line when the folder of an optional kind (books, magazines) is not mounted: its library is made once it is. */
function kindFolderHint(shelves, kind) {
  const sh = shelves.find((s) => s.kind === kind && s.lang === "fr");
  return sh && !sh.exists ? `<p class="hint">${badge(ICON.alert, h.t("ops.set.kindFolderMissing", { path: sh.local }), "idle")}</p>` : "";
}

async function apiKeyHtml() {
  const k = await h.api("/api/admin/apikey");
  return `<div class="ops-apikey" id="ops-apikey">
    <p>${k.set ? badge(ICON.key, h.t("ops.key.set", { hint: k.hint }), "done") : badge(ICON.x, h.t("ops.key.none"), "idle")}${k.created_at ? ` <span class="hint">${h.esc(h.t("ops.key.made", { when: fmtDate(k.created_at) }))}</span>` : ""}</p>
    <div class="ops-key-out" id="ops-key-out" hidden></div>
    <div class="ops-row-btns"><button class="btn btn-secondary btn-small" type="button" data-key="new">${ICON.key}<span>${h.esc(h.t(k.set ? "ops.key.regen" : "ops.key.make"))}</span></button>
      ${k.set ? `<button class="btn btn-quiet btn-small" type="button" data-key="revoke">${ICON.x}<span>${h.esc(h.t("ops.key.revoke"))}</span></button>` : ""}</div>
    <details class="more"><summary><span>${h.esc(h.t("ops.key.routes", { n: k.routes.length }))}</span>${ICON.down}</summary>
      <p class="note">${h.esc(h.t("ops.key.howto"))}</p><pre class="ops-code">curl -H "X-Api-Key: …" ${h.esc(location.origin)}/api/admin/queue</pre>
      <ul class="ops-routes">${k.routes.map((r) => `<li><code>${h.esc(r.method)} ${h.esc(r.path)}</code><span>${h.esc(r.summary)}</span></li>`).join("")}</ul>
      <p class="note"><a href="/api/docs/openapi.json" target="_blank" rel="noopener">openapi.json</a></p></details></div>`;
}

/** Settings > Lists > Release dates: how to get a Google Books key, and a test through the server (the key never
 * comes back to the page). */
const booksHelp = (set) => `<div class="ops-row-btns"><button class="btn btn-secondary btn-small" type="button" data-books-test>${ICON.play2}<span>${h.esc(h.t("books.test"))}</span></button><span class="ops-test" id="ops-test-books" role="status"></span></div>
  <details class="more ops-books"${set ? "" : " open"}><summary><span>${h.esc(h.t("books.steps"))}</span>${ICON.down}</summary>
  <ol class="ops-steps">
    <li>${h.esc(h.t("books.step1"))} <a href="https://console.cloud.google.com/" target="_blank" rel="noopener noreferrer">console.cloud.google.com</a></li>
    ${["books.step2", "books.step3", "books.step4", "books.step5", "books.step6"].map((k) => `<li>${h.esc(h.t(k))}</li>`).join("")}
  </ol>
  <p class="note">${h.esc(h.t("books.free"))} <a href="https://docs.cloud.google.com/docs/authentication/api-keys" target="_blank" rel="noopener noreferrer">${h.esc(h.t("books.doc"))}</a></p></details>`;

function booksResult(res) {
  const text = h.t(`books.r.${res.detail}`, { n: res.found ?? 0, status: res.status ?? "", err: res.error || "" });
  const why = res.message ? `<p class="hint">${h.esc(h.t("books.r.reason", { message: res.message }))}</p>` : "";
  return `${badge(res.ok ? ICON.check : ICON.alert, text, res.ok ? "done" : "bad")}${why}`;
}

const pageLink = (href, key) => `<p class="ops-link"><a class="btn btn-quiet btn-small" href="${href}">${ICON.next}<span>${h.esc(h.t(key))}</span></a></p>`;

/** Accounts: whether members' requests wait for an admin. Saved as soon as it is switched. */
export async function approvalSwitch(box) {
  const key = "general.member_approval";
  let f;
  try { f = (await h.api("/api/admin/settings")).fields.find((x) => x.key === key); } catch { return; } // the page works without it
  if (!f || !box.isConnected) return;
  box.innerHTML = `<div class="ops-group">${fieldHtml({ ...f, source: "" })}</div>`;
  box.querySelector("input").addEventListener("change", async ({ target }) => {
    try {
      await h.api("/api/admin/settings", { method: "PUT", body: { values: { [key]: target.checked } } });
      h.toast(h.t("ops.saved"));
    } catch (err) {
      target.checked = !target.checked;
      if (!(err instanceof h.AuthError)) h.toast(h.errText(err), true);
    }
  });
}

export async function render(token, parts) {
  const current = SECTIONS.find((s) => s[1] === parts[1]) || SECTIONS[0];
  const [section, , groups] = current;
  const box = settingsPage(section, { list: !parts[1] });
  const data = await h.api("/api/admin/settings");
  if (token !== h.token()) return;
  const byKey = Object.fromEntries(data.fields.map((f) => [f.key, f]));
  let html = `<p class="page-sub">${h.esc(h.t(`ops.sec.${section}.hint`))}</p>`;
  const fieldsets = [];
  for (const [group, keys, service, advanced = []] of groups) {
    if (group === "clients") { html += '<div class="ops-clients" id="ops-clients"></div>'; continue; }
    // Fields of a kind still being built (books, magazines) are hidden, and a group left without fields with them.
    const list = (typeof keys === "string" ? data.fields.filter((f) => f.key.startsWith(keys)) : keys.map((k) => byKey[k]))
      .filter((f) => f && !kinds.hiddenKey(f.key));
    if (keys.length && !list.length) continue;
    let extra = "";
    if (group === "shelfState") extra = shelvesHtml(data.shelves, data.readers);
    if (group === "bookShelf" || group === "magazineShelf") extra = kindFolderHint(data.shelves, group === "bookShelf" ? "book" : "magazine");
    if (group === "apikey") extra = await apiKeyHtml();
    if (group === "connections") extra = connections.adminHtml();
    const after = group === "naming" || group === "anilist" || group === "books"; // links and help below the fields
    if (group === "naming") extra = pageLink("#/ranger", "ops.set.tidyPlan");
    if (group === "anilist") extra = pageLink("#/anilist", "ops.set.anilistLink");
    if (group === "books") extra = booksHelp(byKey["lists.google_books_key"]?.set);
    if (group === "extra") extra = `<ul class="ops-routes">${LIRE_TAGS.map((tag) => `<li><code>${h.esc(tag)}</code><span>${h.esc(h.t(`ops.tag.${tag.replace(/<.*>/, "x")}`))}</span></li>`).join("")}</ul>`;
    const test = service ? `<div class="ops-row-btns"><button class="btn btn-secondary btn-small" type="button" data-test="${service}">${ICON.play2}<span>${h.esc(h.t("ops.test"))}</span></button><span class="ops-test" id="ops-test-${service}" role="status"></span></div>` : "";
    // Advanced fields: folded under the main ones (defaults that work), open by itself when one is set.
    const more = advanced.map((k) => byKey[k]).filter(Boolean);
    const folded = more.length ? `<details class="more ops-advanced"${more.some((f) => f.source !== "default") ? " open" : ""}><summary><span>${h.esc(h.t("ops.advanced"))}</span>${ICON.down}</summary>${more.map(fieldHtml).join("")}</details>` : "";
    const inner = `${after ? "" : extra}${list.map(fieldHtml).join("")}${folded}${after ? extra : ""}${test}`, title = h.esc(h.t(`ops.grp.${group}`));
    const fold = FOLDED.includes(group), empty = REQUIRED[group]?.every((k) => !byKey[k]?.value);
    fieldsets.push(fold ? `<details class="ops-group ops-fold"${empty ? " open" : ""}><summary><h3>${title}</h3>${ICON.down}</summary><div>${inner}</div></details>`
      : `<fieldset class="ops-group"><legend>${title}</legend>${inner}</fieldset>`);
  }
  const hasFields = groups.some(([g, keys]) => typeof keys === "string" || keys.length);
  html += `<form class="ops-form" id="ops-form" novalidate>${fieldsets.join("")}
    ${hasFields ? `<div class="ops-save" hidden><button class="btn btn-primary" type="submit">${ICON.check}<span>${h.esc(h.t("ops.save"))}</span></button><span class="hint" id="ops-dirty" aria-live="polite"></span></div>` : ""}</form>`;
  box.innerHTML = html;
  const form = box.querySelector("#ops-form");
  const clientsBox = box.querySelector("#ops-clients");
  if (clientsBox) await clients(clientsBox, byKey);
  if (token !== h.token()) return;
  if (section === "connect") connections.mountAdmin(form).catch((err) => { if (!(err instanceof h.AuthError)) h.toast(h.errText(err), true); });

  const changed = () => {
    const out = {};
    for (const el of form.elements) {
      const f = byKey[el.name];
      if (!f) continue;
      if (f.type === "secret") { if (el.value) out[f.key] = el.value; continue; }
      const value = f.type === "bool" ? el.checked : f.type === "int" || f.type === "float" ? Number(el.value) : el.value;
      if (String(value) !== String(f.value ?? "")) out[f.key] = value;
    }
    return out;
  };
  form.addEventListener("input", () => {
    const n = Object.keys(changed()).length;
    box.querySelector("#ops-dirty").textContent = n ? h.tn(n, "ops.n.change") : "";
    const bar = box.querySelector(".ops-save");
    if (bar) bar.hidden = !n; // nothing to save, no button
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = changed();
    if (!Object.keys(values).length) return h.toast(h.t("ops.nothingChanged"));
    const btn = form.querySelector('[type="submit"]');
    if (await busy(btn, () => h.api("/api/admin/settings", { method: "PUT", body: { values } }))) {
      h.toast("lists.google_books_key" in values ? `${h.t("ops.saved")} ${h.t("books.saved")}` : h.t("ops.saved"));
      if (values["ui.date_format"] || values["ui.first_day"] || values["ui.language"] !== undefined) Object.assign(ui, await h.api("/api/ui-settings"));
      render(token, parts);
    }
  });
  box.addEventListener("click", async (event) => {
    const reset = event.target.closest("[data-reset]");
    const test = event.target.closest("[data-test]");
    const key = event.target.closest("[data-key]");
    const books = event.target.closest("[data-books-test]");
    if (books) {
      const out = box.querySelector("#ops-test-books");
      out.innerHTML = "";
      const typed = form.elements["lists.google_books_key"]?.value || "";
      const res = await busy(books, () => h.api("/api/admin/books/test", { method: "POST", body: { key: typed } }));
      if (res) {
        out.innerHTML = booksResult(res);
        out.scrollIntoView({ block: "center", behavior: "smooth" });
      }
    }
    if (reset && await busy(reset, () => h.api(`/api/admin/settings/${encodeURIComponent(reset.dataset.reset)}`, { method: "DELETE" }))) {
      h.toast(h.t("ops.resetDone", { field: label(reset.dataset.reset) }));
      render(token, parts);
    }
    if (test) {
      const [urlKey, userKey, secretKey] = TEST_KEYS[test.dataset.test];
      const out = box.querySelector(`#ops-test-${test.dataset.test}`);
      const body = { url: form.elements[urlKey].value, user: userKey ? form.elements[userKey].value : "", secret: form.elements[secretKey].value };
      out.innerHTML = "";
      const res = await busy(test, () => h.api(`/api/admin/settings/test/${test.dataset.test}`, { method: "POST", body }));
      if (res) out.innerHTML = res.ok ? badge(ICON.check, h.t("ops.test.ok", { version: res.version || "" }).trim(), "done") : badge(ICON.alert, testText(res), "bad");
    }
    if (key) await apiKey(key, box);
  });
}

/** Why a test failed. With `params`, a problem System > Health knows too: said in its words, with what to do. */
function testText(res) {
  if (!res.params) return h.t(`ops.test.${res.detail}`, { err: res.error || "" });
  const p = { ...res.params, service: h.t(`ops.svc.${res.params.service}`) };
  return `${h.t(`ops.health.${res.detail}`, p)} ${h.t(`ops.health.${res.detail}.fix`, p)}`;
}

async function apiKey(btn, box) {
  if (btn.dataset.key === "revoke") {
    if (!await h.confirmDialog({ title: h.t("ops.key.revokeTitle"), body: h.t("ops.key.revokeBody"), confirm: h.t("ops.key.revoke"), danger: true })) return;
    if (await busy(btn, () => h.api("/api/admin/apikey", { method: "DELETE" }))) box.querySelector("#ops-apikey").outerHTML = await apiKeyHtml();
    return;
  }
  const had = Boolean(box.querySelector('[data-key="revoke"]'));
  if (had && !await h.confirmDialog({ title: h.t("ops.key.regenTitle"), body: h.t("ops.key.regenBody"), confirm: h.t("ops.key.regen") })) return;
  const res = await busy(btn, () => h.api("/api/admin/apikey", { method: "POST" }));
  if (!res) return;
  box.querySelector("#ops-apikey").outerHTML = await apiKeyHtml();
  const out = box.querySelector("#ops-key-out");
  out.hidden = false;
  out.innerHTML = `<label for="ops-key-value">${h.esc(h.t("ops.key.once"))}</label><div class="ops-secret"><input class="input ops-mono" id="ops-key-value" readonly value="${h.esc(res.key)}">
    <button class="btn btn-secondary btn-small" type="button" id="ops-key-copy">${ICON.copy}<span>${h.esc(h.t("ops.key.copy"))}</span></button></div>`;
  const field = out.querySelector("input");
  field.focus();
  field.select();
  out.querySelector("#ops-key-copy").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(res.key); h.toast(h.t("ops.key.copied")); } catch { field.select(); }
  });
}

/* ---------- Download clients: any number, each with its own form; passwords and keys are write-only ---------- */

const SHELF_KEYS = kinds.NAMES;
const URL_EXAMPLE = { qbittorrent: "http://qbittorrent:8080", transmission: "http://transmission:9091", deluge: "http://deluge:8112",
  rtorrent: "http://rutorrent:8080/RPC2", sabnzbd: "http://sabnzbd:8080", nzbget: "http://nzbget:6789" };
const CAPS = ["pause", "recheck", "queue", "move", "rename", "skip_files", "delete_files"];

/** What a kind of client can and cannot do: an icon and a word per line, never colour alone. */
function capsHtml(kind) {
  const line = (icon, tone, text) => `<li>${badge(icon, text, tone)}</li>`;
  return `<ul class="ops-caps" aria-label="${h.esc(h.t("ops.cl.caps", { client: kind.label }))}">${CAPS.map((a) => {
    if (a === "rename") {
      const ok = kind.rename === "full" || kind.rename === "disk";
      return line(ok ? ICON.check : kind.rename === "none" ? ICON.x : ICON.alert, ok ? "done" : "bad", h.t(`ops.cl.rename.${kind.rename}`));
    }
    const ok = kind.can.includes(a);
    return line(ok ? ICON.check : ICON.x, ok ? "done" : "bad", h.t(`ops.cl.${ok ? "can" : "cannot"}.${a}`));
  }).join("")}</ul>`;
}

function clientRow(c, kind) {
  const state = c.enabled ? badge(ICON.check, h.t("ops.cl.on"), "done") : badge(ICON.pause, h.t("ops.cl.off"), "idle");
  const url = c.url || c.inherited.url;
  return `<div class="row ops-client" data-tone="${c.enabled ? "done" : "idle"}" data-client-id="${c.id}">
    <span class="row-lead" aria-hidden="true">${c.enabled ? ICON.check : ICON.pause}</span>
    <div class="row-main"><div class="row-title">${h.esc(c.name)}<span class="tag">${h.esc(`${kind.label} · ${h.t(`ops.cl.proto.${c.protocol}`)}`)}</span></div>
      <div class="row-meta">${state}<span class="tnum">${h.esc(h.t("ops.cl.priorityN", { n: c.priority }))}</span>${url ? `<code>${h.esc(url)}</code>` : badge(ICON.alert, h.t("ops.test.no_url"), "bad")}</div>
      <div class="ops-row-btns">
        <button class="btn btn-secondary btn-small" type="button" data-cl="test">${ICON.play2}<span>${h.esc(h.t("ops.test"))}</span></button>
        <button class="btn btn-secondary btn-small" type="button" data-cl="edit" aria-label="${h.esc(h.t("ops.cl.editFor", { name: c.name }))}">${ICON.edit}<span>${h.esc(h.t("ops.cl.edit"))}</span></button>
        <button class="btn btn-quiet btn-small" type="button" data-cl="remove" aria-label="${h.esc(h.t("ops.cl.removeFor", { name: c.name }))}">${ICON.trash}<span>${h.esc(h.t("ops.cl.remove"))}</span></button>
        <span class="ops-test" role="status"></span></div></div></div>`;
}

function clientField(name, labelKey, value, { type = "text", placeholder = "", hint = "", attrs = "" } = {}) {
  const id = `cl-${name}`;
  return `<div class="field ops-field"><label for="${id}">${h.esc(h.t(labelKey))}</label>
    <input class="input" type="${type}" id="${id}" name="${name}" value="${h.esc(value ?? "")}" placeholder="${h.esc(placeholder)}" autocomplete="off" spellcheck="false"${hint ? ` aria-describedby="${id}-help"` : ""}${attrs}>
    ${hint ? `<p class="hint" id="${id}-help">${h.esc(hint)}</p>` : ""}</div>`;
}

/** Folded: the folder of each shelf where Lire finds the finished files of a client that does not save into the library. */
function completedHtml(c) {
  const set = c && SHELF_KEYS.some((k) => c.completed[k]);
  return `<details class="more ops-advanced"${set ? " open" : ""}><summary><span>${h.esc(h.t("ops.cl.completed"))}</span>${ICON.down}</summary>
    <p class="hint">${h.esc(h.t("ops.cl.completed.help"))}</p>
    ${SHELF_KEYS.map((k) => clientField(`${k}_completed`, `mi.kind.${k}`, c ? c.completed[k] : "")).join("")}</details>`;
}

function clientForm(c, kind, defaults) {
  const inh = c ? c.inherited : { url: "", username: "", categories: defaults.categories, roots: defaults.roots };
  const secretSet = Boolean(c && c.secret_set);
  const secretLabel = kind.secret === "api_key" ? "ops.cl.apiKey" : "ops.cl.password";
  const usenet = kind.protocol === "usenet";
  return `<form class="ops-group ops-client-form" id="ops-client-form" novalidate data-kind="${h.esc(kind.kind)}"${c ? ` data-id="${c.id}"` : ""}>
    <h2 class="ops-cl-title">${h.esc(c ? h.t("ops.cl.editTitle", { name: c.name }) : h.t("ops.cl.addTitle", { client: kind.label }))}</h2>
    ${clientField("name", "ops.cl.name", c ? c.name : kind.label, { attrs: ' required maxlength="40"' })}
    <div class="field ops-field"><label class="ops-switch" for="cl-enabled"><input type="checkbox" role="switch" id="cl-enabled" name="enabled"${!c || c.enabled ? " checked" : ""}><span>${h.esc(h.t("ops.cl.enabled"))}</span></label></div>
    ${clientField("priority", "ops.cl.priority", c ? c.priority : 1, { type: "number", hint: h.t("ops.cl.priority.help"), attrs: ' min="1" max="50" step="1" inputmode="numeric"' })}
    ${clientField("url", "ops.cl.url", c ? c.url : "", { type: "url", placeholder: inh.url || URL_EXAMPLE[kind.kind], hint: inh.url ? h.t("ops.cl.inherited", { value: inh.url }) : "", attrs: inh.url ? "" : " required" })}
    ${kind.user ? clientField("username", "ops.cl.username", c ? c.username : "", { placeholder: inh.username || "" }) : ""}
    <div class="field ops-field"><label for="cl-secret">${h.esc(h.t(secretLabel))}</label><div class="ops-secret">
      <input class="input" type="password" id="cl-secret" name="secret" autocomplete="new-password" placeholder="${h.esc(h.t(secretSet ? "ops.secret.keep" : "ops.secret.empty"))}">
      ${badge(secretSet ? ICON.check : ICON.x, h.t(secretSet ? "ops.secret.set" : "ops.secret.notSet"), secretSet ? "done" : "bad")}</div></div>
    ${kind.kind === "qbittorrent" ? `<div class="field ops-field"><label class="ops-switch" for="cl-tags_in_lire"><input type="checkbox" role="switch" id="cl-tags_in_lire" name="tags_in_lire" aria-describedby="cl-tags_in_lire-help"${c && c.tags_in_lire ? " checked" : ""}><span>${h.esc(h.t("ops.cl.tagsInLire"))}</span></label>
      <p class="hint" id="cl-tags_in_lire-help">${h.esc(h.t("ops.cl.tagsInLire.help"))}</p></div>` : ""}
    <fieldset class="ops-cl-shelves"><legend>${h.esc(h.t("ops.cl.shelves"))}</legend>
      <p class="hint">${h.esc(h.t("ops.cl.shelves.help", { client: kind.label }))}</p>
      ${SHELF_KEYS.map((k) => `<div class="ops-cl-shelf">
        ${clientField(`${k}_category`, `ops.cl.category.${k}`, c ? c.categories[k] : "", { placeholder: inh.categories[k] })}
        ${clientField(`${k}_root`, `ops.cl.root.${k}`, c ? c.roots[k] : "", { placeholder: inh.roots[k] })}</div>`).join("")}
      ${usenet ? `<p class="hint">${h.esc(h.t("ops.cl.usenetFolder", { client: kind.label, root: (c && c.roots.manga) || inh.roots.manga }))}</p>` : completedHtml(c)}
    </fieldset>
    <div><p class="ops-cl-sub">${h.esc(h.t("ops.cl.caps", { client: kind.label }))}</p>${capsHtml(kind)}</div>
    <div class="ops-row-btns">
      <button class="btn btn-primary" type="submit">${ICON.check}<span>${h.esc(h.t(c ? "ops.cl.save" : "ops.cl.add"))}</span></button>
      <button class="btn btn-secondary" type="button" data-cl="test-form">${ICON.play2}<span>${h.esc(h.t("ops.test"))}</span></button>
      <button class="btn btn-quiet" type="button" data-cl="cancel">${ICON.x}<span>${h.esc(h.t("common.cancel"))}</span></button>
      <span class="ops-test" id="ops-cl-test" role="status"></span></div></form>`;
}

function testResult(res) {
  return res.ok ? badge(ICON.check, h.t("ops.test.ok", { version: res.version || "" }).trim(), "done")
    : badge(ICON.alert, h.t(`ops.test.${res.detail}`, { err: res.error || "" }), "bad");
}

/** The Download clients block of Settings > Download, kept apart from the settings form (its own API). */
async function clients(holder, byKey) {
  const defaults = {
    categories: Object.fromEntries(SHELF_KEYS.map((k) => [k, byKey[`download.${k}_category`]?.value || ""])),
    roots: Object.fromEntries(SHELF_KEYS.map((k) => [k, byKey[`media.${kinds.KINDS[k].shares || k}_save_root`]?.value || ""])),
  };
  let data = await h.api("/api/admin/download-clients");
  const kindOf = (k) => data.kinds.find((x) => x.kind === k);

  function list() {
    const options = ["torrent", "usenet"].map((p) => `<optgroup label="${h.esc(h.t(`ops.cl.proto.${p}`))}">${data.kinds.filter((k) => k.protocol === p)
      .map((k) => `<option value="${h.esc(k.kind)}">${h.esc(k.label)}</option>`).join("")}</optgroup>`).join("");
    const none = !data.clients.some((c) => c.enabled);
    holder.innerHTML = `<section class="ops-group" aria-labelledby="ops-cl-head"><h2 class="ops-cl-title" id="ops-cl-head">${h.esc(h.t("ops.grp.clients"))}</h2>
      <p class="hint">${h.esc(h.t("ops.cl.help"))}</p>
      ${none ? `<p>${badge(ICON.alert, h.t("ops.cl.none"), "bad")}</p>` : ""}
      ${data.clients.length ? `<div class="list">${data.clients.map((c) => clientRow(c, kindOf(c.kind))).join("")}</div>` : ""}
      <div class="ops-row-btns ops-cl-add"><label for="ops-cl-kind">${h.esc(h.t("ops.cl.kind"))}</label>
        <select class="input" id="ops-cl-kind">${options}</select>
        <button class="btn btn-secondary btn-small" type="button" data-cl="add">${ICON.get}<span>${h.esc(h.t("ops.cl.add"))}</span></button></div></section>`;
  }

  function edit(c, kind) {
    holder.innerHTML = clientForm(c, kind, defaults);
    holder.querySelector("#cl-name").focus();
  }

  function formBody(form) {
    const body = { kind: form.dataset.kind };
    for (const el of form.elements) {
      if (!el.name) continue;
      body[el.name] = el.type === "checkbox" ? el.checked : el.name === "priority" ? Number(el.value) || 1 : el.value.trim();
    }
    if (form.dataset.id) body.id = Number(form.dataset.id);
    return body;
  }

  list();
  holder.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    if (!form.reportValidity()) return;
    const body = formBody(form);
    const id = body.id;
    delete body.id;
    const btn = form.querySelector('[type="submit"]');
    const res = await busy(btn, () => h.api(id ? `/api/admin/download-clients/${id}` : "/api/admin/download-clients", { method: id ? "PUT" : "POST", body }));
    if (!res) return;
    data = res;
    h.toast(h.t("ops.cl.saved", { name: body.name }));
    list();
  });
  holder.addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-cl]");
    if (!btn) return;
    const row = btn.closest("[data-client-id]");
    const c = row && data.clients.find((x) => x.id === Number(row.dataset.clientId));
    const act = btn.dataset.cl;
    if (act === "add") edit(null, kindOf(holder.querySelector("#ops-cl-kind").value));
    else if (act === "cancel") list();
    else if (act === "edit") edit(c, kindOf(c.kind));
    else if (act === "test" || act === "test-form") {
      const form = btn.closest("form");
      const out = (form || row).querySelector(".ops-test");
      const body = form ? formBody(form) : { id: c.id, kind: c.kind, name: c.name };
      out.innerHTML = "";
      const res = await busy(btn, () => h.api("/api/admin/download-clients/test", { method: "POST", body }));
      if (res) out.innerHTML = testResult(res);
    } else if (act === "remove") {
      const ok = await h.confirmDialog({ title: h.t("ops.cl.removeTitle", { name: c.name }), body: h.t("ops.cl.removeBody"), confirm: h.t("ops.cl.remove"), danger: true });
      if (!ok) return;
      const res = await busy(btn, () => h.api(`/api/admin/download-clients/${c.id}`, { method: "DELETE" }));
      if (res) {
        data = res;
        h.toast(h.t("ops.cl.removed", { name: c.name }));
        list();
      }
    }
  });
}
