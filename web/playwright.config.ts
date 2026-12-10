import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  timeout: 90_000,
  use: {
    baseURL: process.env.GAADIDESK_PREVIEW_URL || "http://127.0.0.1:3000",
    channel: "chrome",
    viewport: { width: 1366, height: 768 },
    contextOptions: { reducedMotion: "reduce" },
    trace: "retain-on-failure",
  },
});
