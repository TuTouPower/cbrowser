import { existsSync, renameSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

function renameEntryHtml(outDir: string): Plugin {
  return {
    name: "rename-clean-slate-index",
    closeBundle() {
      const src = resolve(import.meta.dirname, outDir, "clean_slate.html");
      const dst = resolve(import.meta.dirname, outDir, "index.html");
      if (existsSync(src)) {
        renameSync(src, dst);
      }
    },
  };
}

export default defineConfig({
  publicDir: false,
  plugins: [react(), tailwindcss(), renameEntryHtml("dist-clean-slate")],
  build: {
    outDir: "dist-clean-slate",
    emptyOutDir: true,
    rollupOptions: {
      input: {
        index: resolve(import.meta.dirname, "clean_slate.html"),
      },
    },
  },
});
