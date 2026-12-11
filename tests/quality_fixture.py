"""Snapshot determinístico com rejeições independentes em staging e curated."""

import json
from datetime import date

import pandas as pd

from contract_platform.generate_raw import RawGenerationConfig, gerar_snapshot_inicial
from contract_platform.job_operations import executar_operacao
from contract_platform.raw_snapshot_framework import sha256_arquivo


def snapshot_com_rejeicoes(raw_dir):
    raw = gerar_snapshot_inicial(RawGenerationConfig(
        scenario_id="Investigação de qualidade", qtd_empresas=20, seed=42, data_referencia=date(2026, 7, 30),
    ), raw_dir)
    manifesto = raw["manifesto"]
    caminho = raw["arquivo_manifesto"]
    fonte = manifesto["sources"]["pagamentos"]
    pagamentos = caminho.parent / fonte["path"]
    dados = pd.read_csv(pagamentos, dtype=str, keep_default_na=False)
    dados.loc[:11, "Centro_Custo"] = "Inválido"
    dados.loc[1, "Cód_Pagamento"] = dados.loc[0, "Cód_Pagamento"]
    dados.loc[:10, "Valor_Pago"] = "25.25"
    dados.loc[11, "Valor_Pago"] = "-inf"
    dados.loc[12, "CNPJ"] = "00000000000000"
    dados.loc[12, "Valor_Pago"] = "50.50"
    dados.to_csv(pagamentos, index=False, encoding="utf-8-sig")
    fonte["sha256"] = sha256_arquivo(pagamentos)
    caminho.write_text(json.dumps(manifesto, ensure_ascii=False), encoding="utf-8")
    return caminho, manifesto


def executar_job(fila, operacao, entradas, **parametros):
    job_id = fila.submeter(operacao, entradas=entradas, parametros=parametros)
    assert fila.processar_proximo(lambda job: executar_operacao(fila, job)) == job_id
    return fila.consultar(job_id)
