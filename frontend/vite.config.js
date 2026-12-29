import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: { outDir: "../nifty_app/web/static", emptyOutDir: true },  // FastAPI serves this folder
  server: { proxy: { "/api": "http://localhost:8000" } },           // while developing, data comes from the running app
});
