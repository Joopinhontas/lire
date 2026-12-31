// The notes of a release as System > Status shows them (app/static/update.js): read on stdin, HTML on stdout.
// Run by tests/test_updates.py with Node.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const stub = (name, value) => Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
stub("navigator", { language: "fr", languages: ["fr"] });
stub("localStorage", { getItem: () => null, setItem: () => {} });
stub("document", { documentElement: {}, querySelector: () => null, querySelectorAll: () => [] });
const dir = join(dirname(fileURLToPath(import.meta.url)), "..", "app", "static");
const v = /ops-core\.js(\?v=\d+)/.exec(readFileSync(join(dir, "update.js"), "utf8"))[1]; // the very module it imports
const { h } = await import(join(dir, `ops-core.js${v}`));
const { notesHtml } = await import(join(dir, `update.js${v}`));
h.esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
process.stdout.write(notesHtml(readFileSync(0, "utf8")));
