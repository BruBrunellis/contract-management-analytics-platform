import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';
import { readFileSync, writeFileSync } from 'node:fs';

interface Caso {
  escopo: string | null;
  contratado: string;
  consumido: string;
  saldo: string;
  anual: string;
  pago: string;
  eventos: number;
  pagamentos: number;
  lider: string;
  participacao: number;
  fornecedores: number;
  dependencia: number;
  linhas: number;
  atencao: number;
  principal: string;
  risco: 'alto' | 'medio' | 'baixo';
}

const percentual = new Intl.NumberFormat('pt-BR', { style: 'percent', maximumFractionDigits: 1 });
const moeda = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });

function resposta(page: Page, caminho: string, id: string) {
  return page.waitForResponse(res => {
    const url = new URL(res.url());
    return url.pathname === '/api/' + caminho && url.searchParams.get('publication_id') === id;
  }).then(async res => {
    expect(res.ok(), res.url()).toBeTruthy();
    return res.json();
  });
}

async function conferirPosicao(page: Page, caso: Caso) {
  const painel = page.getByRole('region', { name: 'Posição da carteira', exact: true });
  for (const [titulo, valor] of [
    ['Valor contratado', caso.contratado], ['Valor consumido', caso.consumido], ['Saldo contratual', caso.saldo],
  ]) {
    const card = painel.getByRole('article').filter({ hasText: titulo });
    await expect(card.locator('strong')).toHaveAttribute('data-value', valor);
    await expect(card.locator('strong span')).toHaveAttribute('title', moeda.format(Number(valor)));
  }
}

for (const ativa of [true, false]) {
  const publicacao = ativa ? 'ativa' : 'histórica';
  for (const escopo of [null, 'opex_focused']) {
    test(`reconcilia publicação ${publicacao} · ${escopo ?? 'todos os escopos'}`, async ({ page, request }, info) => {
      test.setTimeout(120_000);
      page.setDefaultTimeout(12_000);
      const matriz: Record<string, Caso[]> = JSON.parse(
        readFileSync(new URL('../../build/portal-matrix.json', import.meta.url), 'utf8'),
      );
      const publicacoes: { active: boolean; publication_id: string }[] = await (await request.get('/api/publications')).json();
      const id = publicacoes.find(p => p.active === ativa)!.publication_id;
      const caso = matriz[id].find(c => c.escopo === escopo)!;
      const filtros = new URLSearchParams({ publication_id: id, year: '2025' });
      if (escopo) filtros.set('macro_group', escopo);
      const posicao = { contracted_value: caso.contratado, paid_value: caso.consumido, balance_value: caso.saldo };
      if (escopo) await page.setViewportSize({ width: 390, height: 844 });

      const tempos: { rota: string; consulta: number; pagina: number }[] = [];
      async function abrir(rota: string, api: string) {
        const consulta = rota === 'qualidade' ? 'publication_id=' + id : filtros;
        const [dados] = await Promise.all([resposta(page, api, id), page.goto(`/${rota}?${consulta}`)]);
        if (rota !== 'qualidade') expect(dados.publication_id).toBe(id);
        const main = page.getByRole('main');
        await expect(main.getByRole('heading', { level: 1 })).toHaveCount(1);
        await expect(main.locator('.message-panel.loading')).toHaveCount(0);
        const medidas = await main.evaluate(async (no, caminho) => {
          await document.fonts.ready;
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
          const recursos = performance.getEntriesByType('resource').filter(
            item => item instanceof PerformanceResourceTiming && item.responseStatus === 200
              && new URL(item.name).pathname === '/api/' + caminho,
          );
          if (!recursos.length) throw new Error('Consulta sem medição: ' + caminho);
          return {
            consulta: Math.round(Math.max(...recursos.map(item => item.duration))),
            pagina: Math.round(performance.now()),
            excesso: no.scrollWidth - no.clientWidth,
          };
        }, api);
        expect(medidas.excesso, rota).toBe(0);
        tempos.push({ rota, ...medidas });
        await expect(page.getByRole('combobox', { name: 'Publicação', exact: true })).toHaveValue(id);
        await expect(main.getByRole('alert')).toHaveCount(0);
        for (const role of ['combobox', 'button', 'img', 'table', 'searchbox'] as const) {
          await expect(main.getByRole(role, { name: '', exact: true }), rota).toHaveCount(0);
        }
        if (ativa) await page.screenshot({ path: info.outputPath(rota + '.png'), animations: 'disabled' });
        return dados;
      }

      const categoria = await abrir('categorias', 'category-dashboard');
      expect(categoria.position).toEqual(posicao);
      expect(categoria.action_count).toBe(caso.atencao);
      expect(categoria.annual).toMatchObject({ contracted_value: caso.anual, paid_value: caso.pago });
      await conferirPosicao(page, caso);
      await expect(page.getByRole('img', { name: /Evolução de gastos/ })).toBeVisible();

      const [eventos, contratos] = await Promise.all([
        resposta(page, 'contracts/renewals', id), abrir('contratos', 'contracts/summary'),
      ]);
      expect(contratos.position).toEqual(posicao);
      expect(contratos.period_contracted).toBe(caso.anual);
      expect(contratos.period_paid).toBe(caso.pago);
      expect(eventos.total).toBe(caso.eventos);
      expect(contratos.counts.attention_count).toBe(caso.atencao);
      await expect(page.locator('#contratos-em-atencao [data-total]')).toHaveText(String(caso.atencao));
      await conferirPosicao(page, caso);
      await expect(page.locator('#renovacoes .pagination')).toContainText(`de ${caso.eventos} registros`);
      const fluxo = page.getByRole('region', { name: 'Movimentação no período' });
      await expect(fluxo.locator('strong').first()).toHaveAttribute('data-value', caso.anual);
      await expect(fluxo.locator('strong').nth(1)).toHaveAttribute('data-value', caso.pago);

      const [ranking, spending] = await Promise.all([
        resposta(page, 'spending/ranking', id), abrir('spending', 'spending/summary'),
      ]);
      expect(spending.total_spending).toBe(caso.pago);
      expect(spending.payment_count).toBe(caso.pagamentos);
      const lider = ranking.items[0];
      expect(lider.supplier_key).toBe(caso.lider);
      expect(lider.spending_concentration_ratio).toBeCloseTo(caso.participacao, 10);
      await expect(page.locator('.spending-total strong')).toHaveAttribute('data-value', caso.pago);
      await expect(page.locator('#pagamentos .panel-total')).toHaveText(caso.pagamentos.toLocaleString('pt-BR'));
      const primeira = page.getByRole('table', { name: 'Concentração por fornecedor' }).locator('tbody tr').first();
      await expect(primeira).toContainText(percentual.format(caso.participacao));

      const [ativos, fornecedores] = await Promise.all([
        resposta(page, 'supplier-dashboard/active', id), abrir('fornecedores', 'supplier-dashboard/summary'),
      ]);
      expect(ativos.items[0]).toMatchObject({ supplier_key: caso.principal, final_risk: caso.risco });
      const carteira = page.getByRole('table', { name: 'Carteira ativa e risco', exact: true });
      await expect(carteira.locator('tbody tr').first().locator('td').last()).toHaveText(
        { alto: 'Alto', medio: 'Médio', baixo: 'Baixo' }[caso.risco],
      );
      expect(fornecedores.active_supplier_count).toBe(caso.fornecedores);
      expect(fornecedores.weighted_dependency_ratio).toBeCloseTo(caso.dependencia, 10);
      await expect(page.locator('.spending-total')).toContainText(`${caso.fornecedores} fornecedores ativos`);
      await expect(page.locator('.spending-total strong')).toHaveText(percentual.format(caso.dependencia));

      await test.step('confere o controle de pagamentos da publicação', async () => {
        const resumo = await abrir('qualidade', 'quality/summary');
        expect(resumo.quality_passed).toBe(true);
        await expect(page.getByRole('region', { name: 'Gate de qualidade' })).toContainText(resumo.source_snapshot_id);
        await page.keyboard.press('Tab');
        await expect(page.getByRole('link', { name: 'Ir para o conteúdo' })).toBeFocused();
        await page.keyboard.press('Enter');
        await expect(page.getByRole('main')).toBeFocused();
        await page.getByRole('combobox', { name: 'Camada', exact: true }).selectOption('curated');
        const controle = page.waitForResponse(res => {
          const url = new URL(res.url());
          return url.pathname === '/api/quality' && url.searchParams.get('entity') === 'fact_spending'
            && url.searchParams.get('publication_id') === id && url.searchParams.get('layer') === 'curated';
        });
        await page.getByRole('combobox', { name: 'Entidade', exact: true }).selectOption('fact_spending');
        const dados = await (await controle).json();
        expect(dados.items).toMatchObject([{
          source_row_count: caso.linhas, published_row_count: caso.linhas, exception_row_count: 0,
        }]);
        const linha = page.getByRole('table', { name: 'reconciliações' }).locator('tbody tr');
        await expect(linha).toHaveCount(1);
        await expect(linha.getByRole('cell', { name: caso.linhas.toLocaleString('pt-BR'), exact: true })).toHaveCount(2);
      });
      writeFileSync(info.outputPath('medidas.json'), JSON.stringify({ publicacao, id, caso, tempos }, null, 2));
      console.log(publicacao, escopo, tempos);
      for (const medida of tempos) {
        expect(medida.consulta, medida.rota).toBeLessThan(6000);
        expect(medida.pagina, medida.rota).toBeLessThan(15000);
      }
    });
  }
}
