"""Recria as views DuckDB a partir de um manifesto ETL aprovado."""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb

from .analytics_framework import (
    caminho_banco_padrao,
    carregar_entrada,
    criar_views_de_fonte,
    registrar_contexto,
)
from .resources import SQL_DIR, arquivos_sql

VIEWS_ESPERADAS = {
    "vw_suppliers",
    "vw_contracts",
    "vw_spending",
    "vw_rfi",
    "vw_renewals",
    "vw_supplier_financials",
    "vw_quality_reconciliation",
    "vw_quality_exceptions",
}


def recriar_views(caminho_manifesto, database_path=None):
    """Cria um banco local e publica todas as views SQL versionadas."""
    entrada = carregar_entrada(caminho_manifesto)
    database_path = Path(database_path) if database_path else caminho_banco_padrao(entrada)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(database_path)) as conexao:
        criar_views_de_fonte(conexao, entrada)
        registrar_contexto(conexao, entrada)
        for arquivo_sql in arquivos_sql(SQL_DIR):
            conexao.execute(arquivo_sql.read_text(encoding="utf-8"))
        views = {
            linha[0]
            for linha in conexao.execute(
                "SELECT table_name FROM information_schema.views WHERE table_schema = 'main'"
            ).fetchall()
        }
        ausentes = VIEWS_ESPERADAS.difference(views)
        if ausentes:
            raise RuntimeError(f"Views analíticas não publicadas: {', '.join(sorted(ausentes))}.")
    return {"database_path": database_path, "input": entrada, "views": sorted(VIEWS_ESPERADAS)}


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
    print(f"Views: {', '.join(saidas['views'])}")


if __name__ == "__main__":
    main()
