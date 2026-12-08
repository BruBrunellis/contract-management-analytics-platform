"""Executa STAGING e CURATED a partir de um manifesto RAW explícito."""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path

from .config import TIMEZONE, DataPaths, data_paths
from .contracts import ETL_MANIFEST_FILENAME
from .curated import (
    dim_calendario_categoria,
    dim_contratos_gastos,
    dim_fornecedores,
    fact_fornecedor_financeiro,
    facts_risco_renovacao,
    reconciliacoes_curated,
)
from .financial_horizon import VERSAO_FINANCEIRA, VERSAO_FINANCEIRA_LEGADA, ler_horizonte_financeiro
from .raw_snapshot_framework import carregar_manifesto
from .staging import (
    stg_aditamentos,
    stg_contratos,
    stg_empresas,
    stg_homologacoes_risco,
    stg_pagamentos,
)


def novo_pipeline_run_id(snapshot_id):
    return f"{snapshot_id}_etl_{datetime.now(TIMEZONE).strftime('%Y%m%d_%H%M%S')}"


def registrar_contexto(resultado, source_snapshot_id, pipeline_run_id):
    """Acrescenta o contexto da execução aos manifestos de cada etapa."""
    resultado["manifesto"]["source_snapshot_id"] = source_snapshot_id
    resultado["manifesto"]["pipeline_run_id"] = pipeline_run_id
    return resultado


def executar_etl(
    caminho_manifesto,
    *,
    data_dir=None,
    staging_root=None,
    curated_root=None,
    pipeline_run_id=None,
    min_curated_match_rate=0.95,
    financial_reconciliation_tolerance=0.0,
):
    """Materializa um processamento isolado a partir das fontes do manifesto."""
    caminho_manifesto = Path(caminho_manifesto).resolve()
    raw_manifest = carregar_manifesto(caminho_manifesto)
    horizonte = ler_horizonte_financeiro(raw_manifest)
    snapshot_id = raw_manifest["snapshot_id"]
    pipeline_run_id = pipeline_run_id or novo_pipeline_run_id(snapshot_id)
    if staging_root is None or curated_root is None:
        paths = DataPaths(Path(data_dir).resolve()) if data_dir is not None else data_paths()
        staging_root = staging_root if staging_root is not None else paths.staging
        curated_root = curated_root if curated_root is not None else paths.curated
    staging_root = Path(staging_root).resolve()
    curated_root = Path(curated_root).resolve()
    staging_dir = staging_root / pipeline_run_id
    staging_exceptions_dir = staging_dir / "exceptions"
    curated_dir = curated_root / pipeline_run_id
    curated_exceptions_dir = curated_dir / "exceptions"
    if staging_dir.exists() or curated_dir.exists():
        raise FileExistsError(f"pipeline_run_id já possui artefatos: {pipeline_run_id}.")
    fontes = {
        nome: caminho_manifesto.parent / metadados["path"]
        for nome, metadados in raw_manifest["sources"].items()
    }
    data_referencia = date.fromisoformat(raw_manifest["as_of_date"])

    empresas = stg_empresas.executar_staging(
        fontes["empresas"], snapshot_id, data_referencia, staging_dir, staging_exceptions_dir,
        horizonte=horizonte,
    )
    fornecedores = dim_fornecedores.executar_publicacao(
        empresas["arquivo_staging"], snapshot_id, curated_dir, curated_exceptions_dir
    )
    riscos = stg_homologacoes_risco.executar_staging(
        fontes["homologacoes_risco"], snapshot_id, data_referencia, staging_dir, staging_exceptions_dir
    )
    contratos = stg_contratos.executar_staging(
        fontes["contratos"], snapshot_id, data_referencia, staging_dir, staging_exceptions_dir
    )
    aditamentos = stg_aditamentos.executar_staging(
        fontes["aditamentos"], snapshot_id, data_referencia, staging_dir, staging_exceptions_dir,
        contratos["arquivo_staging"],
    )
    pagamentos = stg_pagamentos.executar_staging(
        fontes["pagamentos"], snapshot_id, data_referencia, staging_dir, staging_exceptions_dir,
        contratos["arquivo_staging"],
    )
    compartilhadas = dim_calendario_categoria.executar_publicacao(
        snapshot_id, staging_dir, curated_dir, horizonte=horizonte,
    )
    financeiro_fornecedores = fact_fornecedor_financeiro.executar_publicacao(
        snapshot_id, staging_dir, curated_dir, curated_exceptions_dir,
        horizonte=horizonte, as_of_date=data_referencia,
    )
    contratos_gastos = dim_contratos_gastos.executar_publicacao(
        snapshot_id, staging_dir, curated_dir, curated_exceptions_dir
    )
    risco_renovacao = facts_risco_renovacao.executar_publicacao(
        snapshot_id, staging_dir, curated_dir, curated_exceptions_dir
    )
    qualidade = reconciliacoes_curated.executar_reconciliacoes(
        snapshot_id,
        staging_dir,
        curated_dir,
        curated_exceptions_dir,
        min_curated_match_rate,
        financial_reconciliation_tolerance,
        pipeline_run_id=pipeline_run_id,
        horizonte=horizonte,
        as_of_date=data_referencia,
    )
    for resultado in [
        empresas,
        riscos,
        contratos,
        aditamentos,
        pagamentos,
        fornecedores,
        compartilhadas,
        financeiro_fornecedores,
        contratos_gastos,
        risco_renovacao,
    ]:
        registrar_contexto(resultado, snapshot_id, pipeline_run_id)
    manifesto = {
        "pipeline_run_id": pipeline_run_id,
        "source_snapshot_id": snapshot_id,
        "scenario_id": raw_manifest["scenario_id"],
        "raw_manifest": str(caminho_manifesto),
        "as_of_date": raw_manifest["as_of_date"],
        "financial_contract_version": VERSAO_FINANCEIRA,
        "source_financial_contract_version": raw_manifest.get(
            "financial_contract_version", VERSAO_FINANCEIRA_LEGADA
        ),
        "financial_horizon": horizonte.serializar(),
        "latest_financial_period_end_date": (
            financeiro_fornecedores["manifesto"]["latest_financial_period_end_date"]
        ),
        "directories": {"staging": str(staging_dir), "curated": str(curated_dir)},
        "staging": {
            "empresas": empresas["manifesto"],
            "homologacoes_risco": riscos["manifesto"],
            "contratos": contratos["manifesto"],
            "aditamentos": aditamentos["manifesto"],
            "pagamentos": pagamentos["manifesto"],
        },
        "curated": {
            "fornecedores": fornecedores["manifesto"],
            "compartilhadas": compartilhadas["manifesto"],
            "financeiro_fornecedores": financeiro_fornecedores["manifesto"],
            "contratos_gastos": contratos_gastos["manifesto"],
            "risco_renovacao": risco_renovacao["manifesto"],
            "quality": qualidade["manifesto"],
        },
    }
    arquivo_manifesto = curated_dir / ETL_MANIFEST_FILENAME
    arquivo_manifesto.parent.mkdir(parents=True, exist_ok=True)
    arquivo_manifesto.write_text(json.dumps(manifesto, ensure_ascii=False, indent=2), encoding="utf-8")
    if not qualidade["quality_passed"]:
        entidades = ", ".join(qualidade["entidades_reprovadas"])
        raise reconciliacoes_curated.CuratedQualityError(
            f"Quality gate reprovado para {pipeline_run_id}: {entidades}."
        )
    return {"arquivo_manifesto": arquivo_manifesto, "manifesto": manifesto}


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
