"""Recria as views DuckDB a partir de um manifesto ETL aprovado."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from ..catalog import validar_id
from ..etl_manifests import VERSAO_ETAPA, assinatura_codigo, gravar_json
from ..raw_snapshot_framework import sha256_arquivo
from .analytics_framework import (
    caminho_banco_padrao,
    carregar_entrada,
    criar_views_de_fonte,
    registrar_contexto,
)
from .publication import (
    COLUNAS_PUBLICAS,
    PUBLICATION_VERSION,
    caminho_manifesto_analytics,
    validar_banco,
)
from .resources import SQL_DIR, arquivos_sql


def recriar_views(caminho_manifesto, database_path=None, *, publication_id=None):
    """Cria um banco local e publica todas as views SQL versionadas."""
    entrada = carregar_entrada(caminho_manifesto)
    if publication_id is not None:
        validar_id(publication_id)
    database_path = Path(database_path) if database_path else caminho_banco_padrao(entrada, publication_id)
    manifesto = caminho_manifesto_analytics(database_path)
    if publication_id is not None and (database_path.exists() or manifesto.exists()):
        raise FileExistsError(f"O arquivo analítico já existe: {database_path}.")
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(database_path)) as conexao:
        criar_views_de_fonte(conexao, entrada)
        registrar_contexto(conexao, entrada)
        for arquivo_sql in arquivos_sql(SQL_DIR):
            conexao.execute(arquivo_sql.read_text(encoding="utf-8"))
    validacao = validar_banco(database_path, entrada)
    dados = {
        "manifest_version": VERSAO_ETAPA,
        "stage": "build_analytics",
        "status": "succeeded",
        "scenario_id": entrada.scenario_id,
        "source_snapshot_id": entrada.source_snapshot_id,
        "pipeline_run_id": entrada.pipeline_run_id,
        "configuration": {"as_of_date": entrada.as_of_date},
        "code_sha256": assinatura_codigo(
            ("contracts.py",), (("analytics", ".py"), ("analytics/sql", ".sql")), ("duckdb",),
        ),
        "inputs": {"etl_manifest_sha256": entrada.etl_manifest_sha256,
                   "curated_artifact_sha256": entrada.artifact_sha256},
        "outputs": {database_path.name: sha256_arquivo(database_path)},
        "views": sorted(COLUNAS_PUBLICAS),
    }
    if publication_id is not None:
        dados.update(
            publication_id=publication_id, publication_version=PUBLICATION_VERSION,
            status="approved", approved_at=datetime.now(UTC).isoformat(),
            storage="external_parquet", duckdb_version=duckdb.__version__, validation=validacao,
        )
    gravar_json(manifesto, dados)
    return {
        "database_path": database_path, "manifest_path": manifesto, "input": entrada,
        "views": sorted(COLUNAS_PUBLICAS),
    }


def main():
    from ..job_cli import argumentos_de_submissao, executar_no_terminal

    parser = argparse.ArgumentParser(description=__doc__)
    entrada = parser.add_mutually_exclusive_group(required=True)
    entrada.add_argument("--etl-manifest")
    entrada.add_argument("--etl-run-id")
    parser.add_argument("--database", help="Caminho opcional para o arquivo .duckdb.")
    argumentos_de_submissao(parser)
    argumentos = parser.parse_args()
    if argumentos.etl_manifest:
        entradas = {"etl_manifest_path": str(Path(argumentos.etl_manifest).absolute())}
    else:
        entradas = {"pipeline_run_id": argumentos.etl_run_id}
    destino = str(Path(argumentos.database).absolute()) if argumentos.database else None
    saidas = executar_no_terminal(
        "build_analytics", parametros={"database_path": destino}, entradas=entradas,
        chave=argumentos.idempotency_key,
    )
    print(f"Banco DuckDB: {saidas['database_path']}")
    print(f"Publicação: {saidas['publication_id']}")
    print(f"Views: {', '.join(saidas['views'])}")


if __name__ == "__main__":
    main()
