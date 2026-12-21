import { defineConfig, devices } from '@playwright/test'

// E2E 跑在独立的假流水线后端上（端口 8011，见 e2e/server.sh），
// 不读写 data/，也不调用任何外部模型或搜索。
export default defineConfig({
  testDir: './e2e',
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: 'http://127.0.0.1:8011',
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: 'bash e2e/server.sh',
    url: 'http://127.0.0.1:8011/api/health',
    reuseExistingServer: false,
    timeout: 60_000,
  },
})
