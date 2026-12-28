// Parity of the interface strings: every language holds the keys of the French one, with the same {placeholders}, tags
// and counted forms (French and English in *i18n.js, the others in lang-<code>.js), and every key the pages
// name literally (t("..."), tn(n, "..."), data-i18n, data-i18n-aria) exists. Run by tests/test_i18n.py with Node.
// With --unused it also lists keys no source file names, dynamic ones included, to review by hand.
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

// Node 21+ has a read-only global navigator: define the browser globals rather than assign them.
const stub = (name, value) => Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
stub("navigator", { language: "fr", languages: ["fr"] });
stub("localStorage", { getItem: () => null, setItem: () => {} });
stub("document", { documentElement: {}, querySelectorAll: () => [] });
const dir = join(dirname(fileURLToPath(import.meta.url)), "..", "app", "static");
const { KEYS, LANGUAGES, t, tn, setLang } = await import(join(dir, "i18n.js"));
const fr = new Set(KEYS.fr), en = new Set(KEYS.en);
const problems = [...fr].filter((k) => !en.has(k)).map((k) => `only in French: ${k}`)
  .concat([...en].filter((k) => !fr.has(k)).map((k) => `only in English: ${k}`));
const files = readdirSync(dir).filter((f) => /\.(js|html)$/.test(f) && !/i18n\.js$/.test(f) && !/^lang-\w+\.js$/.test(f));
const texts = (value) => (typeof value === "string" ? { text: value } : value);
const found = (text, re) => [...new Set(text.match(re) || [])].sort().join(" ");
/** The strings of the language in use, read as the pages read them. */
const shown = (key) => { const v = t(key, { reader: "{reader}", readers: "{readers}" }); return v === key ? { one: tn(1, key), other: tn(5, key) } : { text: v }; };
await setLang("en");
const english = Object.fromEntries(KEYS.en.map((k) => [k, shown(k)]));
await setLang("fr");
const french = Object.fromEntries(KEYS.fr.map((k) => [k, shown(k)]));
for (const code of Object.keys(LANGUAGES).filter((l) => l !== "fr" && l !== "en")) {
  const words = (await import(join(dir, `lang-${code}.js`))).default;
  problems.push(...[...fr].filter((k) => !(k in words)).map((k) => `missing in ${code}: ${k}`),
    ...Object.keys(words).filter((k) => !fr.has(k)).map((k) => `only in ${code}: ${k}`));
  for (const [key, value] of Object.entries(words)) {
    if (!fr.has(key)) continue;
    const mine = texts(value), models = [english[key], french[key]];
    if (Object.keys(mine).sort().join() !== Object.keys(models[0]).sort().join()) { problems.push(`${code} ${key}: not the same forms`); continue; }
    if ("one" in mine) continue; // counted nouns: read through tn() above, their number is not a placeholder
    for (const re of [/\{\w+\}/g, /<\/?\w+/g]) {
      if (!models.some((m) => found(m.text, re) === found(mine.text, re))) problems.push(`${code} ${key}: ${found(mine.text, re) || "nothing"} instead of ${found(models[0].text, re)}`);
    }
  }
}
let all = "";
for (const f of files) {
  const src = readFileSync(join(dir, f), "utf8");
  all += src;
  const used = [...src.matchAll(/\bt\(\s*"([\w.]+)"/g), ...src.matchAll(/\btn\([^,()]+,\s*"([\w.]+)"/g),
    ...src.matchAll(/data-i18n(?:-aria)?="([\w.]+)"/g)];
  for (const m of used) if (!fr.has(m[1])) problems.push(`${f}: unknown key ${m[1]}`);
}
if (process.argv.includes("--unused")) {
  console.log([...fr].filter((k) => !all.includes(`"${k}"`) && !all.includes(`${k.slice(0, k.lastIndexOf(".") + 1)}\${`)).join("\n"));
}
console.log(`${fr.size} keys, ${problems.length} problems`);
for (const p of problems) console.log(p);
process.exit(problems.length ? 1 : 0);
