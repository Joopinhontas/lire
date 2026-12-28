// Numbers each language writes its own way: percentages ("92 %" / "92%") and the volume of a
// release on the calendar ("T70" / "Vol. 70"). Run by tests/test_i18n.py with Node.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const stub = (name, value) => Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
stub("navigator", { language: "fr", languages: ["fr"] });
stub("localStorage", { getItem: () => null, setItem: () => {} });
stub("document", { documentElement: {}, querySelectorAll: () => [] });
const dir = join(dirname(fileURLToPath(import.meta.url)), "..", "app", "static");
// Same ?v= as the pages import, so this file and servarr.js share one i18n module (and one current language).
const version = /from "\.\/i18n\.js(\?v=\d+)"/.exec(readFileSync(join(dir, "servarr.js"), "utf8"))[1];
const i18n = await import(pathToFileURL(join(dir, "i18n.js")).href + version);
const servarr = await import(pathToFileURL(join(dir, "servarr.js")).href + version);

const problems = [];
const expect = (what, got, want) => { if (got !== want) problems.push(`${what}: ${JSON.stringify(got)}, expected ${JSON.stringify(want)}`); };
const cases = {
  fr: { pct: "92\u202f%", decimal: "12,5\u202f%", top: "Tome 27 · 92\u202f% de la série", vol: "T70" },
  en: { pct: "92%", decimal: "12.5%", top: "Volume 27 · 92% of the series", vol: "Vol. 70" },
  de: { pct: "92\u00a0%", decimal: "12,5\u00a0%" },
  es: { pct: "92\u00a0%", decimal: "12,5\u00a0%" },
  it: { pct: "92%", decimal: "12,5%" },
  pt: { pct: "92%", decimal: "12,5%" },
};
for (const [code, want] of Object.entries(cases)) {
  if (!(await i18n.setLang(code)) || i18n.lang !== code) problems.push(`${code} does not load`);
  expect(`${code} percent`, i18n.percent(92), want.pct);
  expect(`${code} percent with a decimal`, i18n.percent(12.5), want.decimal);
  if (want.top) expect(`${code} topVolume`, i18n.t("feat.stats.topVolume", { v: 27, pct: i18n.percent(92) }), want.top);
  if (want.vol) expect(`${code} calendar volume`, servarr.issueOf({ kind: "manga", number: 70 }), want.vol);
  expect(`${code} calendar magazine issue`, servarr.issueOf({ kind: "magazine", number: 141, label: "#141" }), "#141");
  expect(`${code} calendar book`, servarr.issueOf({ kind: "book", number: 1 }), "");
  // What FastAPI answers for a field out of bounds is a list, never shown as "Error 422".
  const many = i18n.refusal({ detail: [{ type: "too_long", loc: ["body", "numbers"], msg: "List should have at most 20000 items", ctx: { max_length: 20000 } }] });
  if (!/20.?000/.test(many) || many.includes("{")) problems.push(`${code} too many: ${many}`);
  if (!/ 300 /.test(i18n.refusal({ detail: [{ type: "string_too_long", ctx: { max_length: 300 } }] }))) problems.push(`${code} too long`);
  expect(`${code} refused`, i18n.refusal({ detail: [{ type: "missing" }] }), i18n.t("err.refused"));
  expect(`${code} the server's own sentence`, i18n.refusal({ detail: "Demande introuvable." }), "Demande introuvable.");
  expect(`${code} bare HTTP words`, i18n.refusal({ detail: "Not Found" }) + i18n.refusal(null), "");
  if (i18n.t("err.status", { status: 404 }).split(" ").length < 5) problems.push(`${code} err.status is not a sentence`);
  // The sign comes from percent(): a string that writes its own would print it twice, or with the French space.
  for (const key of i18n.KEYS.fr) {
    const value = i18n.t(key, { pct: "{pct}" });
    if (/\{pct\}\s*%/.test(value)) problems.push(`${code} ${key} writes its own % sign`);
  }
}
console.log(`${problems.length} problems`);
for (const p of problems) console.log(p);
process.exit(problems.length ? 1 : 0);
