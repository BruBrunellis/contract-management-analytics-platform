"""Executa STAGING e CURATED a partir de um manifesto RAW explícito."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from .catalog import validar_id
from .config import TIMEZONE, DataPaths, data_paths
from .contracts import ETL_MANIFEST_FILENAME
from .curated.reconciliacoes_curated import CuratedQualityError
from .etl_steps import ETAPAS, ContextoETL, dependencias, ordenar_etapas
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


def _manifesto_etl(caso, resultados):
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
    arquivo_manifesto.parent.mkdir(parents=True, exist_ok=True)
    arquivo_manifesto.write_text(json.dumps(manifesto, ensure_ascii=False, indent=2), encoding="utf-8")
    if not qualidade["quality_passed"]:
        entidades = ", ".join(qualidade["failed_entities"])
        raise CuratedQualityError(
            f"Quality gate reprovado para {caso.pipeline_run_id}: {entidades}."
        )
    return {"arquivo_manifesto": arquivo_manifesto, "manifesto": manifesto}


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
):
    """Executa um ETL completo ou o recorte necessário para as etapas solicitadas."""
    caso = preparar_etl(
        caminho_manifesto, data_dir=data_dir, staging_root=staging_root, curated_root=curated_root,
        pipeline_run_id=pipeline_run_id, min_curated_match_rate=min_curated_match_rate,
        financial_reconciliation_tolerance=financial_reconciliation_tolerance,
    )
    ordem = ordenar_etapas(etapas, dependencias())
    if caso.staging.exists() or caso.curated.exists():
        raise FileExistsError(f"pipeline_run_id já possui artefatos: {caso.pipeline_run_id}.")
    resultados = {}
    for nome in ordem:
        dados = ETAPAS[nome].executar(caso)["manifesto"]
        if nome != "quality":
            dados.update(source_snapshot_id=caso.snapshot_id, pipeline_run_id=caso.pipeline_run_id)
        resultados[nome] = dados
    if "quality" in resultados:
        return _manifesto_etl(caso, resultados)
    return {"arquivo_manifesto": None, "manifesto": None, "etapas": resultados}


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
