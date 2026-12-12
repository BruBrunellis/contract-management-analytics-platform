# Contract Management Analytics Platform

Plataforma de dados fictícios para análise de contratos, fornecedores, riscos, aditamentos e gastos. O projeto organiza as fontes nas camadas **RAW → STAGING → CURATED**, com foco em qualidade de dados, rastreabilidade e análises de gestão contratual.

## Objetivos

- Simular um portfólio coerente de empresas, contratos, aditamentos, riscos e pagamentos.
- Padronizar e validar as fontes antes do consumo analítico.
- Preparar um modelo dimensional para métricas de consumo, saldo, vencimento, concentração, risco e qualidade de dados.
- Manter uma base reproduzível, testada e pronta para evolução em AWS.

## Estrutura

```text
1.data/
  1.raw/       # Arquivos CSV versionados gerados pelos scripts
  2.staging/   # Arquivos Parquet padronizados e exceções de qualidade
  3.curated/   # Modelo dimensional, reconciliações e exceções por execução
  4.analytics/ # Bancos DuckDB por execução
src/contract_platform/
  generators/  # Geradores das fontes primárias
  staging/     # Transformações da camada staging
  curated/     # Publicações do modelo dimensional
  analytics/   # Build do DuckDB, views e consultas SQL
3.dashboard/   # Relatório e modelo Power BI versionados
tests/         # Testes automatizados
docs/          # Project Charter e documentação complementar
```

## Fontes primárias

| Fonte | Gerador | Saída versionada |
|---|---|---|
| Empresas e grupos econômicos | `company_generator.py` | `empresas_<snapshot_id>.csv` |
| Homologações e risco | `risk_generator.py` | `homologacoes_risco_<snapshot_id>.csv` |
| Contratos e aditamentos | `contract_generator.py` | `contratos_ficticios_*.csv` e `aditamentos_*.csv` |
| Pagamentos | `spending_generator.py` | `spending_ficticio_<snapshot_id>.csv` |
| Empresas tratadas | `stg_empresas.py` | `stg_empresas_<snapshot_id>.parquet` |
| Contratos tratados | `stg_contratos.py` | `stg_contratos_<snapshot_id>.parquet` |
| Aditamentos tratados | `stg_aditamentos.py` | `stg_aditamentos_<snapshot_id>.parquet` |
| Pagamentos tratados | `stg_pagamentos.py` | `stg_pagamentos_<snapshot_id>.parquet` |
| Homologações e risco tratados | `stg_homologacoes_risco.py` | `stg_homologacoes_risco_<snapshot_id>.parquet` |
| Dimensão de fornecedores | `dim_fornecedores.py` | `dim_supplier_<snapshot_id>.parquet` |
| Dimensão de grupos econômicos | `dim_fornecedores.py` | `dim_economic_group_<snapshot_id>.parquet` |
| Dimensão de calendário | `dim_calendario_categoria.py` | `dim_calendar_<snapshot_id>.parquet` |
| Dimensão de categorias | `dim_calendario_categoria.py` | `dim_category_<snapshot_id>.parquet` |
| Dimensão de contratos | `dim_contratos_gastos.py` | `dim_contract_<snapshot_id>.parquet` |
| Fato de pagamentos | `dim_contratos_gastos.py` | `fact_spending_<snapshot_id>.parquet` |
| Fato de homologação e risco | `facts_risco_renovacao.py` | `fact_rfi_<snapshot_id>.parquet` |
| Fato financeiro de fornecedor | `fact_fornecedor_financeiro.py` | `fact_supplier_financial_<snapshot_id>.parquet` |
| Fato de renovação e aditamento | `facts_risco_renovacao.py` | `fact_renewal_<snapshot_id>.parquet` |

Todos os dados são fictícios. Os arquivos CSV e Parquet gerados são ignorados pelo Git para que o repositório contenha código, testes e documentação.

## Execução local

A plataforma suporta CPython 3.12 a 3.15 em Windows e Linux. Instale o
[uv](https://docs.astral.sh/uv/getting-started/installation/) e execute os blocos
a seguir no PowerShell, a partir da raiz do projeto. A CI usa uv 0.13.12.

```powershell
uv sync --locked --no-dev
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
if (-not $env:CONTRACT_PLATFORM_DATA_DIR) {
    $env:CONTRACT_PLATFORM_DATA_DIR = Join-Path (Get-Location).Path '1.data'
}
```

No Linux, o interpretador fica em `.venv/bin/python`.

### Operar pelo menu ou pelo CLI

Abra o menu com `contract-platform menu` no ambiente ativado ou execute
`& $python -m contract_platform menu` com o interpretador do quickstart.
O menu seleciona os snapshots pelo catálogo e mostra data de referência,
seed, contagens RAW, estado do processamento e publicação aprovada. A tabela
mostra os subcomandos equivalentes.

| Ação | Subcomando de `contract-platform` | Resultado |
| --- | --- | --- |
| Criar cenário RAW | `data create --scenario-id compras` | Cria o snapshot inicial de um novo cenário. |
| Atualizar apenas RAW | `data update --scenario-id compras --snapshot-id ID --as-of 2026-09-30` | Cria um filho. O menu mostra o snapshot como sem processamento. |
| Executar etapas específicas | `pipeline stages --scenario-id compras --snapshot-id ID --stage stg_pagamentos` | Inclui as dependências da etapa, com reuso opcional por `--reuse-run-id`. |
| Processar e publicar | `pipeline run --scenario-id compras --snapshot-id ID` | Executa o ETL e publica o DuckDB a partir do snapshot escolhido. |
| Atualizar e publicar o filho | `data update --scenario-id compras --snapshot-id ID --as-of 2026-09-30 --process` | Cria o filho e publica o DuckDB após o ETL aprovado. |
| Criar cenário e preparar dashboard | `data create --scenario-id compras --prepare` | Gera o RAW inicial, processa o snapshot e promove a publicação aprovada. |
| Importar manifestos existentes | `import` | Registra os cenários e artefatos da raiz configurada. |
| Consultar histórico | `jobs list` ou `jobs status JOB_ID` | Mostra o estado, as etapas e os caminhos de evidências de uma execução. |
| Diagnosticar ambiente | `doctor` | Mostra versões, raiz de dados, catálogo e publicação ativa. |

Comece com um cenário independente e consulte os IDs pelo catálogo.

```powershell
& $python -m contract_platform data create --scenario-id compras --qtd-empresas 20 `
  --seed 42 --as-of 2026-07-30 --prepare
& $python -m contract_platform data list --scenario-id compras
```

Em `pipeline stages`, use `--plan` para consultar o plano e `--expect-plan`
para exigir a mesma impressão digital na execução. O CLI imprime o
progresso em stderr e o resultado em JSON em stdout. Nas operações de
escrita, `--idempotency-key` reaproveita uma submissão idêntica.
Os exemplos por manifesto a seguir continuam disponíveis.

### Usar a API local

Inicie o servidor no endereço de loopback. O contrato OpenAPI fica em
`/openapi.json` e a documentação interativa, em `/docs`.

```powershell
& $python -m contract_platform serve --port 8000
```

Consulte a publicação ativa uma vez e envie o ID em todas as consultas
da mesma tela. Assim os resultados continuam no mesmo DuckDB durante uma
promoção. O servidor abre as publicações em modo somente de leitura e
usa o ID e os filtros como chave de cache. O resumo da carteira usa a data
do snapshot e compara as duas janelas mais recentes de 12 meses.

```powershell
$base = 'http://127.0.0.1:8000'
$publicacao = Invoke-RestMethod "$base/api/publications/active"
$id = $publicacao.publication_id
Invoke-RestMethod "$base/api/overview?publication_id=$id"
Invoke-RestMethod "$base/api/contracts?publication_id=$id&limit=25&offset=0"
```

O catálogo oferece `GET /api/scenarios`, `/api/snapshots?scenario_id=...`
e `/api/publications`. Os domínios paginados incluem `contracts`, `spending`,
`suppliers`, `categories`, `renewals`, `financials`, `risks`, `quality` e
`quality/exceptions`. Use os filtros disponíveis no domínio com
`limit`, `offset`, `sort_by` e `direction`. Filtros de data usam limites
inclusivos. Os valores monetários são strings decimais com duas casas,
as datas usam ISO 8601 e valores ausentes são `null`. Erros usam o objeto
`error`, com código, mensagem e campos quando aplicável.

Para qualidade, use `GET /api/quality/summary` com o ID da publicação para
consultar o gate e as entidades disponíveis. `quality` e `quality/exceptions`
aceitam `layer=staging|curated` e `entity`. Um job reprovado no gate pode ser
consultado por `GET /api/jobs/{job_id}/quality`, com os mesmos sufixos
`/summary` e `/exceptions`. Os resultados desse job são lidos pelo catálogo
e mantêm o vínculo com a execução original. Veja [Qualidade do pipeline](docs/curated_quality.md).

`POST /api/jobs` recebe o cabeçalho `X-Operation-Token`. Configure
`CONTRACT_PLATFORM_API_TOKEN` antes de iniciar o servidor ou use o token
gerado no terminal. Requisições com `Origin` precisam usar a origem do
próprio servidor. A chave `Idempotency-Key` identifica uma submissão e
permite repeti-la com o mesmo conteúdo.

```powershell
$token = Read-Host 'Token local de operação'
$headers = @{
    'X-Operation-Token' = $token
    'Idempotency-Key' = [guid]::NewGuid().ToString()
}
$body = @{
    operation = 'create_dashboard'
    scenario_id = 'compras-api'
    as_of_date = '2026-07-30'
    company_count = 20
    seed = 42
} | ConvertTo-Json
$job = Invoke-RestMethod "$base/api/jobs" -Method Post -Headers $headers -ContentType 'application/json' -Body $body
Invoke-RestMethod "$base/api/jobs/$($job.job_id)"
```

A submissão retorna HTTP 202 e o endereço do job no cabeçalho `Location`.
O executor usa a mesma fila da CLI. O status do job mostra etapas, erros
e caminhos de evidências relativos à raiz de dados.

`GET /api/operations/stages` lista as etapas disponíveis.
`POST /api/operations/stage-plan` recebe `scenario_id`, `snapshot_id`,
`stages` e, opcionalmente, `reuse_run_id`. A prévia usa o mesmo token e
origem de uma submissão, retorna dependências, ações e `fingerprint`, e
pode ser vinculada ao job de etapas pelo campo `expected_plan`.
`GET /api/operations/diagnostics` resume o estado do catálogo, do executor
e das dependências do ambiente local.

### Abrir o portal de análise

Para operar o portal com Python e navegador, siga o [guia da distribuição local](docs/portal_local.md).
O pacote inclui o frontend compilado, SQL, launcher e dependências fixadas.
Os comandos a seguir são para desenvolvimento a partir do checkout.

Com Node.js 22.12 ou posterior, instale e compile o portal a partir da raiz
do checkout. Sirva o build na mesma origem da API em loopback.

```powershell
npm --prefix portal ci
npm --prefix portal run build
& $python -m contract_platform serve --port 8000 --portal-dir portal/dist
```

Abra a [Visão de Categoria local](http://127.0.0.1:8000/categorias).
O portal fixa a publicação na URL e preserva os filtros ao navegar.
A publicação selecionada, o cenário e a data do snapshot aparecem no
cabeçalho. A posição acumulada e o valor por escopo seguem a data de corte.
Os cards anuais, o spending mensal e o ranking de fornecedores seguem o ano
selecionado. A comparação móvel usa a data do snapshot como fim da janela.

Na página **Dados e execuções**, use o token exibido no terminal ou definido
em `CONTRACT_PLATFORM_API_TOKEN`. Para começar com o catálogo vazio, execute
**Criar cenário e preparar dashboard**. Para atualizar a publicação, escolha
um cenário e snapshot e use **Atualizar e publicar**. Para reexecutar o ETL
sobre o mesmo RAW, use **Processar e publicar snapshot**. As etapas reais
aparecem no detalhe da execução. Quando o job aprova uma publicação, use
**Abrir publicação** para carregar a versão resultante.

Se a resposta da submissão se perder, volte a **Dados e execuções** na mesma
aba e use **Retomar submissão**. O navegador reapresenta o mesmo pedido, com a
mesma chave. Recarregar a página exige informar novamente o token.

Os gráficos usam Chart.js com os controladores de linha e barra, tooltips
e botões de série. Cada gráfico oferece uma tabela de dados acessível por
teclado. O código dos gráficos é carregado com a rota de categoria.
No build verificado, o trecho da rota de categoria ocupou cerca de 67 kB
compactados com gzip, além dos cerca de 92 kB compartilhados pelo portal.

Em desenvolvimento, `npm --prefix portal run dev` roda o Vite em
`http://127.0.0.1:5173` e encaminha `/api` para a API local em
`http://127.0.0.1:8000`. Defina `PORTAL_API_URL` se usar outra porta na API.

Para os testes de navegador, compile o portal, instale o Chromium do
Playwright ou indique um Chrome local em `PORTAL_BROWSER`, e execute
`npm --prefix portal run test:e2e`. `PORTAL_PYTHON` permite apontar para o
interpretador do ambiente do projeto. Os testes criam publicações de
referência em um diretório temporário e iniciam a API local. A
[validação integrada](docs/portal_validation.md) registra a matriz de métricas,
as diferenças em relação ao PBIP, os testes de recuperação e os tempos medidos.

### Criar um cenário

O exemplo usa 20 matrizes e uma seed fixa. Cada execução desse bloco escolhe
um novo ID de cenário e preserva as simulações anteriores. O comando imprime
o caminho do manifesto do snapshot inicial, guardado em `$manifestoRaw`.

```powershell
$cenario = "quickstart-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
$manifestoRaw = & $python -m contract_platform.generate_raw `
  --scenario-id $cenario `
  --qtd-empresas 20 `
  --seed 42 `
  --data-referencia 2026-07-30 |
  ForEach-Object { if ($_ -match '^Manifesto RAW: (.+)$') { $Matches[1] } }
if ($LASTEXITCODE -ne 0 -or -not $manifestoRaw) { throw 'Falha ao gerar o snapshot RAW.' }
```

### Processar o snapshot e construir o DuckDB

O ETL usa o manifesto RAW selecionado. Após o quality gate, passe o manifesto
da execução ao build analítico. O comando final imprime o caminho do banco.

```powershell
$manifestoEtl = & $python -m contract_platform.run_etl --raw-manifest $manifestoRaw |
  ForEach-Object { if ($_ -match '^Manifesto ETL: (.+)$') { $Matches[1] } }
if ($LASTEXITCODE -ne 0 -or -not $manifestoEtl) { throw 'Falha ao processar o snapshot.' }

& $python -m contract_platform.analytics.build_analytics --etl-manifest $manifestoEtl
if ($LASTEXITCODE -ne 0) { throw 'Falha ao construir a publicação DuckDB.' }
```

Por padrão, cada DuckDB fica em `1.data/4.analytics/<publication_id>/`.
Para reprocessar a mesma entrada, execute esse bloco com o mesmo manifesto
RAW e um novo ID de execução. A CLI gera esse ID por padrão e aceita
`--pipeline-run-id` para especificá-lo. As views e consultas disponíveis
estão descritas nos [contratos analíticos](docs/analytics_contracts.md).

### Atualizar o cenário

A atualização grava um filho completo em data posterior. Guarde o caminho
do pai e atribua o manifesto do filho à variável usada no ETL.

```powershell
$manifestoPai = $manifestoRaw
$manifestoFilho = & $python -m contract_platform.update_raw `
  --from-manifest $manifestoPai `
  --data-referencia 2026-09-30 `
  --seed 99 `
  --probabilidade-novos-fornecedores 0.10 `
  --probabilidade-novos-contratos 1.0 `
  --probabilidade-novos-pagamentos 1.0 `
  --probabilidade-reavaliacao-risco 1.0 |
  ForEach-Object { if ($_ -match '^Manifesto RAW: (.+)$') { $Matches[1] } }
if ($LASTEXITCODE -ne 0 -or -not $manifestoFilho) { throw 'Falha ao atualizar o snapshot.' }
$manifestoRaw = $manifestoFilho
```

Para publicar o filho, repita o [bloco de ETL e DuckDB](#processar-o-snapshot-e-construir-o-duckdb).
O módulo `contract_platform.run_pipeline` é um atalho da geração inicial até curated. A publicação
DuckDB usa o manifesto ETL emitido. Consulte o
[contrato de atualização de cenários](docs/raw_snapshots.md) para conhecer as
transições e a unidade de cada parâmetro.

### Configurar o horizonte financeiro

O cenário padrão usa 2022–2026. Para preparar 2027 com liberação em
15/02/2027, gere um cenário com o horizonte ampliado.

```powershell
$cenario = "financeiro-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
& $python -m contract_platform.generate_raw --scenario-id $cenario --seed 42 `
  --data-referencia 2027-02-14 --ano-financeiro-inicial 2022 --ano-financeiro-final 2027 `
  --disponibilidade-financeira '2027=2027-02-15'
```

`run_pipeline` aceita as mesmas opções. No arquivo JSON de configuração, use
`horizonte_financeiro` com a estrutura de `financial_horizon` do manifesto.
Use o manifesto gerado para atualizar a referência até a data de liberação
e processar o filho. A atualização herda o horizonte do pai. O manifesto
ETL e `analytics_run_context` exibem a referência do cenário e o último
fechamento financeiro publicado.

### Consultar o catálogo e os jobs

Os comandos de escrita registram um job em `operations/catalog.sqlite3`, sob
`CONTRACT_PLATFORM_DATA_DIR`, e executam o processamento em outro processo.
Use a mesma raiz para compartilhar a fila entre terminais. O ID do job aparece
na saída de diagnóstico e os caminhos dos artefatos continuam na saída padrão.

```powershell
& $python -m contract_platform.job_cli import
& $python -m contract_platform.job_cli list
& $python -m contract_platform.job_cli status <job-id>
```

O comando `import` registra os manifestos RAW e ETL já existentes na estrutura
da raiz, além dos bancos DuckDB no caminho padrão cuja linhagem é confirmada.
O relatório inclui os artefatos rejeitados e o motivo. Depois de importar,
`update_raw` e `run_etl` aceitam `--scenario-id` com `--snapshot-id`, e o build
analítico aceita `--etl-run-id`. Os comandos também aceitam os manifestos
explícitos na raiz configurada.

Use `--idempotency-key` para repetir uma submissão com a mesma operação,
entradas e parâmetros. Para uma nova tentativa após falha ou interrupção,
use uma chave nova ou omita a opção. Se tiver informado `--pipeline-run-id`,
escolha um ID novo para a tentativa. O status mostra tanto as saídas
registradas quanto os caminhos previstos das etapas que ficaram incompletas.
Após uma parada abrupta, o próximo executor marca o job anterior como
`interrupted`. O comando `job_cli worker` também pode fazer essa recuperação
e processar o primeiro job pendente.

Cada build analítico grava um arquivo novo e promove a publicação depois de
validar qualidade, esquemas e consultas. O CLI imprime o caminho e o ID da
publicação. Com `--database`, escolha um arquivo novo dentro da raiz de dados.
O catálogo resolve a publicação ativa e as versões anteriores por ID. Use
`Catalog.conectar_publicacao(publication_id)` para abrir uma conexão somente
de leitura com uma versão específica.

### Planejar e reprocessar etapas do ETL

`run_etl` parte de um snapshot RAW existente. A execução completa percorre as
etapas de staging, curated e qualidade e preserva o snapshot de origem. Para
executar um recorte, indique uma ou mais opções `--stage`. O grafo inclui os
pré-requisitos da etapa solicitada.

```powershell
$origem = Split-Path -Leaf (Split-Path -Parent $manifestoEtl)
$plano = & $python -m contract_platform.run_etl --raw-manifest $manifestoRaw `
  --stage curated_contratos_gastos --reuse-run-id $origem --plan | ConvertFrom-Json
$plano.steps | Format-Table stage, action, reason

& $python -m contract_platform.run_etl --raw-manifest $manifestoRaw `
  --stage curated_contratos_gastos --reuse-run-id $origem --expect-plan $plano.fingerprint
```

`--plan` consulta as entradas e imprime o plano. Ao executar, `--expect-plan`
exige a mesma impressão digital. O reuso exige o mesmo cenário e snapshot e
valida a versão do código, a configuração e os hashes. A etapa solicitada
é executada novamente. Os pré-requisitos sem evidências compatíveis são
recalculados, inclusive em execuções legadas ainda sem manifestos de etapa.

Cada execução registra o plano em `3.curated/<pipeline_run_id>/pipeline_plan.json`
e os manifestos no subdiretório `steps/`. O histórico do job mostra as etapas
executadas e reutilizadas, com os caminhos das evidências. Falhas no quality
gate mantêm o relatório de reprovação e as exceções. O manifesto completo
aprovado só é emitido quando todas as etapas exigidas passam.

`analytics.build_analytics --etl-run-id $origem` reconstrói o DuckDB a partir
do manifesto aprovado e dos Parquets curated dessa execução. A reconstrução
valida os hashes declarados e registra as entradas e o hash do banco em um
manifesto ao lado do DuckDB.

### Exportar uma publicação portátil

O comando materializa as fontes internas no DuckDB exportado e preserva as
views públicas e as macros de métricas. Por padrão, exporta a publicação ativa.
Passe `--publication-id` para escolher uma versão anterior aprovada.

```powershell
& $python -m contract_platform.analytics.export_analytics --output .\exports\contratos.duckdb
```

Distribua o arquivo exportado. Ele inclui a linhagem da publicação e pode
ser consultado depois de movido para outro diretório. Para uma versão
histórica importada, faça um novo build do ETL aprovado para gerar o
manifesto de publicação exigido pela exportação.

No modo local, mantenha juntos o DuckDB, seu manifesto e o diretório curated
da execução no caminho original. Preserve esses arquivos enquanto a
publicação estiver ativa ou houver leitores usando seu ID. O catálogo
SQLite guarda a referência ativa e os IDs das versões anteriores.

### Usar o pacote instalado

Na raiz do checkout, execute `uv sync --locked --no-dev --no-editable`. Use o
caminho absoluto do interpretador do ambiente para executar os módulos de
qualquer diretório com os comandos do quickstart.

Use `CONTRACT_PLATFORM_DATA_DIR` com um caminho absoluto para escolher a
raiz de dados. O quickstart configura `1.data` na raiz do checkout. Se a
variável estiver ausente, os módulos usam `.contract-platform` no diretório do usuário.
O snapshot filho usa a raiz do manifesto RAW pai. O DuckDB usa a raiz do
lote curated ou o caminho informado em `--database`.

### Instalar com pip

Gere a lista de execução com versões e hashes do `uv.lock`. Com um ambiente
virtual ativo, instale as dependências exportadas e o pacote.

```powershell
uv export --locked --no-dev --no-emit-project --format requirements.txt -o requirements.txt
python -m pip install --require-hashes -r requirements.txt
python -m pip install --no-deps .
```

Para incluir as ferramentas de desenvolvimento, exporte e instale
`requirements-dev.txt` com os comandos abaixo e instale o pacote com
`python -m pip install --no-deps -e .`.

```powershell
uv export --locked --no-emit-project --format requirements.txt -o requirements-dev.txt
python -m pip install --require-hashes -r requirements-dev.txt
```

### Dashboard executivo

O dashboard local é criado no Power BI Desktop a partir das views analíticas do
DuckDB. A [especificação do dashboard](docs/dashboard_specification.md) define
o contrato de consumo, as páginas centradas em categoria, os filtros e os
critérios de validação. O [pacote Power BI](3.dashboard/README.md) versiona as
consultas, medidas, instruções de atualização e checklist de reconciliação para
o projeto PBIP.

## Qualidade e CI

Instale as dependências de desenvolvimento e execute as verificações.

```powershell
uv lock --check
uv sync --locked
uv run --locked ruff check .
uv run --locked pytest
```

As dependências diretas ficam no `pyproject.toml`. Ao alterá-las, execute
`uv lock` e versione o `uv.lock` junto com a mudança. O Dependabot acompanha o
manifesto e o lock. Os arquivos de requisitos para pip são exportações locais.

No Windows, o `pytest` cria um diretório temporário exclusivo para cada
execução em `.pytest_tmp` e o remove ao finalizar a sessão. Dessa forma, não
reutiliza nem tenta apagar uma pasta que possa estar bloqueada por outro
processo. O cache persistente do pytest fica desabilitado para evitar bloqueios
de `.pytest_cache`.

Em pushes e pull requests para `main`, o GitHub Actions roda essas verificações
no Windows e no Linux, com Python 3.12, 3.13, 3.14 e 3.15. Em cada combinação,
também instala a wheel em um ambiente limpo e executa o quickstart até consultar
o DuckDB fora do checkout.

## Regras relevantes

- Contratos só são gerados para fornecedores homologados com risco aprovado.
- Uma homologação de risco alto pode encerrar ciclos de renovação.
- Aditamentos registram renovações e aportes separadamente.
- Os contratos do snapshot filho conciliam valor original, aditamentos efetivos e pagamentos até a data de referência.
- A staging padroniza identificadores, tipos e metadados de carga, além de separar registros inválidos em uma saída de exceções. Consulte os [contratos técnicos de staging](docs/staging_contracts.md).
- A camada curated publica dimensões de fornecedores, grupos econômicos, calendário, categorias e contratos, além dos fatos de pagamentos, risco e renovação. Consulte os [contratos técnicos curated](docs/curated_contracts.md).
- O pipeline publica um relatório de reconciliação e um índice consolidado de exceções curated por lote. Consulte o [quality gate curated](docs/curated_quality.md).

## Próximos passos

1. Publicar o dashboard no Power BI Service e definir sua estratégia de acesso.
2. Configurar gateway e atualização agendada quando houver uma fonte de dados persistente.

Consulte o [Project Charter](docs/Contract_Management_Analytics_Project_Charter.docx) para o planejamento detalhado.
