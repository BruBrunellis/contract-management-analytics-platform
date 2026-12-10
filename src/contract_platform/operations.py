"""Fachada compartilhada para submeter e consultar operações da plataforma."""

import os
import platform
import sqlite3
from datetime import date
from importlib.metadata import PackageNotFoundError, version

from .analytics.resources import SQL_DIR, arquivos_sql
from .catalog import Catalog, CatalogError, validar_id
from .config import TIMEZONE, parametros_config
from .etl_manifests import planejar
from .etl_steps import dependencias, ordenar_etapas
from .generate_raw import validar_config as validar_geracao
from .jobs import JobQueue
from .run_etl import preparar_etl
from .update_raw import validar_config as validar_atualizacao


def diagnosticar(root=None):
    catalogo = Catalog(root, somente_leitura=True)
    bibliotecas = {}
    for nome in ("contract-platform", "duckdb", "pandas", "pyarrow"):
        try:
            bibliotecas[nome] = version(nome)
        except PackageNotFoundError:
            bibliotecas[nome] = None
    ativa = None
    if catalogo.database.is_file():
        try:
            publicacao_id = catalogo.id_publicacao_ativa()
            if publicacao_id is not None:
                ativa = catalogo.publicacao(publicacao_id)["publication_id"]
        except (CatalogError, OSError, sqlite3.Error) as erro:
            ativa = {"error": str(erro)}
    raiz = catalogo.paths.root
    pasta_existente = next((pasta for pasta in (raiz, *raiz.parents) if pasta.is_dir()), raiz)
    return {
        "python": platform.python_version(), "platform": platform.system(),
        "timezone": str(TIMEZONE), "data_root": str(raiz), "data_root_exists": raiz.is_dir(),
        "data_root_writable": os.access(pasta_existente, os.W_OK), "catalog": str(catalogo.database),
        "catalog_exists": catalogo.database.is_file(), "packages": bibliotecas,
        "analytics_sql_files": len(arquivos_sql(SQL_DIR)), "active_publication": ativa,
    }


class Operacoes:
    """Submete jobs e fornece consultas para o terminal e a futura API."""

    def __init__(self, fila=None):
        self.fila = JobQueue() if fila is None else fila
        self.catalogo = self.fila.catalogo

    def cenarios(self):
        return self.catalogo.cenarios()

    def snapshots(self, scenario_id):
        return self.catalogo.estado_dos_snapshots(scenario_id)

    def jobs(self):
        return self.fila.listar()

    def job(self, job_id):
        return self.fila.consultar(job_id)

    def _entrada(self, scenario_id, snapshot_id):
        snapshot = self.catalogo.snapshot(scenario_id, snapshot_id)
        return {"scenario_id": scenario_id, "snapshot_id": snapshot_id}, snapshot

    def criar(self, config, *, processar=False, chave=None):
        validar_id(config.scenario_id)
        validar_geracao(config)
        return self.fila.submeter(
            "operate_platform", chave=chave,
            parametros={"action": "create_dashboard" if processar else "create",
                        "config": parametros_config(config)},
        )

    def atualizar(self, scenario_id, snapshot_id, config, *, processar=False, chave=None):
        entrada, snapshot = self._entrada(scenario_id, snapshot_id)
        validar_atualizacao(config, date.fromisoformat(snapshot["as_of_date"]))
        parametros = parametros_config(config)
        if processar:
            return self.fila.submeter(
                "operate_platform", entradas=entrada, chave=chave,
                parametros={"action": "update_dashboard", "config": parametros},
            )
        return self.fila.submeter("update_raw", entradas=entrada, parametros=parametros, chave=chave)

    def processar(self, scenario_id, snapshot_id, *, chave=None):
        entrada, _ = self._entrada(scenario_id, snapshot_id)
        return self.fila.submeter(
            "operate_platform", entradas=entrada, parametros={"action": "process"}, chave=chave,
        )

    def planejar_etapas(self, scenario_id, snapshot_id, etapas, *, reusar_execucao=None):
        _, snapshot = self._entrada(scenario_id, snapshot_id)
        caso = preparar_etl(snapshot["manifest_path"], data_dir=self.catalogo.paths.root)
        return planejar(caso, etapas, reusar_execucao).descrever()

    def executar_etapas(self, scenario_id, snapshot_id, etapas, *, reusar_execucao=None,
                        fingerprint_esperado=None, chave=None):
        entrada, _ = self._entrada(scenario_id, snapshot_id)
        etapas = tuple(dict.fromkeys(etapas))
        if not etapas:
            raise ValueError("Informe pelo menos uma etapa.")
        ordenar_etapas(etapas, dependencias())
        if reusar_execucao is not None:
            validar_id(reusar_execucao)
        return self.fila.submeter(
            "run_etl", entradas=entrada, chave=chave,
            parametros={"etapas": etapas, "reusar_execucao": reusar_execucao,
                        "fingerprint_esperado": fingerprint_esperado},
        )

    def importar(self, *, chave=None):
        return self.fila.submeter("import", chave=chave)
