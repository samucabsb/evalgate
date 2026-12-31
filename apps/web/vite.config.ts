import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const apiTarget = process.env.EVALGATE_API_URL ?? "http://127.0.0.1:8080";

const proxyConfig = {
  "/v1": { target: apiTarget, changeOrigin: false },
  "/health": { target: apiTarget, changeOrigin: false },
  "/status": { target: apiTarget, changeOrigin: false },
};

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: proxyConfig,
  },
  preview: {
    host: "127.0.0.1",
    port: 4173,
    strictPort: true,
    proxy: proxyConfig,
  },
});
