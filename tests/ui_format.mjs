// Numbers the interface writes differently in French and English: percentages ("92 %" / "92%") and the volume of a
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
};
for (const [code, want] of Object.entries(cases)) {
  i18n.setLang(code);
  expect(`${code} percent`, i18n.percent(92), want.pct);
  expect(`${code} percent with a decimal`, i18n.percent(12.5), want.decimal);
  expect(`${code} topVolume`, i18n.t("feat.stats.topVolume", { v: 27, pct: i18n.percent(92) }), want.top);
  expect(`${code} calendar volume`, servarr.issueOf({ kind: "manga", number: 70 }), want.vol);
  expect(`${code} calendar magazine issue`, servarr.issueOf({ kind: "magazine", number: 141, label: "#141" }), "#141");
  expect(`${code} calendar book`, servarr.issueOf({ kind: "book", number: 1 }), "");
  // The sign comes from percent(): a string that writes its own would print it twice, or with the French space.
  for (const key of i18n.KEYS[code]) {
    const value = i18n.t(key, { pct: "{pct}" });
    if (/\{pct\}\s*%/.test(value)) problems.push(`${code} ${key} writes its own % sign`);
  }
}
console.log(`${problems.length} problems`);
for (const p of problems) console.log(p);
process.exit(problems.length ? 1 : 0);
