// Renders docs/blueprint.md (with Mermaid diagrams) to docs/blueprint.pdf in headless Chromium.
// Usage: node scripts/render-docs.mjs   (PW_CHANNEL=chrome to use an installed Chrome)
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { marked } from "marked";
import { chromium } from "@playwright/test";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "../..");
const nm = resolve(here, "../node_modules");
const md = readFileSync(join(root, "docs/blueprint.md"), "utf8");

const renderer = new marked.Renderer();
const baseCode = renderer.code.bind(renderer);
renderer.code = (token) =>
  token.lang === "mermaid" ? `<pre class="mermaid">${escapeHtml(token.text)}</pre>` : baseCode(token);
function escapeHtml(t) {
  return t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
const body = marked.parse(md, { renderer, gfm: true });

const font = (pkg, file) => pathToFileURL(join(nm, "@fontsource", pkg, "files", file)).href;
export const fontCss = `
@font-face { font-family: Barlow; font-weight: 400; src: url(${font("barlow", "barlow-latin-400-normal.woff2")}); }
@font-face { font-family: Barlow; font-weight: 600; src: url(${font("barlow", "barlow-latin-600-normal.woff2")}); }
@font-face { font-family: Barlow; font-weight: 700; src: url(${font("barlow", "barlow-latin-700-normal.woff2")}); }
@font-face { font-family: "Barlow Semi Condensed"; font-weight: 600; src: url(${font("barlow-semi-condensed", "barlow-semi-condensed-latin-600-normal.woff2")}); }
@font-face { font-family: "Barlow Semi Condensed"; font-weight: 700; src: url(${font("barlow-semi-condensed", "barlow-semi-condensed-latin-700-normal.woff2")}); }`;

const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Construction Fleet Platform: Technical Blueprint</title>
<style>${fontCss}
:root { --ink: #1d252c; --muted: #5b6670; --line: #d5dad6; --amber: #f2b705; }
body { font: 10.5pt/1.45 Barlow, "DejaVu Sans", sans-serif; color: var(--ink); margin: 0; }
h1, h2, h3 { font-family: "Barlow Semi Condensed", Barlow, sans-serif; line-height: 1.15; }
h1 { font-size: 26pt; margin: 0 0 6pt; padding-bottom: 8pt; border-bottom: 6px solid; border-image: repeating-linear-gradient(-45deg, var(--ink) 0 8px, var(--amber) 8px 16px) 6; }
h2 { font-size: 17pt; margin: 22pt 0 6pt; break-before: page; }
h2:first-of-type { break-before: auto; }
h3 { font-size: 12.5pt; margin: 14pt 0 4pt; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 10pt; font-size: 9pt; break-inside: auto; }
tr { break-inside: avoid; }
th, td { border-bottom: 1px solid var(--line); padding: 3pt 5pt; text-align: left; vertical-align: top; }
th { background: #eef0ee; font-weight: 600; }
code { font: 8.6pt/1.4 "DejaVu Sans Mono", monospace; background: #f1f3f1; padding: 0 2px; border-radius: 2px; }
pre { background: #f6f7f6; border: 1px solid var(--line); padding: 6pt 8pt; overflow: hidden; white-space: pre-wrap; break-inside: avoid; }
pre code { background: none; padding: 0; }
pre.mermaid { background: none; border: 0; text-align: center; }
pre.mermaid svg { max-width: 100%; height: auto; max-height: 235mm; }
a { color: #0b5394; text-decoration: none; }
hr { border: 0; border-top: 1px solid var(--line); margin: 14pt 0; }
</style></head><body>${body}</body></html>`;

const dir = mkdtempSync(join(tmpdir(), "blueprint-"));
const file = join(dir, "blueprint.html");
writeFileSync(file, html);

const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || undefined });
const page = await browser.newPage();
await page.goto(pathToFileURL(file).href);
await page.addScriptTag({ path: join(nm, "mermaid/dist/mermaid.min.js") });
await page.evaluate(async () => {
  // biome-ignore lint: mermaid is a global from the script tag
  const m = window.mermaid;
  m.initialize({ startOnLoad: false, theme: "neutral", fontFamily: "Barlow, sans-serif", flowchart: { useMaxWidth: true }, gantt: { useMaxWidth: true } });
  const bad = [];
  for (const [i, el] of [...document.querySelectorAll("pre.mermaid")].entries()) {
    try {
      const { svg } = await m.render(`d${i}`, el.textContent);
      el.innerHTML = svg;
    } catch (e) {
      bad.push(`diagram ${i}: ${e?.message ?? e}`);
    }
  }
  if (bad.length) throw new Error(bad.join("\n"));
});
const errors = await page.locator("pre.mermaid:not(:has(svg))").count();
if (errors) throw new Error(`${errors} Mermaid diagram(s) failed to render`);
await page.evaluate(() => document.fonts.ready);
await page.pdf({
  path: join(root, "docs/blueprint.pdf"),
  format: "A4",
  margin: { top: "16mm", bottom: "16mm", left: "15mm", right: "15mm" },
  printBackground: true,
  displayHeaderFooter: true,
  headerTemplate: "<span></span>",
  footerTemplate: `<div style="font: 8px sans-serif; color: #777; width: 100%; padding: 0 15mm; display: flex; justify-content: space-between;"><span>Construction Fleet Platform: Technical Blueprint · Molti Denchi · synthetic data</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>`,
});
await browser.close();
console.log("wrote docs/blueprint.pdf");
