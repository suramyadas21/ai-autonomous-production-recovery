
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const operatorKey = process.env.CORE_API_TEST_OPERATOR_KEY ?? "";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
        configure: (proxy) => {
          proxy.on("proxyReq", (proxyReq, req) => {
            if (req.url?.startsWith("/api/v1/incidents") && operatorKey) {
              proxyReq.setHeader(
                "Authorization",
                `Bearer ${operatorKey}`
              );
            }
          });
        },
      },
    },
  },
});
