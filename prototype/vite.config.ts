import { defineConfig } from "vite";

// GitHub Pages serves the site under /<repo>/; override with BASE=/ for local preview.
export default defineConfig({
  base: process.env.BASE ?? "/construction-fleet-blueprint/",
  build: { target: "es2022", chunkSizeWarningLimit: 1200 },
  test: { include: ["src/**/*.test.ts"] },
} as Parameters<typeof defineConfig>[0]);
