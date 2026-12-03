import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import path from "path";

const devFrontendPort = Number(process.env.EDEN_DEV_FRONTEND_PORT || 3100) || 3100;
const devBackendPort = Number(process.env.VITE_DEV_BACKEND_PORT || process.env.EDEN_DEV_BACKEND_PORT || 8000) || 8000;
const devBackendHttp = `http://127.0.0.1:${devBackendPort}`;
const devBackendWs = `ws://127.0.0.1:${devBackendPort}`;

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "~": path.resolve(__dirname, "./src/client"),
      "@": path.resolve(__dirname, "./src/client"),
      "@shared": path.resolve(__dirname, "./src/shared"),
      "@features": path.resolve(__dirname, "./src/client/features"),
      "@ui": path.resolve(__dirname, "./src/client/ui"),
      "@services": path.resolve(__dirname, "./src/client/services"),
      "@store": path.resolve(__dirname, "./src/client/store"),
      "@utils": path.resolve(__dirname, "./src/client/utils"),
    },
  },
  cacheDir: path.resolve(__dirname, "./.vite_cache"),
  optimizeDeps: {
    include: [
      "react",
      "react-dom",
      "react/jsx-runtime",
      "react/jsx-dev-runtime",
      "react-dom/client",
      "react-router-dom",
      "clsx",
      "tailwind-merge",
      "class-variance-authority",
      "@radix-ui/react-slot",
      "@radix-ui/react-dialog",
      "@radix-ui/react-dropdown-menu",
      "@radix-ui/react-separator",
      "@radix-ui/react-tabs",
      "@radix-ui/react-switch",
      "@radix-ui/react-label",
      "lucide-react",
      "zustand",
      "framer-motion",
      "react-syntax-highlighter",
      "react-syntax-highlighter/dist/esm/prism-light",
      "react-syntax-highlighter/dist/esm/styles/prism/one-dark",
      "react-syntax-highlighter/dist/esm/styles/prism/one-light",
      "react-syntax-highlighter/dist/esm/languages/prism/bash",
      "react-syntax-highlighter/dist/esm/languages/prism/css",
      "react-syntax-highlighter/dist/esm/languages/prism/javascript",
      "react-syntax-highlighter/dist/esm/languages/prism/json",
      "react-syntax-highlighter/dist/esm/languages/prism/jsx",
      "react-syntax-highlighter/dist/esm/languages/prism/markdown",
      "react-syntax-highlighter/dist/esm/languages/prism/python",
      "react-syntax-highlighter/dist/esm/languages/prism/tsx",
      "react-syntax-highlighter/dist/esm/languages/prism/typescript",
      "react-syntax-highlighter/dist/esm/languages/prism/yaml",
    ],
  },
  server: {
    port: devFrontendPort,
    proxy: {
      '/api': {
        target: devBackendHttp,
        changeOrigin: true,
      },
      '/ws': {
        target: devBackendWs,
        ws: true,
        changeOrigin: true,
      },
      // Vite owns the development origin, but mini-program files, public avatars,
      // and their backend proxy live on the Python server.
      '^/avatars(?:/|$)': {
        target: devBackendHttp,
        changeOrigin: true,
      },
      '^/uploads(?:/|$)': {
        target: 'http://47.93.187.177:3405',
        changeOrigin: true,
      },
      '^/mp-api(?:/|$)': {
        target: devBackendHttp,
        changeOrigin: true,
      },
      '^/mp(?:/|$)': {
        target: devBackendHttp,
        changeOrigin: true,
      },
    },
    watch: {
      ignored: ["**/eden-skills-config.json", "**/.git/**", "**/node_modules/**"],
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    // Vite's default [hash] names are content-addressed. Appending a build
    // timestamp turns unchanged files into cache misses on every deployment.
    manifest: true,
    chunkSizeWarningLimit: 2600,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes("node_modules")) return undefined;
          if (id.includes("mermaid") || id.includes("khroma") || id.includes("dagre") || id.includes("elkjs")) {
            return "vendor-mermaid";
          }
          if (id.includes("cytoscape") || id.includes("cose-base") || id.includes("layout-base")) {
            return "vendor-cytoscape";
          }
          if (id.includes("katex")) {
            return "vendor-katex";
          }
          if (id.includes("@xterm")) {
            return "vendor-xterm";
          }
          if (id.includes("react-syntax-highlighter") || id.includes("refractor") || id.includes("prismjs")) {
            return "vendor-syntax";
          }
          if (id.includes("lucide-react")) {
            return "vendor-icons";
          }
          if (id.includes("framer-motion")) {
            return "vendor-motion";
          }
          return undefined;
        },
      },
    },
  },
});
