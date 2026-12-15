import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev proxy + prod nginx both put the API at the same relative path, so
// src/api.js needs zero environment branching — every call is just
// fetch('/api/...').
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8001",
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.js"],
    coverage: {
      provider: "v8",
      reporter: ["text", "lcov"],
      reportsDirectory: "./coverage",
      include: ["src/**/*.{js,jsx}"],
      exclude: ["src/test/**", "src/**/*.test.{js,jsx}", "src/main.jsx"],
    },
  },
});
