"""Catálogo operacional SQLite e resolução de artefatos da plataforma."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path, PureWindowsPath
from uuid import NAMESPACE_URL, uuid5

from .config import DataPaths, data_paths
from .contracts import (
    ARTEFATOS_CURATED,
    ETL_MANIFEST_FILENAME,
    RAW_MANIFEST_FILENAME,
    nome_artefato_curated,
)
from .financial_horizon import ler_horizonte_financeiro
from .raw_snapshot_framework import carregar_manifesto

SCHEMA = """
CREATE TABLE IF NOT EXISTS scenarios (
    scenario_id TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS snapshots (
    scenario_id TEXT NOT NULL REFERENCES scenarios (scenario_id),
    snapshot_id TEXT NOT NULL,
    parent_snapshot_id TEXT,
    as_of_date TEXT NOT NULL,
    manifest_path TEXT NOT NULL UNIQUE,
    metadata TEXT NOT NULL,
    PRIMARY KEY (scenario_id, snapshot_id)
);
CREATE TABLE IF NOT EXISTS etl_runs (
    pipeline_run_id TEXT PRIMARY KEY,
    scenario_id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    manifest_path TEXT NOT NULL UNIQUE,
    quality_passed INTEGER NOT NULL,
    FOREIGN KEY (scenario_id, snapshot_id) REFERENCES snapshots
);
CREATE TABLE IF NOT EXISTS publications (
    publication_id TEXT PRIMARY KEY,
    pipeline_run_id TEXT NOT NULL REFERENCES etl_runs (pipeline_run_id),
    database_path TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS active_publication (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    publication_id TEXT NOT NULL REFERENCES publications (publication_id)
);
"""


class CatalogError(ValueError):
    """Entrada ausente, conflitante ou inválida para o catálogo."""


def validar_id(valor):
    """Valida um identificador que também pode ser usado como nome de diretório."""
    if (
        not isinstance(valor, str)
        or not valor
        or valor != valor.strip()
        or valor.endswith(".")
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', valor)
        or re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])", valor.split(".")[0])
    ):
        raise CatalogError(f"Identificador inválido: {valor!r}.")
    return valor


def json_canonico(dados):
    return json.dumps(dados, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


class Catalog:
    def __init__(self, root=None, *, somente_leitura=False):
        self.paths = DataPaths(Path(root if root is not None else data_paths().root).resolve())
        operacoes = self.resolver_caminho(self.paths.operational)
        self.database = self.resolver_caminho(operacoes / "catalog.sqlite3", base=operacoes)
        self.somente_leitura = somente_leitura
        if not somente_leitura:
            operacoes.mkdir(parents=True, exist_ok=True)
            with self.conexao() as conexao:
                conexao.executescript(SCHEMA)

    @contextmanager
    def conexao(self):
        banco = self.database
        if self.somente_leitura:
            if not banco.is_file():
                raise CatalogError("Catálogo ausente. Importe os manifestos ou informe o caminho do RAW.")
            banco = f"{banco.as_uri()}?mode=ro"
        with closing(sqlite3.connect(banco, timeout=30, uri=self.somente_leitura)) as conexao, conexao:
            conexao.row_factory = sqlite3.Row
            conexao.execute("PRAGMA foreign_keys = ON")
            yield conexao

    def resolver_caminho(self, valor, *, base=None):
        caminho = Path(valor)
        base = Path(base or self.paths.root).resolve()
        if ".." in caminho.parts or ".." in PureWindowsPath(valor).parts:
            raise CatalogError(f"Caminho contém navegação para diretório pai: {valor}.")
        if not caminho.is_absolute() and PureWindowsPath(valor).anchor:
            raise CatalogError(f"Caminho inválido nesta plataforma: {valor}.")
        resolvido = (base / caminho).resolve()
        if not base.is_relative_to(self.paths.root) or not resolvido.is_relative_to(base):
            raise CatalogError(f"Caminho fora de {base}: {valor}.")
        return resolvido

    def caminho_relativo(self, valor):
        return self.resolver_caminho(valor).relative_to(self.paths.root).as_posix()

    def _referencia_legada(self, valor):
        caminho = Path(valor)
        if not caminho.is_absolute() and caminho.parts and caminho.parts[0] == self.paths.root.name:
            return self.resolver_caminho(Path(*caminho.parts[1:]))
        return self.resolver_caminho(valor)

    def ler_snapshot(self, caminho, *, validar_hash=True):
        arquivo = self.resolver_caminho(caminho, base=self.paths.raw)
        dados = carregar_manifesto(arquivo, validar_hash=validar_hash)
        scenario_id = validar_id(dados["scenario_id"])
        snapshot_id = validar_id(dados["snapshot_id"])
        esperado = self.paths.raw / scenario_id / snapshot_id / RAW_MANIFEST_FILENAME
        if arquivo != esperado:
            raise CatalogError(f"Manifesto RAW incompatível com o cenário e snapshot: {arquivo}.")
        return arquivo, dados

    def registrar_snapshot(self, caminho):
        arquivo, dados = self.ler_snapshot(caminho)
        scenario_id, snapshot_id = dados["scenario_id"], dados["snapshot_id"]
        pai = dados.get("parent_snapshot_id")
        if pai is not None:
            validar_id(pai)
            if pai == snapshot_id:
                raise CatalogError("O snapshot não pode ser seu próprio pai.")
        caminho_relativo = self.caminho_relativo(arquivo)
        metadados = dados | {"financial_horizon": ler_horizonte_financeiro(dados).serializar()}
        with self.conexao() as conexao:
            conexao.execute("INSERT OR IGNORE INTO scenarios VALUES (?)", (scenario_id,))
            cursor = conexao.execute(
                """INSERT INTO snapshots VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (scenario_id, snapshot_id) DO UPDATE SET metadata = excluded.metadata
                WHERE snapshots.manifest_path = excluded.manifest_path
                    AND snapshots.metadata = excluded.metadata""",
                (scenario_id, snapshot_id, pai, date.fromisoformat(dados["as_of_date"]).isoformat(),
                 caminho_relativo, json_canonico(metadados)),
            )
            if not cursor.rowcount:
                raise CatalogError(f"Conflito no snapshot {scenario_id}/{snapshot_id}.")
        return scenario_id, snapshot_id

    def _registro_snapshot(self, scenario_id, snapshot_id):
        with self.conexao() as conexao:
            return conexao.execute(
                "SELECT * FROM snapshots WHERE scenario_id = ? AND snapshot_id = ?",
                (validar_id(scenario_id), validar_id(snapshot_id)),
            ).fetchone()

    def snapshot(self, scenario_id, snapshot_id):
        registro = self._registro_snapshot(scenario_id, snapshot_id)
        if registro is None:
            raise CatalogError(f"Snapshot desconhecido: {scenario_id}/{snapshot_id}.")
        caminho, dados = self.ler_snapshot(
            self.resolver_caminho(registro["manifest_path"]), validar_hash=False,
        )
        metadados = json.loads(registro["metadata"])
        if dados | {"financial_horizon": ler_horizonte_financeiro(dados).serializar()} != metadados:
            raise CatalogError(f"Manifesto RAW alterado desde o registro: {caminho}.")
        return dict(registro) | {"manifest_path": caminho, "metadata": metadados}

    def _ler_etl(self, caminho, *, importar_snapshot=False, verificar_raw=True):
        arquivo = self.resolver_caminho(caminho, base=self.paths.curated)
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
        run_id = validar_id(dados["pipeline_run_id"])
        if arquivo != self.paths.curated / run_id / ETL_MANIFEST_FILENAME:
            raise CatalogError(f"Manifesto ETL incompatível com a execução: {arquivo}.")
        scenario_id = validar_id(dados["scenario_id"])
        snapshot_id = validar_id(dados["source_snapshot_id"])
        origem = self._referencia_legada(dados["raw_manifest"])
        esperado = self.paths.raw / scenario_id / snapshot_id / RAW_MANIFEST_FILENAME
        if origem != esperado:
            raise CatalogError(f"Linhagem RAW divergente no ETL {run_id}.")
        registro = self._registro_snapshot(scenario_id, snapshot_id)
        if importar_snapshot and registro is None:
            self.registrar_snapshot(origem)
            registro = self._registro_snapshot(scenario_id, snapshot_id)
        if registro is None:
            raise CatalogError(f"Snapshot desconhecido: {scenario_id}/{snapshot_id}.")
        if verificar_raw:
            self.snapshot(scenario_id, snapshot_id)
        if (
            dados["as_of_date"] != registro["as_of_date"]
            or origem != self.resolver_caminho(registro["manifest_path"])
        ):
            raise CatalogError(f"Linhagem RAW divergente no ETL {run_id}.")
        for camada in ("staging", "curated"):
            pasta = self._referencia_legada(dados["directories"][camada])
            if pasta != getattr(self.paths, camada) / run_id:
                raise CatalogError(f"Diretório de {camada} incompatível com o ETL {run_id}.")
        for nome in ARTEFATOS_CURATED:
            artefato = nome_artefato_curated(nome, snapshot_id)
            self.resolver_caminho(artefato, base=arquivo.parent)
        if not isinstance(dados["curated"]["quality"]["quality_passed"], bool):
            raise CatalogError(f"Resultado de qualidade inválido no ETL {run_id}.")
        return arquivo, dados

    def registrar_etl(self, caminho, *, importar_snapshot=False, verificar_raw=True):
        arquivo, dados = self._ler_etl(
            caminho, importar_snapshot=importar_snapshot, verificar_raw=verificar_raw,
        )
        run_id = dados["pipeline_run_id"]
        with self.conexao() as conexao:
            cursor = conexao.execute(
                """INSERT INTO etl_runs VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (pipeline_run_id) DO UPDATE SET manifest_path = excluded.manifest_path
                WHERE etl_runs.scenario_id = excluded.scenario_id
                    AND etl_runs.snapshot_id = excluded.snapshot_id
                    AND etl_runs.manifest_path = excluded.manifest_path
                    AND etl_runs.quality_passed = excluded.quality_passed""",
                (run_id, dados["scenario_id"], dados["source_snapshot_id"],
                 self.caminho_relativo(arquivo), dados["curated"]["quality"]["quality_passed"]),
            )
            if not cursor.rowcount:
                raise CatalogError(f"Conflito na execução ETL {run_id}.")
        return run_id

    def etl(self, pipeline_run_id, *, verificar_raw=True):
        with self.conexao() as conexao:
            registro = conexao.execute(
                "SELECT * FROM etl_runs WHERE pipeline_run_id = ?", (validar_id(pipeline_run_id),),
            ).fetchone()
        if registro is None:
            raise CatalogError(f"Execução ETL desconhecida: {pipeline_run_id}.")
        caminho, dados = self._ler_etl(
            self.resolver_caminho(registro["manifest_path"]), verificar_raw=verificar_raw,
        )
        if (
            dados["scenario_id"] != registro["scenario_id"]
            or dados["source_snapshot_id"] != registro["snapshot_id"]
            or dados["curated"]["quality"]["quality_passed"] != registro["quality_passed"]
        ):
            raise CatalogError(f"Linhagem ou resultado de qualidade alterado no ETL {pipeline_run_id}.")
        return dict(registro) | {"manifest_path": caminho, "as_of_date": dados["as_of_date"]}

    def destino_publicado(self, caminho):
        with self.conexao() as conexao:
            return conexao.execute(
                "SELECT 1 FROM publications WHERE database_path = ?", (self.caminho_relativo(caminho),),
            ).fetchone() is not None

    def registrar_publicacao(self, pipeline_run_id, caminho, *, promover=False):
        import duckdb

        from .analytics.analytics_framework import AnalyticsContractError, carregar_entrada
        from .analytics.publication import (
            caminho_manifesto_analytics,
            ler_manifesto_analytics,
            validar_banco,
            validar_manifesto_aprovado,
        )

        etl = self.etl(pipeline_run_id, verificar_raw=False)
        if not etl["quality_passed"]:
            raise CatalogError(f"ETL {pipeline_run_id} reprovado no quality gate.")
        entrada = carregar_entrada(etl["manifest_path"])
        arquivo = self.resolver_caminho(caminho)
        if not arquivo.is_file():
            raise CatalogError(f"DuckDB não encontrado: {arquivo}.")
        caminho_manifesto = self.resolver_caminho(caminho_manifesto_analytics(arquivo))
        dados = ler_manifesto_analytics(caminho_manifesto) or {}
        relativo = self.caminho_relativo(arquivo)
        versionada = "publication_version" in dados
        if promover and not versionada:
            raise CatalogError("A promoção exige um manifesto de publicação aprovado.")
        publication_id = (
            validar_id(dados.get("publication_id")) if versionada
            else uuid5(NAMESPACE_URL, f"{pipeline_run_id}:{relativo}").hex
        )
        try:
            validar_banco(arquivo, entrada, completo=versionada, resolver=self._referencia_legada)
            if versionada:
                validar_manifesto_aprovado(dados, arquivo, entrada)
        except (AnalyticsContractError, duckdb.Error) as erro:
            raise CatalogError(f"Não foi possível validar o DuckDB {arquivo}: {erro}.") from erro
        with self.conexao() as conexao:
            cursor = conexao.execute(
                """INSERT INTO publications VALUES (?, ?, ?)
                ON CONFLICT (database_path) DO UPDATE SET database_path = excluded.database_path
                WHERE publications.publication_id = excluded.publication_id""",
                (publication_id, pipeline_run_id, relativo),
            )
            if not cursor.rowcount:
                raise CatalogError(f"Publicação conflitante: {arquivo}.")
            if promover:
                conexao.execute(
                    """INSERT INTO active_publication VALUES (1, ?)
                    ON CONFLICT (singleton) DO UPDATE SET publication_id = excluded.publication_id""",
                    (publication_id,),
                )
        return publication_id

    def publicacao(self, publication_id):
        from .analytics.publication import caminho_manifesto_analytics

        with self.conexao() as conexao:
            registro = conexao.execute(
                "SELECT * FROM publications WHERE publication_id = ?", (publication_id,),
            ).fetchone()
        if registro is None:
            raise CatalogError(f"Publicação desconhecida: {publication_id}.")
        caminho = self.resolver_caminho(registro["database_path"])
        if not caminho.is_file():
            raise CatalogError(f"DuckDB não encontrado: {caminho}.")
        etl = self.etl(registro["pipeline_run_id"], verificar_raw=False)
        manifesto = self.resolver_caminho(caminho_manifesto_analytics(caminho))
        return dict(registro) | {
            "database_path": caminho, "manifest_path": manifesto if manifesto.is_file() else None,
            "etl": etl,
        }

    def id_publicacao_ativa(self):
        with self.conexao() as conexao:
            tabela = conexao.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'active_publication'"
            ).fetchone()
            registro = conexao.execute(
                "SELECT publication_id FROM active_publication WHERE singleton = 1"
            ).fetchone() if tabela is not None else None
        return registro["publication_id"] if registro is not None else None

    def publicacao_ativa(self):
        publication_id = self.id_publicacao_ativa()
        if publication_id is None:
            raise CatalogError("Nenhuma publicação foi promovida.")
        return self.publicacao(publication_id)

    @contextmanager
    def conectar_publicacao(self, publication_id=None):
        import duckdb

        publicacao = self.publicacao_ativa() if publication_id is None else self.publicacao(publication_id)
        with duckdb.connect(str(publicacao["database_path"]), read_only=True) as conexao:
            yield conexao

    def cenarios(self):
        with self.conexao() as conexao:
            registros = conexao.execute("SELECT scenario_id FROM scenarios ORDER BY scenario_id")
            return [registro["scenario_id"] for registro in registros]

    def snapshots(self, scenario_id):
        with self.conexao() as conexao:
            registros = conexao.execute(
                """SELECT snapshot_id FROM snapshots WHERE scenario_id = ?
                ORDER BY as_of_date DESC, snapshot_id""", (validar_id(scenario_id),),
            ).fetchall()
        return [self.snapshot(scenario_id, registro["snapshot_id"]) for registro in registros]

    def estado_dos_snapshots(self, scenario_id):
        """Resume o processamento de cada snapshot no cenário selecionado."""
        snapshots = self.snapshots(scenario_id)
        with self.conexao() as conexao:
            execucoes = conexao.execute(
                """SELECT snapshot_id, max(quality_passed) AS approved
                   FROM etl_runs WHERE scenario_id = ? GROUP BY snapshot_id""", (scenario_id,),
            ).fetchall()
            publicacoes = conexao.execute(
                """SELECT e.snapshot_id, p.publication_id, p.database_path,
                          p.publication_id = (SELECT publication_id FROM active_publication) AS active
                   FROM publications p JOIN etl_runs e USING (pipeline_run_id)
                   WHERE e.scenario_id = ? ORDER BY active DESC, p.rowid DESC""", (scenario_id,),
            ).fetchall()
        estados = {registro["snapshot_id"]: registro["approved"] for registro in execucoes}
        aprovadas = {}
        for registro in publicacoes:
            if self.resolver_caminho(registro["database_path"]).is_file():
                aprovadas.setdefault(registro["snapshot_id"], registro)
        resultado = []
        for snapshot in snapshots:
            snapshot_id = snapshot["snapshot_id"]
            metadados = snapshot["metadata"]
            publicacao = aprovadas.get(snapshot_id)
            status = {
                None: "unprocessed", 0: "quality_failed", 1: "processed",
            }[estados.get(snapshot_id)]
            resultado.append({
                "scenario_id": scenario_id, "snapshot_id": snapshot_id,
                "parent_snapshot_id": snapshot["parent_snapshot_id"],
                "as_of_date": snapshot["as_of_date"], "seed": metadados.get("parameters", {}).get("seed"),
                "row_counts": {nome: fonte.get("row_count") for nome, fonte in metadados["sources"].items()},
                "status": "published" if publicacao is not None else status,
                "publication_id": publicacao["publication_id"] if publicacao is not None else None,
                "active": bool(publicacao["active"]) if publicacao is not None else False,
            })
        return resultado

    def publicacoes(self, scenario_id):
        with self.conexao() as conexao:
            registros = conexao.execute(
                """SELECT publication_id FROM publications JOIN etl_runs USING (pipeline_run_id)
                WHERE scenario_id = ? ORDER BY publication_id""", (validar_id(scenario_id),),
            ).fetchall()
        return [self.publicacao(registro["publication_id"]) for registro in registros]

    def importar_manifestos(self):
        from .analytics.publication import caminho_manifesto_analytics, ler_manifesto_analytics

        resultado = {"snapshots": [], "etl_runs": [], "publications": [], "errors": []}
        for caminho in sorted(self.paths.raw.glob(f"*/*/{RAW_MANIFEST_FILENAME}")):
            try:
                resultado["snapshots"].append(self.registrar_snapshot(caminho))
            except (ValueError, OSError, KeyError, TypeError) as erro:
                resultado["errors"].append({"path": str(caminho), "error": str(erro)})
        for caminho in sorted(self.paths.curated.glob(f"*/{ETL_MANIFEST_FILENAME}")):
            try:
                run_id = self.registrar_etl(caminho)
                resultado["etl_runs"].append(run_id)
            except (ValueError, OSError, KeyError, TypeError) as erro:
                resultado["errors"].append({"path": str(caminho), "error": str(erro)})
        for caminho in sorted(self.paths.analytics.glob("*/contract_analytics.duckdb")):
            try:
                manifesto = self.resolver_caminho(caminho_manifesto_analytics(caminho))
                dados = ler_manifesto_analytics(manifesto) or {}
                run_id = dados.get("pipeline_run_id", caminho.parent.name)
                resultado["publications"].append(self.registrar_publicacao(run_id, caminho))
            except (ValueError, OSError, KeyError, TypeError) as erro:
                resultado["errors"].append({"path": str(caminho), "error": str(erro)})
        return resultado
