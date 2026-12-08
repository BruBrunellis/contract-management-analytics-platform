"""Fila SQLite persistente, compartilhada pelo terminal e por outros processos."""

from __future__ import annotations

import errno
import json
import os
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

from .catalog import Catalog, CatalogError, json_canonico

OPERACOES = frozenset({
    "generate_raw", "update_raw", "run_etl", "run_pipeline", "build_analytics", "import",
    "operate_platform",
})
ESTADOS_FINAIS = frozenset({"succeeded", "failed", "interrupted"})


class JobConflictError(CatalogError):
    """Chave de idempotência já usada com outra requisição."""



SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    sequence INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL UNIQUE,
    idempotency_key TEXT NOT NULL UNIQUE,
    operation TEXT NOT NULL,
    parameters TEXT NOT NULL,
    inputs TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'interrupted')),
    queued_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    stage TEXT,
    outputs TEXT NOT NULL DEFAULT '{}',
    error TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS jobs_single_running ON jobs (status) WHERE status = 'running';
CREATE INDEX IF NOT EXISTS jobs_queue ON jobs (status, sequence);
CREATE TABLE IF NOT EXISTS job_steps (
    sequence INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs (job_id),
    stage TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed', 'interrupted')),
    artifacts TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS job_steps_job ON job_steps (job_id, sequence);
"""


def _agora():
    return datetime.now(UTC).isoformat()


@contextmanager
def lock_de_escrita(catalogo):
    """Mantém o lock no descritor do processo que escreve. O sistema o solta após uma queda."""
    caminho = catalogo.resolver_caminho(catalogo.paths.operational / "writer.lock",
                                        base=catalogo.paths.operational)
    # O inode precisa ser estável para todos os processos, mesmo quando fica sem dono.
    with caminho.open("a+b") as arquivo:
        arquivo.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(arquivo.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(arquivo.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as erro:
            if erro.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            yield False
        else:
            yield True


class JobQueue:
    def __init__(self, catalogo=None):
        self.catalogo = catalogo if catalogo is not None else Catalog()
        with self.catalogo.conexao() as conexao:
            conexao.executescript(SCHEMA)

    def submeter(self, operacao, *, parametros=None, entradas=None, chave=None):
        if operacao not in OPERACOES:
            raise CatalogError(f"Operação desconhecida: {operacao}.")
        if chave is not None and (not isinstance(chave, str) or not chave.strip()):
            raise CatalogError("Informe uma chave de idempotência não vazia.")
        job_id = uuid4().hex
        chave = chave if chave is not None else job_id
        parametros = json_canonico(parametros if parametros is not None else {})
        entradas = json_canonico(entradas if entradas is not None else {})
        with self.catalogo.conexao() as conexao:
            conexao.execute(
                """INSERT INTO jobs (job_id, idempotency_key, operation, parameters, inputs,
                                     status, queued_at)
                VALUES (?, ?, ?, ?, ?, 'queued', ?) ON CONFLICT (idempotency_key) DO NOTHING""",
                (job_id, chave, operacao, parametros, entradas, _agora()),
            )
            registro = conexao.execute(
                "SELECT * FROM jobs WHERE idempotency_key = ?", (chave,),
            ).fetchone()
            if (registro["operation"], registro["parameters"], registro["inputs"]) != (
                operacao, parametros, entradas,
            ):
                raise JobConflictError("Chave de idempotência já usada com outra operação ou parâmetros.")
        return registro["job_id"]

    def consultar(self, job_id):
        with self.catalogo.conexao() as conexao:
            conexao.execute("BEGIN")
            registro = conexao.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if registro is None:
                raise CatalogError(f"Job desconhecido: {job_id}.")
            etapas = conexao.execute(
                """SELECT stage, status, started_at, finished_at, artifacts FROM job_steps
                WHERE job_id = ? ORDER BY sequence""", (job_id,),
            ).fetchall()
        job = dict(registro)
        for campo in ("parameters", "inputs", "outputs", "error"):
            if job[campo] is not None:
                job[campo] = json.loads(job[campo])
        job["steps"] = []
        for etapa in etapas:
            artefatos = json.loads(etapa["artifacts"])
            acao = artefatos.pop("action", "execute")
            job["steps"].append(dict(etapa) | {"artifacts": artefatos, "action": acao})
        return job

    def listar(self):
        with self.catalogo.conexao() as conexao:
            registros = conexao.execute(
                "SELECT job_id, operation, status, stage, queued_at, finished_at FROM jobs ORDER BY sequence DESC"
            )
            return [dict(registro) for registro in registros]

    def _recuperar_e_retirar(self, ate_job_id):
        agora = _agora()
        erro = json_canonico({"type": "WorkerInterrupted", "message": "Executor interrompido."})
        with self.catalogo.conexao() as conexao:
            conexao.execute(
                "UPDATE job_steps SET status = 'interrupted', finished_at = ? WHERE status = 'running'",
                (agora,),
            )
            conexao.execute(
                """UPDATE jobs SET status = 'interrupted', finished_at = ?, error = ?
                WHERE status = 'running'""", (agora, erro),
            )
            if ate_job_id is not None:
                alvo = conexao.execute(
                    "SELECT status FROM jobs WHERE job_id = ?", (ate_job_id,),
                ).fetchone()
                if alvo is None or alvo["status"] in ESTADOS_FINAIS:
                    return None
            registro = conexao.execute(
                "SELECT job_id FROM jobs WHERE status = 'queued' ORDER BY sequence LIMIT 1",
            ).fetchone()
            if registro is not None:
                conexao.execute(
                    "UPDATE jobs SET status = 'running', started_at = ? WHERE job_id = ?",
                    (agora, registro["job_id"]),
                )
        return registro["job_id"] if registro else None

    @contextmanager
    def etapa(self, job_id, etapa, *, acao="execute", **artefatos):
        artefatos = {nome: self.catalogo.caminho_relativo(caminho)
                     for nome, caminho in artefatos.items()}
        artefatos["action"] = acao
        with self.catalogo.conexao() as conexao:
            conexao.execute("UPDATE jobs SET stage = ? WHERE job_id = ?", (etapa, job_id))
            passo = conexao.execute(
                """INSERT INTO job_steps (job_id, stage, status, started_at, artifacts)
                VALUES (?, ?, 'running', ?, ?)""", (job_id, etapa, _agora(), json_canonico(artefatos)),
            ).lastrowid
        yield
        with self.catalogo.conexao() as conexao:
            conexao.execute(
                "UPDATE job_steps SET status = 'succeeded', finished_at = ? WHERE sequence = ?",
                (_agora(), passo),
            )

    def registrar_saidas(self, job_id, **saidas):
        with self.catalogo.conexao() as conexao:
            conexao.execute("BEGIN IMMEDIATE")
            atual = conexao.execute("SELECT outputs FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            conexao.execute(
                "UPDATE jobs SET outputs = ? WHERE job_id = ?",
                (json_canonico(json.loads(atual["outputs"]) | saidas), job_id),
            )

    def processar_proximo(self, executar, *, ate_job_id=None):
        """Executa até um job. Deve ser chamado no processo de trabalho."""
        with lock_de_escrita(self.catalogo) as livre:
            if not livre:
                return None
            job_id = self._recuperar_e_retirar(ate_job_id)
            if job_id is None:
                return None
            try:
                executar(self.consultar(job_id))
            except Exception as erro:  # noqa: BLE001 - limite do executor, cada falha pertence ao job
                status = "failed"
                detalhe = json_canonico({"type": type(erro).__name__, "message": str(erro)})
            else:
                status, detalhe = "succeeded", None
            agora = _agora()
            with self.catalogo.conexao() as conexao:
                conexao.execute(
                    """UPDATE job_steps SET status = 'failed', finished_at = ?
                    WHERE job_id = ? AND status = 'running'""", (agora, job_id),
                )
                conexao.execute(
                    "UPDATE jobs SET status = ?, finished_at = ?, error = ? WHERE job_id = ?",
                    (status, agora, detalhe, job_id),
                )
            return job_id
