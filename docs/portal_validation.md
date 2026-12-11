# Validação integrada do portal

A [issue #72](https://github.com/BruBrunellis/contract-management-analytics-platform/issues/72) usa dois cenários sintéticos independentes, cada um com 20 matrizes. Junho é a publicação histórica (30/06/2026, seed 31). Julho é a ativa (30/07/2026, seed 42). Cada teste fixa o ID da publicação. A posição usa a data do snapshot, os fluxos usam 2025 e o escopo OPEX usa `opex_focused`.

## Matriz de equivalência

[Referência em Python](../tests/portal_matrix.py) e [teste do navegador](../portal/e2e/matrix.spec.ts) usam os mesmos casos. A referência lê as dimensões e os fatos `src_*` antes das views de negócio, resolve datas pelo calendário e soma cada fato separadamente. Compara os resultados às macros do DuckDB. O Playwright compara a mesma referência às respostas HTTP recebidas pela página e aos indicadores renderizados. Valores em reais são comparados até o centavo, contagens são exatas e razões são comparadas com dez casas de precisão na API e uma casa percentual na tela.

| Corte e escopo | Contratado no corte (R$) | Saldo no corte (R$) | Contratado em 2025 (R$) | Pago em 2025 (R$) | Pagamentos | Aditamentos |
|---|---:|---:|---:|---:|---:|---:|
| Junho, todos | 1.176.453.829,04 | 589.902.127,00 | 418.793.887,79 | 186.401.679,50 | 421 | 22 |
| Junho, OPEX | 977.504.445,41 | 518.662.295,73 | 390.505.292,38 | 165.724.160,97 | 358 | 19 |
| Julho, todos | 893.594.598,28 | 412.708.336,60 | 252.151.047,74 | 160.726.310,15 | 636 | 23 |
| Julho, OPEX | 770.672.861,77 | 349.147.706,46 | 225.362.108,99 | 130.270.638,14 | 517 | 18 |

| Corte e escopo | Contratos em atenção | Participação do líder em pagamentos | CNPJs ativos | Dependência ponderada | Risco do maior fornecedor por carteira anualizada |
|---|---:|---:|---:|---:|---|
| Junho, todos | 15 | 40,4% | 24 | 13,2% | Médio |
| Junho, OPEX | 11 | 38,7% | 22 | 13,9% | Médio |
| Julho, todos | 21 | 11,4% | 32 | 8,7% | Baixo |
| Julho, OPEX | 20 | 14,1% | 26 | 9,5% | Baixo |

A concentração usa o gasto selecionado antes da paginação. A dependência de cada CNPJ usa sua carteira ativa completa e a última receita disponível. O escopo restringe os pesos dos contratos elegíveis. O risco vem da última avaliação, com desempate pelo ID. Os [casos pequenos](metric_baseline.md#casos-de-referência) e os [testes de métricas](../tests/test_analytics_metrics.py) cobrem as bordas do ano, várias renovações de um contrato, janelas móveis, matriz e filial e denominadores ausentes ou nulos.

Qualidade tem filtros próprios. Em `curated/fact_spending`, o manifesto RAW, o fato, a reconciliação SQL, a API e a tabela registram 1.168 pagamentos em junho e 1.904 em julho, sem rejeições nesses cenários. A [amostra com falhas](../tests/test_quality_api.py) separa 12 rejeições de STAGING e uma de CURATED. A [investigação pelo catálogo](../portal/e2e/quality.spec.ts) testa a paginação 10 + 2 e encontra duas linhas com a mesma chave.

## Comparação com o PBIP

O confronto é estático com as [medidas TMDL](../3.dashboard/contract_management_analytics.SemanticModel/definition/tables/analytics_run_context.tmdl) e o [checklist do Power BI](../3.dashboard/validation/dashboard_validation.md). A rodada não executa o mecanismo DAX, não atualiza o DSN e não atesta paridade visual com o Power BI Desktop.

| Leitura | Como interpretar a diferença |
|---|---|
| Posição e exercício | O PBIP deriva o corte do máximo de `dCalendar` e usa `dAno` para fluxos. No portal, Categoria assume o corte e o ano do snapshot. Para reproduzir a matriz no PBIP, fixe o corte e selecione 2025 em `dAno`. |
| Atenção e renovações | A fila inclui prazos já vencidos e términos até D+90 pelo snapshot. A medida DAX de vencimento próximo usa `TODAY()` e apenas ativos nos próximos 90 dias. A tabela de eventos inclui renovações e aportes. A medida de contratos renovados conta chaves distintas apenas de renovação. |
| Spending | A série, a tabela e o total seguem a data de pagamento. O rótulo em bilhões do PBIP herda a medida anual que remove `dCalendar`. Para comparar, use `Spending Total` com 2025 no calendário de pagamentos. A liderança por gasto difere do ranking DAX por valor contratado e razão social. |
| Fornecedores | A carteira ativa anualizada e a ponderação por contrato seguem a regra das medidas de dependência. A exposição financeira histórica inclui vigências que interceptam o exercício. Trocar o exercício do gráfico não redefine a carteira ativa. |
| Qualidade | O portal acrescenta evidências por camada, entidade e execução reprovada. Essas consultas não têm equivalente nas quatro páginas do PBIP. Publicações legadas podem ter somente CURATED. |

## Operação e recuperação

- [Primeiro uso e atualização](../portal/e2e/operations.spec.ts) exercitam clique duplo, resposta perdida após aceite, retomada com a mesma chave, atualização e reprocessamento sem novo RAW.
- [Concorrência](../tests/test_jobs.py) mantém o escritor bloqueado até que CLI e API submetam a mesma criação. Após a liberação há um job e um snapshot. Outro caso interrompe o executor em um subprocesso real.
- [Reinício](../tests/test_api_jobs.py) injeta falhas em `stg_pagamentos` e na criação das views, simula a saída do executor durante uma etapa e recria o serviço no mesmo catálogo. Verifica diagnóstico, manifesto, hash do banco ativo e leitura da versão histórica após nova publicação. O reinício marca o job pendente de conclusão como `interrupted`. A nova tentativa usa outra chave.
- Os testes de [Contratos](../portal/e2e/contracts.spec.ts), [Spending](../portal/e2e/spending.spec.ts) e [Fornecedores](../portal/e2e/suppliers.spec.ts) abrem detalhes e voltam ao recorte original. A navegação por teclado inclui salto ao conteúdo, menu, foco após Escape e tabelas alternativas aos gráficos.

## Desempenho e acessibilidade

O orçamento de regressão para a amostra é de **menos de 6 s por consulta principal e menos de 15 s por página**. Esses limites locais permitem variação de carga na CI. O teste reprova cada violação individual. As capturas ficam fora do tempo medido.

- A consulta é a duração HTTP completa medida pelo navegador na própria origem. Para cada rota vale a maior duração bem-sucedida do resumo da página ou de `category-dashboard`. Inclui API, consulta ao DuckDB, serialização e transferência local.
- A página é medida a partir da navegação até a resposta principal, o título único, o fim dos indicadores de carregamento, a disponibilidade das fontes e dois quadros de renderização. Inclui o tempo de espera do Playwright. Consultas de tabelas e gráficos podem ocorrer em paralelo.
- A matriz verifica o nome acessível de seletores, botões, imagens, tabelas e buscas, além da largura do conteúdo principal. Tabelas com muitas colunas têm rolagem interna. Os cenários com todos os escopos usam 1440 × 900 e os de OPEX usam 390 × 844. Na Qualidade, a largura muda e o filtro permanece por camada e entidade.

### Resultados de 11/12/2026

As 13 jornadas do Playwright passaram em uma única rodada. A suíte Python teve 97 testes aprovados e um ignorado por indisponibilidade de link simbólico no Windows. O Ruff e o build do portal passaram.

No Windows com Chrome 160, Playwright 1.65.2 e um worker, os quatro recortes produziram 20 medições. O conteúdo principal coube na largura disponível em todas elas. Os links mostram a publicação ativa. Cada coluna de tempo traz o máximo observado na rota entre os quatro casos, em milissegundos.

| Página | Captura | Consulta (ms) | Página (ms) |
|---|---|---:|---:|
| [Visão de Categoria](portal_validation/categorias.png) | 1440 × 900 | 1.343 | 2.499 |
| [Contratos](portal_validation/contratos.png) | 1440 × 900 | 578 | 1.089 |
| [Spending](portal_validation/spending.png) | 390 × 844 | 364 | 1.661 |
| [Fornecedores](portal_validation/fornecedores.png) | 1440 × 900 | 399 | 1.991 |
| [Qualidade](portal_validation/qualidade.png) | 390 × 844 | 228 | 2.829 |

O ensaio cobre Chromium e navegação por teclado. Permanecem fora desta medição leitores de tela reais, certificação WCAG, Firefox, WebKit, dispositivos físicos, múltiplos usuários simultâneos e grandes volumes. A amostra não estima percentis nem garante tempo de resposta em produção.

## Reprodução

A partir da raiz, com Python 3.14, uv e Node 22.12 ou posterior, execute no PowerShell

```powershell
uv sync --locked --python 3.14
uv run --locked pytest
npm --prefix portal ci
npm --prefix portal run build
Push-Location portal
npx playwright install chromium
Pop-Location
$env:PORTAL_PYTHON = (Resolve-Path .venv/Scripts/python.exe).Path
npm --prefix portal run test:e2e -- --workers=1
```

A [CI](../.github/workflows/ci.yml) usa Chromium no Ubuntu. Os servidores locais das portas 8812 e 8813 usam catálogos descartáveis separados para leitura e escrita. O artefato `portal-validation` preserva a matriz em `build/portal-matrix.json`, capturas e medidas por teste em `portal/test-results/` por 14 dias. Os identificadores mudam a cada execução.
