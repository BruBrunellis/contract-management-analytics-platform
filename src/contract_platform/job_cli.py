"""Consulta a fila, importa manifestos e inicia o executor local."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from time import sleep

from .catalog import CatalogError
from .job_operations import executar_operacao
from .jobs import ESTADOS_FINAIS, JobQueue


def argumentos_de_submissao(parser):
    parser.add_argument("--idempotency-key", help="Reutiliza o job em uma nova submissão idêntica.")


def entrada_raw(parser, argumentos, campo_manifesto):
    manifesto = getattr(argumentos, campo_manifesto)
    scenario_id, snapshot_id = argumentos.scenario_id, argumentos.snapshot_id
    if manifesto and not (scenario_id or snapshot_id):
        return {"raw_manifest_path": str(Path(manifesto).absolute())}
    if not manifesto and scenario_id and snapshot_id:
        return {"scenario_id": scenario_id, "snapshot_id": snapshot_id}
    parser.error(f"Informe --{campo_manifesto.replace('_', '-')} ou --scenario-id com --snapshot-id.")


def comando_executor(job_id=None, *, continuo=False):
    comando = [sys.executable]
    if sys.flags.isolated:
        comando.append("-I")
    comando.extend(["-X", "utf8", "-m", "contract_platform.job_cli", "worker"])
    if continuo:
        comando.append("--poll")
    elif job_id is not None:
        comando.extend(["--until", job_id])
    return comando


def executar_no_terminal(operacao, *, parametros=None, entradas=None, chave=None):
    fila = JobQueue()
    try:
        job_id = fila.submeter(operacao, parametros=parametros, entradas=entradas, chave=chave)
    except CatalogError as erro:
        raise SystemExit(str(erro)) from erro
    print(f"Job: {job_id}", file=sys.stderr, flush=True)
    job = fila.consultar(job_id)
    if job["status"] not in ESTADOS_FINAIS:
        subprocess.run(comando_executor(job_id), check=True)
        job = fila.consultar(job_id)
    if job["status"] != "succeeded":
        raise SystemExit(f"Job {job_id} ({job['status']}) — {job['error']['message']}")
    return {
        chave: fila.catalogo.resolver_caminho(valor) if chave.endswith("_path") else valor
        for chave, valor in job["outputs"].items()
    }


def _executar_worker(fila, job_id, *, continuo=False):
    def executar(job):
        executar_operacao(fila, job)

    if job_id is None and not continuo:
        fila.processar_proximo(executar)
        return
    while continuo or fila.consultar(job_id)["status"] not in ESTADOS_FINAIS:
        if fila.processar_proximo(executar, ate_job_id=job_id) is None:
            sleep(0.2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    comandos = parser.add_subparsers(dest="comando", required=True)
    consulta = comandos.add_parser("status", help="Consulta os detalhes de um job.")
    consulta.add_argument("job_id")
    comandos.add_parser("list", help="Lista os jobs cadastrados.")
    importar = comandos.add_parser("import", help="Importa os manifestos na raiz configurada.")
    argumentos_de_submissao(importar)
    worker = comandos.add_parser("worker", help="Processa um job ou espera pelo ID solicitado.")
    modo = worker.add_mutually_exclusive_group()
    modo.add_argument("--until", metavar="JOB_ID")
    modo.add_argument("--poll", action="store_true", help="Atende continuamente a fila local.")
    args = parser.parse_args()
    try:
        if args.comando == "import":
            resultado = executar_no_terminal("import", chave=args.idempotency_key)
        else:
            fila = JobQueue()
            if args.comando == "worker":
                _executar_worker(fila, args.until, continuo=args.poll)
                return
            resultado = fila.consultar(args.job_id) if args.comando == "status" else fila.listar()
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    except CatalogError as erro:
        parser.error(str(erro))


if __name__ == "__main__":
    main()
