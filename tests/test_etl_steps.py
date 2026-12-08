from datetime import date

import pytest

from contract_platform.etl_steps import ETAPAS, dependencias, ordenar_etapas
from contract_platform.generate_raw import RawGenerationConfig, gerar_snapshot_inicial
from contract_platform.raw_snapshot_framework import sha256_arquivo
from contract_platform.run_etl import executar_etl


@pytest.fixture
def raw(tmp_path):
    config = RawGenerationConfig(
        scenario_id="cenario", qtd_empresas=20, seed=42, data_referencia=date(2026, 7, 30),
    )
    return gerar_snapshot_inicial(config, tmp_path / "1.raw")["arquivo_manifesto"]


def test_grafo_ordena_pre_requisitos_e_rejeita_ciclos():
    grafo = dependencias()
    assert ordenar_etapas(("stg_pagamentos", "stg_contratos"), grafo) == (
        "stg_contratos", "stg_pagamentos",
    )
    completo = ordenar_etapas(("quality",), grafo)
    assert set(completo) == set(ETAPAS)
    assert completo[-1] == "quality"
    with pytest.raises(ValueError, match="Etapa desconhecida"):
        ordenar_etapas(("fora",), grafo)
    with pytest.raises(ValueError, match="Dependência circular"):
        ordenar_etapas(("a",), {"a": ("b",), "b": ("a",)})


def test_recorte_materializa_apenas_dependencias_e_preserva_raw(raw, tmp_path):
    hashes_raw = {arquivo: sha256_arquivo(arquivo) for arquivo in raw.parent.iterdir()}
    resultado = executar_etl(
        raw, data_dir=tmp_path, pipeline_run_id="recorte", etapas=("stg_pagamentos",),
    )
    assert tuple(resultado["etapas"]) == ("stg_contratos", "stg_pagamentos")
    assert resultado["arquivo_manifesto"] is None
    assert not (tmp_path / "3.curated" / "recorte" / "etl_manifest.json").exists()
    assert len(list((tmp_path / "2.staging" / "recorte").rglob("*.parquet"))) == 4
    assert {arquivo: sha256_arquivo(arquivo) for arquivo in raw.parent.iterdir()} == hashes_raw
