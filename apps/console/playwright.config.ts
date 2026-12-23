import { defineConfig } from "@playwright/test"

/** The whole app in the Chrome that is already installed, on sample data. */
export default defineConfig({
  testDir: "./e2e",
  // The tests share one set of sample data.
  workers: 1,
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  // The first visit to a page also compiles it.
  timeout: 90_000,
  expect: { timeout: 20_000 },
  reporter: "list",
  use: {
    baseURL: "http://localhost:3100",
    channel: "chrome",
    viewport: { width: 1280, height: 900 },
    trace: "retain-on-failure",
    // Nothing is still moving when a test looks. e2e/motion.spec.ts turns motion back on.
    contextOptions: { reducedMotion: "reduce" },
  },
  webServer: {
    command: "pnpm dev",
    env: { TETRA_SAMPLE_DATA: "1" },
    url: "http://localhost:3100/projects",
    reuseExistingServer: !process.env.CI,
    timeout: 180_000,
  },
})
