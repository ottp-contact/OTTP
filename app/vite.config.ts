import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Base relative : le même build sert Cloudflare Pages et le webview Tauri (protocole tauri://).
export default defineConfig({
  base: "./",
  plugins: [react()],
  clearScreen: false,
  server: { port: 5173, strictPort: true },
  build: { target: "es2020", chunkSizeWarningLimit: 900 },
});
