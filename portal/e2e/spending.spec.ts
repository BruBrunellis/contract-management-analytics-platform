import { expect, test } from '@playwright/test';
import type { Locator, Page } from '@playwright/test';

async function ativar(controle: Locator) {
  await expect(controle).toBeVisible();
  await expect(controle).toBeEnabled();
  await controle.evaluate(elemento => (elemento as HTMLElement).click());
}

async function periodo(page: Page, inicio: string, fim: string) {
  await page.getByRole('combobox', { name: 'Ano de análise', exact: true }).selectOption('periodo');
  const de = page.getByLabel('Data inicial', { exact: true });
  const ate = page.getByLabel('Data final', { exact: true });
  await expect(de).toBeEditable();
  await de.fill(inicio, { force: true });
  await expect(ate).toBeEditable();
  await ate.fill(fim, { force: true });
  await ativar(page.getByRole('button', { name: 'Aplicar período', exact: true }));
}

test('alterna a granularidade da série e reconcilia o gasto do recorte', async ({ page, request }) => {
  await page.goto('/spending');
  const serie = page.getByRole('region', { name: 'Evolução de gastos', exact: true });
  await expect(serie).toContainText('Por ano · Todo o histórico');
  const total = serie.locator('[data-value]');
  const id = new URL(page.url()).searchParams.get('publication_id')!;
  const historico = await (await request.get(`/api/spending/summary?publication_id=${id}`)).json();
  expect(historico.total_spending).toBeTruthy();
  await expect(total).toHaveAttribute('data-value', historico.total_spending);

  await page.getByRole('combobox', { name: 'Ano de análise', exact: true }).selectOption('2025');
  await expect(serie).toContainText('Por mês · 01/01/2025 a 31/12/2025');
  await ativar(serie.getByText('Ver dados do gráfico', { exact: true }));
  const tabela = serie.getByRole('table', { name: 'Evolução de gastos, em reais', exact: true });
  await expect(tabela.locator('tbody tr')).toHaveCount(12);

  await periodo(page, '2025-02-01', '2025-04-01');
  await expect(serie).toContainText('Por mês · 01/02/2025 a 01/04/2025');
  let filtros = new URL(page.url()).searchParams;
  expect(filtros.has('year')).toBe(false);
  expect(filtros.get('date_from')).toBe('2025-02-01');
  expect(filtros.get('date_to')).toBe('2025-04-01');

  await periodo(page, '2024-01-01', '2025-06-30');
  await expect(serie).toContainText('Por trimestre · 01/01/2024 a 30/06/2025');
  filtros = new URL(page.url()).searchParams;
  const trimestre = await (await request.get(`/api/spending/summary?${filtros}`)).json();
  await expect(total).toHaveAttribute('data-value', trimestre.total_spending);
  await ativar(serie.getByText('Ver dados do gráfico', { exact: true }));
  await expect(tabela.locator('tbody tr')).toHaveCount(6);
  await expect(tabela.getByRole('rowheader', { name: '1º tri 2024' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Gastos por categoria', exact: true })).toBeVisible();

  await page.goto(`/spending?publication_id=${id}&year=1900`);
  await expect(serie).toContainText('Sem valores para os filtros selecionados.');
  await expect(page.getByRole('region', { name: 'Pagamentos', exact: true }))
    .toContainText('Nenhum registro neste recorte');
});

test('combina fornecedor e categoria e retorna do contrato ao mesmo recorte em tela estreita', async ({
  page, request,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/spending');
  const escopo = page.getByRole('combobox', { name: 'Escopo', exact: true });
  await expect(escopo).toBeEnabled();
  const id = new URL(page.url()).searchParams.get('publication_id');
  expect(id).toBeTruthy();
  const catalogo = await (await request.get(
    `/api/spending/payments?publication_id=${id}&macro_group=opex_focused&limit=1`,
  )).json();
  const pagamento = catalogo.items[0];
  expect(pagamento).toBeTruthy();
  await escopo.selectOption('opex_focused');
  const categorias = page.locator('.category-selection');
  await ativar(categorias.locator('summary'));
  await ativar(categorias.getByRole('group', { name: 'Categorias', exact: true })
    .getByRole('checkbox', { name: pagamento.category_name, exact: false }));
  await ativar(categorias.locator('summary'));
  await page.getByRole('combobox', { name: 'Fornecedor ou grupo', exact: true })
    .selectOption(`supplier_key=${pagamento.supplier_key}`);
  const parametros = new URL(page.url()).searchParams;
  expect(parametros.getAll('category_keys')).toEqual([pagamento.category_key]);
  expect(parametros.get('supplier_key')).toBe(pagamento.supplier_key);
  const resumo = await (await request.get(`/api/spending/summary?${parametros}`)).json();
  await expect(page.locator('.spending-total [data-value]')).toHaveAttribute('data-value', resumo.total_spending);
  expect(await page.locator('#conteudo').evaluate(no => no.scrollWidth <= no.clientWidth)).toBe(true);

  const pagamentos = page.getByRole('region', { name: 'Pagamentos', exact: true });
  const link = pagamentos.getByRole('link', { name: pagamento.contract_id, exact: true }).first();
  await expect(link).toBeVisible();
  await link.focus();
  await expect(link).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(new RegExp(`/contratos/${encodeURIComponent(pagamento.contract_key)}\\?`));
  await page.reload({ waitUntil: 'domcontentloaded' });
  await ativar(page.getByRole('link', { name: 'Voltar para Spending', exact: true }));
  const destino = new URL(page.url());
  expect(destino.pathname).toBe('/spending');
  expect(destino.search).toBe(`?${parametros}`);
  expect(destino.hash).toBe('#pagamentos');
  await expect(pagamentos).toBeFocused();
});
