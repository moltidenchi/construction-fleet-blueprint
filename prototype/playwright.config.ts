import { defineConfig, devices } from "@playwright/test";

const channel = process.env.PW_CHANNEL; // e.g. "chrome" to use an installed browser

export default defineConfig({
  testDir: "tests",
  timeout: 30_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: process.env.BASE_URL ?? "http://localhost:4173/construction-fleet-blueprint/",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], channel, viewport: { width: 1280, height: 800 } }, testIgnore: /responsive/ },
    { name: "mobile", use: { ...devices["Pixel 7"], channel }, testMatch: /responsive/ },
  ],
  webServer: process.env.BASE_URL
    ? undefined
    : { command: "npm run preview", url: "http://localhost:4173/construction-fleet-blueprint/", reuseExistingServer: true },
});
