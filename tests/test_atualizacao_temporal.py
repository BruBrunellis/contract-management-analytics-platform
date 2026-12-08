import random
from dataclasses import replace
from datetime import date

import pandas as pd
import pytest

from contract_platform.generators import company_generator, risk_generator
from contract_platform.raw_snapshot_framework import (
    RawSnapshotError,
    carregar_fontes,
    gravar_snapshot,
)
from contract_platform.update_raw import RawUpdateConfig, atualizar_snapshot

D0 = date(2026, 7, 30)
D1 = date(2026, 8, 2)
CONFIG = RawUpdateConfig(
    data_referencia=D1,
    seed=17,
    probabilidade_novos_fornecedores=0,
    probabilidade_novos_contratos=0,
    probabilidade_novos_pagamentos=0,
    probabilidade_reavaliacao_risco=0,
)


def _fornecedor(indice, *, risco_alto=False):
    cnpj = f"10.000.{indice:03d}/0001-10"
    empresa = company_generator.gerar_empresa_matriz(set(), rng=random.Random(indice))
    empresa.update({
        "CNPJ": cnpj, "CNPJ8": f"10000{indice:03d}", "CNPJ_Matriz": cnpj,
        "Faturamento_2025": 900_000, "Faturamento_2026": 1_000_000,
        "Juros_Divida_2026": 10_000, "Lucro_Liquido_2026": 150_000,
        "Cenario_Financeiro": "Normal", "Num_Total_Func": 100,
        "Processos_Trabalhistas": 20 if risco_alto else 0,
    })
    return empresa


def _avaliacao(empresa, indice, dia="2026-01-01", expira="2026-12-31", *, aprovada=True):
    perfil = empresa | {"Processos_Trabalhistas": 0 if aprovada else 20}
    resultado, _ = risk_generator.avaliar_risco_na_data(perfil, date.fromisoformat(dia), indice)
    return resultado | {"Data_Expiracao": expira} if aprovada else resultado


def _contrato(empresa, indice=1, *, inicio="2026-01-01", fim="2026-07-31", renovavel=False):
    return {
        "Cód_Contrato": f"CS{indice:08d}", "CNPJ": empresa["CNPJ"],
        "Nome_Contrato": f"Contrato {indice}", "Fornecedor": empresa["Razao_Social"],
        "Escopo": "Consultoria", "Vigência Inicio": inicio, "Vigência Fim": fim,
        "Valor_Original": 100.0, "Valor_Total": 100.0, "Saldo": 100.0,
        "Tipo_Contrato": "Contrato Renovado" if renovavel else "Novo Contrato",
        "Status": "Ativo", "Data_Avaliacao_Risco": "", "Risco_Final": "Baixo",
        "Motivo_Encerramento": "",
    }


def _pagamento(contrato, indice=1, *, dia="2026-07-31", valor=30):
    return {
        "Cód_Contrato": contrato["Cód_Contrato"], "Cód_Pagamento": f"PAG{indice:08d}",
        "CNPJ": contrato["CNPJ"], "Fornecedor": contrato["Fornecedor"],
        "Data_Pagamento": dia, "Valor_Pago": valor, "Centro_Custo": "CC-200",
        "Categoria": "Consultoria",
    }


def _aditamento(contrato, sequencia, tipo, dia, fim, valor):
    return {
        "Cód_Contrato": contrato["Cód_Contrato"], "Sequencia_Aditamento": sequencia,
        "Tipo_Aditamento": tipo, "Vigência_Inicio": dia, "Vigência_Fim": fim, "Valor": valor,
    }


def _gravar_pai(tmp_path, empresas, riscos, contratos, pagamentos=(), aditamentos=(), d0=D0):
    fontes = {
        "empresas": pd.DataFrame(empresas),
        "homologacoes_risco": pd.DataFrame(riscos),
        "contratos": pd.DataFrame(contratos),
        "aditamentos": pd.DataFrame(
            aditamentos, columns=list(_aditamento(contratos[0], 1, "", "", "", 0)),
        ),
        "pagamentos": pd.DataFrame(pagamentos, columns=list(_pagamento(contratos[0]))),
    }
    arquivo, _ = gravar_snapshot(
        fontes, raw_dir=tmp_path, scenario_id="temporal", snapshot_id="pai", data_referencia=d0,
    )
    return arquivo


def _fontes(resultado):
    return carregar_fontes(resultado["manifesto"], resultado["arquivo_manifesto"].parent)


def test_pagamento_materializado_no_ultimo_dia_vence_com_saldo_e_nao_debita_de_novo(tmp_path):
    empresa = _fornecedor(1)
    vencendo = _contrato(empresa)
    ativo = _contrato(empresa, 2, fim="2026-08-02")
    pai = _gravar_pai(
        tmp_path, [empresa], [_avaliacao(empresa, 1)], [vencendo, ativo],
        [_pagamento(vencendo), _pagamento(ativo, 2, dia="2026-08-02", valor=99.99)],
    )

    filho = atualizar_snapshot(pai, replace(CONFIG, probabilidade_novos_pagamentos=1))
    fontes = _fontes(filho)
    vencido, vigente = fontes["contratos"].to_dict("records")
    assert (vencido["Status"], vencido["Saldo"]) == ("Vencido", 70)
    assert (vigente["Status"], vigente["Saldo"]) == ("Ativo", 0)
    pagamentos = fontes["pagamentos"].set_index("Cód_Pagamento")
    assert pagamentos["Valor_Pago"].to_dict() == {
        "PAG00000001": 30, "PAG00000002": 99.99, "PAG00000003": 0.01,
    }
    assert pagamentos.loc["PAG00000003", "Data_Pagamento"] == "2026-08-02"
    resumo = filho["manifesto"]["update_summary"]["sources"]
    assert resumo["pagamentos"] == {"added": 1, "changed": 0}
    assert resumo["contratos"] == {"added": 0, "changed": 2}

    neto = atualizar_snapshot(filho["arquivo_manifesto"], replace(CONFIG, data_referencia=date(2026, 8, 3)))
    fontes_neto = _fontes(neto)
    assert fontes_neto["contratos"]["Status"].tolist() == ["Vencido", "Vencido"]
    assert fontes_neto["contratos"]["Saldo"].tolist() == [70, 0]
    pd.testing.assert_frame_equal(fontes["pagamentos"], fontes_neto["pagamentos"])


def test_pagamento_em_d1_reserva_saldo_para_evento_futuro_do_pai(tmp_path):
    empresa = _fornecedor(1)
    contrato = _contrato(empresa, fim="2026-08-05")
    pai = _gravar_pai(
        tmp_path, [empresa], [_avaliacao(empresa, 1)], [contrato],
        [_pagamento(contrato, dia="2026-08-04", valor=99.99)],
    )
    filho = atualizar_snapshot(pai, replace(CONFIG, probabilidade_novos_pagamentos=1))
    assert _fontes(filho)["contratos"]["Saldo"].tolist() == [99.99]
    assert _fontes(filho)["pagamentos"]["Valor_Pago"].tolist() == [99.99, 0.01]

    neto = atualizar_snapshot(filho["arquivo_manifesto"], replace(CONFIG, data_referencia=date(2026, 8, 4)))
    assert _fontes(neto)["contratos"]["Saldo"].tolist() == [0]
    pd.testing.assert_frame_equal(_fontes(filho)["pagamentos"], _fontes(neto)["pagamentos"])


def test_renovacoes_e_aporte_efetivo_e_encerramento_no_mesmo_dia_da_renovacao(tmp_path):
    regular, vetada, elegivel = (_fornecedor(1), _fornecedor(2, risco_alto=True), _fornecedor(3))
    contratos = [
        _contrato(empresa, indice, inicio="2025-08-01", fim="2027-07-31", renovavel=True)
        for indice, empresa in enumerate((regular, vetada, elegivel), 1)
    ]
    renovacao = _aditamento(contratos[0], 1, "Renovação", "2026-08-01", "2027-07-31", 50)
    aporte = _aditamento(contratos[0], 2, "Aporte", "2026-08-02", "2027-07-31", 25)
    pai = _gravar_pai(
        tmp_path, [regular, vetada, elegivel],
        [_avaliacao(regular, 1, expira="2026-07-31"),
         _avaliacao(vetada, 2, expira="2026-07-31"), _avaliacao(elegivel, 3)],
        contratos, [_pagamento(contratos[0], dia="2026-08-01", valor=125), _pagamento(contratos[1], 2)],
        [renovacao, aporte],
    )
    filho = atualizar_snapshot(pai, replace(CONFIG, probabilidade_reavaliacao_risco=1))
    fontes = _fontes(filho)
    mantido, encerrado, renovado = fontes["contratos"].to_dict("records")
    assert (mantido["Status"], mantido["Valor_Total"], mantido["Saldo"]) == ("Ativo", 175, 50)
    assert (encerrado["Status"], encerrado["Vigência Fim"], encerrado["Saldo"]) == (
        "Encerrado", "2026-07-31", 70,
    )
    assert encerrado["Data_Encerramento"] == "2026-08-01"
    negada = fontes["homologacoes_risco"].set_index("Id_Avaliacao_Risco").loc[encerrado["Id_Avaliacao_Risco"]]
    assert (negada["Data_Avaliacao"], negada["Risco_Final"], negada["Resultado_Homologacao"]) == (
        "2026-08-01", "Alto", "Reprovada",
    )
    assert renovado["Status"] == "Ativo"
    assert renovado["Vigência Fim"] == "2027-07-31"
    eventos = fontes["aditamentos"].to_dict("records")
    assert eventos[:2] == [renovacao, aporte]
    gerados = eventos[2:]
    assert gerados[0]["Tipo_Aditamento"] == "Renovação"
    assert gerados[0]["Vigência_Inicio"] == "2026-08-01"
    assert {evento["Cód_Contrato"] for evento in gerados} == {contratos[2]["Cód_Contrato"]}
    assert fontes["homologacoes_risco"]["Data_Avaliacao"].str.startswith("2026-08-01").sum() == 2

    neto = atualizar_snapshot(filho["arquivo_manifesto"], replace(CONFIG, data_referencia=date(2026, 8, 3)))
    assert _fontes(neto)["contratos"]["Saldo"].tolist() == fontes["contratos"]["Saldo"].tolist()
    pd.testing.assert_frame_equal(_fontes(neto)["aditamentos"], fontes["aditamentos"])


def test_contratacao_por_cnpj_existente_respeita_desempate_e_avaliacao_futura(tmp_path):
    matriz, futura = _fornecedor(1), _fornecedor(2)
    filial = company_generator.gerar_filiais(matriz, rng=random.Random(19))[0]
    contrato = _contrato(matriz)
    avaliacoes = [
        _avaliacao(matriz, 4, dia="2026-08-02"),
        _avaliacao(matriz, 1, dia="2026-08-02", aprovada=False),
        _avaliacao(filial, 2),
        _avaliacao(futura, 3, dia="2026-08-03"),
    ]
    pai = _gravar_pai(tmp_path, [matriz, filial, futura], avaliacoes, [contrato])
    filho = atualizar_snapshot(pai, replace(CONFIG, probabilidade_novos_contratos=1))
    fontes = _fontes(filho)
    novas = fontes["contratos"].loc[lambda df: ~df["Cód_Contrato"].eq(contrato["Cód_Contrato"])]
    assert set(novas["CNPJ"]) == {matriz["CNPJ"], filial["CNPJ"]}
    assert novas["Vigência Inicio"].eq("2026-08-02").all()
    assert novas["Saldo"].equals(novas["Valor_Original"])
    assert fontes["contratos"]["Cód_Contrato"].is_unique
    assert filho["manifesto"]["update_summary"]["sources"]["empresas"] == {"added": 0, "changed": 0}


def test_reavaliacao_sem_exercicio_disponivel_conserva_expiracao_e_registra_motivo(tmp_path):
    empresa = _fornecedor(1)
    contrato = _contrato(empresa, fim="2027-02-01")
    pai = _gravar_pai(
        tmp_path, [empresa], [_avaliacao(empresa, 1)], [contrato], d0=date(2026, 12, 30),
    )
    config = replace(
        CONFIG, data_referencia=date(2027, 1, 2),
        probabilidade_reavaliacao_risco=1, probabilidade_novos_contratos=1,
    )
    filho = atualizar_snapshot(pai, config)
    fontes = _fontes(filho)
    assert fontes["homologacoes_risco"]["Status_Homologacao"].tolist() == ["Expirada"]
    assert "Faturamento_2027" not in fontes["empresas"]
    assert len(fontes["contratos"]) == 1
    assert filho["manifesto"]["update_summary"]["skipped_risk_assessments"] == [{
        "cnpj": empresa["CNPJ"], "date": "2027-01-01", "type": "reassessment",
        "reason": "faturamento_indisponivel",
    }]


def test_reavaliacao_ja_expirada_ocorre_no_primeiro_dia_e_aguarda_dados(tmp_path):
    empresa = _fornecedor(1)
    avaliacao = _avaliacao(empresa, 1, expira="2026-07-29")
    empresa["Data_Disponibilidade_Financeira_2026"] = "2026-08-02"
    pai = _gravar_pai(tmp_path, [empresa], [avaliacao], [_contrato(empresa)])
    filho = atualizar_snapshot(pai, replace(CONFIG, probabilidade_reavaliacao_risco=1))
    assert _fontes(filho)["homologacoes_risco"]["Status_Homologacao"].tolist() == ["Expirada"]
    resumo = filho["manifesto"]["update_summary"]
    assert resumo["skipped_risk_assessments"] == [{
        "cnpj": empresa["CNPJ"], "date": "2026-07-31", "type": "reassessment",
        "reason": "faturamento_indisponivel",
    }]


@pytest.mark.parametrize("valor", [100.01, 30])
def test_conflito_com_pagamento_materializado_rejeita_filho(tmp_path, valor):
    empresa = _fornecedor(1, risco_alto=True)
    contrato = _contrato(empresa, fim="2026-12-31")
    data_pagamento = "2026-07-31" if valor > 100 else "2026-08-01"
    pai = _gravar_pai(
        tmp_path, [empresa], [_avaliacao(empresa, 1, expira="2026-07-31")], [contrato],
        [_pagamento(contrato, dia=data_pagamento, valor=valor)],
    )
    origem = {arquivo.name: arquivo.read_bytes() for arquivo in pai.parent.iterdir()}
    with pytest.raises(RawSnapshotError, match="PAG00000001"):
        atualizar_snapshot(pai, replace(CONFIG, probabilidade_reavaliacao_risco=1), snapshot_id="filho")
    assert not (pai.parent.parent / "filho").exists()
    assert {arquivo.name: arquivo.read_bytes() for arquivo in pai.parent.iterdir()} == origem


def test_renovacao_programada_apos_d1_nao_pode_sobrepor_ciclo_novo(tmp_path):
    empresa = _fornecedor(1)
    contrato = _contrato(empresa, inicio="2025-08-01", fim="2027-07-31", renovavel=True)
    renovacao = _aditamento(contrato, 1, "Renovação", "2026-09-01", "2027-07-31", 50)
    pai = _gravar_pai(tmp_path, [empresa], [_avaliacao(empresa, 1)], [contrato], aditamentos=[renovacao])
    with pytest.raises(RawSnapshotError, match="renovação 1 em 2026-09-01 sobrepõe"):
        atualizar_snapshot(pai, CONFIG, snapshot_id="filho")
    assert not (pai.parent.parent / "filho").exists()
