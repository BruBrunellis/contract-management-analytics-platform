import { expect, test } from '@playwright/test';
import type { Locator } from '@playwright/test';

async function ativar(controle: Locator) {
  await expect(controle).toBeVisible();
  await expect(controle).toBeEnabled();
  await controle.evaluate(elemento => (elemento as HTMLElement).click());
}

async function preencher(campo: Locator, valor: string) {
  await expect(campo).toBeVisible();
  await expect(campo).toBeEditable();
  await campo.fill(valor, { force: true });
}

test('abre os contratos em atenção pelo card e aplica ano ou período inclusivo', async ({ page, request }) => {
  await page.goto('/categorias');
  const card = page.getByRole('link', { name: 'Contratos em atenção', exact: true });
  await expect(card).toBeVisible();
  const id = new URL(page.url()).searchParams.get('publication_id');
  expect(id).toBeTruthy();
  const categoria = await (await request.get(`/api/category-dashboard?publication_id=${id}`)).json();
  await ativar(card);
  const atencao = page.getByRole('region', { name: 'Contratos em atenção', exact: true });
  await expect(atencao).toBeFocused();
  await expect(atencao.locator('[data-total]')).toHaveAttribute('data-total', String(categoria.action_count));
  expect(new URL(page.url()).hash).toBe('#contratos-em-atencao');
  expect(new URL(page.url()).searchParams.get('publication_id')).toBe(id);
  await expect(page.getByRole('heading', { name: 'Risco de aporte', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Encerrados por risco alto', exact: true })).toBeVisible();

  const ano = page.getByRole('combobox', { name: 'Ano de análise', exact: true });
  await ano.selectOption('2026');
  const fluxos = page.getByRole('region', { name: 'Movimentação no período', exact: true });
  await expect(fluxos).toContainText('Ano de 2026');
  await ano.selectOption('periodo');
  await preencher(page.getByLabel('Data inicial', { exact: true }), '2026-01-01');
  await preencher(page.getByLabel('Data final', { exact: true }), '2026-07-30');
  await ativar(page.getByRole('button', { name: 'Aplicar período', exact: true }));
  await expect(fluxos).toContainText('01/01/2026 a 30/07/2026');
  const filtros = new URL(page.url()).searchParams;
  expect(filtros.has('year')).toBe(false);
  expect(filtros.get('date_from')).toBe('2026-01-01');
  expect(filtros.get('date_to')).toBe('2026-07-30');
  await expect(atencao.locator('[data-total]')).toHaveAttribute('data-total', String(categoria.action_count));

  await page.getByRole('combobox', { name: 'Status do contrato', exact: true }).selectOption('ativo');
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('combobox', { name: 'Status do contrato', exact: true })).toHaveValue('ativo');
  await expect(page.getByLabel('Data inicial', { exact: true })).toHaveValue('2026-01-01');
  await expect(page.getByLabel('Data final', { exact: true })).toHaveValue('2026-07-30');
});
