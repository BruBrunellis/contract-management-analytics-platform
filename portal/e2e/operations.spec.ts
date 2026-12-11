import { expect, test } from '@playwright/test';
import type { Locator, Page } from '@playwright/test';

test.use({ baseURL: 'http://127.0.0.1:8813' });

function publicationId(page: Page) {
  return new URL(page.url()).searchParams.get('publication_id');
}

async function fill(locator: Locator, value: string) {
  await expect(locator).toBeVisible();
  await expect(locator).toBeEditable();
  await locator.fill(value, { force: true });
}

async function activate(control: Locator) {
  await expect(control).toBeVisible();
  // O catálogo pode voltar ao estado de carregamento enquanto o job anterior é atualizado.
  await expect.poll(() => control.evaluateAll(elements => {
    if (elements.length !== 1 || elements[0].matches(':disabled')) return false;
    (elements[0] as HTMLElement).click();
    return true;
  })).toBe(true);
}

async function openResult(page: Page) {
  await expect(page.getByRole('status', { name: 'Estado da execução' })).toContainText('Concluído', { timeout: 90_000 });
  await page.getByRole('button', { name: 'Abrir publicação', exact: true }).click();
  await expect(page).toHaveURL(/\/categorias\?.*publication_id=/);
  await expect(page.getByRole('heading', { name: 'Posição da carteira' })).toBeVisible();
  const id = publicationId(page);
  expect(id).toBeTruthy();
  return id;
}

test('cria, atualiza e reprocessa pelo portal, recupera submissão e preserva a última publicação', async ({ page, request }) => {
  test.setTimeout(300_000);
  page.setDefaultTimeout(12_000);
  page.setDefaultNavigationTimeout(20_000);
  const attempts: { key: string; body: string | null }[] = [];
  await page.route('**/api/jobs', async route => {
    const outgoing = route.request();
    if (outgoing.method() !== 'POST') {
      await route.continue();
      return;
    }
    attempts.push({ key: outgoing.headers()['idempotency-key'], body: outgoing.postData() });
    if (attempts.length === 1) {
      const accepted = await route.fetch();
      expect(accepted.status()).toBe(202);
      await route.abort('failed');
    } else {
      await route.continue();
    }
  });

  await page.goto('/categorias');
  await expect(page.getByText('Nenhuma publicação ativa')).toBeVisible();
  await activate(page.getByRole('link', { name: 'Abrir Dados e execuções' }));
  const token = page.getByLabel('Token local de operação');
  const operation = page.getByRole('combobox', { name: 'Operação', exact: true });
  const date = page.getByLabel('Data de referência', { exact: true });
  const run = page.getByRole('button', { name: 'Executar', exact: true });
  await fill(token, 'portal-e2e');
  await fill(page.getByLabel('ID do novo cenário'), 'compras-portal');
  await fill(page.getByLabel('Quantidade de empresas'), '20');
  await fill(page.getByLabel('Seed (opcional)', { exact: true }), '42');
  await fill(date, '2026-07-30');
  await run.evaluate(button => {
    (button as HTMLButtonElement).click();
    (button as HTMLButtonElement).click();
  });
  const resume = page.getByRole('button', { name: 'Retomar submissão' });
  await expect(resume).toBeVisible();
  expect(attempts).toHaveLength(1);
  expect(JSON.parse(attempts[0].body!)).toMatchObject({
    operation: 'create_dashboard', scenario_id: 'compras-portal', as_of_date: '2026-07-30',
    company_count: 20, seed: 42, financial_start_year: 2022, financial_end_year: 2026,
  });
  expect(await (await request.get('/api/jobs')).json()).toHaveLength(1);
  await page.reload();
  await expect(token).toHaveValue('');
  await expect(resume).toBeVisible();
  await fill(token, 'portal-e2e');
  await activate(resume);
  await expect(page.getByRole('main').getByText('Publicação ativa', { exact: true })).toBeVisible({
    timeout: 90_000,
  });
  expect(publicationId(page)).toBeNull();
  const first = await openResult(page);
  expect(attempts).toHaveLength(2);
  expect(attempts[1]).toEqual(attempts[0]);
  expect(await (await request.get('/api/jobs')).json()).toHaveLength(1);

  const operations = page.getByRole('link', { name: 'Dados e execuções', exact: true });
  await activate(operations);
  await operation.selectOption('update_dashboard');
  await fill(date, '2026-08-30');
  await activate(run);
  await expect.poll(() => attempts.length).toBe(3);
  const detail = page.getByRole('region', { name: 'Detalhe da execução' });
  await expect(detail).toContainText('Atualizar e publicar');
  await activate(page.getByRole('link', { name: 'Visão de Categoria', exact: true }));
  await expect(page.getByRole('heading', { name: 'Posição da carteira' })).toBeVisible();
  expect(publicationId(page)).toBe(first);
  await activate(operations);
  await expect(page.getByRole('button', { name: 'Abrir publicação', exact: true })).toBeVisible({ timeout: 90_000 });
  expect(publicationId(page)).toBe(first);
  const second = await openResult(page);
  expect(second).not.toBe(first);
  expect(attempts).toHaveLength(3);
  expect(JSON.parse(attempts[2].body!)).toMatchObject({
    operation: 'update_dashboard', scenario_id: 'compras-portal', as_of_date: '2026-08-30',
  });
  const snapshotPath = '/api/snapshots?scenario_id=compras-portal';
  const before = await (await request.get(snapshotPath)).json();
  expect(before).toHaveLength(2);
  expect(before[0].parent_snapshot_id).toBe(before[1].snapshot_id);

  await activate(operations);
  await operation.selectOption('process');
  const snapshot = page.getByRole('combobox', { name: 'Snapshot', exact: true });
  await expect(snapshot).toHaveValue(before[0].snapshot_id);
  await activate(run);
  await expect.poll(() => attempts.length).toBe(4);
  // Espere a próxima execução substituir o detalhe anterior antes de usar seu resultado.
  await expect(detail).toContainText('Processar e publicar snapshot');
  const third = await openResult(page);
  expect(third).not.toBe(second);
  expect(JSON.parse(attempts[3].body!)).toMatchObject({
    operation: 'process', scenario_id: 'compras-portal', snapshot_id: before[0].snapshot_id,
  });
  const after = await (await request.get(snapshotPath)).json();
  expect(after.map((item: { snapshot_id: string }) => item.snapshot_id)).toEqual(
    before.map((item: { snapshot_id: string }) => item.snapshot_id),
  );

  await activate(operations);
  await operation.selectOption('stages');
  await activate(page.getByRole('checkbox', { name: 'stg_pagamentos', exact: true }));
  await activate(page.getByRole('button', { name: 'Consultar prévia', exact: true }));
  const preview = page.getByRole('region', { name: 'Prévia de etapas' });
  await expect(preview).toContainText('stg_pagamentos');
  await expect(run).toBeEnabled();
  await activate(page.getByRole('checkbox', { name: 'stg_empresas', exact: true }));
  await expect(run).toBeDisabled();

  await operation.selectOption('create_dashboard');
  await fill(page.getByLabel('ID do novo cenário'), 'compras-portal');
  await fill(date, '2026-09-30');
  await activate(run);
  await expect(page.getByText('A execução falhou', { exact: true })).toBeVisible({ timeout: 90_000 });
  await expect(page.getByRole('status', { name: 'Estado da execução' })).toContainText('Verificar cenário');
  await expect(page.getByRole('button', { name: 'Abrir publicação', exact: true })).toHaveCount(0);
  await activate(page.getByRole('link', { name: 'Visão de Categoria', exact: true }));
  await expect(page.getByRole('heading', { name: 'Posição da carteira' })).toBeVisible();
  expect(publicationId(page)).toBe(third);
  expect((await (await request.get('/api/publications/active')).json()).publication_id).toBe(third);
  expect(await (await request.get('/api/jobs')).json()).toHaveLength(4);
});
