import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
const apiPort = Number(process.env.LIFELINE_PROXY_PORT || 8000);
export default defineConfig({
    plugins: [react()],
    server: {
        port: 5173,
        proxy: {
            "/api": "http://127.0.0.1:8000",
            "/ws": { target: "ws://127.0.0.1:8000", ws: true },
        },
    },
    preview: {
        port: 4173,
        proxy: {
            "/api": `http://127.0.0.1:${apiPort}`,
            "/ws": { target: `ws://127.0.0.1:${apiPort}`, ws: true },
        },
    },
});
