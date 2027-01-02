// Fails the build when a review/triage export carries a positive planet
// confirmation claim, a truthy confirmation flag, a bad pixel verdict, or a
// CSV cell that starts with a spreadsheet formula character.
//
// Usage: node tests/check-export-claims.mjs [--results-dir DIR] [--web-dir DIR]

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { hasConfirmationClaim, inspectConfirmationClaims } from "../lib/triage.ts";

export { hasConfirmationClaim };

const FORMULA_CHARS = new Set(["=", "+", "-", "@", "\t", "\r", "\n"]);

function inspectObject(value, where, issues) {
  inspectConfirmationClaims(value, where, issues);
}

export function inspectCsv(text, label, issues) {
  const rows = [];
  let row = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          cell += '"';
          i += 1;
        } else {
          quoted = false;
        }
      } else {
        cell += ch;
      }
    } else if (ch === '"') {
      quoted = true;
    } else if (ch === ",") {
      row.push(cell);
      cell = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i += 1;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else {
      cell += ch;
    }
  }
  if (cell.length || row.length) {
    row.push(cell);
    rows.push(row);
  }
  rows.forEach((cols, rowIdx) => {
    cols.forEach((value, colIdx) => {
      const spot = `${label} row ${rowIdx + 1} column ${colIdx + 1}`;
      if (rowIdx > 0) {
        const stripped = value.replace(/^[ \u00a0]+/, "");
        let parsed = null;
        if (stripped.startsWith("{") || stripped.startsWith("[")) {
          try {
            parsed = JSON.parse(value);
          } catch {
            parsed = null;
          }
        }
        if (parsed !== null) {
          inspectObject(parsed, spot, issues);
        } else if (hasConfirmationClaim(value)) {
          issues.push(`${spot}: positive confirmation claim in ${JSON.stringify(value)}`);
        }
      }
      const trimmed = value.replace(/^[ \u00a0]+/, "");
      if (trimmed && FORMULA_CHARS.has(trimmed[0])) {
        issues.push(`${spot}: cell starts with a spreadsheet formula character: ${JSON.stringify(value)}`);
      }
    });
  });
}

const EXPORT_NAME_RE = /^review_(?:queue|triage).*\.(?:json|csv)$/;

function exportFiles(dir, recursive = false) {
  if (!dir || !fs.existsSync(dir)) return [];
  const out = [];
  for (const name of fs.readdirSync(dir).sort()) {
    const full = path.join(dir, name);
    const stat = fs.statSync(full);
    if (stat.isDirectory()) {
      if (recursive) out.push(...exportFiles(full, true));
    } else if (stat.isFile() && EXPORT_NAME_RE.test(name)) {
      out.push(full);
    }
  }
  return out;
}

export function scanExportClaims({ resultsDir, webDir, fixturesDir = null }) {
  const seen = new Set();
  const issues = [];
  for (const file of [
    ...exportFiles(resultsDir),
    ...exportFiles(webDir),
    ...exportFiles(fixturesDir, true),
  ]) {
    const real = fs.realpathSync(file);
    const key = `${file}:${real}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const text = fs.readFileSync(file, "utf8");
    if (file.endsWith(".json")) {
      let parsed;
      try {
        parsed = JSON.parse(text);
      } catch (err) {
        issues.push(`${file}: invalid JSON: ${err.message}`);
        continue;
      }
      inspectObject(parsed, file, issues);
    } else {
      inspectCsv(text, file, issues);
    }
  }
  return issues;
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
  let resultsDir = path.join(root, "results");
  let webDir = path.join(root, "web", "public", "data");
  let fixturesDir = path.join(root, "web", "public", "fixtures");
  const args = process.argv.slice(2);
  for (let i = 0; i < args.length; i += 1) {
    if (args[i] === "--results-dir" && args[i + 1]) resultsDir = path.resolve(args[++i]);
    else if (args[i] === "--web-dir" && args[i + 1]) webDir = path.resolve(args[++i]);
    else if (args[i] === "--fixtures-dir" && args[i + 1]) fixturesDir = path.resolve(args[++i]);
  }
  const issues = scanExportClaims({ resultsDir, webDir, fixturesDir });
  if (issues.length) {
    console.error("Export claim scan failed:");
    for (const issue of issues) console.error(`  - ${issue}`);
    process.exit(1);
  }
  console.log("Export claim scan passed: no confirmation claims or formula-leading CSV cells in review/triage exports or served fixtures.");
}
