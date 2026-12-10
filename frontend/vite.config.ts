import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Em dev o Vite faz proxy de /api para o uvicorn do app privado.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { "/api": "http://127.0.0.1:8001" },
  },
  build: { outDir: "dist" },
  test: {
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    globals: true,
    css: true,
    // Horários dos testes em UTC, definido antes de qualquer formatação de data.
    env: { TZ: "UTC" },
  },
});
