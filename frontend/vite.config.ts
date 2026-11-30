import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Dev only: the API runs on :8000; proxying keeps everything same-origin (no CORS, media cookie works).
// The app uses hash routes (#/create/12), so page URLs never collide with API paths like /create/12.
const API = "http://127.0.0.1:8000";
// Must list every top-level API prefix (backend/tests/test_frontend_proxy.py checks this against the FastAPI app).
const apiPaths = ["/auth", "/me", "/jobs", "/create", "/admin", "/health", "/config"];

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: Object.fromEntries(apiPaths.map((p) => [p, { target: API, changeOrigin: false }])),
  },
  build: { outDir: "dist", sourcemap: false },
});
