import json
from dataclasses import replace
from datetime import date

import duckdb

from contract_platform.analytics.build_analytics import recriar_views
from contract_platform.financial_horizon import HorizonteFinanceiro
from contract_platform.generate_raw import (
    RawGenerationConfig,
    gerar_snapshot_inicial,
    horizonte_dos_argumentos,
)
from contract_platform.raw_snapshot_framework import carregar_fontes, sha256_arquivo
from contract_platform.run_etl import executar_etl
from contract_platform.run_pipeline import carregar_config, criar_parser
from contract_platform.update_raw import RawUpdateConfig, atualizar_snapshot


def _publicar(resultado, raiz, id_execucao):
    etl = executar_etl(resultado["arquivo_manifesto"], data_dir=raiz, pipeline_run_id=id_execucao)
    entrada = recriar_views(etl["arquivo_manifesto"])
    return etl["manifesto"], entrada["database_path"]


def _config_atualizacao(data):
    return RawUpdateConfig(
        data_referencia=data, seed=99, probabilidade_novos_fornecedores=0,
        probabilidade_novos_contratos=1, probabilidade_novos_pagamentos=0,
        probabilidade_reavaliacao_risco=0,
    )


def test_horizonte_herdado_publica_no_dia_da_liberacao(tmp_path):
    liberacao = date(2027, 2, 15)
    horizonte = HorizonteFinanceiro.de_anos(2022, 2027, {2027: liberacao})
    pai = gerar_snapshot_inicial(
        RawGenerationConfig(
            "horizonte", qtd_empresas=20, seed=42, data_referencia=date(2027, 2, 13),
            horizonte_financeiro=horizonte,
        ),
        tmp_path / "1.raw",
    )
    arquivo = pai["arquivo_manifesto"]
    hashes = {item: sha256_arquivo(item) for item in arquivo.parent.iterdir()}
    fontes = carregar_fontes(pai["manifesto"], arquivo.parent)
    assert fontes["empresas"]["Faturamento_2027"].gt(0).all()
    assert not fontes["homologacoes_risco"]["Data_Avaliacao"].str.startswith("2027").any()

    config = _config_atualizacao(date(2027, 2, 14))
    anterior = atualizar_snapshot(arquivo, config)
    liberado = atualizar_snapshot(anterior["arquivo_manifesto"], replace(config, data_referencia=liberacao))
    assert anterior["manifesto"]["update_summary"]["sources"]["contratos"]["added"] == 0
    assert liberado["manifesto"]["update_summary"]["sources"]["contratos"]["added"] > 0
    assert liberado["manifesto"]["financial_horizon"] == pai["manifesto"]["financial_horizon"]
    assert hashes == {item: sha256_arquivo(item) for item in arquivo.parent.iterdir()}

    for snapshot, corte, ultimo, anos in (
        (anterior, date(2027, 2, 14), date(2026, 12, 31), list(horizonte.anos[:-1])),
        (liberado, liberacao, date(2027, 12, 31), list(horizonte.anos)),
    ):
        manifesto, banco = _publicar(snapshot, tmp_path, corte.isoformat())
        assert manifesto["financial_contract_version"] == "2.0"
        assert manifesto["financial_horizon"] == horizonte.serializar()
        assert manifesto["latest_financial_period_end_date"] == ultimo.isoformat()
        cobertura = manifesto["curated"]["financeiro_fornecedores"]["financial_coverage"]
        assert cobertura["is_reconciled"]
        assert cobertura["future_row_count"] == (len(fontes["empresas"]) if corte < liberacao else 0)
        with duckdb.connect(str(banco), read_only=True) as conexao:
            assert conexao.execute(
                "SELECT as_of_date, latest_financial_period_end_date FROM analytics_run_context"
            ).fetchone() == (corte, ultimo)
            assert conexao.execute(
                "SELECT DISTINCT financial_year FROM vw_supplier_financials ORDER BY 1"
            ).fetchnumpy()["financial_year"].tolist() == anos
            assert conexao.execute(
                "SELECT DISTINCT latest_revenue_period_end_date FROM metric_supplier_active_dependency()"
            ).fetchall() == [(ultimo,)]
            assert conexao.execute(
                "SELECT DISTINCT financial_available_date FROM src_fact_supplier_financial WHERE financial_year = 2027"
            ).fetchall() == ([(liberacao,)] if corte == liberacao else [])


def test_snapshot_legado_pode_avancar_sem_publicar_um_exercicio_novo(tmp_path):
    pai = gerar_snapshot_inicial(
        RawGenerationConfig("legado", qtd_empresas=20, seed=42, data_referencia=date(2026, 12, 30)),
        tmp_path / "1.raw",
    )
    arquivo = pai["arquivo_manifesto"]
    legado = dict(pai["manifesto"])
    del legado["financial_contract_version"]
    del legado["financial_horizon"]
    arquivo.write_text(json.dumps(legado), encoding="utf-8")
    corte = date(2027, 1, 2)
    filho = atualizar_snapshot(arquivo, _config_atualizacao(corte))
    assert filho["manifesto"]["financial_horizon"]["periods"][-1]["year"] == 2026
    assert filho["manifesto"]["update_summary"]["sources"]["contratos"]["added"] == 0
    csv = carregar_fontes(filho["manifesto"], filho["arquivo_manifesto"].parent)
    assert "Faturamento_2027" not in csv["empresas"]
    manifesto, banco = _publicar(filho, tmp_path, "etl-legado")
    assert manifesto["latest_financial_period_end_date"] == "2026-12-31"
    with duckdb.connect(str(banco), read_only=True) as conexao:
        assert conexao.execute(
            "SELECT as_of_date, latest_financial_period_end_date FROM analytics_run_context"
        ).fetchone() == (corte, date(2026, 12, 31))


def test_cenario_aguarda_a_primeira_liberacao_financeira(tmp_path):
    liberacao = date(2027, 2, 15)
    pai = gerar_snapshot_inicial(
        RawGenerationConfig(
            "primeira-liberacao", qtd_empresas=20, seed=42, data_referencia=date(2027, 2, 14),
            horizonte_financeiro=HorizonteFinanceiro.de_anos(2027, 2027, {2027: liberacao}),
        ),
        tmp_path / "1.raw",
    )
    assert pai["manifesto"]["sources"]["homologacoes_risco"]["row_count"] == 0
    assert pai["manifesto"]["sources"]["contratos"]["row_count"] == 0
    etl, banco = _publicar(pai, tmp_path, "sem-liberacao")
    assert etl["latest_financial_period_end_date"] is None
    with duckdb.connect(str(banco), read_only=True) as conexao:
        assert conexao.execute("SELECT count(*) FROM vw_supplier_financials").fetchone() == (0,)

    filho = atualizar_snapshot(pai["arquivo_manifesto"], _config_atualizacao(liberacao))
    fontes = carregar_fontes(filho["manifesto"], filho["arquivo_manifesto"].parent)
    assert len(fontes["homologacoes_risco"]) == len(fontes["empresas"])
    assert fontes["homologacoes_risco"]["Data_Avaliacao"].eq("2027-02-15").all()
    assert not fontes["contratos"].empty
    assert fontes["contratos"]["Vigência Inicio"].eq("2027-02-15").all()


def test_cli_e_config_do_pipeline_compartilham_o_horizonte(tmp_path):
    arquivo = tmp_path / "pipeline.json"
    horizonte = HorizonteFinanceiro.de_anos(2025, 2027, {2026: date(2026, 3, 1)})
    arquivo.write_text(json.dumps({"horizonte_financeiro": horizonte.serializar()}), encoding="utf-8")
    config = carregar_config(arquivo)
    assert config.horizonte_financeiro == horizonte
    args = criar_parser().parse_args(["--ano-financeiro-final", "2028", "--disponibilidade-financeira", "2028=2028-04-01"])
    combinado = horizonte_dos_argumentos(args, config.horizonte_financeiro)
    assert combinado.anos == (2025, 2026, 2027, 2028)
    assert combinado.periodo(2026).disponivel_em == date(2026, 3, 1)
    assert combinado.periodo(2028).disponivel_em == date(2028, 4, 1)
