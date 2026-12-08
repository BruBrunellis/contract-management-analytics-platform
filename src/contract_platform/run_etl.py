"""Executa STAGING e CURATED a partir de um manifesto RAW explícito."""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from .catalog import validar_id
from .config import TIMEZONE, DataPaths, data_paths
from .contracts import ETL_MANIFEST_FILENAME
from .curated.reconciliacoes_curated import CuratedQualityError
from .etl_manifests import (
    PLANO_FILENAME,
    VERSAO_ETAPA,
    configuracao,
    gravar_json,
    hashes_artefatos,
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


def _executar_etapa(caso, plano, passo):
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
        if passo.reuso is None:
            dados = etapa.executar(caso)["manifesto"]
        else:
            dados = reutilizar(caso, passo, registro["inputs"])
        saidas = hashes_artefatos(caso, etapa.saidas)
        if passo.reuso is not None and passo.reuso.manifesto["outputs"] != saidas:
            raise ValueError(f"As saídas de {passo.nome} mudaram após o planejamento.")
    except Exception as erro:
        registro.update(status="failed", error={"type": type(erro).__name__, "message": str(erro)})
        gravar_json(arquivo, registro)
        raise
    dados.update(source_snapshot_id=caso.snapshot_id, pipeline_run_id=caso.pipeline_run_id)
    aprovado = passo.nome != "quality" or dados["quality_passed"]
    registro.update(status="succeeded" if aprovado else "failed", outputs=saidas, summary=dados)
    gravar_json(arquivo, registro)
    return dados, saidas


def executar_plano(caso, plano, *, fingerprint_esperado=None):
    dados_plano = plano.descrever()
    if fingerprint_esperado is not None and fingerprint_esperado != dados_plano["fingerprint"]:
        raise ValueError("O plano mudou desde a prévia. Consulte a prévia novamente.")
    if caso.staging.exists() or caso.curated.exists():
        raise FileExistsError(f"pipeline_run_id já possui artefatos: {caso.pipeline_run_id}.")
    caso.curated.mkdir(parents=True)
    arquivo_plano = caso.curated / PLANO_FILENAME
    gravar_json(arquivo_plano, dados_plano | {"pipeline_run_id": caso.pipeline_run_id})
    resultados, saidas = {}, {}
    for passo in plano.passos:
        resultados[passo.nome], arquivos = _executar_etapa(caso, plano, passo)
        saidas.update(arquivos)
    if "quality" in resultados and resultados.keys() >= ETAPAS.keys():
        resultado = _manifesto_etl(caso, resultados, saidas)
    else:
        resultado = {"arquivo_manifesto": None, "manifesto": None}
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
    argumentos_de_submissao(parser)
    argumentos = parser.parse_args()
    saidas = executar_no_terminal(
        "run_etl", parametros={"pipeline_run_id": argumentos.pipeline_run_id},
        entradas=entrada_raw(parser, argumentos, "raw_manifest"), chave=argumentos.idempotency_key,
    )
    print(f"Manifesto ETL: {saidas['etl_manifest_path']}")


if __name__ == "__main__":
    main()
