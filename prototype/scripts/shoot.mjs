// Capture prototype screenshots. Usage:
//   node scripts/shoot.mjs <baseUrl> <outDir> [names...]
// Runs from prototype/ so @playwright/test resolves; uses PW_CHANNEL if set.
import { chromium } from "@playwright/test";
import { mkdir } from "node:fs/promises";

const [base, out, ...only] = process.argv.slice(2);
const shots = [
  { name: "01-live-map", url: "?freeze#/map", prep: async (p) => { await p.waitForSelector(".map-wrap[data-ready]"); await p.waitForTimeout(3500); } },
  { name: "02-asset-detail-ex07", url: "?freeze#/map?asset=EX-07", prep: async (p) => { await p.waitForSelector(".map-wrap[data-ready]"); await p.waitForTimeout(4000); } },
  { name: "03-playback-truck", url: "?freeze&t=0905#/map?asset=TR-14", prep: async (p) => { await p.waitForSelector(".map-wrap[data-ready]"); await p.waitForTimeout(3500); } },
  { name: "04-alerts-inbox", url: "?freeze#/alerts?id=AL-1045", prep: async (p) => { await p.waitForTimeout(600); } },
  { name: "05-alternative-plans", url: "?freeze#/plans", prep: async (p) => { await p.getByRole("button", { name: "Select" }).first().click(); await p.waitForTimeout(2900); } },
  { name: "06-billing-invoice", url: "?freeze#/billing", prep: async (p) => { await p.locator("[data-ev]").first().click(); await p.waitForTimeout(600); } },
  { name: "07-supplier-reconciliation", url: "?freeze#/billing?tab=recon", prep: async (p) => { await p.locator("[data-ev]").nth(2).click(); await p.waitForTimeout(600); } },
  { name: "08-dashboard-fleet-manager", url: "?freeze#/dashboard", prep: async (p) => { await p.waitForTimeout(600); } },
  { name: "09-dashboard-dispatcher", url: "?freeze&role=dispatcher#/dashboard", prep: async (p) => { await p.waitForTimeout(600); } },
  { name: "10-dashboard-finance", url: "?freeze&role=finance#/dashboard", prep: async (p) => { await p.waitForTimeout(600); } },
  { name: "11-customer-portal", url: "?freeze&role=customer#/dashboard", prep: async (p) => { await p.waitForTimeout(600); } },
  { name: "12-mobile-map", url: "?freeze#/map", mobile: true, prep: async (p) => { await p.waitForSelector(".map-wrap[data-ready]"); await p.waitForTimeout(3500); } },
];

await mkdir(out, { recursive: true });
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL, args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
for (const s of shots.filter((s) => !only.length || only.includes(s.name))) {
  const ctx = await browser.newContext(s.mobile ? { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true } : { viewport: { width: 1280, height: 800 } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => console.error(`[${s.name}] pageerror:`, e.message));
  await page.goto(base + s.url, { waitUntil: "load" });
  await s.prep(page);
  await page.screenshot({ path: `${out}/${s.name}.png`, fullPage: false });
  console.log("shot", s.name);
  await ctx.close();
}
await browser.close();
