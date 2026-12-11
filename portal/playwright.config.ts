import { defineConfig } from '@playwright/test';

const porta = 8812;
const url = `http://127.0.0.1:${porta}`;
const python = process.env.PORTAL_PYTHON ?? 'python';

export default defineConfig({
  testDir: './e2e',
  timeout: 45_000,
  expect: { timeout: 12_000 },
  use: {
    baseURL: url,
    locale: 'pt-BR',
    screenshot: 'only-on-failure',
    viewport: { width: 1440, height: 900 },
    launchOptions: { executablePath: process.env.PORTAL_BROWSER },
  },
  webServer: [{
    command: `"${python}" -X utf8 ../tests/portal_fixture.py ${porta}`,
    url: `${url}/api/publications/active`,
    timeout: 300_000,
  }, {
    command: `"${python}" -X utf8 ../tests/portal_fixture.py 8813 operations`,
    url: 'http://127.0.0.1:8813/api/scenarios',
    timeout: 90_000,
  }],
});
