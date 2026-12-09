import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
export default defineConfig({
  plugins: [react()],
  // VITE_STATIC=1: the GitHub Pages demo (relative paths, pre-exported JSON). Otherwise the served dashboard.
  base: process.env.VITE_STATIC === "1" ? "./" : "/static/app/",
  build: { outDir: process.env.VITE_STATIC === "1" ? "../../../../site" : "../static/app", emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: { proxy: { "/api": "http://127.0.0.1:8791", "/charts": "http://127.0.0.1:8791", "/static/vendor": "http://127.0.0.1:8791" } },
});
