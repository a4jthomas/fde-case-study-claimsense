import { defineConfig } from "@playwright/test";

// The console is tested against a real, throwaway ClaimSense API (see e2e/global-setup.ts): its own keys,
// its own state file, on its own ports, so it never touches your real keys.json or state.jsonl.
export const API_PORT = 3210;
export const WEB_PORT = 3211;

export default defineConfig({
  testDir: "./e2e",
  workers: 1, // tests share one API; mutating tests use claims no other test depends on
  fullyParallel: false,
  retries: 0,
  timeout: 30_000,
  reporter: [["list"]],
  globalSetup: "./e2e/global-setup.ts",
  globalTeardown: "./e2e/global-teardown.ts",
  use: { baseURL: `http://localhost:${WEB_PORT}`, trace: "retain-on-failure" },
  webServer: {
    command: `npx next dev -p ${WEB_PORT}`,
    url: `http://localhost:${WEB_PORT}/login`,
    reuseExistingServer: false,
    timeout: 120_000,
    env: { CLAIMSENSE_API_URL: `http://localhost:${API_PORT}/api/v1` },
  },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
});
