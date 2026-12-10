import { expect, test } from "@playwright/test";

test("mobile layout shows the map first and keeps navigation reachable", async ({ page }) => {
  await page.goto("./?offline&freeze#/map");
  await expect(page.locator(".map-wrap[data-ready]")).toBeVisible();
  const map = await page.locator(".map-wrap").boundingBox();
  const list = await page.locator(".side").boundingBox();
  expect(map!.y).toBeLessThan(list!.y);
  await page.getByRole("link", { name: "Alerts" }).click();
  await expect(page.getByRole("heading", { name: "Alerts", exact: true })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});
