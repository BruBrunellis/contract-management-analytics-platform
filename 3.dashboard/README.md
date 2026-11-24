# Dashboard Power BI

O [projeto PBIP](contract_management_analytics.pbip) contém o relatório e o
modelo semântico do dashboard de gestão de contratos. Use o Power BI Desktop
para abrir e editar o projeto versionado.

## Pré-requisitos

- Power BI Desktop e driver DuckDB ODBC de 64 bits.
- DSN de sistema `Contract_analytics`, configurado para o arquivo
  `contract_analytics.duckdb` produzido por `build_analytics.py`.
- parâmetro ODBC `access_mode` configurado como `READ_ONLY` no DSN. Isso permite
  que os processos paralelos de carregamento do Power BI leiam o mesmo banco.
- uma execução analítica construída a partir de um `etl_manifest.json` com
  quality gate aprovado.

Depois de criar o **DSN de Sistema**, configure o parâmetro de leitura no
PowerShell como administrador, se ele ainda precisar ser definido:

```powershell
reg add "HKLM\SOFTWARE\ODBC\ODBC.INI\Contract_analytics" `
  /v access_mode /t REG_SZ /d READ_ONLY /f
```

## Atualizar a fonte

1. Siga o [quickstart](../README.md#execução-local) a partir da raiz do
   repositório. Ele cria o cenário com `generate_raw.py --scenario-id`,
   passa o manifesto RAW emitido para `run_etl.py --raw-manifest` e usa o
   manifesto ETL aprovado em `build_analytics.py --etl-manifest`. Para um
   cenário existente, selecione o manifesto RAW do snapshot desejado.
2. Feche o Power BI Desktop antes de regravar um banco aberto. Aponte o DSN
   `Contract_analytics` para o arquivo informado pelo build do DuckDB.
3. Abra o [projeto PBIP](contract_management_analytics.pbip) no Power BI
   Desktop e selecione **Atualizar**. Confirme o cenário, o snapshot e a
   data de referência e siga o [checklist de validação](validation/dashboard_validation.md).

O fluxo até o DuckDB usa Python e os manifestos. Power BI e ODBC entram na
etapa de consumo do banco. O diretório `.pbi` e os caches do Desktop são
locais e ignorados pelo Git.

## Contrato de consumo

O relatório só pode importar:

- `analytics_run_context`
- `vw_suppliers`, `vw_contracts`, `vw_spending`, `vw_renewals`, `vw_rfi`
- `vw_supplier_financials`, `vw_quality_reconciliation` e
  `vw_quality_exceptions`.

As partições M do PBIP importam as tabelas e views acima. Consulte o
[inventário SQL/DAX](../docs/metric_baseline.md) para a semântica das medidas
e os [contratos analíticos](../docs/analytics_contracts.md) para as consultas
DuckDB disponíveis.
