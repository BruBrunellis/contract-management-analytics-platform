import json
from datetime import date

import pytest

from contract_platform.etl_manifests import manifesto_etapa, planejar
from contract_platform.etl_steps import ETAPAS, dependencias, ordenar_etapas
from contract_platform.generate_raw import RawGenerationConfig, gerar_snapshot_inicial
from contract_platform.raw_snapshot_framework import sha256_arquivo
from contract_platform.run_etl import executar_etl, executar_plano, preparar_etl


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


def test_reuso_verifica_manifestos_e_recusa_uma_previa_desatualizada(raw, tmp_path):
    executar_etl(raw, data_dir=tmp_path, pipeline_run_id="origem", etapas=("stg_pagamentos",))
    novo = preparar_etl(raw, data_dir=tmp_path, pipeline_run_id="novo")
    alvos = ("stg_aditamentos",)
    plano = planejar(novo, alvos, "origem")
    previa = plano.descrever()
    assert [passo["action"] for passo in previa["steps"]] == ["reuse", "execute"]
    assert not novo.curated.exists()
    resultado = executar_plano(novo, plano, fingerprint_esperado=previa["fingerprint"])
    assert resultado["arquivo_manifesto"] is None
    registro = json.loads(manifesto_etapa(novo, "stg_contratos").read_text(encoding="utf-8"))
    assert registro["origin"]["pipeline_run_id"] == "origem"
    assert registro["pipeline_run_id"] == "novo"
    assert registro["configuration"]["as_of_date"] == "2026-07-30"
    assert len(registro["code_sha256"]) == 64
    assert registro["inputs"]["raw/contratos"] == novo.raw["sources"]["contratos"]["sha256"]
    assert registro["outputs"]["staging/stg_contratos"] == sha256_arquivo(
        novo.caminho("staging/stg_contratos"),
    )

    origem = preparar_etl(raw, data_dir=tmp_path, pipeline_run_id="origem")
    arquivo_origem = origem.caminho("staging/stg_contratos")
    arquivo_origem.write_bytes(arquivo_origem.read_bytes() + b"alterado")
    atrasado = preparar_etl(raw, data_dir=tmp_path, pipeline_run_id="atrasado")
    plano_atual = planejar(atrasado, alvos, "origem")
    assert plano_atual.passos[0].motivo == "Hash de saída divergente."
    with pytest.raises(ValueError, match="plano mudou"):
        executar_plano(atrasado, plano_atual, fingerprint_esperado=previa["fingerprint"])
    assert not atrasado.curated.exists()

    etapa = manifesto_etapa(origem, "stg_contratos")
    dados = json.loads(etapa.read_text(encoding="utf-8"))
    dados["code_sha256"] = "versao-antiga"
    etapa.write_text(json.dumps(dados), encoding="utf-8")
    assert "versão" in planejar(atrasado, alvos, "origem").passos[0].motivo


def test_rejeita_reuso_de_outro_cenario_com_mesmo_snapshot_id(raw, tmp_path):
    executar_etl(raw, data_dir=tmp_path, pipeline_run_id="origem", etapas=("stg_contratos",))
    config = RawGenerationConfig(
        scenario_id="outro", qtd_empresas=20, seed=42, data_referencia=date(2026, 7, 30),
    )
    outro = gerar_snapshot_inicial(config, tmp_path / "1.raw", raw.parent.name)["arquivo_manifesto"]
    caso = preparar_etl(outro, data_dir=tmp_path, pipeline_run_id="outro")
    with pytest.raises(ValueError, match="Cenário, snapshot ou manifesto RAW incompatível"):
        planejar(caso, ("stg_aditamentos",), "origem")


def test_planeja_recalculo_para_etl_legado_sem_evidencia_por_etapa(raw, tmp_path):
    legado = tmp_path / "3.curated" / "legado"
    legado.mkdir(parents=True)
    (legado / "etl_manifest.json").write_text(json.dumps({
        "pipeline_run_id": "legado", "scenario_id": "cenario", "source_snapshot_id": raw.parent.name,
    }), encoding="utf-8")
    caso = preparar_etl(raw, data_dir=tmp_path, pipeline_run_id="novo")
    plano = planejar(caso, ("stg_aditamentos",), "legado")
    assert plano.passos[0].reuso is None
    assert "Manifesto da etapa ou artefato ausente" in plano.passos[0].motivo
