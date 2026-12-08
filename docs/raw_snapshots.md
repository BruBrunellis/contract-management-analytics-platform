# Contrato de atualização de cenários

## Conceitos

| Conceito | Identidade e significado |
|---|---|
| Cenário | `scenario_id` identifica uma linha evolutiva de dados fictícios. Use um novo ID para uma simulação independente. |
| Snapshot RAW | `snapshot_id`, dentro do cenário, identifica o estado completo das fontes na `as_of_date`. O campo `parent_snapshot_id` liga uma atualização ao manifesto escolhido como pai. |
| Execução ETL | `pipeline_run_id` identifica uma execução de staging e curated a partir de um manifesto RAW explícito. O `source_snapshot_id` identifica o snapshot processado. Cada reprocessamento tem sua própria execução. |
| Publicação analítica | O banco DuckDB construído de um `etl_manifest.json` aprovado. A tabela `analytics_run_context` registra cenário, snapshot, execução e data de referência. |

Cada snapshot fica em `1.data/1.raw/<scenario_id>/<snapshot_id>/` e possui um
`raw_manifest.json`. O manifesto declara os arquivos, contagens, hashes SHA-256,
parâmetros, data de referência e, quando aplicável, o snapshot-pai.

O diretório do snapshot é exclusivo. A atualização grava os cinco CSVs
completos e o manifesto do filho em outro diretório, preservando o manifesto e
os hashes do pai. Aditamentos e pagamentos carregam o histórico de eventos.
Empresas, contratos e homologações incluem o estado do filho. IDs existentes
continuam identificando os mesmos registros.

## Operações disponíveis

| Operação | Entrada | Resultado |
|---|---|---|
| Criar cenário | ID novo e parâmetros de geração em `generate_raw.py`. | Primeiro snapshot com `parent_snapshot_id` vazio. Os cenários anteriores seguem disponíveis em seus próprios diretórios. |
| Atualizar RAW | `update_raw.py --from-manifest` e `--data-referencia` estritamente posterior à data do pai. | Snapshot filho completo, no mesmo cenário, com linhagem e hashes próprios. |
| Reprocessar | O mesmo `raw_manifest.json` em `run_etl.py --raw-manifest`, com um novo `pipeline_run_id`. | Materialização integral de staging e curated em diretórios da nova execução. O RAW pode ser reutilizado em outras execuções. |
| Atualizar até analytics | Atualização RAW, ETL do manifesto filho e `build_analytics.py --etl-manifest` do ETL aprovado, em sequência. | Novo DuckDB em `1.data/4.analytics/<pipeline_run_id>/`. A geração inicial chega ao mesmo destino seguindo o fluxo a partir de `generate_raw.py`. |

O ETL grava em `1.data/2.staging/<pipeline_run_id>/` e
`1.data/3.curated/<pipeline_run_id>/`. Os Parquets preservam o `batch_id` como
identificador do snapshot de origem. O manifesto ETL e os relatórios de
qualidade registram também o `pipeline_run_id`. O build DuckDB lê os Parquets
da execução aprovada. Para manter duas publicações lado a lado, use execuções
distintas ou indique outro arquivo com `--database`.

Consulte o [quickstart](../README.md#execução-local) e os
[contratos da camada analítica](analytics_contracts.md).

## Regras de atualização temporal

Use a janela `(D0, D1]`, com `D0` como a data do pai e `D1` como a data
solicitada. Datas iguais ou anteriores a `D0` são inválidas para atualização.
Processe eventos por data e, dentro da data, na ordem da tabela. A vigência
contratual e a aprovação da homologação incluem o último dia. Use CNPJ,
contrato e ID de evento como chaves estáveis quando for necessário ordenar
candidatos do mesmo tipo. Preserve os eventos já materializados e seus
identificadores. Aplique cada evento uma vez na reconciliação. Se um evento
já materializado entrar em conflito com uma nova transição, reporte a
inconsistência antes de publicar o filho.

| Ordem na data | Evento | Regra de transição |
|---:|---|---|
| 1 | Entrada de fornecedores | Novas matrizes e filiais entram em `D1`. A elegibilidade é avaliada por CNPJ, inclusive para filiais. Registre uma avaliação inicial de risco quando houver informação suficiente na data da entrada. |
| 2 | Homologação e reavaliação | A aprovação vence no dia seguinte à expiração. Para cada CNPJ cuja avaliação mais recente era aprovada e esteja expirada, faça no máximo um sorteio na atualização. Use a data mais tardia entre o primeiro dia da janela e o primeiro dia após expirar. Uma nova avaliação usa novo ID e os dados disponíveis nessa data. Sem dados suficientes, mantenha a aprovação expirada e registre o motivo. |
| 3 | Encerramento por risco | Uma avaliação reprovada com risco final alto encerra os contratos do CNPJ que estariam em vigência naquela data, inclusive os que teriam ciclo renovado no dia. Registre data, avaliação e motivo. O dia anterior passa a ser o último dia elegível para novos pagamentos desses contratos. Contratos já vencidos ou encerrados conservam seu estado. |
| 4 | Contratação e aditamentos | Um contrato novo, uma renovação ou um aporte requer a última avaliação do CNPJ, disponível até a data do evento, aprovada e válida nessa data. Resolva empates pela data da avaliação e pelo ID, ambos decrescentes. O sorteio inclui fornecedores novos e existentes elegíveis em `D1`. Para cada CNPJ selecionado, a política de quantidade do gerador se aplica a contratos com início em `D1`. Avalie renovações no início do novo ciclo e registre aportes dentro da vigência da renovação correspondente. |
| 5 | Vencimento natural | Quando termina a vigência efetiva, o contrato permanece ativo até o fim desse dia. No dia seguinte, passa a vencido se nenhuma renovação elegível sustentar o novo ciclo. |
| 6 | Pagamento | Aceite eventos datados dentro da janela e da vigência aplicável, com contrato elegível naquele dia. Cada novo evento tem valor positivo em centavos até o saldo disponível após eventos anteriores, e reduz o saldo uma única vez. O sorteio de pagamentos sem data programada ocorre em `D1`, uma vez por contrato ativo na data. |

O saldo do filho deve conciliar valor original, aditamentos efetivos e
pagamentos pela data. O histórico do pai fornece o ponto de partida.
Preserve o saldo restante ao encerrar ou vencer e inclua eventual quitação
somente quando houver um pagamento efetivo elegível. As contagens de
registros novos e alterados, a configuração e a seed efetiva fazem parte da
evidência da atualização.

A atualização registra a data de entrada de fornecedores novos em
`Data_Entrada`. Nos contratos, `Vigência Fim` é o último dia da vigência
efetiva. `Vigência Fim Prevista` conserva o limite previsto para os ciclos
renováveis. Encerramentos por risco incluem `Data_Encerramento`,
`Id_Avaliacao_Risco` e o motivo. Os snapshots legados podem omitir essas colunas.

A vigência inicial de um contrato renovável pode durar até doze meses. A
atualização tenta renovar no início de cada ciclo previsto e pode gerar
aportes dentro da vigência e da janela. Eventos futuros já presentes nos
CSVs do pai conservam seus identificadores e só afetam o saldo quando entram
na janela. Pagamentos sorteados em `D1` reservam saldo para os pagamentos
programados que o pai já registrou para depois de `D1`. O manifesto do filho
registra as contagens por fonte em `update_summary.sources`, os motivos em
`update_summary.skipped_risk_assessments` e a seed efetiva em `parameters.seed`.

### Granularidade dos parâmetros

| Parâmetro | Unidade no contrato de evolução |
|---|---|
| `probabilidade_novos_fornecedores` | Fração de volume em `[0, 1]`. Número de matrizes novas = `round(matrizes_distintas_no_pai × fração)`, com empates de arredondamento para o par. Filiais ficam fora da base. |
| `percentual_matrizes_grandes_com_filiais` | Fração em `[0, 1]` das novas matrizes de porte grande. Selecione sem reposição o número arredondado pela mesma regra. O gerador cria de uma a três filiais por matriz selecionada. |
| `probabilidade_novos_contratos` | Um sorteio por CNPJ elegível em `D1`. |
| `probabilidade_novos_pagamentos` | Um sorteio por contrato elegível em `D1` para geração de pagamento sem data programada. |
| `probabilidade_reavaliacao_risco` | Um sorteio por CNPJ elegível à reavaliação durante a janela. |

Nos sorteios, `0` desabilita e `1` seleciona todos os candidatos
elegíveis. A mesma seed, versão de código, configuração e snapshot pai
devem reproduzir os dados de negócio. IDs de novos snapshots e horários de
criação registram a execução individual.

### Horizonte financeiro

`as_of_date` é a data do estado do cenário. A disponibilidade de indicadores
financeiros é registrada por fornecedor e exercício. Ao simular um evento,
use o exercício aplicável somente se os dados desse exercício estiverem
disponíveis até a data do evento. Receita ausente fica indisponível. Receita
zero é um dado registrado, com razão de dependência indefinida. O avanço da
referência preserva o último período financeiro publicado e a sua data.
Nos arquivos legados, os indicadores existentes seguem a disponibilidade de
1º de janeiro usada pelas avaliações anuais do gerador. A coluna opcional
`Data_Disponibilidade_Financeira_<ano>` informa uma data específica do fornecedor.
O ETL lê manifestos sem metadados financeiros como contrato financeiro 1.0,
com exercícios de 2022 a 2026. No contrato 2.0, `financial_horizon.periods`
declara cada exercício e sua data padrão de liberação. Os manifestos RAW e
ETL registram a versão em `financial_contract_version`. O manifesto ETL
também registra o último fechamento publicado em
`latest_financial_period_end_date`.

O calendário cobre o horizonte declarado. A fato financeira inclui
observações do exercício disponíveis até a `as_of_date`. Exercícios
futuros e sem observação são contabilizados na cobertura e ficam fora da
fato. Um período com outros indicadores válidos pode ser publicado com
receita nula, assim como um período com receita zero. As razões que
precisam dessa receita ficam nulas. A data de fechamento fiscal continua
sendo 31 de dezembro de cada exercício.

O horizonte padrão do gerador é 2022–2026. A criação de cenários aceita um
intervalo diferente e datas de liberação por exercício. O filho herda o
horizonte, inclusive quando o pai usa o contrato legado. Avançar a referência
libera valores já preparados para o exercício, quando chega a data
configurada. Os anos fora do horizonte permanecem sem indicadores.
Se o fornecedor ainda não tiver avaliação, a primeira liberação de dados
suficientes permite registrar sua avaliação no dia da liberação.
Consulte o [exemplo de configuração](../README.md#configurar-o-horizonte-financeiro).

O contrato analítico da carteira ativa usa a última receita publicada no
snapshot e identifica sua data, conforme a
[baseline de métricas](metric_baseline.md#financeiro-por-cnpj-e-por-categoria).

### Exemplos de transição

| Entrada | Resultado esperado |
|---|---|
| Pai em 2026-07-30 e atualização pedida para 2026-07-30. | A atualização é rejeitada. As fontes do pai continuam disponíveis. |
| Pai em 2026-07-30, filho em 2026-08-02 e contrato ativo até 2026-07-31 com saldo de R$ 100. Há pagamento datado de R$ 30 no dia 31 e nenhuma renovação elegível. | Em 31/07, o pagamento é elegível e o saldo passa a R$ 70. Em 01/08, o contrato passa a vencido. Em 02/08, o sorteio de pagamentos exclui o contrato. |
| Contrato que estaria ativo em 2026-08-01 e avaliação do mesmo CNPJ reprovada por risco alto nessa data. Há uma renovação candidata nessa data. | O contrato é encerrado com o ID da avaliação. A renovação candidata e novos pagamentos no mesmo dia ficam inelegíveis. Eventos efetivos até 31/07 integram o histórico. |
| O pai tem 100 matrizes e 60 filiais. A fração de novas matrizes é 10%. Dessas novas matrizes, quatro são grandes e a fração com filiais é 50%. | São geradas 10 matrizes. Duas das quatro grandes recebem de uma a três filiais cada. |
| O filho tem data 2027-01-02, com indicadores para o CNPJ somente até 2026. | A referência avança para 2027. O período mais recente publicado continua 2026. A reavaliação que exija receita de 2027 fica sem esse insumo até a publicação de dados do exercício. |

## Validação do quickstart

No Windows, com Python 3.14.6 e DuckDB 2.0.1, o quickstart executado em um
diretório de dados temporário gerou um pai com 88 contratos e um filho com 202.
As duas execuções de ETL passaram no quality gate e cada banco registrou o
snapshot correspondente em `analytics_run_context`. O total contratado, o
saldo e o consumo do filho em `metric_contract_snapshot()` conciliaram com
`metric_contract_position(DATE '2026-09-30')` até o centavo.

Duas atualizações com a mesma seed produziram os mesmos hashes dos cinco
CSVs e o mesmo resumo de alterações. O manifesto e os cinco CSVs do pai
mantiveram os hashes SHA-256.

Com o horizonte estendido e a liberação de 2027 configurada para 15/02,
um snapshot de 14/02/2027 publicou dados até o fechamento de 2026. A
atualização para 15/02 publicou o exercício de 2027 no DuckDB. Um
snapshot legado avançado para 2027 continuou com o fechamento de 2026.
