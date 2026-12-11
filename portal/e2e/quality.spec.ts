import { expect, test } from '@playwright/test';

test('investiga a reprovação pelo catálogo e concilia as exceções filtradas', async ({ page, request }) => {
  const ativa = await (await request.get('/api/publications/active')).json();
  const jobs = await (await request.get('/api/jobs')).json() as { job_id: string; status: string }[];
  const reprovado = jobs.find(item => item.status === 'failed');
  expect(reprovado).toBeDefined();

  await page.goto(`/qualidade?publication_id=${ativa.publication_id}`);
  const gate = page.getByRole('region', { name: 'Gate de qualidade' });
  await expect(gate).toContainText('Publicação aprovada');
  await expect(gate).toContainText('Aprovado');
  const camada = page.getByRole('combobox', { name: 'Camada', exact: true });
  await camada.selectOption('staging');
  await page.getByRole('combobox', { name: 'Entidade', exact: true }).selectOption('stg_empresas');
  await expect(page.getByText('Nenhuma exceção neste recorte')).toBeVisible();

  await page.getByRole('link', { name: 'Dados e execuções', exact: true }).click();
  await page.getByRole('button', { name: `Consultar execução ${reprovado!.job_id}` }).click();
  await page.getByRole('link', { name: 'Investigar qualidade da execução' }).click();
  await expect(page.getByRole('heading', { name: 'Qualidade da execução' })).toBeVisible();
  await expect(gate).toContainText('Reprovado');
  await expect(gate).toContainText(reprovado!.job_id);

  await camada.selectOption('staging');
  await page.getByRole('combobox', { name: 'Entidade', exact: true }).selectOption('stg_pagamentos');
  const excecoes = page.getByRole('region', { name: 'Exceções', exact: true });
  const tabela = excecoes.getByRole('table', { name: 'exceções', exact: true });
  const total = excecoes.getByRole('status').filter({ hasText: 'Exceções no recorte' });
  await expect(total).toContainText('12');
  await expect(tabela.locator('tbody tr')).toHaveCount(10);
  await excecoes.getByRole('button', { name: 'Próxima página' }).click();
  await expect(tabela.locator('tbody tr')).toHaveCount(2);
  await expect(excecoes.getByText('11–12 de 12 registros')).toBeVisible();
  await excecoes.getByRole('searchbox').fill('duplicado');
  await expect(total).toContainText('2');
  await expect(excecoes.getByText('1–2 de 2 registros')).toBeVisible();
  await expect(tabela.locator('tbody tr').first()).toContainText('payment_id duplicado');

  const publicacao = page.getByRole('combobox', { name: 'Publicação', exact: true });
  await expect(publicacao).toHaveValue(ativa.publication_id);
  await page.getByRole('link', { name: 'Visão de Categoria' }).click();
  await expect(page.getByRole('heading', { name: 'Posição da carteira' })).toBeVisible();
  expect((await (await request.get('/api/publications/active')).json()).publication_id).toBe(ativa.publication_id);
});
