import { defineConfig, devices } from "@playwright/test";

const existing = process.env.FOLIO_E2E_EXISTING === "1";
const backend = process.env.FOLIO_PYTHON || "python";
const channel = process.env.PLAYWRIGHT_CHROMIUM_CHANNEL;
const url = "http://127.0.0.1:3000";

export default defineConfig({
  testDir: "./e2e",
  timeout: 45_000,
  workers: 1,
  reporter: "list",
  use: { baseURL: url, trace: "retain-on-failure", ...(channel ? { channel } : {}) },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 1050 } } },
    { name: "mobile", use: { ...devices["iPhone 13"], defaultBrowserType: "chromium" } },
  ],
  webServer: existing ? undefined : [
    {
      command: `"${backend}" -m uvicorn folio.main:app --host 127.0.0.1 --port 8000 --no-access-log`,
      cwd: "../api", url: "http://127.0.0.1:8000/api/health", timeout: 60_000,
      env: {
        FOLIO_LOCAL_MODE: "1", FOLIO_LOCAL_DB: "../.folio/e2e.sqlite3",
        SUPABASE_URL: "", SUPABASE_PUBLISHABLE_KEY: "",
      },
    },
    {
      command: "npm run dev", url, timeout: 90_000,
      env: { NEXT_PUBLIC_FOLIO_LOCAL: "1", NEXT_PUBLIC_SUPABASE_URL: "", NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY: "" },
    },
  ],
});
