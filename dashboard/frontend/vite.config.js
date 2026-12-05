import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  plugins: [vue()],
  build: {
    outDir: "../static",
    emptyOutDir: true,
    rollupOptions: {
      output: {
        manualChunks: {
          echarts: ["echarts/core", "echarts/components", "echarts/charts", "echarts/renderers"],
          vendor: ["vue", "lucide-vue-next"],
        },
      },
    },
  },
});
