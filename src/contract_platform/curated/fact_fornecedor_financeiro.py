"""Publica indicadores financeiros anuais por fornecedor da camada curated."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from ..config import data_paths
from ..contracts import nome_artefato_curated
from ..financial_horizon import HORIZONTE_LEGADO, INDICADORES_FINANCEIROS, coluna_disponibilidade

COLUNAS_LINHAGEM = ["source_file", "source_row_number", "load_date", "batch_id"]
MEDIDAS_FINANCEIRAS = tuple(INDICADORES_FINANCEIROS.values())


def localizar_arquivo(tabela, identificador_lote, diretorio):
    arquivo = Path(diretorio) / f"{tabela}_{identificador_lote}.parquet"
    if not arquivo.exists():
        raise FileNotFoundError(f"Não foi encontrado {tabela} para o lote {identificador_lote}: {arquivo}.")
    return arquivo


def carregar_fontes(identificador_lote, staging_dir=None, curated_dir=None):
    """Carrega empresas tratadas e dimensões necessárias à resolução da fato."""
    if staging_dir is None:
        staging_dir = data_paths().staging
    if curated_dir is None:
        curated_dir = data_paths().curated
    arquivos = {
        "empresas": ("stg_empresas", staging_dir, None),
        "fornecedores": (
            "dim_supplier",
            curated_dir,
            ["supplier_cnpj", "supplier_key", "economic_group_key"],
        ),
        "calendario": ("dim_calendar", curated_dir, ["calendar_date", "calendar_key"]),
    }
    fontes = {}
    for nome, (tabela, diretorio, colunas) in arquivos.items():
        try:
            fontes[nome] = pd.read_parquet(
                localizar_arquivo(tabela, identificador_lote, diretorio), columns=colunas
            )
        except Exception as erro:
            raise ValueError(f"Não foi possível carregar {nome}: {erro}") from erro
    return fontes


def adicionar_erro(erros, mascara, mensagem):
    erros.loc[mascara] = erros.loc[mascara].map(
        lambda atual: f"{atual}; {mensagem}" if atual else mensagem
    )


def explodir_indicadores_financeiros(empresas, horizonte=HORIZONTE_LEGADO):
    """Normaliza a fonte para uma observação por CNPJ e exercício configurado."""
    periodos = []
    ausentes = pd.Series(pd.NA, index=empresas.index)
    for periodo in horizonte.periodos:
        ano = periodo.ano
        observacoes = empresas.reindex(columns=["cnpj", *COLUNAS_LINHAGEM]).copy()
        observacoes["financial_year"] = ano
        observacoes["financial_period_end_date"] = periodo.fechamento
        coluna = coluna_disponibilidade(ano).lower()
        datas = pd.to_datetime(empresas.get(coluna, ausentes), errors="coerce")
        observacoes["financial_available_date"] = datas.fillna(pd.Timestamp(periodo.disponivel_em))
        erro = empresas.get(f"erro_financeiro_{ano}", ausentes)
        observacoes["curated_validation_errors"] = erro.astype("string").fillna("")
        for origem, destino in INDICADORES_FINANCEIROS.items():
            bruto = empresas.get(f"{origem.lower()}_{ano}", ausentes)
            observacoes[destino] = pd.to_numeric(bruto, errors="coerce").astype("Float64")
        periodos.append(observacoes)
    resultado = pd.concat(periodos, ignore_index=True)
    resultado["financial_snapshot_key"] = (
        "FIN-" + resultado["cnpj"].astype("string") + "-" + resultado["financial_year"].astype("string")
    )
    return resultado


def selecionar_indicadores_financeiros(empresas, horizonte, as_of_date):
    """Seleciona os períodos conhecidos no corte sem confundir nulo com zero."""
    periodos = explodir_indicadores_financeiros(empresas, horizonte)
    observados = (
        periodos[list(MEDIDAS_FINANCEIRAS)].notna().any(axis=1)
        | periodos["curated_validation_errors"].ne("")
    )
    conhecidos = periodos.loc[observados]
    liberados = conhecidos if as_of_date is None else conhecidos.loc[
        conhecidos["financial_available_date"].le(pd.Timestamp(as_of_date))
    ]
    return liberados, {
        "unobserved_row_count": len(periodos) - len(conhecidos),
        "future_row_count": len(conhecidos) - len(liberados),
    }


def construir_fact_supplier_financial(fontes, *, horizonte=HORIZONTE_LEGADO, as_of_date=None):
    """Resolve fatos anuais contra fornecedor e calendário, isolando exceções."""
    candidatos, _ = selecionar_indicadores_financeiros(fontes["empresas"], horizonte, as_of_date)
    return _resolver_fato(candidatos, fontes)


def _resolver_fato(fatos, fontes):
    fornecedores = fontes["fornecedores"].rename(
        columns={
            "supplier_key": "resolved_supplier_key",
            "economic_group_key": "resolved_economic_group_key",
        }
    )
    fatos = fatos.merge(
        fornecedores,
        left_on="cnpj",
        right_on="supplier_cnpj",
        how="left",
        validate="many_to_one",
    )
    chaves_calendario = fontes["calendario"].set_index("calendar_date")["calendar_key"]
    fatos["financial_period_calendar_key"] = fatos["financial_period_end_date"].map(chaves_calendario)

    erros = fatos["curated_validation_errors"].copy()
    adicionar_erro(
        erros,
        fatos["financial_snapshot_key"].duplicated(keep=False),
        "financial_snapshot_key duplicada na fonte curated",
    )
    adicionar_erro(erros, fatos["resolved_supplier_key"].isna(), "cnpj não encontrado em dim_supplier")
    adicionar_erro(
        erros,
        fatos["financial_period_calendar_key"].isna(),
        "financial_period_end_date não encontrado em dim_calendar",
    )
    for coluna in MEDIDAS_FINANCEIRAS:
        if coluna != "gross_revenue":
            adicionar_erro(erros, fatos[coluna].isna(), f"{coluna} ausente ou inválida")
        adicionar_erro(erros, fatos[coluna].lt(0).fillna(False), f"{coluna} não pode ser negativa")
    adicionar_erro(
        erros,
        fatos["payroll_cost"].gt(fatos["total_cost"]).fillna(False),
        "payroll_cost maior que total_cost",
    )
    adicionar_erro(
        erros,
        fatos["total_cost"].gt(fatos["gross_revenue"]).fillna(False),
        "total_cost maior que gross_revenue",
    )
    adicionar_erro(
        erros,
        fatos["gross_profit"].gt(fatos["gross_revenue"]).fillna(False),
        "gross_profit maior que gross_revenue",
    )
    adicionar_erro(
        erros,
        fatos["net_income"].gt(fatos["gross_profit"]).fillna(False),
        "net_income maior que gross_profit",
    )

    fatos["curated_validation_errors"] = erros
    resolvidos = fatos.loc[erros.eq("")].copy()
    excecoes = fatos.loc[erros.ne("")].copy()
    resolvidos = resolvidos.rename(
        columns={
            "resolved_supplier_key": "supplier_key",
            "resolved_economic_group_key": "economic_group_key",
        }
    )
    colunas = [
        "financial_snapshot_key",
        "supplier_key",
        "economic_group_key",
        "financial_period_calendar_key",
        "financial_year",
        "financial_available_date",
        *MEDIDAS_FINANCEIRAS,
        *COLUNAS_LINHAGEM,
    ]
    return resolvidos[colunas], excecoes


def construir_cobertura(candidatos, fato, excecoes):
    """Comprova que cada combinação fornecedor-ano foi publicada ou explicada."""
    esperados = len(candidatos)
    return {
        "source_row_count": esperados,
        "fact_row_count": len(fato),
        "exception_row_count": len(excecoes),
        "is_reconciled": esperados == len(fato) + len(excecoes),
    }


def executar_publicacao(
    identificador_lote,
    staging_dir=None,
    curated_dir=None,
    exceptions_dir=None,
    *,
    horizonte=HORIZONTE_LEGADO,
    as_of_date=None,
):
    """Publica a fato financeira anual e suas exceções para um lote curated."""
    if staging_dir is None:
        staging_dir = data_paths().staging
    if curated_dir is None:
        curated_dir = data_paths().curated
    if exceptions_dir is None:
        exceptions_dir = data_paths().curated_exceptions
    fontes = carregar_fontes(identificador_lote, staging_dir, curated_dir)
    candidatos, indisponiveis = selecionar_indicadores_financeiros(fontes["empresas"], horizonte, as_of_date)
    fato, excecoes = _resolver_fato(candidatos, fontes)
    cobertura = construir_cobertura(candidatos, fato, excecoes)
    cobertura.update(indisponiveis)
    ultimo = date(int(fato["financial_year"].max()), 12, 31).isoformat() if not fato.empty else None
    if not cobertura["is_reconciled"]:
        raise ValueError("A cobertura entre stg_empresas, fato financeira e exceções falhou.")

    curated_dir = Path(curated_dir)
    exceptions_dir = Path(exceptions_dir)
    curated_dir.mkdir(parents=True, exist_ok=True)
    exceptions_dir.mkdir(parents=True, exist_ok=True)
    arquivo_fato = curated_dir / nome_artefato_curated("fact_supplier_financial", identificador_lote)
    arquivo_excecoes = exceptions_dir / f"fact_supplier_financial_exceptions_{identificador_lote}.parquet"
    fato.to_parquet(arquivo_fato, index=False)
    excecoes.to_parquet(arquivo_excecoes, index=False)

    print(f"Indicadores financeiros publicados: {len(fato)}")
    print(f"Indicadores financeiros com exceção: {len(excecoes)}")
    return {
        "arquivo_fact_supplier_financial": arquivo_fato,
        "arquivo_excecoes": arquivo_excecoes,
        "indicadores_publicados": len(fato),
        "indicadores_invalidos": len(excecoes),
        "manifesto": {
            "batch_id": identificador_lote,
            "tables": {"fact_supplier_financial": {"row_count": len(fato)}},
            "financial_coverage": cobertura,
            "latest_financial_period_end_date": ultimo,
        },
    }


def main():
    arquivo = max(data_paths().staging.glob("stg_empresas_*.parquet"))
    executar_publicacao(arquivo.stem.removeprefix("stg_empresas_"))


if __name__ == "__main__":
    main()
