import { defineConfig } from "@playwright/test";

const host = process.env.PLAYWRIGHT_HOST || "127.0.0.1";
const port = process.env.PLAYWRIGHT_PORT || "3300";

const baseURL = process.env.BASE_URL || new URL("http://" + host + ":" + port).href;
const startWeb = process.env.ACADEMY_E2E_START_WEB === "1";

export default defineConfig({
  testDir: "./tests",
  testMatch: "**/academy-smoke.spec.ts",
  fullyParallel: true,
  webServer: startWeb ? {
    command: "node scripts/serve-with-proxy.mjs dev --hostname 127.0.0.1 --port 3300",
    cwd: process.cwd(),
    url: baseURL,
    timeout: 180_000,
  } : undefined,
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
});
