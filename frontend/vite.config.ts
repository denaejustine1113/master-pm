/// <reference types="vitest" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

const fixtures = fileURLToPath(new URL("../docs/design/fixtures", import.meta.url));

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@fixtures": fixtures } },
  server: {
    port: 5173,
    fs: { allow: [".."] },
    // live backend: uvicorn app.main:create_app --factory (port 8000)
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } },
  },
  // scripts/preview.sh (inherits the /api proxy above); Codespaces forwards the port on its own domain
  preview: { allowedHosts: [".app.github.dev"] },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
