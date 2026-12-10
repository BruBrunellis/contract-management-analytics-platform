import { expect, test } from '@playwright/test';
import type { Locator } from '@playwright/test';

async function ativar(controle: Locator) {
  await expect(controle).toBeVisible();
  await expect(controle).toBeEnabled();
  await controle.evaluate(elemento => (elemento as HTMLElement).click());
}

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

  const mosaico = page.getByRole('region', { name: 'Valor contratado no ano', exact: true });
  await expect(mosaico.getByRole('img', { name: /Mosaico proporcional/ })).toBeVisible();
  await expect(mosaico).toContainText('Categorias · 2026');
  const abrirMosaico = mosaico.getByText('Ver dados do mosaico', { exact: true });
  await abrirMosaico.focus();
  await page.keyboard.press('Enter');
  const tabelaMosaico = mosaico.getByRole('table', { name: 'Valor contratado no ano, em reais' });
  await expect(tabelaMosaico).toBeVisible();
  const valores = await tabelaMosaico.locator('tbody td[data-value]').evaluateAll(
    celulas => celulas.map(celula => celula.getAttribute('data-value')),
  );
  expect(valores).toEqual(snapshot.annual_treemap.items.map(
    (item: { contracted_value: string | null }) => item.contracted_value,
  ).filter((valor: string | null) => valor !== null));
  const titulos = await page.locator('main h2').allTextContents();
  expect(titulos.slice(titulos.indexOf('Valor por escopo'), titulos.indexOf('Comparação móvel') + 1))
    .toEqual(['Valor por escopo', 'Valor contratado no ano', 'Comparação móvel']);
  const fonte = await page.getByRole('heading', { name: 'Visão de Categoria' }).evaluate(async titulo => {
    const familia = getComputedStyle(titulo).fontFamily;
    const faces = await document.fonts.load('650 32px "Source Serif 4 Variable"');
    return { familia, carregada: faces.some(face => face.status === 'loaded') };
  });
  expect(fonte.familia).toContain('Source Serif 4 Variable');
  expect(fonte.carregada).toBe(true);

  const escopo = page.getByRole('combobox', { name: 'Escopo', exact: true });
  await expect(escopo).toBeEnabled();
  await escopo.selectOption('opex_focused');
  const categorias = page.locator('.category-selection');
  const abrirCategorias = categorias.locator('summary');
  await ativar(abrirCategorias);
  await expect(categorias.getByRole('checkbox', { name: /^CAPEX \/ / })).toHaveCount(0);
  const grupo = categorias.getByRole('group', { name: 'Grupos', exact: true }).getByRole('checkbox').first();
  const categoria = categorias.getByRole('group', { name: 'Categorias', exact: true }).getByRole('checkbox').first();
  const nomeGrupo = await grupo.locator('..').innerText();
  const nomeCategoria = await categoria.locator('..').innerText();
  await ativar(grupo);
  await ativar(categoria);
  await expect(abrirCategorias).toContainText('2 seleções');
  await ativar(abrirCategorias);
  await page.getByRole('combobox', { name: 'Ano de análise', exact: true }).selectOption('2025');
  await expect(page.getByRole('heading', { name: 'Visão de 2025' })).toBeVisible();
  await expect(mosaico).toContainText('Categorias · 2025');
  const recorte = new URL(page.url()).search;
  const parametros = new URLSearchParams(recorte);
  expect(parametros.get('macro_group')).toBe('opex_focused');
  expect(parametros.getAll('category_groups')).toHaveLength(1);
  expect(parametros.getAll('category_keys')).toHaveLength(1);
  expect(recorte).toContain('year=2025');
  await ativar(page.getByRole('link', { name: 'Contratos', exact: true }));
  await expect(page.getByRole('heading', { name: 'Contratos', exact: true })).toBeVisible();
  expect(new URL(page.url()).search).toBe(recorte);
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Contratos', exact: true })).toBeVisible();
  await expect(page.getByRole('combobox', { name: 'Publicação', exact: true })).toHaveValue(inicial!);
  expect(new URL(page.url()).search).toBe(recorte);
  await ativar(abrirCategorias);
  await expect(categorias.getByRole('checkbox', { name: nomeGrupo, exact: true })).toBeChecked();
  await expect(categorias.getByRole('checkbox', { name: nomeCategoria, exact: true })).toBeChecked();
  await ativar(page.getByRole('link', { name: 'Visão de Categoria', exact: true }));
  await expect(page.getByRole('heading', { name: 'Visão de 2025' })).toBeVisible();
  expect(new URL(page.url()).search).toBe(recorte);
  await expect(escopo).toBeEnabled();
  await escopo.selectOption('capex_focused');
  const depois = new URL(page.url()).searchParams;
  expect(depois.get('publication_id')).toBe(inicial);
  expect(depois.get('year')).toBe('2025');
  expect(depois.get('macro_group')).toBe('capex_focused');
  expect(depois.has('category_groups')).toBe(false);
  expect(depois.has('category_keys')).toBe(false);
  await ativar(abrirCategorias);
  await expect(categorias.getByRole('checkbox', { name: /^CAPEX \/ / }).first()).toBeVisible();
  await expect(categorias.getByRole('checkbox', { name: /^OPEX \/ / })).toHaveCount(0);
});

test('mantém a publicação histórica e permite navegação por teclado na tela estreita', async ({ page, request }) => {
  const publicacoes = await (await request.get('/api/publications')).json();
  const historica = publicacoes.find((item: { active: boolean }) => !item.active);
  expect(historica).toBeTruthy();
  await page.setViewportSize({ width: 390, height: 844 });
  const parametros = new URLSearchParams({ publication_id: historica.publication_id });
  const catalogo = await (await request.get(`/api/categories?${parametros}`)).json();
  parametros.set('category_key', catalogo.items[0].category_key);
  await page.goto(`/categorias?${parametros}`);
  await expect(page.getByText('Publicação histórica')).toBeAttached();
  await expect(page.getByRole('heading', { name: 'Posição da carteira' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Valor contratado no ano', exact: true })).toBeVisible();
  const seletor = page.locator('.category-selection');
  const categorias = seletor.locator('summary');
  await ativar(categorias);
  const marcada = seletor.getByRole('checkbox', { checked: true });
  await expect(marcada).toBeVisible();
  expect(await page.locator('#conteudo').evaluate((elemento) => elemento.scrollWidth <= elemento.clientWidth)).toBe(true);
  await marcada.press('Escape');
  await expect(seletor).not.toHaveAttribute('open', '');
  await expect(categorias).toBeFocused();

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
  await expect(link.locator('svg.lucide-dollar-sign')).toHaveCount(1);
  await link.focus();
  await page.keyboard.press('Enter');
  await expect(menu).not.toBeVisible();
  await expect(page.getByRole('heading', { name: 'Spending', exact: true })).toBeVisible();
  expect(new URL(page.url()).searchParams.get('publication_id')).toBe(historica.publication_id);
  expect(new URL(page.url()).searchParams.get('category_key')).toBe(catalogo.items[0].category_key);
});
