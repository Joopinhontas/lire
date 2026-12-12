// French/English parity of the interface strings: both languages hold the same keys, and every key the pages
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
const { KEYS } = await import(join(dir, "i18n.js"));
const fr = new Set(KEYS.fr), en = new Set(KEYS.en);
const problems = [...fr].filter((k) => !en.has(k)).map((k) => `only in French: ${k}`)
  .concat([...en].filter((k) => !fr.has(k)).map((k) => `only in English: ${k}`));
const files = readdirSync(dir).filter((f) => /\.(js|html)$/.test(f) && !/i18n\.js$/.test(f));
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
