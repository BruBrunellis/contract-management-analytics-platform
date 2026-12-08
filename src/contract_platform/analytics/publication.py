"""Contrato e validações das publicações analíticas."""

from __future__ import annotations

import json

import duckdb

from ..raw_snapshot_framework import sha256_arquivo
from .analytics_framework import AnalyticsContractError
from .resources import KPI_DIR, arquivos_sql

PUBLICATION_VERSION = 1

COLUNAS_PUBLICAS = {
    "vw_suppliers": {"supplier_key": ("VARCHAR",), "supplier_cnpj": ("VARCHAR",)},
    "vw_contracts": {
        "contract_key": ("VARCHAR",), "validity_end_date": ("DATE", "TIMESTAMP"),
        "total_value": ("DECIMAL", "DOUBLE", "BIGINT"),
    },
    "vw_spending": {
        "spending_key": ("VARCHAR",), "payment_date": ("DATE", "TIMESTAMP"),
        "payment_value": ("DECIMAL", "DOUBLE", "BIGINT"),
    },
    "vw_renewals": {"renewal_key": ("VARCHAR",), "is_renewal": ("BOOLEAN",)},
    "vw_rfi": {"rfi_key": ("VARCHAR",), "assessment_date": ("DATE", "TIMESTAMP")},
    "vw_supplier_financials": {
        "supplier_key": ("VARCHAR",), "gross_revenue": ("DECIMAL", "DOUBLE", "BIGINT"),
    },
    "vw_quality_reconciliation": {"entity": ("VARCHAR",), "status": ("VARCHAR",)},
    "vw_quality_exceptions": {"entity": ("VARCHAR",), "exception_cause": ("VARCHAR",)},
}


def caminho_manifesto_analytics(banco):
    return banco.with_suffix(f"{banco.suffix}.manifest.json")


def ler_manifesto_analytics(arquivo):
    if not arquivo.is_file():
        return None
    dados = json.loads(arquivo.read_text(encoding="utf-8"))
    if not isinstance(dados, dict):
        raise AnalyticsContractError(f"Manifesto analítico inválido: {arquivo}.")
    return dados


def validar_contexto(conexao, entrada, *, resolver=None):
    contexto = conexao.execute(
        """SELECT pipeline_run_id, scenario_id, source_snapshot_id, CAST(as_of_date AS VARCHAR),
               etl_manifest_path, curated_dir
           FROM analytics_run_context"""
    ).fetchall()
    esperado = (entrada.pipeline_run_id, entrada.scenario_id, entrada.source_snapshot_id,
                entrada.as_of_date)
    if len(contexto) != 1 or contexto[0][:4] != esperado:
        raise AnalyticsContractError("Linhagem divergente no contexto analítico.")
    caminhos = contexto[0][4:]
    if resolver is not None:
        caminhos = tuple(str(resolver(caminho)) for caminho in caminhos)
    if caminhos != (str(entrada.etl_manifest_path), str(entrada.curated_dir.resolve())):
        raise AnalyticsContractError("Caminhos de origem divergentes no contexto analítico.")


def validar_views(conexao, *, executar_consultas):
    views = conexao.execute(
        """SELECT table_name FROM information_schema.views
           WHERE table_catalog = current_database() AND table_schema = 'main'"""
    ).fetchall()
    ausentes = COLUNAS_PUBLICAS.keys() - {nome for nome, in views}
    if ausentes:
        raise AnalyticsContractError(f"Views públicas ausentes: {', '.join(sorted(ausentes))}.")
    if not executar_consultas:
        return {}

    esquemas = {}
    for nome, esperado in COLUNAS_PUBLICAS.items():
        esquema = {coluna: tipo for coluna, tipo, *_ in conexao.execute(f"DESCRIBE {nome}").fetchall()}
        for coluna, tipos in esperado.items():
            if not esquema.get(coluna, "").startswith(tipos):
                raise AnalyticsContractError(f"Schema incompatível em {nome}.{coluna}: {esquema.get(coluna)}.")
        conexao.execute(f"SELECT * FROM {nome} LIMIT 1").fetchall()
        esquemas[nome] = esquema
    return esquemas


def validar_consultas(conexao, pipeline_run_id, snapshot_id):
    esquemas = validar_views(conexao, executar_consultas=True)
    total, invalidos = conexao.execute(
        """SELECT count(*), count(*) FILTER (WHERE status IS DISTINCT FROM 'approved'
                 OR pipeline_run_id IS DISTINCT FROM ? OR source_snapshot_id IS DISTINCT FROM ?)
           FROM vw_quality_reconciliation""",
        [pipeline_run_id, snapshot_id],
    ).fetchone()
    if not total or invalidos:
        raise AnalyticsContractError("Relatório analítico de qualidade reprovado ou sem linhagem válida.")

    consultas = []
    for arquivo in arquivos_sql(KPI_DIR):
        conexao.execute(arquivo.read_text(encoding="utf-8")).fetchone()
        consultas.append(arquivo.name)
    conexao.execute("SELECT * FROM metric_contract_rolling()").fetchone()
    conexao.execute("SELECT * FROM metric_category_active_dependency() WHERE is_total").fetchone()
    consultas.extend(("metric_contract_rolling", "metric_category_active_dependency"))
    return {"view_schemas": esquemas, "queries": consultas, "reconciliation_rows": total}


def validar_banco(banco, entrada, *, completo=True, resolver=None):
    with duckdb.connect(str(banco), read_only=True) as conexao:
        validar_contexto(conexao, entrada, resolver=resolver)
        if completo:
            return validar_consultas(conexao, entrada.pipeline_run_id, entrada.source_snapshot_id)
        return validar_views(conexao, executar_consultas=False)


def validar_manifesto_aprovado(dados, banco, entrada):
    esperado = {
        "publication_version": PUBLICATION_VERSION,
        "status": "approved",
        "scenario_id": entrada.scenario_id,
        "source_snapshot_id": entrada.source_snapshot_id,
        "pipeline_run_id": entrada.pipeline_run_id,
        "configuration": {"as_of_date": entrada.as_of_date},
        "inputs": {"etl_manifest_sha256": entrada.etl_manifest_sha256,
                   "curated_artifact_sha256": entrada.artifact_sha256},
        "outputs": {banco.name: sha256_arquivo(banco)},
    }
    if any(dados.get(campo) != valor for campo, valor in esperado.items()):
        raise AnalyticsContractError("Manifesto aprovado incompatível com a linhagem ou os hashes da publicação.")
