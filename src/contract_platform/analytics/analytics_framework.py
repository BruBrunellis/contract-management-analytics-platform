"""Utilitários de contrato para a camada analítica DuckDB."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from ..config import DataPaths
from ..contracts import ARTEFATOS_CURATED, ETL_MANIFEST_VERSION, nome_artefato_curated
from ..raw_snapshot_framework import sha256_arquivo
from .quality import COLUNAS_LEGADAS, completar_colunas_qualidade

COLUNAS_MONETARIAS = (
    "original_value", "total_value", "balance_value", "payment_value", "amendment_value",
)


class AnalyticsContractError(ValueError):
    """Indica um manifesto ETL ou artefato curated impróprio para consumo."""


@dataclass(frozen=True)
class AnalyticsInput:
    """Contexto imutável de uma execução analítica."""

    etl_manifest_path: Path
    pipeline_run_id: str
    source_snapshot_id: str
    scenario_id: str
    as_of_date: str
    curated_dir: Path
    artifacts: dict[str, Path]
    artifact_sha256: dict[str, str]
    etl_manifest_sha256: str


def carregar_entrada(caminho_manifesto):
    """Valida o handoff ETL e resolve somente os Parquets curated declarados."""
    caminho_manifesto = Path(caminho_manifesto).resolve()
    dados = json.loads(caminho_manifesto.read_text(encoding="utf-8"))
    campos = {"pipeline_run_id", "source_snapshot_id", "scenario_id", "as_of_date", "directories", "curated"}
    ausentes = campos.difference(dados)
    if ausentes:
        raise AnalyticsContractError(f"Manifesto ETL sem campos obrigatórios: {', '.join(sorted(ausentes))}.")
    if dados["curated"].get("quality", {}).get("quality_passed") is not True:
        raise AnalyticsContractError("O quality gate curated não foi aprovado para este pipeline run.")
    versao = dados.get("etl_manifest_version", 1)
    if versao not in (1, ETL_MANIFEST_VERSION):
        raise AnalyticsContractError(f"Versão de manifesto ETL desconhecida: {versao}.")
    curated_path = dados["directories"].get("curated")
    if not curated_path:
        raise AnalyticsContractError("Manifesto ETL sem diretório curated.")
    curated_dir = Path(curated_path)
    if not curated_dir.is_absolute():
        # O ETL legado gravava o manifesto na própria pasta do lote.
        curated_dir = caminho_manifesto.parent
    if not curated_dir.is_dir():
        raise AnalyticsContractError(f"Diretório curated inexistente: {curated_dir}.")
    snapshot_id = str(dados["source_snapshot_id"])
    artifacts = {
        nome: curated_dir / nome_artefato_curated(nome, snapshot_id)
        for nome in ARTEFATOS_CURATED
    }
    ausentes = [str(arquivo) for arquivo in artifacts.values() if not arquivo.is_file()]
    if ausentes:
        raise AnalyticsContractError(f"Artefatos curated ausentes: {', '.join(ausentes)}.")
    hashes = {arquivo.name: sha256_arquivo(arquivo) for arquivo in artifacts.values()}
    if versao == ETL_MANIFEST_VERSION or "curated_artifact_sha256" in dados:
        declarados = dados.get("curated_artifact_sha256")
        if declarados != hashes:
            raise AnalyticsContractError("Hashes de artefatos curated divergentes do manifesto ETL.")
    return AnalyticsInput(
        etl_manifest_path=caminho_manifesto,
        pipeline_run_id=str(dados["pipeline_run_id"]),
        source_snapshot_id=snapshot_id,
        scenario_id=str(dados["scenario_id"]),
        as_of_date=str(dados["as_of_date"]),
        curated_dir=curated_dir,
        artifacts=artifacts,
        artifact_sha256=hashes,
        etl_manifest_sha256=sha256_arquivo(caminho_manifesto),
    )


def caminho_banco_padrao(entrada, publication_id=None):
    """Deriva um banco local isolado a partir do diretório `1.data`."""
    data_dir = entrada.etl_manifest_path.parents[2]
    return DataPaths(data_dir).analytics / (publication_id or entrada.pipeline_run_id) / "contract_analytics.duckdb"


def literal_sql(valor):
    """Converte um caminho ou texto em literal SQL DuckDB seguro."""
    return "'" + str(valor).replace("'", "''") + "'"


def criar_views_de_fonte(conexao, entrada):
    """Expõe Parquets curated como fontes internas das views analíticas."""
    for nome, arquivo in entrada.artifacts.items():
        consulta = f"SELECT * FROM read_parquet({literal_sql(arquivo.as_posix())})"
        esquema = {
            coluna: tipo for coluna, tipo, *_ in conexao.execute(f"DESCRIBE {consulta}").fetchall()
        }
        # Parquets vazios podem não declarar precisão para colunas monetárias.
        ajustes = [
            f"CAST({coluna} AS DECIMAL(18, 2)) AS {coluna}"
            for coluna in COLUNAS_MONETARIAS if esquema.get(coluna) == '"NULL"'
        ]
        if ajustes:
            consulta = f"SELECT * REPLACE ({', '.join(ajustes)}) FROM ({consulta})"
        if nome == "fact_supplier_financial":
            if "financial_available_date" not in esquema:
                consulta = f"SELECT *, make_date(financial_year, 1, 1) AS financial_available_date FROM ({consulta})"
            consulta = (
                f"SELECT * REPLACE (CAST(financial_available_date AS DATE) AS financial_available_date) "
                f"FROM ({consulta}) WHERE financial_available_date <= DATE {literal_sql(entrada.as_of_date)}"
            )
        if nome in COLUNAS_LEGADAS:
            consulta = completar_colunas_qualidade(conexao, nome, consulta)
        conexao.execute(f"CREATE OR REPLACE VIEW src_{nome} AS {consulta};")


def registrar_contexto(conexao, entrada):
    """Registra a linhagem do banco, sem misturá-la às views de negócio."""
    conexao.execute(
        """
        DROP TABLE IF EXISTS analytics_run_context;
        CREATE TABLE analytics_run_context (
            pipeline_run_id VARCHAR PRIMARY KEY,
            source_snapshot_id VARCHAR NOT NULL,
            scenario_id VARCHAR NOT NULL,
            as_of_date DATE NOT NULL,
            etl_manifest_path VARCHAR NOT NULL,
            curated_dir VARCHAR NOT NULL,
            latest_financial_period_end_date DATE
        )
        """
    )
    conexao.execute(
        """
        INSERT INTO analytics_run_context
        SELECT ?, ?, ?, ?, ?, ?, max(make_date(financial_year, 12, 31))
        FROM src_fact_supplier_financial
        """,
        [
            entrada.pipeline_run_id,
            entrada.source_snapshot_id,
            entrada.scenario_id,
            entrada.as_of_date,
            str(entrada.etl_manifest_path),
            str(entrada.curated_dir),
        ],
    )
