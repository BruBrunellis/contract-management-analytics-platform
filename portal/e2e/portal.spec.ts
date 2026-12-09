import { expect, test } from '@playwright/test';

test('reconcilia a carteira com a API e preserva filtros ao navegar e ao recarregar', async ({ page, request }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Visão de Categoria' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Posição da carteira' })).toBeVisible();
  const inicial = new URL(page.url()).searchParams.get('publication_id');
  expect(inicial).toBeTruthy();
  const snapshot = await (await request.get(`/api/category-dashboard?publication_id=${inicial}`)).json();
  await expect(page.getByText('Valor contratado', { exact: true }).locator('..').locator('strong'))
    .toHaveAttribute('data-value', snapshot.position.contracted_value);

  const grafico = page.getByRole('img', { name: /Evolução de gastos/ });
  await expect(grafico).toBeVisible();
  const dados = page.getByText('Ver dados do gráfico').first();
  await dados.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('table', { name: 'Evolução de gastos, em reais' })).toBeVisible();

  const escopo = page.getByRole('combobox', { name: 'Escopo', exact: true });
  const categoria = await escopo.locator('optgroup[label="Categoria"] option').first().getAttribute('value');
  expect(categoria).toBeTruthy();
  await escopo.selectOption(categoria!);
  await page.getByRole('combobox', { name: 'Ano de análise', exact: true }).selectOption('2025');
  await expect(page.getByRole('heading', { name: 'Visão de 2025' })).toBeVisible();
  const recorte = new URL(page.url()).search;
  expect(recorte).toContain('category_key=');
  expect(recorte).toContain('year=2025');
  await page.getByRole('link', { name: 'Contratos', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Contratos', exact: true })).toBeVisible();
  expect(new URL(page.url()).search).toBe(recorte);
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Contratos', exact: true })).toBeVisible();
  await expect(page.getByRole('combobox', { name: 'Publicação', exact: true })).toHaveValue(inicial!);
  await page.getByRole('link', { name: 'Visão de Categoria', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Visão de 2025' })).toBeVisible();
  expect(new URL(page.url()).search).toBe(recorte);
});

test('mantém a publicação histórica e permite navegação por teclado na tela estreita', async ({ page, request }) => {
  const publicacoes = await (await request.get('/api/publications')).json();
  const historica = publicacoes.find((item: { active: boolean }) => !item.active);
  expect(historica).toBeTruthy();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/categorias?publication_id=${historica.publication_id}`);
  await expect(page.getByText('Publicação histórica')).toBeAttached();
  await expect(page.getByRole('heading', { name: 'Posição da carteira' })).toBeVisible();
  expect(await page.locator('#conteudo').evaluate((elemento) => elemento.scrollWidth <= elemento.clientWidth)).toBe(true);

  const abrir = page.getByRole('button', { name: 'Abrir navegação' });
  await abrir.focus();
  await page.keyboard.press('Enter');
  const menu = page.getByRole('dialog', { name: 'Menu de navegação' });
  await expect(menu).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(menu).not.toBeVisible();
  await expect(abrir).toBeFocused();
  await page.keyboard.press('Enter');
  const link = menu.getByRole('link', { name: 'Spending', exact: true });
  await link.focus();
  await page.keyboard.press('Enter');
  await expect(menu).not.toBeVisible();
  await expect(page.getByRole('heading', { name: 'Spending', exact: true })).toBeVisible();
  expect(new URL(page.url()).searchParams.get('publication_id')).toBe(historica.publication_id);
});
