import { expect, test } from "@playwright/test";

// ?offline uses the bundled map style (no external tiles); ?freeze stops the clock.
const go = (q: string, hash: string) => `./?offline&freeze${q}#/${hash}`;

test.describe("live map", () => {
  test("renders the fleet, filters and asset detail", async ({ page }) => {
    await page.goto(go("", "map"));
    await expect(page.locator(".map-wrap[data-ready]")).toBeVisible();
    await expect(page.locator("#map canvas")).toBeVisible();
    await expect(page.locator("#f-count")).toHaveText("40 of 40 assets");

    await page.getByLabel("Project").selectOption("P-07");
    await expect(page.locator("#f-count")).toHaveText(/^\d+ of 40 assets$/);
    const count = await page.locator("#asset-list li").count();
    expect(count).toBeGreaterThan(3);
    expect(count).toBeLessThan(40);

    await page.getByLabel("Project").selectOption("");
    await page.getByPlaceholder("Search by fleet number or name").fill("EX-07");
    await page.locator("[data-asset=EX-07]").click();
    const detail = page.locator("#detail");
    await expect(detail.getByRole("heading", { name: "EX-07 22 t excavator" })).toBeVisible();
    await expect(detail).toContainText("Broken down");
    await expect(detail).toContainText("SPN 110");
    await expect(detail).toContainText("Engine hour meter");
  });

  test("playback moves the clock", async ({ page }) => {
    await page.goto(go("&t=0800", "map?asset=TR-14"));
    await expect(page.locator(".map-wrap[data-ready]")).toBeVisible();
    await expect(page.locator("#pb-clock")).toHaveText("08:00");
    await page.locator("#pb-range").fill("420");
    await expect(page.locator("#pb-clock")).toHaveText("07:00");
    await page.getByRole("button", { name: "Play route playback" }).click();
    await expect(page.locator("#pb-clock")).not.toHaveText("07:00", { timeout: 5000 });
    await expect(page.locator("#detail")).toContainText("Geofence events");
  });
});

test.describe("alerts", () => {
  test("critical alert must be acknowledged before snoozing; actions are audited", async ({ page }) => {
    await page.goto(go("", "alerts?id=AL-1045"));
    const detail = page.locator(".alert-detail");
    await expect(detail).toContainText("Wind above crane lifting limit");
    await expect(detail).toContainText("€1,060.00");
    await expect(detail).toContainText("Recommended action");

    await detail.getByRole("button", { name: "Snooze 30 Min" }).click();
    await expect(page.getByRole("status")).toHaveText("Acknowledge this critical alert before snoozing it.");

    await detail.getByRole("button", { name: "Acknowledge" }).click();
    await detail.getByRole("button", { name: "Escalate" }).click();
    await page.getByLabel("Assign").selectOption("Mechanic");
    await expect(detail.locator(".history")).toContainText("Acknowledged by Fleet manager");
    await expect(detail.locator(".history")).toContainText("Escalated to site supervisor");
    await expect(detail.locator(".history")).toContainText("Assigned by Fleet manager: Mechanic");

    await detail.getByRole("button", { name: "Snooze 30 Min" }).click();
    await expect(detail).toContainText("Snoozed until 11:00");
  });
});

test.describe("alternative plans", () => {
  test("ranks options, explains exclusions and records the decision", async ({ page }) => {
    await page.goto(go("", "plans"));
    const rows = page.locator("#plan-table tbody tr");
    await expect(rows.first()).toContainText("Own EX-11");
    await expect(rows.first()).toContainText("0.99");
    await expect(page.locator("#plan-table")).toContainText("service due in 12 h, job needs 24 h");

    await page.locator("#w-cost").fill("0");
    await page.locator("#w-risk").fill("0");
    await expect(rows.nth(1)).toContainText("0.91"); // delay-only: 1 - (4.39 - 1.89) / (30 - 1.89)

    await rows.first().getByRole("button", { name: "Select" }).click();
    await expect(page.locator(".decision")).toContainText("Own EX-11 (23 t) from depot north selected");
    await expect(page.locator(".decision")).toContainText("TR-40 lowbed");
  });
});

test.describe("billing", () => {
  test("invoice lines link to ledger evidence; reconciliation explains overbilling", async ({ page }) => {
    await page.goto(go("", "billing"));
    await expect(page.locator(".total-row")).toContainText("€2,729.38");
    await page.getByRole("button", { name: "Show ledger entry L000101" }).first().click();
    await expect(page.locator("#b-side")).toContainText("Ledger Entry L000101");
    await expect(page.locator("#b-side")).toContainText(/Entry hash\s*[0-9a-f]{32}/);

    await page.getByRole("tab", { name: "Supplier Reconciliation" }).click();
    await expect(page.locator(".figures")).toContainText("€2,230.62");
    await expect(page.locator("table")).toContainText("Breakdown day billed");
    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Export Dispute" }).click();
    expect((await download).suggestedFilename()).toBe("dispute-PH-55871.csv");
  });

  test("customer sees only the customer invoice and portal", async ({ page }) => {
    await page.goto(go("&role=customer", "billing"));
    await expect(page.getByRole("tab", { name: "Customer Invoice" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "Supplier Reconciliation" })).toHaveCount(0);
    await expect(page.getByRole("navigation", { name: "Main" })).not.toContainText("Alerts");
    await page.goto(go("&role=customer", "dashboard"));
    await expect(page.getByRole("heading", { name: "Customer Portal" })).toBeVisible();
    await expect(page.locator("main")).not.toContainText("D-3381"); // another customer's delivery
  });
});

test("role dashboards switch content", async ({ page }) => {
  await page.goto(go("", "dashboard"));
  await expect(page.getByRole("heading", { name: "Fleet manager Dashboard" })).toBeVisible();
  await page.getByLabel("View as").selectOption("dispatcher");
  await expect(page.getByRole("heading", { name: "Deliveries Today" })).toBeVisible();
  await page.getByLabel("View as").selectOption("finance");
  await expect(page.getByRole("heading", { name: "Equipment Chargeback Today" })).toBeVisible();
});
