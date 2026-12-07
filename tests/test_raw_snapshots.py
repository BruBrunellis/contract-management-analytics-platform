import os
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pandas as pd
from conftest import PROJECT_ROOT

from contract_platform import generate_raw as generate
from contract_platform import run_etl as etl
from contract_platform import update_raw as update
from contract_platform.config import DATA_DIR_ENV


def test_snapshot_inicial_atualizacao_e_etl_por_manifesto(tmp_path):
    raw_dir = tmp_path / "raw"
    data_dir = tmp_path / "data"
    inicial = generate.gerar_snapshot_inicial(
        generate.RawGenerationConfig(
            scenario_id="cenario_teste",
            qtd_empresas=20,
            seed=42,
            data_referencia=date(2026, 7, 30),
        ),
        raw_dir,
        snapshot_id="20260730_120000",
    )
    manifesto_inicial = inicial["arquivo_manifesto"]
    contratos_pai = pd.read_csv(
        manifesto_inicial.parent / inicial["manifesto"]["sources"]["contratos"]["path"]
    )

    atualizado = update.atualizar_snapshot(
        manifesto_inicial,
        update.RawUpdateConfig(
            data_referencia=date(2026, 9, 30),
            seed=99,
            probabilidade_novos_fornecedores=0.10,
            probabilidade_novos_contratos=1.0,
            probabilidade_novos_pagamentos=1.0,
            probabilidade_reavaliacao_risco=1.0,
        ),
        raw_dir,
        snapshot_id="20260930_120000",
    )
    contratos_pai_apos = pd.read_csv(
        manifesto_inicial.parent / inicial["manifesto"]["sources"]["contratos"]["path"]
    )
    assert contratos_pai.equals(contratos_pai_apos)
    assert atualizado["manifesto"]["parent_snapshot_id"] == "20260730_120000"
    assert atualizado["manifesto"]["sources"]["pagamentos"]["row_count"] >= inicial["manifesto"]["sources"]["pagamentos"]["row_count"]

    resultado_etl = etl.executar_etl(
        atualizado["arquivo_manifesto"], data_dir=data_dir, pipeline_run_id="etl_teste"
    )
    manifesto_etl = resultado_etl["manifesto"]
    assert manifesto_etl["source_snapshot_id"] == "20260930_120000"
    assert manifesto_etl["pipeline_run_id"] == "etl_teste"
    assert Path(resultado_etl["arquivo_manifesto"]).exists()
    assert manifesto_etl["staging"]["contratos"]["source_snapshot_id"] == "20260930_120000"
    assert manifesto_etl["curated"]["contratos_gastos"]["pipeline_run_id"] == "etl_teste"
    assert manifesto_etl["curated"]["quality"]["pipeline_run_id"] == "etl_teste"


def test_entrada_legada_usa_raiz_do_checkout_fora_do_diretorio_corrente(tmp_path):
    checkout = tmp_path / "checkout"
    shutil.copytree(PROJECT_ROOT / "2.src", checkout / "2.src")
    shutil.copytree(PROJECT_ROOT / "src" / "contract_platform", checkout / "src" / "contract_platform")
    env = os.environ.copy()
    env.pop(DATA_DIR_ENV, None)
    env["PYTHONIOENCODING"] = "utf-8"
    resultado = subprocess.run(
        [
            sys.executable,
            str(checkout / "2.src" / "generate_raw.py"),
            "--scenario-id", "cenario_legado",
            "--qtd-empresas", "20",
            "--seed", "42",
            "--data-referencia", "2026-07-30",
        ],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    manifesto = Path(resultado.stdout.removeprefix("Manifesto RAW: ").strip())
    assert manifesto.is_file()
    assert manifesto.parent.parent == checkout / "1.data" / "1.raw" / "cenario_legado"
