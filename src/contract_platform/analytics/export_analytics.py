"""Exporta uma publicação do catálogo como um DuckDB autocontido."""

import argparse
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import duckdb

from ..catalog import Catalog
from ..contracts import ARTEFATOS_CURATED
from ..raw_snapshot_framework import sha256_arquivo
from .analytics_framework import AnalyticsContractError, carregar_entrada
from .publication import (
    ler_manifesto_analytics,
    validar_consultas,
    validar_manifesto_aprovado,
)


def _materializar(banco, dados):
    with duckdb.connect(str(banco)) as conexao:
        conexao.execute("BEGIN TRANSACTION")
        for nome in ARTEFATOS_CURATED:
            fonte = f"src_{nome}"
            tabela = f"_export_{nome}"
            conexao.execute(f"CREATE TABLE {tabela} AS SELECT * FROM {fonte}")
            conexao.execute(f"DROP VIEW {fonte}")
            conexao.execute(f"ALTER TABLE {tabela} RENAME TO {fonte}")
        conexao.execute(
            """UPDATE analytics_run_context
               SET etl_manifest_path = 'embedded:lineage', curated_dir = 'embedded:curated'"""
        )
        conexao.execute(
            """CREATE TABLE analytics_export_context (
                   publication_id VARCHAR NOT NULL,
                   source_database_sha256 VARCHAR NOT NULL,
                   source_etl_manifest_sha256 VARCHAR NOT NULL
               )"""
        )
        conexao.execute(
            "INSERT INTO analytics_export_context VALUES (?, ?, ?)", [
                dados["publication_id"], dados["database_sha256"], dados["etl_manifest_sha256"],
            ],
        )
        conexao.execute("COMMIT")


def exportar(catalogo, destino, *, publication_id=None):
    destino = Path(destino).absolute()
    if destino.exists() or destino.is_symlink():
        raise FileExistsError(f"O destino da exportação já existe: {destino}.")
    publicacao = catalogo.publicacao_ativa() if publication_id is None else catalogo.publicacao(publication_id)
    origem = publicacao["database_path"]
    manifesto = publicacao["manifest_path"]
    dados = ler_manifesto_analytics(manifesto) if manifesto is not None else None
    if dados is None or dados.get("publication_id") != publicacao["publication_id"]:
        raise AnalyticsContractError("Publique novamente a execução ETL para gerar um manifesto exportável.")
    entrada = carregar_entrada(publicacao["etl"]["manifest_path"])
    validar_manifesto_aprovado(dados, origem, entrada)

    destino.parent.mkdir(parents=True, exist_ok=True)
    hash_origem = dados["outputs"][origem.name]
    with TemporaryDirectory(prefix=".duckdb-export-", dir=destino.parent) as tmp:
        copia = Path(tmp) / "portable.duckdb"
        copyfile(origem, copia)
        if sha256_arquivo(copia) != hash_origem:
            raise AnalyticsContractError("O banco da publicação mudou durante a exportação.")
        _materializar(copia, {
            "publication_id": dados["publication_id"],
            "database_sha256": hash_origem,
            "etl_manifest_sha256": entrada.etl_manifest_sha256,
        })
        with duckdb.connect(
            str(copia), read_only=True, config={"enable_external_access": "false"},
        ) as conexao:
            validar_consultas(conexao, entrada.pipeline_run_id, entrada.source_snapshot_id)
        # Reserva o destino sem sobrescrever e instala o arquivo já validado no mesmo volume.
        with destino.open("xb"):
            pass
        try:
            copia.replace(destino)
        except OSError:
            destino.unlink(missing_ok=True)
            raise
    return destino


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publication-id", help="ID da publicação. Por padrão usa a publicação ativa.")
    parser.add_argument("--output", required=True, type=Path, help="Caminho do novo arquivo DuckDB.")
    argumentos = parser.parse_args()
    try:
        destino = exportar(
            Catalog(somente_leitura=True), argumentos.output, publication_id=argumentos.publication_id,
        )
    except (ValueError, OSError, duckdb.Error) as erro:
        parser.error(str(erro))
    print(f"Banco DuckDB portátil: {destino}")


if __name__ == "__main__":
    main()
