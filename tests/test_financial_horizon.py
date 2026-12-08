import random
from datetime import date

import pandas as pd
import pytest

from contract_platform.curated import fact_fornecedor_financeiro as financeiro
from contract_platform.curated import reconciliacoes_curated as reconciliacoes
from contract_platform.curated.dim_calendario_categoria import (
    COLUNAS_DE_DATA,
    construir_dim_calendar,
)
from contract_platform.financial_horizon import HorizonteFinanceiro, ler_horizonte_financeiro
from contract_platform.generators.company_generator import gerar_tabela_empresas
from contract_platform.staging import stg_empresas


def test_horizonte_versionado_e_leitura_legada():
    legado = ler_horizonte_financeiro({})
    assert legado.anos == (2022, 2023, 2024, 2025, 2026)
    assert legado.periodo(2026).disponivel_em == date(2026, 1, 1)

    horizonte = HorizonteFinanceiro.de_anos(2026, 2027, {2027: date(2027, 2, 15)})
    manifesto = {"financial_contract_version": "2.0", "financial_horizon": horizonte.serializar()}
    assert ler_horizonte_financeiro(manifesto) == horizonte
    with pytest.raises(ValueError, match="Versão de contrato financeiro"):
        ler_horizonte_financeiro(manifesto | {"financial_contract_version": "3.0"})
    with pytest.raises(ValueError, match="consecutivos"):
        HorizonteFinanceiro.de_anos(2027, 2026)


def test_publicacao_reconcilia_apenas_periodos_disponiveis_e_preserva_receita_nula(tmp_path):
    horizonte = HorizonteFinanceiro.de_anos(2026, 2027, {2027: date(2027, 2, 15)})
    empresas = gerar_tabela_empresas(4, 0, rng=random.Random(42))
    medidas = ["Faturamento", "Custo", "Custo_Folha", "Lucro_Bruto", "Juros_Divida", "Lucro_Liquido"]
    for medida in medidas:
        empresas[f"{medida}_2027"] = [None, 0, None, empresas.loc[3, f"{medida}_2026"]]
    empresas.loc[0, "Custo_2027"] = 100
    empresas.loc[0, "Custo_Folha_2027"] = 50
    empresas.loc[0, "Lucro_Bruto_2027"] = 10
    empresas.loc[0, "Juros_Divida_2027"] = 2
    empresas.loc[0, "Lucro_Liquido_2027"] = 8
    empresas.loc[3, "Data_Disponibilidade_Financeira_2027"] = "2027-03-01"
    csv = tmp_path / "empresas_20260215_000000.csv"
    empresas.to_csv(csv, index=False)
    staging = stg_empresas.preparar_dataframe(csv, horizonte=horizonte)
    assert stg_empresas.validar_empresas(staging).eq("").all()

    eventos = {
        tabela: pd.DataFrame({coluna: [date(2026, 6, 1)] for coluna in colunas})
        for tabela, colunas in COLUNAS_DE_DATA.items()
    }
    calendario = construir_dim_calendar(eventos, horizonte=horizonte)
    assert set(calendario["calendar_year"]) == {2026, 2027}
    assert calendario["calendar_date"].max() == date(2027, 12, 31)
    fornecedores = pd.DataFrame({
        "supplier_key": staging["cnpj"], "supplier_cnpj": staging["cnpj"],
        "economic_group_key": staging["cnpj8"],
    })
    fontes = {"empresas": staging, "fornecedores": fornecedores, "calendario": calendario}

    corte_antes = date(2027, 2, 14)
    anteriores, _ = financeiro.construir_fact_supplier_financial(
        fontes, horizonte=horizonte, as_of_date=corte_antes,
    )
    assert anteriores["financial_year"].tolist() == [2026] * 4

    corte = date(2027, 2, 15)
    fato, excecoes = financeiro.construir_fact_supplier_financial(fontes, horizonte=horizonte, as_of_date=corte)
    assert excecoes.empty
    novos = fato.loc[fato["financial_year"].eq(2027)].set_index("supplier_key")
    assert set(novos.index) == set(staging["cnpj"].iloc[:2])
    assert pd.isna(novos.at[staging.loc[0, "cnpj"], "gross_revenue"])
    assert novos.at[staging.loc[1, "cnpj"], "gross_revenue"] == 0
    esperado = reconciliacoes.explodir_empresas_financeiro(staging, horizonte=horizonte, as_of_date=corte)
    assert set(esperado["financial_snapshot_key"]) == set(fato["financial_snapshot_key"])
    _, pendentes = financeiro.selecionar_indicadores_financeiros(staging, horizonte, corte)
    assert pendentes == {"unobserved_row_count": 1, "future_row_count": 1}
