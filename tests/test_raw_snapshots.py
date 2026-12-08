import os
import random
import subprocess
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from contract_platform import generate_raw as generate
from contract_platform import run_etl as etl
from contract_platform import update_raw as update
from contract_platform.config import DATA_DIR_ENV
from contract_platform.raw_snapshot_framework import RawSnapshotError, sha256_arquivo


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
    hashes_pai = {arquivo: sha256_arquivo(arquivo) for arquivo in manifesto_inicial.parent.iterdir()}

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
    )
    assert hashes_pai == {arquivo: sha256_arquivo(arquivo) for arquivo in manifesto_inicial.parent.iterdir()}
    assert atualizado["manifesto"]["parent_snapshot_id"] == "20260730_120000"
    assert atualizado["manifesto"]["sources"]["pagamentos"]["row_count"] >= inicial["manifesto"]["sources"]["pagamentos"]["row_count"]

    resultado_etl = etl.executar_etl(
        atualizado["arquivo_manifesto"], data_dir=data_dir, pipeline_run_id="etl_teste"
    )
    manifesto_etl = resultado_etl["manifesto"]
    snapshot_id = atualizado["manifesto"]["snapshot_id"]
    assert manifesto_etl["source_snapshot_id"] == snapshot_id
    assert manifesto_etl["pipeline_run_id"] == "etl_teste"
    assert Path(resultado_etl["arquivo_manifesto"]).exists()
    assert manifesto_etl["staging"]["contratos"]["source_snapshot_id"] == snapshot_id
    assert manifesto_etl["staging"]["contratos"]["batch_id"] == snapshot_id
    assert manifesto_etl["curated"]["contratos_gastos"]["pipeline_run_id"] == "etl_teste"
    assert manifesto_etl["curated"]["quality"]["pipeline_run_id"] == "etl_teste"


def test_atualizacao_reproduz_seed_efetiva_e_conta_matrizes(tmp_path, monkeypatch):
    pai = generate.gerar_snapshot_inicial(
        generate.RawGenerationConfig(
            scenario_id="reproducao",
            qtd_empresas=20,
            percentual_matrizes_grandes_com_filiais=1.0,
            seed=42,
            data_referencia=date(2026, 7, 30),
        ),
        tmp_path,
    )
    config = update.RawUpdateConfig(
        data_referencia=date(2026, 9, 30),
        probabilidade_novos_fornecedores=0.125,
        probabilidade_novos_contratos=1.0,
        probabilidade_novos_pagamentos=1.0,
        probabilidade_reavaliacao_risco=1.0,
        percentual_matrizes_grandes_com_filiais=0.5,
    )
    monkeypatch.setattr(update, "randbits", lambda _: 99)
    estado_aleatorio = random.getstate()
    caminho_pai = pai["arquivo_manifesto"]
    primeiro = update.atualizar_snapshot(caminho_pai, config)
    seed = primeiro["manifesto"]["parameters"]["seed"]
    assert seed == 99
    segundo = update.atualizar_snapshot(caminho_pai, replace(config, seed=seed))
    assert random.getstate() == estado_aleatorio
    assert primeiro["manifesto"]["snapshot_id"] != segundo["manifesto"]["snapshot_id"]
    assert len(primeiro["manifesto"]["sources"]) == 5
    for nome, fonte in primeiro["manifesto"]["sources"].items():
        assert fonte["sha256"] == segundo["manifesto"]["sources"][nome]["sha256"]

    with pytest.raises(RawSnapshotError, match="não pode ser sobrescrito"):
        update.atualizar_snapshot(caminho_pai, config, snapshot_id=primeiro["manifesto"]["snapshot_id"])
    for data_invalida in (date(2026, 7, 29), date(2026, 7, 30)):
        with pytest.raises(RawSnapshotError, match="posterior"):
            update.atualizar_snapshot(caminho_pai, replace(config, data_referencia=data_invalida))

    empresas_pai = pd.read_csv(
        caminho_pai.parent / pai["manifesto"]["sources"]["empresas"]["path"], dtype={"CNPJ8": str}
    )
    empresas = pd.read_csv(
        primeiro["arquivo_manifesto"].parent / primeiro["manifesto"]["sources"]["empresas"]["path"],
        dtype={"CNPJ8": str},
    )
    novas = empresas.loc[~empresas["CNPJ"].isin(empresas_pai["CNPJ"])]
    matrizes = novas.loc[novas["Hierarquia"].eq("Matriz")]
    grandes = matrizes.loc[matrizes["Porte_Empresa"].eq("Grande"), "CNPJ"]
    filiais = novas.loc[novas["Hierarquia"].eq("Filial")]
    assert empresas["CNPJ"].is_unique
    assert set(novas["CNPJ8"]).isdisjoint(empresas_pai["CNPJ8"])
    assert len(matrizes) == 2  # 20 matrizes × 0,125 arredonda 2,5 para o par.
    assert set(filiais["CNPJ_Matriz"]).issubset(grandes)
    assert filiais["CNPJ_Matriz"].nunique() == round(len(grandes) * 0.5)
    assert novas["Data_Entrada"].eq("2026-09-30").all()

    fonte_risco = primeiro["manifesto"]["sources"]["homologacoes_risco"]["path"]
    riscos = pd.read_csv(primeiro["arquivo_manifesto"].parent / fonte_risco)
    avaliacoes_iniciais = riscos.loc[riscos["CNPJ"].isin(novas["CNPJ"])]
    assert len(avaliacoes_iniciais) == len(novas)
    assert avaliacoes_iniciais["Data_Avaliacao"].eq("2026-09-30").all()


def test_modulo_instalado_usa_raiz_de_dados_configurada_fora_do_checkout(tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    data_dir = tmp_path / "1.data"
    env = os.environ | {DATA_DIR_ENV: str(data_dir)}
    resultado = subprocess.run(
        [
            sys.executable,
            "-I", "-X", "utf8", "-m", "contract_platform.generate_raw",
            "--scenario-id", "cenario_cli",
            "--qtd-empresas", "20",
            "--seed", "42",
            "--data-referencia", "2026-07-30",
        ],
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    manifesto = Path(resultado.stdout.removeprefix("Manifesto RAW: ").strip())
    assert manifesto.is_file()
    assert manifesto.parent.parent == data_dir / "1.raw" / "cenario_cli"
