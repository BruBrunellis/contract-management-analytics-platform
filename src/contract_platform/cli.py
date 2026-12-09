"""Entrada principal para operar a plataforma de contratos."""

import argparse
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from time import sleep

from .config import DATA_DIR_ENV, today
from .etl_steps import ETAPAS
from .generate_raw import (
    RawGenerationConfig,
    adicionar_argumentos_financeiros,
    horizonte_dos_argumentos,
)
from .job_cli import argumentos_de_submissao, comando_executor
from .jobs import ESTADOS_FINAIS
from .operations import Operacoes, diagnosticar
from .update_raw import RawUpdateConfig


def _mostrar_progresso(job, vistos):
    for indice, passo in enumerate(job["steps"]):
        atual = (indice, passo["status"])
        if atual not in vistos:
            vistos.add(atual)
            print(f"{passo['stage']}: {passo['status']} ({passo['action']})", file=sys.stderr, flush=True)


def acompanhar(operacoes, job_id):
    print(f"Job: {job_id}", file=sys.stderr, flush=True)
    vistos = set()
    job = operacoes.job(job_id)
    if job["status"] not in ESTADOS_FINAIS:
        env = os.environ | {DATA_DIR_ENV: str(operacoes.catalogo.paths.root)}
        with subprocess.Popen(comando_executor(job_id), env=env, stdout=sys.stderr) as executor:
            try:
                while executor.poll() is None:
                    _mostrar_progresso(operacoes.job(job_id), vistos)
                    sleep(0.2)
            except KeyboardInterrupt:
                executor.terminate()
                raise
        job = operacoes.job(job_id)
        if executor.returncode and job["status"] not in ESTADOS_FINAIS:
            raise RuntimeError(f"Executor encerrou com código {executor.returncode}. Consulte o job {job_id}.")
    _mostrar_progresso(job, vistos)
    if job["status"] != "succeeded":
        etapa = job["stage"] or "submissão"
        erro = job["error"]["message"]
        evidencias = job["steps"][-1]["artifacts"] if job["steps"] else {}
        caminhos = ", ".join(str(caminho) for caminho in evidencias.values())
        detalhe = f" Evidências na raiz de dados: {caminhos}." if caminhos else ""
        raise RuntimeError(f"Job {job_id} ({job['status']}), etapa {etapa}. {erro}{detalhe}")
    return {"job_id": job_id, "status": job["status"], "outputs": job["outputs"]}


def _selecionar_snapshot(parser):
    parser.add_argument("--scenario-id", required=True)
    parser.add_argument("--snapshot-id", required=True)


def criar_parser():
    parser = argparse.ArgumentParser(prog="contract-platform", description=__doc__)
    grupos = parser.add_subparsers(dest="grupo", required=True)
    grupos.add_parser("menu", help="Abre o menu interativo.")
    grupos.add_parser("doctor", help="Diagnostica o ambiente de operação.")
    servidor = grupos.add_parser("serve", help="Inicia a API local.")
    servidor.add_argument("--port", type=int, default=8000)
    servidor.add_argument("--portal-dir", type=Path, help="Diretório do portal compilado.")
    importar = grupos.add_parser("import", help="Registra os manifestos existentes no catálogo.")
    argumentos_de_submissao(importar)

    dados = grupos.add_parser("data", help="Consulta, cria e atualiza cenários RAW.")
    dados_acoes = dados.add_subparsers(dest="acao", required=True)
    listar = dados_acoes.add_parser("list", help="Lista cenários ou snapshots de um cenário.")
    listar.add_argument("--scenario-id")
    criar = dados_acoes.add_parser("create", help="Cria um cenário independente.")
    criar.add_argument("--scenario-id", required=True)
    criar.add_argument("--qtd-empresas", type=int, default=RawGenerationConfig.qtd_empresas)
    criar.add_argument("--seed", type=int)
    criar.add_argument("--as-of", type=date.fromisoformat)
    criar.add_argument("--prepare", action="store_true", help="Executa o ETL e publica o DuckDB.")
    adicionar_argumentos_financeiros(criar)
    argumentos_de_submissao(criar)
    atualizar = dados_acoes.add_parser("update", help="Cria um snapshot filho.")
    _selecionar_snapshot(atualizar)
    atualizar.add_argument("--as-of", type=date.fromisoformat, required=True)
    atualizar.add_argument("--seed", type=int)
    atualizar.add_argument("--process", action="store_true", help="Executa o ETL e publica o DuckDB.")
    argumentos_de_submissao(atualizar)

    pipeline = grupos.add_parser("pipeline", help="Opera sobre um snapshot RAW já cadastrado.")
    pipeline_acoes = pipeline.add_subparsers(dest="acao", required=True)
    processar = pipeline_acoes.add_parser("run", help="Executa o ETL completo e publica o DuckDB.")
    _selecionar_snapshot(processar)
    argumentos_de_submissao(processar)
    parcial = pipeline_acoes.add_parser("stages", help="Planeja ou executa um recorte do ETL.")
    _selecionar_snapshot(parcial)
    parcial.add_argument("--stage", action="append", choices=ETAPAS, required=True)
    parcial.add_argument("--reuse-run-id")
    previa = parcial.add_mutually_exclusive_group()
    previa.add_argument("--plan", action="store_true")
    previa.add_argument("--expect-plan")
    argumentos_de_submissao(parcial)

    jobs = grupos.add_parser("jobs", help="Consulta o histórico de execuções.")
    jobs_acoes = jobs.add_subparsers(dest="acao", required=True)
    jobs_acoes.add_parser("list", help="Lista o histórico de jobs.")
    consultar = jobs_acoes.add_parser("status", help="Mostra etapas e evidências de um job.")
    consultar.add_argument("job_id")
    return parser


def _dados(operacoes, args):
    if args.acao == "list":
        return operacoes.snapshots(args.scenario_id) if args.scenario_id else operacoes.cenarios()
    if args.acao == "create":
        config = RawGenerationConfig(
            scenario_id=args.scenario_id, qtd_empresas=args.qtd_empresas, seed=args.seed,
            data_referencia=args.as_of or today(), horizonte_financeiro=horizonte_dos_argumentos(args),
        )
        job_id = operacoes.criar(config, processar=args.prepare, chave=args.idempotency_key)
    else:
        config = RawUpdateConfig(args.as_of, seed=args.seed)
        job_id = operacoes.atualizar(
            args.scenario_id, args.snapshot_id, config, processar=args.process, chave=args.idempotency_key,
        )
    return acompanhar(operacoes, job_id)


def _pipeline(operacoes, args):
    selecao = (args.scenario_id, args.snapshot_id)
    if args.acao == "run":
        job_id = operacoes.processar(*selecao, chave=args.idempotency_key)
    elif args.plan:
        return operacoes.planejar_etapas(*selecao, args.stage, reusar_execucao=args.reuse_run_id)
    else:
        job_id = operacoes.executar_etapas(
            *selecao, args.stage, reusar_execucao=args.reuse_run_id,
            fingerprint_esperado=args.expect_plan, chave=args.idempotency_key,
        )
    return acompanhar(operacoes, job_id)


def main():
    parser = criar_parser()
    argumentos = parser.parse_args()
    try:
        if argumentos.grupo == "serve":
            from .api.app import servir

            servir(argumentos.port, argumentos.portal_dir)
            return
        if argumentos.grupo == "doctor":
            resultado = diagnosticar()
        else:
            operacoes = Operacoes()
            if argumentos.grupo == "menu":
                from .menu import abrir_menu

                abrir_menu(operacoes, acompanhar, diagnosticar)
                return
            if argumentos.grupo == "data":
                resultado = _dados(operacoes, argumentos)
            elif argumentos.grupo == "pipeline":
                resultado = _pipeline(operacoes, argumentos)
            elif argumentos.grupo == "jobs":
                resultado = operacoes.jobs() if argumentos.acao == "list" else operacoes.job(argumentos.job_id)
            else:
                resultado = acompanhar(operacoes, operacoes.importar(chave=argumentos.idempotency_key))
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    except (ValueError, OSError, RuntimeError) as erro:
        parser.exit(1, f"{erro}\n")
    except KeyboardInterrupt:
        parser.exit(130, "\nOperação interrompida no terminal. Consulte o histórico do job.\n")
