# Qualidade do pipeline RAW → STAGING → CURATED

O quality gate concilia as cinco fontes RAW com suas saídas staging e valida as dimensões e fatos curated. Ele é executado após as transformações e antes de permitir a publicação.

## Artefatos

| Arquivo | Conteúdo |
|---|---|
| `curated_reconciliation_report_<lote>.parquet` | Controles de contagem, match rate, totais financeiros e status por entidade. |
| `curated_exception_index_<lote>.parquet` | Uma linha por registro rejeitado em cada camada e entidade, com causa, chave de negócio, arquivo de exceções e linhagem RAW. |

Em staging, o controle compara a contagem declarada no manifesto RAW com as linhas aceitas e rejeitadas nos Parquets. Em curated, o controle direto compara as linhas elegíveis de staging com as linhas publicadas e rejeitadas. O gate também valida as chaves esperadas de `dim_economic_group`, `dim_calendar` e `dim_category`.

| Controle | Numerador do match rate | Denominador do match rate |
|---|---|---|
| RAW → STAGING | Linhas aceitas em staging | Linhas da fonte RAW |
| STAGING → CURATED direto | Linhas publicadas na dimensão ou fato | Linhas staging elegíveis. Para `fact_supplier_financial`, são os registros fornecedor–ano fiscal disponíveis na data do snapshot. |
| Invariante CURATED | Chaves esperadas presentes no destino | Chaves distintas esperadas para a dimensão |

Uma origem vazia tem match rate de 100%. O delta de contagem direto é a contagem da origem menos as linhas aceitas e as rejeitadas. Várias regras podem aparecer na causa de uma única exceção. Chaves de negócio repetidas continuam identificáveis por arquivo e linha de origem.

Pagamentos e aditamentos conciliam os valores finitos no controle RAW → STAGING, usando a mesma normalização monetária da transformação. A linha rejeitada por valor inválido continua na contagem de exceções, e a soma monetária usa apenas os valores interpretáveis e finitos. O controle direto STAGING → CURATED também concilia a receita bruta dos registros financeiros elegíveis. O delta monetário é o total da origem menos o total do destino e o total das exceções.

## Limiares

Os parâmetros pertencem ao `PipelineConfig` e podem ser definidos em arquivo JSON:

| Parâmetro | Padrão | Regra |
|---|---:|---|
| `min_curated_match_rate` | `0.95` | Match rate mínimo dos controles curated. O match rate de staging é informativo. |
| `financial_reconciliation_tolerance` | `0.0` | Diferença monetária absoluta máxima nos controles com valores. |

Cada controle direto exige que o destino e as exceções cubram todas as linhas da origem. O relatório e o manifesto são gravados antes de o pipeline lançar `CuratedQualityError`. O catálogo registra o ETL reprovado e mantém a publicação ativa. Os relatórios identificam `source_snapshot_id` e `pipeline_run_id`.

## Investigação no portal

**Qualidade** consulta a publicação selecionada. Em **Dados e execuções**, abra o detalhe de um job reprovado no gate e selecione **Investigar qualidade da execução** para consultar seus Parquets de evidências. Os filtros de camada e entidade valem para as duas tabelas. O card de exceções reflete o total paginado do mesmo recorte, incluindo a busca por chave, causa ou arquivo. Execuções antigas com evidência apenas CURATED exibem a cobertura disponível.
