import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [vue()],
  // 构建产物放到 /static/，避免和运行时图片资源目录 /assets/（后端挂载自 data/assets）冲突
  build: {
    assetsDir: 'static',
  },
  server: {
    port: 5174,
    strictPort: true,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8001', changeOrigin: true },
      '/assets': { target: 'http://127.0.0.1:8001', changeOrigin: true },
    },
  },
  test: {
    environment: 'node',
    // e2e/ 下是 Playwright 用例（*.spec.ts），不归 Vitest 跑
    include: ['src/**/*.{test,spec}.ts'],
  },
})
