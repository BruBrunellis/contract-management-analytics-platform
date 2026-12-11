"""Consolida reconciliações e quality gate da camada curated por lote."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from ..config import data_paths
from ..contracts import nome_artefato_curated
from ..financial_horizon import HORIZONTE_LEGADO
from .dim_calendario_categoria import COLUNAS_DE_DATA, intervalo_calendario
from .fact_fornecedor_financeiro import selecionar_indicadores_financeiros

COLUNAS_LINHAGEM = ["source_file", "source_row_number", "load_date"]
COLUNAS_INDICE = [
    "batch_id", "layer", "entity", "exception_file", "business_key_type", "business_key",
    "exception_cause", *COLUNAS_LINHAGEM, "source_batch_id",
]

MAPEAMENTOS_DIRETOS = [
    {
        "entity": "dim_supplier",
        "source": "stg_empresas",
        "target": "dim_supplier",
        "exceptions": "dim_supplier_resolution_exceptions",
        "business_key": "cnpj",
    },
    {
        "entity": "dim_contract",
        "source": "stg_contratos",
        "target": "dim_contract",
        "exceptions": "dim_contract_resolution_exceptions",
        "business_key": "contract_id",
    },
    {
        "entity": "fact_spending",
        "source": "stg_pagamentos",
        "target": "fact_spending",
        "exceptions": "fact_spending_exceptions",
        "business_key": "payment_id",
        "monetary_column": "payment_value",
    },
    {
        "entity": "fact_rfi",
        "source": "stg_homologacoes_risco",
        "target": "fact_rfi",
        "exceptions": "fact_rfi_exceptions",
        "business_key": "risk_assessment_id",
    },
    {
        "entity": "fact_renewal",
        "source": "stg_aditamentos",
        "target": "fact_renewal",
        "exceptions": "fact_renewal_exceptions",
        "business_key": "amendment_id",
        "monetary_column": "amendment_value",
    },
    {
        "entity": "fact_supplier_financial",
        "source": "stg_empresas_financial",
        "target": "fact_supplier_financial",
        "exceptions": "fact_supplier_financial_exceptions",
        "business_key": "financial_snapshot_key",
        "monetary_column": "gross_revenue",
    },
]
COLUNAS_STAGING = {
    "stg_empresas": ["cnpj"],
    "stg_contratos": [
        "contract_id",
        "contract_category",
        "validity_start_date",
        "validity_end_date",
        "risk_evaluation_date",
    ],
    "stg_pagamentos": ["payment_id", "payment_date", "payment_category", "payment_value"],
    "stg_homologacoes_risco": [
        "risk_assessment_id",
        "assessment_date",
        "last_approval_date",
        "expiration_date",
    ],
    "stg_aditamentos": ["amendment_id", "validity_start_date", "validity_end_date", "amendment_value"],
}
COLUNAS_CURATED = {
    "dim_supplier": ["supplier_cnpj", "economic_group_key"],
    "dim_economic_group": ["economic_group_key"],
    "dim_calendar": ["calendar_date", "calendar_key"],
    "dim_category": ["category_code", "category_key"],
    "dim_contract": ["contract_id"],
    "fact_spending": ["payment_id", "payment_value"],
    "fact_rfi": ["risk_assessment_id"],
    "fact_renewal": ["amendment_id", "amendment_value"],
    "fact_supplier_financial": ["financial_snapshot_key", "gross_revenue"],
}


@dataclass(frozen=True)
class QualityThresholds:
    """Limiares que determinam se uma execução curated é aprovada."""

    min_match_rate: float = 0.95
    financial_tolerance: Decimal = Decimal("0.00")


class CuratedQualityError(ValueError):
    """Indica que o lote foi materializado, mas reprovado no quality gate."""


def localizar_arquivo(tabela, identificador_lote, diretorio):
    arquivo = Path(diretorio) / f"{tabela}_{identificador_lote}.parquet"
    if not arquivo.exists():
        raise FileNotFoundError(f"Não foi encontrado {tabela} para o lote {identificador_lote}: {arquivo}.")
    return arquivo


def carregar_fontes(identificador_lote, staging_dir=None, curated_dir=None, exceptions_dir=None, *, horizonte=HORIZONTE_LEGADO, as_of_date=None):
    """Carrega as fontes necessárias para conciliar o lote completo."""
    if staging_dir is None:
        staging_dir = data_paths().staging
    if curated_dir is None:
        curated_dir = data_paths().curated
    if exceptions_dir is None:
        exceptions_dir = data_paths().curated_exceptions
    fontes = {}
    for tabela, colunas in COLUNAS_STAGING.items():
        arquivo = localizar_arquivo(tabela, identificador_lote, staging_dir)
        if tabela in COLUNAS_DE_DATA and "load_date" in pq.read_schema(arquivo).names:
            colunas = [*colunas, "load_date"]
        fontes[tabela] = pd.read_parquet(arquivo, columns=colunas)
    for tabela, colunas in COLUNAS_CURATED.items():
        fontes[tabela] = pd.read_parquet(localizar_arquivo(tabela, identificador_lote, curated_dir), columns=colunas)
    empresas = pd.read_parquet(localizar_arquivo("stg_empresas", identificador_lote, staging_dir))
    fontes["stg_empresas_financial"] = explodir_empresas_financeiro(empresas, horizonte=horizonte, as_of_date=as_of_date)
    for mapeamento in MAPEAMENTOS_DIRETOS:
        tabela = mapeamento["exceptions"]
        fontes[tabela] = pd.read_parquet(localizar_arquivo(tabela, identificador_lote, exceptions_dir))
    return fontes


def explodir_empresas_financeiro(empresas, *, horizonte=HORIZONTE_LEGADO, as_of_date=None):
    """Lê do staging as chaves e receitas esperadas na publicação."""
    candidatos, _ = selecionar_indicadores_financeiros(empresas, horizonte, as_of_date)
    return candidatos[["financial_snapshot_key", "gross_revenue"]]


def total_monetario(valores):
    decimais = (Decimal(str(valor)) for valor in valores if pd.notna(valor))
    total = sum((valor for valor in decimais if valor.is_finite()), Decimal(0))
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _taxa_match(publicados, origem):
    return 1.0 if origem == 0 else publicados / origem


def _registro_direto(mapeamento, fontes):
    origem = fontes[mapeamento["source"]]
    destino = fontes[mapeamento["target"]]
    excecoes = fontes[mapeamento["exceptions"]]
    coluna_monetaria = mapeamento.get("monetary_column")
    totais = (
        tuple(total_monetario(tabela[coluna_monetaria]) for tabela in (origem, destino, excecoes))
        if coluna_monetaria else (None, None, None)
    )
    return reconciliar_contagens(mapeamento, len(origem), len(destino), len(excecoes), totais, layer="curated")


def reconciliar_contagens(mapeamento, origem, publicado, invalido, totais, *, layer):
    total_origem, total_destino, total_excecoes = totais
    diferenca_monetaria = total_origem - total_destino - total_excecoes if total_origem is not None else None
    return {
        "layer": layer,
        "entity": mapeamento["entity"],
        "reconciliation_type": "direct",
        "source_table": mapeamento["source"],
        "target_table": mapeamento["target"],
        "curated_table": mapeamento["target"] if layer == "curated" else pd.NA,
        "exception_table": mapeamento["exceptions"],
        "source_row_count": origem,
        "published_row_count": publicado,
        "exception_row_count": invalido,
        "match_rate": _taxa_match(publicado, origem),
        "row_count_delta": origem - publicado - invalido,
        "source_monetary_total": str(total_origem) if total_origem is not None else pd.NA,
        "target_monetary_total": str(total_destino) if total_destino is not None else pd.NA,
        "curated_monetary_total": str(total_destino) if total_destino is not None and layer == "curated" else pd.NA,
        "exception_monetary_total": str(total_excecoes) if total_excecoes is not None else pd.NA,
        "monetary_delta": str(diferenca_monetaria) if diferenca_monetaria is not None else pd.NA,
        "is_row_count_reconciled": origem == publicado + invalido,
        "is_monetary_reconciled": diferenca_monetaria == Decimal(0) if diferenca_monetaria is not None else True,
    }


def _registro_derivado(entity, source_table, curated_table, expected_keys, actual_keys):
    expected = set(expected_keys.dropna())
    actual = set(actual_keys.dropna())
    correspondentes = len(expected.intersection(actual))
    return {
        "layer": "curated",
        "entity": entity,
        "reconciliation_type": "derived",
        "source_table": source_table,
        "target_table": curated_table,
        "curated_table": curated_table,
        "exception_table": pd.NA,
        "source_row_count": len(expected),
        "published_row_count": len(actual),
        "exception_row_count": 0,
        "match_rate": _taxa_match(correspondentes, len(expected)),
        "row_count_delta": len(expected) - len(actual),
        "source_monetary_total": pd.NA,
        "target_monetary_total": pd.NA,
        "curated_monetary_total": pd.NA,
        "exception_monetary_total": pd.NA,
        "monetary_delta": pd.NA,
        "is_row_count_reconciled": expected == actual,
        "is_monetary_reconciled": True,
    }


def construir_reconciliacoes(fontes, *, horizonte=None):
    """Calcula controles diretos e invariantes das dimensões derivadas."""
    registros = [_registro_direto(mapeamento, fontes) for mapeamento in MAPEAMENTOS_DIRETOS]
    registros.append(
        _registro_derivado(
            "dim_economic_group",
            "dim_supplier",
            "dim_economic_group",
            fontes["dim_supplier"]["economic_group_key"],
            fontes["dim_economic_group"]["economic_group_key"],
        )
    )
    categorias_esperadas = pd.concat(
        [fontes["stg_contratos"]["contract_category"], fontes["stg_pagamentos"]["payment_category"]],
        ignore_index=True,
    )
    registros.append(
        _registro_derivado(
            "dim_category",
            "stg_contratos + stg_pagamentos",
            "dim_category",
            categorias_esperadas,
            fontes["dim_category"]["category_code"],
        )
    )
    intervalo = intervalo_calendario(fontes, horizonte=horizonte)
    registros.append(
        _registro_derivado(
            "dim_calendar",
            "stagings do lote",
            "dim_calendar",
            pd.Series(intervalo.date),
            fontes["dim_calendar"]["calendar_date"],
        )
    )
    return pd.DataFrame(registros)


def aplicar_limiares(relatorio, limiares):
    """Marca cada entidade como aprovada ou reprovada sem perder suas evidências."""
    resultado = relatorio.copy()
    resultado["min_match_rate"] = limiares.min_match_rate
    resultado.loc[resultado["layer"].eq("staging"), "min_match_rate"] = None
    resultado["financial_tolerance"] = str(limiares.financial_tolerance)
    resultado.loc[resultado["monetary_delta"].isna(), "financial_tolerance"] = None
    status = []
    motivos = []
    for _, linha in resultado.iterrows():
        falhas = []
        if not linha["is_row_count_reconciled"]:
            falhas.append("contagem não reconciliada")
        if pd.notna(linha["min_match_rate"]) and linha["match_rate"] < linha["min_match_rate"]:
            falhas.append("match rate abaixo do limiar")
        if not linha["is_monetary_reconciled"]:
            diferenca = abs(Decimal(str(linha["monetary_delta"])))
            if diferenca > limiares.financial_tolerance:
                falhas.append("diferença financeira acima da tolerância")
        status.append("failed" if falhas else "approved")
        motivos.append("; ".join(falhas))
    resultado["status"] = pd.Series(status, dtype="string")
    resultado["failure_reasons"] = pd.Series(motivos, dtype="string")
    return resultado


def construir_indice_excecoes(fontes, identificador_lote):
    """Padroniza as exceções curated mantendo chave, causa e linhagem auditáveis."""
    registros = []
    for mapeamento in MAPEAMENTOS_DIRETOS:
        excecoes = fontes[mapeamento["exceptions"]]
        if excecoes.empty:
            continue
        registros.append(indexar_excecoes(mapeamento, excecoes, identificador_lote, layer="curated"))
    return pd.concat(registros, ignore_index=True) if registros else pd.DataFrame(columns=COLUNAS_INDICE)


def indexar_excecoes(mapeamento, excecoes, lote, *, layer):
    chave = mapeamento["business_key"]
    causa = "validation_errors" if layer == "staging" else "curated_validation_errors"
    return pd.DataFrame({
        "batch_id": lote,
        "layer": layer,
        "entity": mapeamento["entity"],
        "exception_file": f"{mapeamento['exceptions']}_{lote}.parquet",
        "business_key_type": chave,
        "business_key": excecoes[chave].astype("string"),
        "exception_cause": excecoes[causa].astype("string"),
        **{coluna: excecoes.get(coluna, pd.NA) for coluna in COLUNAS_LINHAGEM},
        "source_batch_id": excecoes.get("batch_id", pd.NA),
    }, columns=COLUNAS_INDICE)


def executar_reconciliacoes(
    identificador_lote,
    staging_dir=None,
    curated_dir=None,
    exceptions_dir=None,
    min_match_rate=0.95,
    financial_tolerance=Decimal("0.00"),
    pipeline_run_id=None,
    horizonte=None,
    as_of_date=None,
    evidencias_staging=(),
):
    """Publica relatório e índice de exceções e devolve o resultado do quality gate."""
    if staging_dir is None:
        staging_dir = data_paths().staging
    if curated_dir is None:
        curated_dir = data_paths().curated
    if exceptions_dir is None:
        exceptions_dir = data_paths().curated_exceptions
    limiares = QualityThresholds(float(min_match_rate), Decimal(str(financial_tolerance)))
    fontes = carregar_fontes(
        identificador_lote, staging_dir, curated_dir, exceptions_dir,
        horizonte=horizonte or HORIZONTE_LEGADO, as_of_date=as_of_date,
    )
    relatorio = construir_reconciliacoes(fontes, horizonte=horizonte)
    indice_curated = construir_indice_excecoes(fontes, identificador_lote)
    indices = [indice_curated] if not indice_curated.empty else []
    if evidencias_staging:
        controles, excecoes = zip(*evidencias_staging, strict=True)
        relatorio = pd.concat([pd.DataFrame(controles), relatorio], ignore_index=True)
        indices.extend(indice for indice in excecoes if not indice.empty)
    relatorio = aplicar_limiares(relatorio, limiares)
    indice_excecoes = pd.concat(indices, ignore_index=True) if indices else indice_curated
    relatorio.insert(0, "pipeline_run_id", pipeline_run_id or identificador_lote)
    relatorio.insert(1, "source_snapshot_id", identificador_lote)
    indice_excecoes.insert(1, "pipeline_run_id", pipeline_run_id or identificador_lote)

    curated_dir = Path(curated_dir)
    curated_dir.mkdir(parents=True, exist_ok=True)
    arquivo_relatorio = curated_dir / nome_artefato_curated("quality_reconciliation", identificador_lote)
    arquivo_indice = curated_dir / nome_artefato_curated("quality_exceptions", identificador_lote)
    relatorio.to_parquet(arquivo_relatorio, index=False)
    indice_excecoes.to_parquet(arquivo_indice, index=False)
    entidades_reprovadas = relatorio.loc[relatorio["status"].eq("failed"), "entity"].tolist()
    return {
        "arquivo_relatorio": arquivo_relatorio,
        "arquivo_indice_excecoes": arquivo_indice,
        "quality_passed": not entidades_reprovadas,
        "entidades_reprovadas": entidades_reprovadas,
        "manifesto": {
            "batch_id": identificador_lote,
            "pipeline_run_id": pipeline_run_id or identificador_lote,
            "source_snapshot_id": identificador_lote,
            "thresholds": {
                "min_match_rate": limiares.min_match_rate,
                "financial_tolerance": str(limiares.financial_tolerance),
            },
            "quality_passed": not entidades_reprovadas,
            "failed_entities": entidades_reprovadas,
            "reconciliation_report_rows": len(relatorio),
            "exception_index_rows": len(indice_excecoes),
        },
    }
