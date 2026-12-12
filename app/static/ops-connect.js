// Connections: notifications that leave Lire (Discord, Telegram, ntfy, Gotify, Pushover, Slack, email, webhook),
// Sonarr's "Connect". Admins manage the server's list in Settings > Notifications; every reader may add their own
// ntfy topic or Discord webhook on #/alertes. One list and one editor for both, built from what the API describes
// (providers, their fields, the events). Secrets are write-only: the page only learns whether one is set.
import { h, ICON, badge, busy, fmtDate, page } from "./ops-core.js?v=21";

const svg = (body) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
const BELL = svg('<path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 20.5h4"/>');
const PLUS = svg('<path d="M12 5v14M5 12h14"/>');
const SEND = svg('<path d="M4 12 20 4l-6 16-3-7z"/>');

const ADMIN = "/api/admin/connections";
const MINE = "/api/me/connections";

const kindName = (kind) => h.t(`ops.cn.kind.${kind}`);
const fieldLabel = (kind, name) => h.t(h.has(`ops.cn.f.${kind}.${name}`) ? `ops.cn.f.${kind}.${name}` : `ops.cn.f.${name}`);
const fieldHint = (kind, name, reader) => {
  const key = reader && h.has(`ops.cn.h.mine.${kind}.${name}`) ? `ops.cn.h.mine.${kind}.${name}` : `ops.cn.h.${kind}.${name}`;
  return h.has(key) ? h.t(key) : "";
};

function lastBadge(c) {
  if (!c.enabled) return badge(ICON.pause, h.t("ops.cn.paused"), "idle");
  if (c.last.ok === true) return badge(ICON.check, h.t("ops.cn.lastOk", { when: fmtDate(c.last.at) }), "done");
  if (c.last.ok === false) return badge(ICON.alert, h.t("ops.cn.lastFail", { detail: c.last.detail || "" }), "bad");
  return badge(ICON.info, h.t("ops.cn.never"), "idle");
}

function itemHtml(c, all) {
  const events = c.events.map((e) => h.t(`ops.cn.ev.${e}`));
  const summary = events.length === all.length ? h.t("ops.cn.allEvents", { n: events.length })
    : h.t("ops.cn.eventsList", { count: h.tn(events.length, "ops.cn.n.event"), list: events.join(", ") });
  return `<li class="cn-item" data-cn="${c.id}">
    <div class="cn-head"><span class="cn-kind">${BELL}${h.esc(kindName(c.kind))}</span><strong class="cn-name">${h.esc(c.name)}</strong></div>
    <div class="cn-meta">${c.enabled ? badge(ICON.check, h.t("ops.cn.on"), "live") : ""}${lastBadge(c)}</div>
    <p class="cn-events">${h.esc(events.length ? summary : h.t("ops.cn.noEvent"))}</p>
    <div class="ops-row-btns">
      <button class="btn btn-secondary btn-small" type="button" data-cn-test>${SEND}<span>${h.esc(h.t("ops.cn.test"))}</span></button>
      <button class="btn btn-quiet btn-small" type="button" data-cn-edit>${ICON.edit}<span>${h.esc(h.t("ops.cn.edit"))}</span></button>
      <button class="btn btn-quiet btn-small" type="button" data-cn-toggle>${c.enabled ? ICON.pause : ICON.play}<span>${h.esc(h.t(c.enabled ? "ops.cn.pause" : "ops.cn.resume"))}</span></button>
      <button class="btn btn-quiet btn-small" type="button" data-cn-del>${ICON.trash}<span>${h.esc(h.t("ops.cn.remove"))}</span></button>
      <span class="ops-test" role="status"></span></div></li>`;
}

function resultBadge(res) {
  return res.ok ? badge(ICON.check, h.t("ops.cn.testOk", { detail: res.detail }), "done")
    : badge(ICON.alert, h.t("ops.cn.testFail", { detail: res.detail }), "bad");
}

function listHtml(data, reader) {
  const items = data.items.length ? `<ul class="cn-list">${data.items.map((c) => itemHtml(c, data.events)).join("")}</ul>`
    : h.stateHtml({ icon: BELL, title: h.t(reader ? "ops.cn.mine.empty" : "ops.cn.empty"), body: h.t(reader ? "ops.cn.mine.emptyHint" : "ops.cn.emptyHint"), compact: true });
  const full = reader && data.items.length >= data.max;
  return `${items}<div class="ops-row-btns"><button class="btn btn-primary btn-small" type="button" data-cn-add${full ? " disabled" : ""}>${PLUS}<span>${h.esc(h.t("ops.cn.add"))}</span></button>
    ${full ? `<span class="hint">${h.esc(h.t("ops.cn.mine.full", { n: data.max }))}</span>` : ""}</div>`;
}

function inputHtml(kind, f, current, secrets, reader) {
  const id = `cn-f-${f.name}`;
  const hint = fieldHint(kind, f.name, reader);
  const described = hint ? ` aria-describedby="${id}-help"` : "";
  const required = f.required && !(f.secret && secrets[f.name]) ? " required" : "";
  const label = `<label for="${id}">${h.esc(fieldLabel(kind, f.name))}${f.required ? "" : ` <span class="hint">${h.esc(h.t("ops.cn.optional"))}</span>`}</label>`;
  let control;
  if (f.secret) {
    const set = Boolean(secrets[f.name]);
    control = `<div class="ops-secret"><input class="input" type="password" id="${id}" name="${f.name}" autocomplete="new-password" spellcheck="false" placeholder="${h.esc(h.t(set ? "ops.secret.keep" : "ops.secret.empty"))}"${required}${described}>
      ${set ? badge(ICON.check, h.t("ops.secret.set"), "done") : ""}</div>`;
  } else if (f.type === "choice") {
    control = `<select class="input" id="${id}" name="${f.name}"${described}>${f.options.map((o) => `<option value="${h.esc(o)}"${o === (current ?? f.default) ? " selected" : ""}>${h.esc(h.t(`ops.cn.opt.${o}`))}</option>`).join("")}</select>`;
  } else {
    const type = f.type === "int" ? "number" : f.type === "url" || f.type === "discord" ? "url" : f.type === "email" ? "email" : "text";
    const range = f.type === "int" ? ` min="${f.options[0]}" max="${f.options[1]}" step="1" inputmode="numeric"` : "";
    control = `<input class="input" type="${type}"${range} id="${id}" name="${f.name}" value="${h.esc(String(current ?? f.default ?? ""))}" autocomplete="off" spellcheck="false"${required}${described}>`;
  }
  return `<div class="field">${label}${control}${hint ? `<p class="hint" id="${id}-help">${h.esc(hint)}</p>` : ""}</div>`;
}

function formHtml(data, kind, c, reader) {
  const events = c ? c.events : data.defaults;
  return `<div class="field"><label for="cn-name">${h.esc(h.t("ops.cn.name"))}</label>
      <input class="input" id="cn-name" name="name" maxlength="60" value="${h.esc(c ? c.name : kindName(kind))}" autocomplete="off"></div>
    ${reader && kind === "ntfy" ? `<p class="hint cn-server">${h.esc(h.t("ops.cn.mine.server", { server: data.ntfy_server }))}</p>` : ""}
    ${data.providers[kind].map((f) => inputHtml(kind, f, c?.config[f.name], c?.secrets || {}, reader)).join("")}
    <fieldset class="cn-events-pick"><legend>${h.esc(h.t("ops.cn.events"))}</legend>
      ${data.events.map((e) => `<label class="cn-check"><input type="checkbox" name="ev" value="${h.esc(e)}"${events.includes(e) ? " checked" : ""}><span>${h.esc(h.t(`ops.cn.ev.${e}`))}</span></label>`).join("")}</fieldset>
    <label class="ops-switch cn-enabled" for="cn-enabled"><input type="checkbox" role="switch" id="cn-enabled" name="enabled"${!c || c.enabled ? " checked" : ""}><span>${h.esc(h.t("ops.cn.enabled"))}</span></label>
    <div class="ops-row-btns cn-try"><button class="btn btn-secondary btn-small" type="button" data-try>${SEND}<span>${h.esc(h.t("ops.cn.test"))}</span></button><span class="ops-test" role="status" id="cn-try-out"></span></div>
    <p class="form-error" id="cn-error" aria-live="assertive"></p>`;
}

/** The values of the editor as the API wants them (an empty secret keeps the saved one). */
function bodyOf(form, data, kind, c) {
  const config = {};
  for (const f of data.providers[kind]) {
    const el = form.elements[f.name];
    if (!el) continue;
    config[f.name] = f.type === "int" && el.value !== "" ? Number(el.value) : el.value.trim();
  }
  return { kind, name: form.elements.name.value.trim(), enabled: form.elements.enabled.checked, config,
    events: [...form.querySelectorAll('input[name="ev"]:checked')].map((el) => el.value), ...(c ? { id: c.id } : {}) };
}

/** Add (c null) or edit one connection. Resolves true when something was saved. */
function editor(data, base, reader, c = null) {
  return new Promise((resolve) => {
    let kind = c?.kind || null;
    const dialog = document.createElement("dialog");
    dialog.className = "sheet cn-sheet";
    dialog.setAttribute("aria-labelledby", "cn-dlg-title");
    const title = c ? h.t("ops.cn.editTitle", { name: c.name }) : h.t("ops.cn.addTitle");
    const picker = () => `<h2 id="cn-dlg-title">${h.esc(title)}</h2><p>${h.esc(h.t("ops.cn.pick"))}</p>
      <div class="cn-kinds" role="list">${Object.keys(data.providers).map((k) => `<button class="cn-kind-btn" type="button" role="listitem" data-kind="${k}"><strong>${h.esc(kindName(k))}</strong><span>${h.esc(h.t(`ops.cn.about.${k}`))}</span></button>`).join("")}</div>
      <div class="sheet-actions"><button class="btn btn-secondary" type="button" data-cancel>${h.esc(h.t("common.cancel"))}</button></div>`;
    const editorHtml = () => `<h2 id="cn-dlg-title">${h.esc(title)}</h2><p class="cn-sub">${BELL}<span>${h.esc(kindName(kind))}</span>${c ? "" : `<button class="btn btn-quiet btn-small" type="button" data-back>${ICON.prev}<span>${h.esc(h.t("ops.cn.other"))}</span></button>`}</p>
      ${formHtml(data, kind, c, reader)}
      <div class="sheet-actions"><button class="btn btn-secondary" type="button" data-cancel>${h.esc(h.t("common.cancel"))}</button>
        <button class="btn btn-primary" type="submit">${ICON.check}<span>${h.esc(h.t("ops.save"))}</span></button></div>`;
    dialog.innerHTML = `<form class="sheet-body cn-form" novalidate>${kind ? editorHtml() : picker()}</form>`;
    const form = dialog.querySelector("form");
    let saved = false;
    const draw = (html) => {
      form.innerHTML = html;
      (form.querySelector("#cn-name") || form.querySelector("[data-kind]"))?.focus();
    };
    dialog.addEventListener("click", async (event) => {
      if (event.target.closest("[data-cancel]")) return dialog.close();
      const pick = event.target.closest("[data-kind]");
      if (pick) { kind = pick.dataset.kind; return draw(editorHtml()); }
      if (event.target.closest("[data-back]")) { kind = null; return draw(picker()); }
      const tryBtn = event.target.closest("[data-try]");
      if (tryBtn) {
        const out = form.querySelector("#cn-try-out");
        out.innerHTML = "";
        const res = await busy(tryBtn, () => h.api(`${base}/test`, { method: "POST", body: bodyOf(form, data, kind, c) }));
        if (res) out.innerHTML = resultBadge(res);
      }
    });
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const error = form.querySelector("#cn-error");
      const missing = [...form.querySelectorAll("[required]")].find((el) => !el.value.trim());
      if (missing) {
        error.textContent = h.t("ops.cn.missing", { field: form.querySelector(`label[for="${missing.id}"]`).firstChild.textContent.trim() });
        return missing.focus();
      }
      error.textContent = "";
      const body = bodyOf(form, data, kind, c);
      delete body.id;
      try {
        await h.api(c ? `${base}/${c.id}` : base, { method: c ? "PUT" : "POST", body });
        saved = true;
        h.toast(h.t("ops.cn.saved", { name: body.name || kindName(kind) }));
        dialog.close();
      } catch (err) {
        if (!(err instanceof h.AuthError)) error.textContent = h.errText(err);
      }
    });
    dialog.addEventListener("close", () => { dialog.remove(); resolve(saved); }, { once: true });
    document.body.append(dialog);
    dialog.showModal();
    (form.querySelector("#cn-name") || form.querySelector("[data-kind]"))?.focus();
  });
}

/** Draw the list into `box` and wire its buttons; `reload` redraws after a change. */
async function mount(box, base, reader) {
  const data = await h.api(base);
  if (!box.isConnected) return;
  const holder = box.querySelector("[data-cn-list]") || box;
  holder.innerHTML = listHtml(data, reader);
  const byId = Object.fromEntries(data.items.map((c) => [String(c.id), c]));
  const reload = () => mount(box, base, reader);
  holder.onclick = async (event) => {
    const btn = event.target.closest("button");
    if (!btn) return;
    if (btn.matches("[data-cn-add]")) { if (await editor(data, base, reader)) reload(); return; }
    const c = byId[btn.closest("[data-cn]")?.dataset.cn];
    if (!c) return;
    const body = { kind: c.kind, name: c.name, enabled: c.enabled, events: c.events, config: {} }; // empty config: keep everything
    if (btn.matches("[data-cn-edit]") && await editor(data, base, reader, c)) reload();
    if (btn.matches("[data-cn-test]")) {
      const out = btn.parentElement.querySelector(".ops-test");
      out.innerHTML = "";
      const res = await busy(btn, () => h.api(`${base}/test`, { method: "POST", body: { ...body, id: c.id } }));
      if (res) out.innerHTML = resultBadge(res);
    }
    if (btn.matches("[data-cn-toggle]") && await busy(btn, () => h.api(`${base}/${c.id}`, { method: "PUT", body: { ...body, enabled: !c.enabled } }))) {
      h.toast(h.t(c.enabled ? "ops.cn.pausedToast" : "ops.cn.resumedToast", { name: c.name }));
      reload();
    }
    if (btn.matches("[data-cn-del]")) {
      if (!await h.confirmDialog({ title: h.t("ops.cn.removeTitle", { name: c.name }), body: h.t("ops.cn.removeBody"), confirm: h.t("ops.cn.remove"), danger: true })) return;
      if (await busy(btn, () => h.api(`${base}/${c.id}`, { method: "DELETE" }))) reload();
    }
  };
}

/** Settings > Notifications: the server's connections, above the bell switches. */
export const adminHtml = () => `<p class="hint">${h.esc(h.t("ops.cn.intro"))}</p><div class="cn-box" data-cn-list>${h.loadingLine()}</div>`;
export const mountAdmin = (box) => mount(box.querySelector(".cn-box").parentElement, ADMIN, false);

/** Route #/alertes: a reader's own connections (their own news only). */
export async function render(token) {
  const box = page({ title: h.t("ops.cn.mine.title"), sub: h.esc(h.t("ops.cn.mine.sub")), cls: "ops-settings cn-page" });
  const data = await h.api(MINE);
  if (token !== h.token()) return;
  if (!data.allowed) {
    box.innerHTML = h.stateHtml({ icon: BELL, title: h.t("ops.cn.mine.off"), body: h.t("ops.cn.mine.offHint") });
    return;
  }
  box.innerHTML = `<div class="ops-form"><section class="ops-group cn-mine" aria-labelledby="cn-mine-h"><h2 class="cn-h" id="cn-mine-h">${h.esc(h.t("ops.cn.mine.list"))}</h2>
    <div class="cn-box" data-cn-list>${h.loadingLine()}</div></section></div>`;
  await mount(box.querySelector(".cn-mine"), MINE, true);
}
