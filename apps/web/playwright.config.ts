import { defineConfig, devices } from "@playwright/test";

// Runs against a running stack (docker compose up, or local dev) with freshly seeded demo data.
export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 20_000 },
  retries: 0,
  reporter: [["list"]],
  outputDir: "e2e/test-results",
  use: { baseURL: process.env.BASE_URL ?? "http://localhost:3000", trace: "retain-on-failure", ...devices["Desktop Chrome"] },
});
