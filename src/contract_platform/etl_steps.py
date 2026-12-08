"""Etapas de STAGING e CURATED e os artefatos que ligam o ETL."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from functools import partial
from pathlib import Path

from .curated import (
    dim_calendario_categoria,
    dim_contratos_gastos,
    dim_fornecedores,
    fact_fornecedor_financeiro,
    facts_risco_renovacao,
    reconciliacoes_curated,
)
from .financial_horizon import HorizonteFinanceiro
from .staging import (
    stg_aditamentos,
    stg_contratos,
    stg_empresas,
    stg_homologacoes_risco,
    stg_pagamentos,
)


@dataclass(frozen=True)
class ContextoETL:
    manifesto_raw: Path
    raw: dict
    horizonte: HorizonteFinanceiro
    pipeline_run_id: str
    staging: Path
    curated: Path
    min_curated_match_rate: float
    financial_reconciliation_tolerance: float

    @property
    def snapshot_id(self):
        return self.raw["snapshot_id"]

    @property
    def data_referencia(self):
        return date.fromisoformat(self.raw["as_of_date"])

    def caminho(self, artefato):
        camada, nome = artefato.split("/", 1)
        if camada == "raw":
            return self.manifesto_raw.parent / self.raw["sources"][nome]["path"]
        return getattr(self, camada) / f"{nome}_{self.snapshot_id}.parquet"


@dataclass(frozen=True)
class Etapa:
    entradas: tuple[str, ...]
    saidas: tuple[str, ...]
    executar: Callable[[ContextoETL], dict]


def _staging(funcao, fonte, caso):
    extras = {}
    if fonte == "raw/empresas":
        extras["horizonte"] = caso.horizonte
    if fonte in {"raw/pagamentos", "raw/aditamentos"}:
        extras["arquivo_stg_contratos"] = caso.caminho("staging/stg_contratos")
    return funcao(
        caso.caminho(fonte), caso.snapshot_id, caso.data_referencia,
        caso.staging, caso.staging / "exceptions", **extras,
    )


def _fornecedores(caso):
    return dim_fornecedores.executar_publicacao(
        caso.caminho("staging/stg_empresas"), caso.snapshot_id, caso.curated,
        caso.curated / "exceptions",
    )


def _compartilhadas(caso):
    return dim_calendario_categoria.executar_publicacao(
        caso.snapshot_id, caso.staging, caso.curated, horizonte=caso.horizonte,
    )


def _financeiro(caso):
    return fact_fornecedor_financeiro.executar_publicacao(
        caso.snapshot_id, caso.staging, caso.curated, caso.curated / "exceptions",
        horizonte=caso.horizonte, as_of_date=caso.data_referencia,
    )


def _contratos_gastos(caso):
    return dim_contratos_gastos.executar_publicacao(
        caso.snapshot_id, caso.staging, caso.curated, caso.curated / "exceptions",
    )


def _risco_renovacao(caso):
    return facts_risco_renovacao.executar_publicacao(
        caso.snapshot_id, caso.staging, caso.curated, caso.curated / "exceptions",
    )


def _qualidade(caso):
    return reconciliacoes_curated.executar_reconciliacoes(
        caso.snapshot_id, caso.staging, caso.curated, caso.curated / "exceptions",
        caso.min_curated_match_rate, caso.financial_reconciliation_tolerance,
        pipeline_run_id=caso.pipeline_run_id, horizonte=caso.horizonte,
        as_of_date=caso.data_referencia,
    )


ETAPAS = {
    "stg_empresas": Etapa(
        ("raw/empresas",),
        ("staging/stg_empresas", "staging/exceptions/stg_empresas_invalidas"),
        partial(_staging, stg_empresas.executar_staging, "raw/empresas"),
    ),
    "curated_fornecedores": Etapa(
        ("staging/stg_empresas",),
        ("curated/dim_supplier", "curated/dim_economic_group",
         "curated/exceptions/dim_supplier_resolution_exceptions"),
        _fornecedores,
    ),
    "stg_homologacoes_risco": Etapa(
        ("raw/homologacoes_risco",),
        ("staging/stg_homologacoes_risco", "staging/exceptions/stg_homologacoes_risco_invalidas"),
        partial(_staging, stg_homologacoes_risco.executar_staging, "raw/homologacoes_risco"),
    ),
    "stg_contratos": Etapa(
        ("raw/contratos",),
        ("staging/stg_contratos", "staging/exceptions/stg_contratos_invalidos"),
        partial(_staging, stg_contratos.executar_staging, "raw/contratos"),
    ),
    "stg_aditamentos": Etapa(
        ("raw/aditamentos", "staging/stg_contratos"),
        ("staging/stg_aditamentos", "staging/exceptions/stg_aditamentos_invalidos"),
        partial(_staging, stg_aditamentos.executar_staging, "raw/aditamentos"),
    ),
    "stg_pagamentos": Etapa(
        ("raw/pagamentos", "staging/stg_contratos"),
        ("staging/stg_pagamentos", "staging/exceptions/stg_pagamentos_invalidos"),
        partial(_staging, stg_pagamentos.executar_staging, "raw/pagamentos"),
    ),
    "curated_compartilhadas": Etapa(
        tuple(f"staging/{tabela}" for tabela in dim_calendario_categoria.COLUNAS_DE_DATA),
        ("curated/dim_calendar", "curated/dim_category"),
        _compartilhadas,
    ),
    "curated_financeiro_fornecedores": Etapa(
        ("staging/stg_empresas", "curated/dim_supplier", "curated/dim_calendar"),
        ("curated/fact_supplier_financial", "curated/exceptions/fact_supplier_financial_exceptions"),
        _financeiro,
    ),
    "curated_contratos_gastos": Etapa(
        ("staging/stg_contratos", "staging/stg_pagamentos", "curated/dim_supplier",
         "curated/dim_category", "curated/dim_calendar"),
        ("curated/dim_contract", "curated/fact_spending",
         "curated/exceptions/dim_contract_resolution_exceptions",
         "curated/exceptions/fact_spending_exceptions"),
        _contratos_gastos,
    ),
    "curated_risco_renovacao": Etapa(
        ("staging/stg_homologacoes_risco", "staging/stg_aditamentos", "curated/dim_supplier",
         "curated/dim_contract", "curated/dim_calendar"),
        ("curated/fact_rfi", "curated/fact_renewal", "curated/exceptions/fact_rfi_exceptions",
         "curated/exceptions/fact_renewal_exceptions"),
        _risco_renovacao,
    ),
    "quality": Etapa(
        (
            *(f"staging/{tabela}" for tabela in reconciliacoes_curated.COLUNAS_STAGING),
            *(f"curated/{tabela}" for tabela in reconciliacoes_curated.COLUNAS_CURATED),
            *(f"curated/exceptions/{item['exceptions']}"
              for item in reconciliacoes_curated.MAPEAMENTOS_DIRETOS),
        ),
        ("curated/curated_reconciliation_report", "curated/curated_exception_index"),
        _qualidade,
    ),
}


def dependencias():
    produtor = {}
    for nome, etapa in ETAPAS.items():
        for artefato in etapa.saidas:
            if artefato in produtor:
                raise ValueError(f"Mais de uma etapa produz {artefato}.")
            produtor[artefato] = nome
    grafo = {}
    for nome, etapa in ETAPAS.items():
        pre_requisitos = {}
        for entrada in etapa.entradas:
            if entrada.startswith("raw/"):
                continue
            if entrada not in produtor:
                raise ValueError(f"{nome} exige {entrada}, sem etapa que o produza.")
            pre_requisitos[produtor[entrada]] = None
        grafo[nome] = tuple(pre_requisitos)
    return grafo


def ordenar_etapas(alvos, grafo):
    pendentes, ordenadas = set(), {}

    def visitar(nome):
        if nome in ordenadas:
            return
        if nome in pendentes:
            raise ValueError(f"Dependência circular na etapa {nome}.")
        if nome not in grafo:
            raise ValueError(f"Etapa desconhecida: {nome}.")
        pendentes.add(nome)
        for requisito in grafo[nome]:
            visitar(requisito)
        pendentes.remove(nome)
        ordenadas[nome] = None

    for alvo in alvos:
        visitar(alvo)
    return tuple(ordenadas)
