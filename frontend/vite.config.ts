/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The dev server proxies the API to the backend (make dev-backend on 127.0.0.1:8050).
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: { "/api": { target: "http://127.0.0.1:8050", changeOrigin: false } },
  },
  build: { outDir: "dist", sourcemap: false, emptyOutDir: true, chunkSizeWarningLimit: 1200 },
  test: { environment: "node" },
});
