import json
from datetime import date

import pytest

from contract_platform.analytics.build_analytics import recriar_views
from contract_platform.catalog import Catalog, CatalogError
from contract_platform.generate_raw import RawGenerationConfig, gerar_snapshot_inicial
from contract_platform.run_etl import executar_etl

SNAPSHOT_ID = "20260730_000000"


def gerar_raw(catalogo, cenario):
    config = RawGenerationConfig(
        scenario_id=cenario, qtd_empresas=20, seed=42, data_referencia=date(2026, 7, 30),
    )
    return gerar_snapshot_inicial(config, catalogo.paths.raw, SNAPSHOT_ID)["arquivo_manifesto"]


def test_importa_manifestos_legados_e_atuais_sem_misturar_cenarios(tmp_path):
    catalogo = Catalog(tmp_path)
    legado = gerar_raw(catalogo, "legado")
    dados = json.loads(legado.read_text(encoding="utf-8"))
    del dados["financial_horizon"]
    del dados["financial_contract_version"]
    legado.write_text(json.dumps(dados), encoding="utf-8")
    atual = gerar_raw(catalogo, "atual")
    etl = executar_etl(legado, data_dir=tmp_path, pipeline_run_id="etl")["arquivo_manifesto"]
    dados_etl = json.loads(etl.read_text(encoding="utf-8"))
    del dados_etl["etl_manifest_version"]
    del dados_etl["curated_artifact_sha256"]
    dados_etl["raw_manifest"] = (tmp_path.name / legado.relative_to(tmp_path)).as_posix()
    dados_etl["directories"]["curated"] = etl.parent.relative_to(tmp_path).as_posix()
    etl.write_text(json.dumps(dados_etl), encoding="utf-8")
    banco = recriar_views(etl)["database_path"]

    primeiro = catalogo.importar_manifestos()
    assert primeiro["errors"] == []
    assert len(primeiro["publications"]) == 1
    assert Catalog(tmp_path).importar_manifestos() == primeiro
    assert catalogo.cenarios() == ["atual", "legado"]
    assert catalogo.snapshot("atual", SNAPSHOT_ID)["manifest_path"] == atual
    assert catalogo.snapshots("legado")[0]["manifest_path"] == legado
    assert catalogo.etl("etl")["scenario_id"] == "legado"
    assert catalogo.publicacoes("atual") == []
    publicacao = catalogo.publicacoes("legado")[0]
    assert publicacao["database_path"] == banco
    assert publicacao["publication_id"] == primeiro["publications"][0]

    dados_etl["raw_manifest"] = str(atual)
    etl.write_text(json.dumps(dados_etl), encoding="utf-8")
    with pytest.raises(CatalogError, match="Linhagem RAW divergente"):
        catalogo.etl("etl")


def test_rejeita_referencias_fora_do_snapshot_e_da_raiz(tmp_path):
    catalogo = Catalog(tmp_path / "dados")
    arquivo = gerar_raw(catalogo, "cenario")
    with pytest.raises(CatalogError, match="Caminho fora"):
        catalogo.registrar_snapshot(tmp_path / "raw_manifest.json")
    with pytest.raises(CatalogError, match="Identificador inválido"):
        catalogo.snapshot("cenario", "../snapshot")
    dados = json.loads(arquivo.read_text(encoding="utf-8"))
    dados["sources"]["empresas"]["path"] = "../empresas.csv"
    arquivo.write_text(json.dumps(dados), encoding="utf-8")
    resultado = catalogo.importar_manifestos()
    assert resultado["snapshots"] == []
    assert "Fonte fora do diretório" in resultado["errors"][0]["error"]


def test_revalida_caminho_de_artefato_na_consulta_por_id(tmp_path):
    catalogo = Catalog(tmp_path / "dados")
    arquivo = gerar_raw(catalogo, "cenario")
    catalogo.registrar_snapshot(arquivo)
    dados = json.loads(arquivo.read_text(encoding="utf-8"))
    fonte = arquivo.parent / dados["sources"]["empresas"]["path"]
    externo = tmp_path / "empresas.csv"
    fonte.replace(externo)
    try:
        fonte.symlink_to(externo)
    except OSError as erro:
        pytest.skip(f"Link simbólico indisponível: {erro}")
    with pytest.raises(ValueError, match="Fonte fora do diretório"):
        catalogo.snapshot("cenario", SNAPSHOT_ID)
