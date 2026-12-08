"""Versões e nomes dos artefatos trocados entre as camadas."""

RAW_MANIFEST_FILENAME = "raw_manifest.json"
ETL_MANIFEST_FILENAME = "etl_manifest.json"
ETL_MANIFEST_VERSION = 2

MANIFEST_VERSION = "1.0"
SNAPSHOT_ID_PATTERN = r"\d{8}_\d{6}(?:_[0-9a-f]{16})?"
SOURCE_FILENAMES = {
    "empresas": "empresas_{snapshot_id}.csv",
    "homologacoes_risco": "homologacoes_risco_{snapshot_id}.csv",
    "contratos": "contratos_ficticios_{snapshot_id}.csv",
    "aditamentos": "aditamentos_{snapshot_id}.csv",
    "pagamentos": "spending_ficticio_{snapshot_id}.csv",
}

ARTEFATOS_CURATED = {
    "dim_supplier": "dim_supplier_{snapshot_id}.parquet",
    "dim_economic_group": "dim_economic_group_{snapshot_id}.parquet",
    "dim_calendar": "dim_calendar_{snapshot_id}.parquet",
    "dim_category": "dim_category_{snapshot_id}.parquet",
    "dim_contract": "dim_contract_{snapshot_id}.parquet",
    "fact_spending": "fact_spending_{snapshot_id}.parquet",
    "fact_rfi": "fact_rfi_{snapshot_id}.parquet",
    "fact_renewal": "fact_renewal_{snapshot_id}.parquet",
    "fact_supplier_financial": "fact_supplier_financial_{snapshot_id}.parquet",
    "quality_reconciliation": "curated_reconciliation_report_{snapshot_id}.parquet",
    "quality_exceptions": "curated_exception_index_{snapshot_id}.parquet",
}


def nome_artefato_curated(nome, snapshot_id):
    return ARTEFATOS_CURATED[nome].format(snapshot_id=snapshot_id)
