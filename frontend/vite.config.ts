import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const backendTarget = "http://127.0.0.1:8000";

const apiProxy = {
  target: backendTarget,
  bypass(request: { method?: string; headers: { accept?: string } }) {
    if (request.method === "GET" && request.headers.accept?.includes("text/html")) {
      return "/index.html";
    }
  },
};

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/auth": { ...apiProxy },
      "/services": { ...apiProxy },
      "/health": { ...apiProxy },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    clearMocks: true,
  },
});
