import json
import os
import subprocess
import sys
from dataclasses import replace
from datetime import date

import duckdb
import pytest

from contract_platform.catalog import Catalog
from contract_platform.config import DATA_DIR_ENV
from contract_platform.etl_steps import ETAPAS
from contract_platform.generate_raw import RawGenerationConfig, gerar_snapshot_inicial
from contract_platform.job_operations import executar_operacao
from contract_platform.jobs import JobQueue
from contract_platform.raw_snapshot_framework import sha256_arquivo


@pytest.fixture
def raw(tmp_path):
    config = RawGenerationConfig(
        scenario_id="cenario", qtd_empresas=20, seed=42, data_referencia=date(2026, 7, 30),
    )
    return gerar_snapshot_inicial(config, tmp_path / "1.raw")["arquivo_manifesto"]


def _executar(fila, operacao, entradas, **parametros):
    job_id = fila.submeter(operacao, entradas=entradas, parametros=parametros)
    assert fila.processar_proximo(lambda job: executar_operacao(fila, job)) == job_id
    return fila.consultar(job_id)


def test_cli_previa_somente_leitura_e_registro_do_reuso(raw, tmp_path):
    env = os.environ | {DATA_DIR_ENV: str(tmp_path)}

    def cli(*argumentos):
        return subprocess.run(
            [sys.executable, "-I", "-X", "utf8", "-m", "contract_platform.run_etl", *argumentos],
            env=env, capture_output=True, text=True, encoding="utf-8", check=True, timeout=90,
        )

    primeira = cli("--raw-manifest", str(raw), "--stage", "stg_pagamentos", "--plan")
    assert [passo["stage"] for passo in json.loads(primeira.stdout)["steps"]] == [
        "stg_contratos", "stg_pagamentos",
    ]
    assert not (tmp_path / "operations").exists()
    assert not (tmp_path / "2.staging").exists()
    assert not (tmp_path / "3.curated").exists()

    cli("--raw-manifest", str(raw), "--stage", "stg_pagamentos", "--pipeline-run-id", "origem")
    args = (
        "--scenario-id", "cenario", "--snapshot-id", raw.parent.name, "--stage", "stg_aditamentos",
        "--reuse-run-id", "origem", "--pipeline-run-id", "recorte",
    )
    previa = json.loads(cli(*args, "--plan").stdout)
    assert [passo["action"] for passo in previa["steps"]] == ["reuse", "execute"]
    resultado = cli(*args, "--expect-plan", previa["fingerprint"])
    assert "Plano ETL: " in resultado.stdout
    fila = JobQueue(Catalog(tmp_path))
    assert len(fila.listar()) == 2
    job = fila.consultar(fila.listar()[0]["job_id"])
    assert [(passo["stage"], passo["action"], passo["status"]) for passo in job["steps"]] == [
        ("plan_etl", "execute", "succeeded"),
        ("stg_contratos", "reuse", "succeeded"),
        ("stg_aditamentos", "execute", "succeeded"),
    ]
    assert job["steps"][1]["artifacts"]["source_step_manifest_path"] == (
        "3.curated/origem/steps/stg_contratos.json"
    )
    assert not (tmp_path / "3.curated" / "recorte" / "etl_manifest.json").exists()


def test_falha_intermediaria_preserva_evidencias(raw, tmp_path, monkeypatch):
    def falhar(_):
        raise RuntimeError("falha de etapa")

    nome = "curated_fornecedores"
    monkeypatch.setitem(ETAPAS, nome, replace(ETAPAS[nome], executar=falhar))
    fila = JobQueue(Catalog(tmp_path))
    job = _executar(fila, "run_etl", {"raw_manifest_path": str(raw)}, pipeline_run_id="falhou")
    assert job["status"] == "failed"
    assert job["steps"][-1]["stage"] == nome
    assert job["steps"][-1]["status"] == "failed"
    assert "falha de etapa" in job["error"]["message"]
    pasta = tmp_path / "3.curated" / "falhou"
    assert (pasta / "pipeline_plan.json").is_file()
    assert (pasta / "steps" / "stg_empresas.json").is_file()
    falha = json.loads((pasta / "steps" / f"{nome}.json").read_text(encoding="utf-8"))
    assert falha["status"] == "failed"
    assert falha["error"]["type"] == "RuntimeError"
    assert not (pasta / "etl_manifest.json").exists()


def test_quality_gate_registra_reprovacao_e_impede_analytics(raw, tmp_path, monkeypatch):
    verificar = ETAPAS["quality"].executar

    def reprovar(caso):
        resultado = verificar(caso)
        resultado["manifesto"].update(quality_passed=False, failed_entities=["dim_supplier"])
        return resultado

    monkeypatch.setitem(ETAPAS, "quality", replace(ETAPAS["quality"], executar=reprovar))
    fila = JobQueue(Catalog(tmp_path))
    job = _executar(fila, "run_etl", {"raw_manifest_path": str(raw)}, pipeline_run_id="reprovado")
    assert job["status"] == "failed"
    assert job["steps"][-1]["stage"] == "quality"
    assert job["steps"][-1]["status"] == "failed"
    registro = fila.catalogo.etl("reprovado")
    assert not registro["quality_passed"]
    manifesto = json.loads(registro["manifest_path"].read_text(encoding="utf-8"))
    assert not manifesto["curated"]["quality"]["quality_passed"]
    analytics = _executar(fila, "build_analytics", {"pipeline_run_id": "reprovado"})
    assert analytics["status"] == "failed"
    assert "quality gate" in analytics["error"]["message"]
    assert fila.catalogo.publicacoes("cenario") == []


def test_analytics_verifica_curated_aprovado_sem_acessar_raw_ou_staging(raw, tmp_path):
    catalogo = Catalog(tmp_path)
    fila = JobQueue(catalogo)
    job = _executar(fila, "run_etl", {"raw_manifest_path": str(raw)}, pipeline_run_id="aprovado")
    assert job["status"] == "succeeded", job["error"]
    catalogo.paths.raw.rename(tmp_path / "raw-arquivado")
    catalogo.paths.staging.rename(tmp_path / "staging-arquivado")

    analytics = _executar(fila, "build_analytics", {"pipeline_run_id": "aprovado"})
    assert analytics["status"] == "succeeded", analytics["error"]
    banco = tmp_path / analytics["outputs"]["database_path"]
    etapa = tmp_path / analytics["outputs"]["analytics_manifest_path"]
    dados = json.loads(etapa.read_text(encoding="utf-8"))
    assert dados["outputs"][banco.name] == sha256_arquivo(banco)
    assert dados["source_snapshot_id"] == raw.parent.name
    assert len(dados["inputs"]["curated_artifact_sha256"]) == 11
    with duckdb.connect(str(banco), read_only=True) as conexao:
        assert conexao.execute("SELECT count(*) FROM vw_contracts").fetchone()[0] > 0

    parquet = next((catalogo.paths.curated / "aprovado").glob("dim_contract_*.parquet"))
    parquet.write_bytes(parquet.read_bytes() + b"alterado")
    falha = _executar(fila, "build_analytics", {"pipeline_run_id": "aprovado"})
    assert falha["status"] == "failed"
    assert "Hashes de artefatos curated divergentes" in falha["error"]["message"]
    assert len(catalogo.publicacoes("cenario")) == 1
