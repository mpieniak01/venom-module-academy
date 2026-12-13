import { defineConfig } from "@playwright/test";

const host = process.env.PLAYWRIGHT_HOST || "127.0.0.1";
const port = process.env.PLAYWRIGHT_PORT || "3300";

export default defineConfig({
  testDir: "./tests",
  testMatch: "**/academy-smoke.spec.ts",
  fullyParallel: true,
  use: {
    baseURL: process.env.BASE_URL || new URL("http://" + host + ":" + port).href,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
});
