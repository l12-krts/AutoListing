// Fails when a UI text has no Greek translation, a Greek entry is no longer used, or
// {placeholders} differ. Keys are the English strings passed to t("…") / tn(n, "…", "…").
const fs = require("node:fs");
const path = require("node:path");

const src = path.resolve(__dirname, "..", "src");
const literal = (body) => JSON.parse(`"${body}"`); // the file uses double-quoted strings only

const el = fs.readFileSync(path.join(src, "lib", "el.ts"), "utf8");
const defined = new Map();
const entry = /^\s*(?:"((?:[^"\\]|\\.)*)"|([A-Za-z]+)):\s*\n?\s*"((?:[^"\\]|\\.)*)"/gm;
for (const m of el.matchAll(entry)) defined.set(m[1] !== undefined ? literal(m[1]) : m[2], literal(m[3]));

const files = [];
const walk = (dir) => {
  for (const f of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, f.name);
    if (f.isDirectory()) walk(p);
    else if (/\.tsx?$/.test(f.name)) files.push(p);
  }
};
walk(src);

const used = new Set();
for (const file of files) {
  const text = fs.readFileSync(file, "utf8");
  for (const m of text.matchAll(/\bt\(\s*"((?:[^"\\]|\\.)*)"/g)) used.add(literal(m[1]));
  for (const m of text.matchAll(/\btn\(\s*[^,]+,\s*"((?:[^"\\]|\\.)*)"\s*,\s*"((?:[^"\\]|\\.)*)"/g)) {
    used.add(literal(m[1]));
    used.add(literal(m[2]));
  }
}
// Ledger statuses are translated dynamically with t(row.status).
const dynamic = new Set(["pending", "submitted", "updated", "unchanged", "failed", "deleted"]);
const placeholders = (s) => [...s.matchAll(/\{\w+\}/g)].map((m) => m[0]).sort().join(",");

const missing = [...used].filter((k) => !defined.has(k));
const unused = [...defined.keys()].filter((k) => !used.has(k) && !dynamic.has(k));
const mismatched = [...defined].filter(([k, v]) => placeholders(k) !== placeholders(v)).map(([k]) => k);

const report = (title, list) => list.length && console.error(`${title}:\n${list.map((k) => `  - ${k}`).join("\n")}`);
report("Missing Greek translation (add to src/lib/el.ts)", missing);
report("Greek entries no longer used (remove from src/lib/el.ts)", unused);
report("Placeholders differ between English and Greek", mismatched);
if (missing.length || unused.length || mismatched.length) process.exit(1);
console.log(`Translations OK: ${used.size} texts, all with Greek.`);
