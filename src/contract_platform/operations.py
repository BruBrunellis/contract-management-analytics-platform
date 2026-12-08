"""Fachada compartilhada para submeter e consultar operações da plataforma."""

from datetime import date

from .catalog import validar_id
from .config import parametros_config
from .etl_manifests import planejar
from .etl_steps import dependencias, ordenar_etapas
from .generate_raw import validar_config as validar_geracao
from .jobs import JobQueue
from .run_etl import preparar_etl
from .update_raw import validar_config as validar_atualizacao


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
