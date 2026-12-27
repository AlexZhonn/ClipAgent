import { defineConfig } from '@playwright/test'
export default defineConfig({
  testDir: './e2e', workers: 1, timeout: 60000,
  use: { baseURL: 'http://127.0.0.1:8011', headless: true, viewport: { width: 1440, height: 1000 }, trace: 'retain-on-failure' },
  webServer: {
    command: 'PYTHONPATH=../backend CLIPPER_DEMO_STORAGE_DIR=../storage/browser-test ../.venv/bin/python ../scripts/demo.py --serve --port 8011',
    url: 'http://127.0.0.1:8011/api/health', reuseExistingServer: false, timeout: 30000,
  },
})
