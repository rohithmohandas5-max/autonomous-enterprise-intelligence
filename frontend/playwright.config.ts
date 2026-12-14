import { defineConfig } from "@playwright/test";

// End-to-end tests run against a running stack (Vite dev server or the Docker nginx frontend)
// whose API is backed by a populated warehouse. Set E2E_BASE_URL to target another host and
// PW_CHANNEL=chrome|msedge to use an installed browser instead of the bundled Chromium.
export default defineConfig({
  testDir: "./e2e",
  // Signs in once (E2E_EMAIL / E2E_PASSWORD) and reuses the session cookie in every test.
  globalSetup: "./e2e/global-setup.ts",
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:5173",
    channel: process.env.PW_CHANNEL || undefined,
    viewport: { width: 1440, height: 950 },
    trace: "retain-on-failure",
    storageState: "e2e/.auth/state.json",
  },
});
