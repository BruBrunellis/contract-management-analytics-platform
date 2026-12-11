import { expect, test } from '@playwright/test';
import type { Page } from '../src/api';
import type { ActiveSupplier } from '../src/suppliersApi';

test('pesquisa por CNPJ e preserva filtros entre histórico, perfil e contrato', async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/fornecedores?year=2024&cutoff_date=2026-06-15');
  const cadastro = page.getByRole('region', { name: 'Tabela de Cadastro de fornecedores', exact: true });
  await expect(cadastro).toBeVisible();
  const id = new URL(page.url()).searchParams.get('publication_id');
  const resposta = await request.get(`/api/supplier-dashboard/active?publication_id=${id}&limit=100`);
  expect(resposta.ok()).toBeTruthy();
  const ativos: Page<ActiveSupplier> = await resposta.json();
  const fornecedor = ativos.items.find(item => Number(item.latest_gross_revenue) > 0)!;
  expect(fornecedor).toBeTruthy();
  const nome = fornecedor.supplier_legal_name ?? fornecedor.supplier_key;

  const busca = page.getByRole('searchbox', { name: 'CNPJ, fornecedor ou grupo', exact: true });
  const cnpj = fornecedor.supplier_cnpj.replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, '$1.$2.$3/$4-$5');
  await busca.fill(cnpj);
  await busca.press('Enter');
  await expect(cadastro.getByRole('row')).toHaveCount(2);
  await expect(cadastro.getByText(cnpj, { exact: true })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Carteira ativa e risco', exact: true })).toContainText('30/07/2026');

  const ano = '2022';
  await page.getByRole('combobox', { name: 'Exercício financeiro', exact: true }).selectOption(ano);
  const historico = page.getByRole('region', { name: 'Saúde financeira histórica', exact: true });
  await expect(historico.getByRole('img')).toBeVisible();
  await historico.getByText('Ver dados do gráfico', { exact: true }).click();
  const tabela = historico.getByRole('table', { name: 'Saúde financeira histórica', exact: true });
  await expect(tabela.locator('tbody tr')).toHaveCount(1);
  await expect(tabela.getByRole('rowheader', { name: ano, exact: true })).toBeVisible();
  expect(await page.locator('#conteudo').evaluate(no => no.scrollWidth <= no.clientWidth)).toBe(true);

  const perfilLink = cadastro.getByRole('link', { name: nome, exact: true });
  await perfilLink.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: nome, exact: true })).toBeVisible();
  const perfil = new URL(page.url());
  expect(perfil.searchParams.get('supplier_q')).toBe(cnpj);
  expect(perfil.searchParams.get('financial_year')).toBe(ano);
  expect(perfil.searchParams.get('year')).toBe('2024');
  expect(perfil.searchParams.get('cutoff_date')).toBe('2026-06-15');
  await expect(page.getByRole('region', { name: 'Histórico financeiro do CNPJ', exact: true }).getByRole('rowheader'))
    .toHaveText(ano);

  const contratos = page.getByRole('region', { name: 'Tabela de Contratos ativos', exact: true });
  const contrato = contratos.getByRole('link').first();
  await expect(contrato).toBeVisible();
  await contrato.focus();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/contratos\//);
  await page.getByRole('link', { name: 'Voltar para o fornecedor', exact: true }).click();
  expect(new URL(page.url()).pathname).toBe(perfil.pathname);
  expect(new URL(page.url()).search).toBe(perfil.search);
  await expect(page.getByRole('region', { name: 'Carteira ativa', exact: true })).toBeFocused();
});
