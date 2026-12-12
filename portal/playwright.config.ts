import { defineConfig } from '@playwright/test';
import { dirname } from 'node:path';

const porta = 8812;
const url = `http://127.0.0.1:${porta}`;
const python = process.env.PORTAL_PYTHON ?? 'python';
const launcher = process.env.PORTAL_LAUNCHER;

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
    command: launcher
      ? `"${python}" -I "${launcher}" --port 8813 --no-browser`
      : `"${python}" -X utf8 ../tests/portal_fixture.py 8813 operations`,
    cwd: launcher ? dirname(launcher) : undefined,
    env: launcher ? {
      CONTRACT_PLATFORM_DATA_DIR: dirname(launcher) + '/test-data',
      CONTRACT_PLATFORM_API_TOKEN: 'portal-e2e',
    } : undefined,
    url: 'http://127.0.0.1:8813/api/scenarios',
    timeout: 240_000,
  }],
});
