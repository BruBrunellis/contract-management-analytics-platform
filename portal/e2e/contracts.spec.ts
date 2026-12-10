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

test('abre o contrato pelo teclado e mantém a publicação histórica e o recorte ao voltar', async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const publicacoes = await (await request.get('/api/publications')).json() as {
    publication_id: string; active: boolean;
  }[];
  const historica = publicacoes.find(item => !item.active)!;
  expect(historica).toBeTruthy();
  const id = historica.publication_id;
  const renovo = await (await request.get(`/api/contracts/renewals?publication_id=${id}&limit=100`)).json() as {
    items: { contract_key: string; amendment_id: string }[];
  };
  const repetidos = renovo.items.find((item, indice) =>
    renovo.items.slice(indice + 1).some(outro => outro.contract_key === item.contract_key),
  );
  expect(repetidos).toBeTruthy();
  const chave = encodeURIComponent(repetidos!.contract_key);
  const contrato = await (await request.get(`/api/contracts/${chave}?publication_id=${id}`)).json();
  const historico = await (await request.get(`/api/contracts/${chave}/events?publication_id=${id}`)).json() as {
    items: { amendment_id: string }[];
  };
  expect(historico.items.length).toBeGreaterThan(1);
  const recorte = new URLSearchParams({
    publication_id: id, supplier_key: contrato.supplier_key, category_key: contrato.category_key,
    year: contrato.validity_start_date.slice(0, 4),
  });
  await page.goto(`/contratos?${recorte}#carteira`);
  const carteira = page.getByRole('region', { name: 'Carteira', exact: true });
  const nome = contrato.contract_name || contrato.contract_id;
  const link = carteira.getByRole('link', { name: nome, exact: true });
  await expect(link).toHaveCount(1);
  await link.focus();
  await expect(link).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(new RegExp(`/contratos/${chave}\\?`));
  await expect(page.getByRole('heading', { name: nome, exact: true })).toBeVisible();
  await expect(page.getByText('Publicação histórica')).toBeAttached();
  await expect(page.getByText('Valor contratado', { exact: true }).locator('..').locator('strong'))
    .toHaveAttribute('data-value', contrato.total_value);
  const tabela = page.getByRole('table', { name: 'Histórico de eventos', exact: true });
  await expect(tabela.locator('tbody tr')).toHaveCount(historico.items.length);
  const ids = await tabela.locator('tbody th').allTextContents();
  expect(ids).toEqual(historico.items.map(item => item.amendment_id));
  expect(await page.locator('#conteudo').evaluate(no => no.scrollWidth <= no.clientWidth)).toBe(true);

  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('heading', { name: nome, exact: true })).toBeVisible();
  await ativar(page.getByRole('link', { name: 'Voltar para Contratos', exact: true }));
  expect(new URL(page.url()).search).toBe(`?${recorte}`);
  expect(new URL(page.url()).hash).toBe('#carteira');
  await expect(carteira).toBeFocused();
  await expect(link).toBeVisible();
});
