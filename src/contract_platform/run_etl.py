"""Executa STAGING e CURATED a partir de um manifesto RAW explícito."""

from __future__ import annotations

import argparse
import json
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

from .catalog import Catalog, validar_id
from .config import TIMEZONE, DataPaths, data_paths
from .contracts import ETL_MANIFEST_FILENAME, ETL_MANIFEST_VERSION
from .curated.reconciliacoes_curated import CuratedQualityError
from .etl_manifests import (
    PLANO_FILENAME,
    VERSAO_ETAPA,
    configuracao,
    gravar_json,
    hashes_artefatos,
    identidade,
    manifesto_etapa,
    planejar,
    reutilizar,
)
from .etl_steps import ETAPAS, ContextoETL
from .financial_horizon import VERSAO_FINANCEIRA, VERSAO_FINANCEIRA_LEGADA, ler_horizonte_financeiro
from .raw_snapshot_framework import carregar_manifesto


def novo_pipeline_run_id(snapshot_id):
    return f"{snapshot_id}_etl_{datetime.now(TIMEZONE).strftime('%Y%m%d_%H%M%S')}"


def preparar_etl(
    caminho_manifesto,
    *,
    data_dir=None,
    staging_root=None,
    curated_root=None,
    pipeline_run_id=None,
    min_curated_match_rate=0.95,
    financial_reconciliation_tolerance=0.0,
):
    """Carrega as entradas e resolve os diretórios de uma execução isolada."""
    caminho_manifesto = Path(caminho_manifesto).resolve()
    raw_manifest = carregar_manifesto(caminho_manifesto)
    snapshot_id = validar_id(raw_manifest["snapshot_id"])
    pipeline_run_id = validar_id(pipeline_run_id or novo_pipeline_run_id(snapshot_id))
    if staging_root is None or curated_root is None:
        paths = DataPaths(Path(data_dir).resolve()) if data_dir is not None else data_paths()
        staging_root = staging_root if staging_root is not None else paths.staging
        curated_root = curated_root if curated_root is not None else paths.curated
    return ContextoETL(
        caminho_manifesto, raw_manifest, ler_horizonte_financeiro(raw_manifest), pipeline_run_id,
        Path(staging_root).resolve() / pipeline_run_id,
        Path(curated_root).resolve() / pipeline_run_id,
        min_curated_match_rate, financial_reconciliation_tolerance,
    )


def _manifesto_etl(caso, resultados, saidas):
    qualidade = resultados["quality"]
    manifesto = {
        "etl_manifest_version": ETL_MANIFEST_VERSION,
        "pipeline_run_id": caso.pipeline_run_id,
        "source_snapshot_id": caso.snapshot_id,
        "scenario_id": caso.raw["scenario_id"],
        "raw_manifest": str(caso.manifesto_raw),
        "as_of_date": caso.raw["as_of_date"],
        "financial_contract_version": VERSAO_FINANCEIRA,
        "source_financial_contract_version": caso.raw.get(
            "financial_contract_version", VERSAO_FINANCEIRA_LEGADA
        ),
        "financial_horizon": caso.horizonte.serializar(),
        "latest_financial_period_end_date": (
            resultados["curated_financeiro_fornecedores"]["latest_financial_period_end_date"]
        ),
        "directories": {"staging": str(caso.staging), "curated": str(caso.curated)},
        "curated_artifact_sha256": {
            caso.caminho(nome).name: hash_arquivo for nome, hash_arquivo in saidas.items()
            if nome.startswith("curated/") and not nome.startswith("curated/exceptions/")
        },
        "staging": {
            nome.removeprefix("stg_"): dados
            for nome, dados in resultados.items() if nome.startswith("stg_")
        },
        "curated": {
            nome.removeprefix("curated_"): dados
            for nome, dados in resultados.items() if nome.startswith("curated_") or nome == "quality"
        },
    }
    arquivo_manifesto = caso.curated / ETL_MANIFEST_FILENAME
    gravar_json(arquivo_manifesto, manifesto)
    if not qualidade["quality_passed"]:
        entidades = ", ".join(qualidade["failed_entities"])
        raise CuratedQualityError(
            f"Quality gate reprovado para {caso.pipeline_run_id}: {entidades}."
        )
    return {"arquivo_manifesto": arquivo_manifesto, "manifesto": manifesto}


def _executar_etapa(caso, plano, passo, hashes_esperados):
    etapa = ETAPAS[passo.nome]
    registro = plano.entrada | {
        "manifest_version": VERSAO_ETAPA,
        "stage": passo.nome,
        "pipeline_run_id": caso.pipeline_run_id,
        "code_sha256": plano.codigo,
        "configuration": configuracao(caso, passo.nome),
        "origin": passo.descrever()["origin"],
        "inputs": {},
        "outputs": {},
    }
    arquivo = manifesto_etapa(caso, passo.nome)
    try:
        registro["inputs"] = hashes_artefatos(caso, etapa.entradas)
        for nome, hash_arquivo in registro["inputs"].items():
            if hash_arquivo != hashes_esperados[nome]:
                raise ValueError(f"Hash da entrada {nome} divergiu em {passo.nome}.")
        if passo.reuso is None:
            dados = etapa.executar(caso)["manifesto"]
        else:
            dados = reutilizar(caso, passo, registro["inputs"])
        saidas = hashes_artefatos(caso, etapa.saidas)
        if passo.reuso is not None and passo.reuso.manifesto["outputs"] != saidas:
            raise ValueError(f"As saídas de {passo.nome} mudaram após o planejamento.")
    except Exception as erro:
        registro.update(status="failed", error={"type": type(erro).__name__, "message": str(erro)})
        try:
            gravar_json(arquivo, registro)
        except OSError as erro_evidencia:
            erro.add_note(f"Não foi possível gravar o manifesto da etapa: {erro_evidencia}")
        raise
    dados.update(source_snapshot_id=caso.snapshot_id, pipeline_run_id=caso.pipeline_run_id)
    aprovado = passo.nome != "quality" or dados["quality_passed"]
    registro.update(status="succeeded" if aprovado else "failed", outputs=saidas, summary=dados)
    gravar_json(arquivo, registro)
    return dados, saidas


def validar_previa(plano, fingerprint_esperado):
    dados_plano = plano.descrever()
    if fingerprint_esperado is not None and fingerprint_esperado != dados_plano["fingerprint"]:
        raise ValueError("O plano mudou desde a prévia. Consulte a prévia novamente.")
    return dados_plano


def executar_plano(caso, plano, *, fingerprint_esperado=None, observar=None):
    dados_plano = validar_previa(plano, fingerprint_esperado)
    if identidade(caso) != plano.entrada or configuracao(caso, "quality") != plano.configuracao:
        raise ValueError("Snapshot RAW ou configuração mudou após o planejamento.")
    if caso.staging.exists() or caso.curated.exists():
        raise FileExistsError(f"pipeline_run_id já possui artefatos: {caso.pipeline_run_id}.")
    caso.curated.mkdir(parents=True)
    arquivo_plano = caso.curated / PLANO_FILENAME
    gravar_json(arquivo_plano, dados_plano | {"pipeline_run_id": caso.pipeline_run_id})
    resultados = {}
    hashes_esperados = {f"raw/{nome}": dados["sha256"] for nome, dados in caso.raw["sources"].items()}
    resultado = {"arquivo_manifesto": None, "manifesto": None}
    for passo in plano.passos:
        contexto = observar(passo, arquivo_plano) if observar else nullcontext()
        with contexto:
            resultados[passo.nome], arquivos = _executar_etapa(caso, plano, passo, hashes_esperados)
            hashes_esperados.update(arquivos)
            if passo.nome == "quality" and resultados.keys() >= ETAPAS.keys():
                resultado = _manifesto_etl(caso, resultados, hashes_esperados)
    return resultado | {"arquivo_plano": arquivo_plano, "etapas": resultados}


def executar_etl(
    caminho_manifesto,
    *,
    data_dir=None,
    staging_root=None,
    curated_root=None,
    pipeline_run_id=None,
    min_curated_match_rate=0.95,
    financial_reconciliation_tolerance=0.0,
    etapas=("quality",),
    reusar_execucao=None,
    fingerprint_esperado=None,
):
    """Executa um ETL completo ou o recorte necessário para as etapas solicitadas."""
    caso = preparar_etl(
        caminho_manifesto, data_dir=data_dir, staging_root=staging_root, curated_root=curated_root,
        pipeline_run_id=pipeline_run_id, min_curated_match_rate=min_curated_match_rate,
        financial_reconciliation_tolerance=financial_reconciliation_tolerance,
    )
    plano = planejar(caso, etapas, reusar_execucao)
    return executar_plano(caso, plano, fingerprint_esperado=fingerprint_esperado)


def main():
    from .job_cli import argumentos_de_submissao, entrada_raw, executar_no_terminal

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-manifest")
    parser.add_argument("--scenario-id")
    parser.add_argument("--snapshot-id")
    parser.add_argument("--pipeline-run-id")
    parser.add_argument("--stage", action="append", choices=ETAPAS, help="Etapa alvo. Pode ser repetida.")
    parser.add_argument("--reuse-run-id", help="Execução para reaproveitar pré-requisitos verificados.")
    consulta = parser.add_mutually_exclusive_group()
    consulta.add_argument("--plan", action="store_true", help="Mostra o plano em JSON.")
    consulta.add_argument("--expect-plan", metavar="FINGERPRINT", help="Exige o plano mostrado na prévia.")
    argumentos_de_submissao(parser)
    argumentos = parser.parse_args()
    entradas = entrada_raw(parser, argumentos, "raw_manifest")
    etapas = argumentos.stage or ["quality"]
    if argumentos.plan:
        try:
            catalogo = Catalog(somente_leitura=True)
            if "raw_manifest_path" in entradas:
                caminho, _ = catalogo.ler_snapshot(entradas["raw_manifest_path"], validar_hash=False)
            else:
                caminho = catalogo.snapshot(entradas["scenario_id"], entradas["snapshot_id"])["manifest_path"]
            caso = preparar_etl(caminho, data_dir=catalogo.paths.root, pipeline_run_id=argumentos.pipeline_run_id)
            plano = planejar(caso, etapas, argumentos.reuse_run_id)
        except (ValueError, OSError) as erro:
            parser.error(str(erro))
        print(json.dumps(plano.descrever(), ensure_ascii=False, indent=2))
        return
    parametros = {"pipeline_run_id": argumentos.pipeline_run_id}
    opcionais = {"etapas": argumentos.stage, "reusar_execucao": argumentos.reuse_run_id,
                 "fingerprint_esperado": argumentos.expect_plan}
    parametros.update({nome: valor for nome, valor in opcionais.items() if valor is not None})
    saidas = executar_no_terminal(
        "run_etl", parametros=parametros,
        entradas=entradas, chave=argumentos.idempotency_key,
    )
    if "etl_manifest_path" in saidas:
        print(f"Manifesto ETL: {saidas['etl_manifest_path']}")
    else:
        print(f"Plano ETL: {saidas['pipeline_plan_path']}")


if __name__ == "__main__":
    main()
