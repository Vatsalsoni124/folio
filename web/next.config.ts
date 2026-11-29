import { loadEnvFile } from "node:process";
import { resolve } from "node:path";
import type { NextConfig } from "next";

try {
  loadEnvFile(resolve(process.cwd(), "../.env"));
} catch (error) {
  if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
}

const api = process.env.FOLIO_API_URL ?? "http://127.0.0.1:8000";
const config: NextConfig = {
  output: "standalone",
  devIndicators: false,
  turbopack: { root: process.cwd() },
  poweredByHeader: false,
  experimental: { proxyTimeout: 65_000 },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${api}/api/:path*` }];
  },
  async headers() {
    return [{ source: "/:path*", headers: [
      { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "X-Frame-Options", value: "DENY" },
      { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
    ] }];
  },
};

export default config;
