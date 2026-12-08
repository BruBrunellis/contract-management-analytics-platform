"""Gera avaliações anuais de risco e homologação para fornecedores fictícios."""

from datetime import date, datetime, timedelta
from math import isfinite

import pandas as pd
from dateutil.relativedelta import relativedelta

from ..config import TIMEZONE, data_paths

ANOS_AVALIACAO = range(2022, 2027)


def localizar_arquivo_empresas():
    arquivos = sorted(data_paths().raw.glob("empresas_*.csv"))
    if not arquivos:
        raise FileNotFoundError("Nenhum arquivo versionado de empresas foi encontrado.")
    return arquivos[-1]


def classificar_risco_financeiro(juros_sobre_receita, tendencia_faturamento, margem_liquida, cenario):
    pontos = 0
    pontos += 2 if juros_sobre_receita >= 0.045 else 1 if juros_sobre_receita >= 0.025 else 0
    pontos += 2 if tendencia_faturamento <= -0.08 else 1 if tendencia_faturamento <= 0 else 0
    pontos += 2 if margem_liquida <= 0.03 else 1 if margem_liquida <= 0.08 else 0
    pontos += 1 if cenario == "Em decadência" else 0
    return "Alto" if pontos >= 4 else "Médio" if pontos >= 2 else "Baixo", pontos


def classificar_risco_trabalhista(processos_por_100_funcionarios):
    if processos_por_100_funcionarios > 8:
        return "Alto", 3
    if processos_por_100_funcionarios > 3:
        return "Médio", 2
    return "Baixo", 1


def definir_rating(pontos_financeiros):
    ratings = {0: "AAA", 1: "AA", 2: "A", 3: "BBB", 4: "BB", 5: "B", 6: "CCC", 7: "CC"}
    return ratings.get(min(pontos_financeiros, 7), "D")


def maior_risco(risco_financeiro, risco_trabalhista):
    ordem = {"Baixo": 1, "Médio": 2, "Alto": 3}
    return max((risco_financeiro, risco_trabalhista), key=ordem.get)


def _montar_avaliacao(
    empresa, identificador, data_avaliacao, data_referencia,
    faturamento, faturamento_anterior, juros, lucro_liquido,
):
    tendencia = faturamento / faturamento_anterior - 1
    juros_sobre_receita = juros / faturamento
    margem_liquida = lucro_liquido / faturamento
    processos_por_100 = (
        float(empresa["Processos_Trabalhistas"]) / max(float(empresa["Num_Total_Func"]), 1) * 100
    )
    risco_financeiro, pontos = classificar_risco_financeiro(
        juros_sobre_receita, tendencia, margem_liquida, empresa["Cenario_Financeiro"]
    )
    risco_trabalhista, _ = classificar_risco_trabalhista(processos_por_100)
    risco_final = maior_risco(risco_financeiro, risco_trabalhista)
    aprovado = risco_final != "Alto"
    expiracao = data_avaliacao + relativedelta(years=4) - timedelta(days=1) if aprovado else None
    status = "Negada" if not aprovado else "Expirada" if expiracao < data_referencia else "Ativa"
    return {
        "Id_Avaliacao_Risco": f"RSK{identificador:09d}",
        "CNPJ": empresa["CNPJ"],
        "Data_Avaliacao": data_avaliacao.isoformat(),
        "Data_Ultima_Homologacao": data_avaliacao.isoformat() if aprovado else "",
        "Data_Expiracao": expiracao.isoformat() if aprovado else "",
        "Resultado_Homologacao": "Aprovada" if aprovado else "Reprovada",
        "Status_Homologacao": status,
        "Risco_Financeiro": risco_financeiro,
        "Risco_Trabalhista": risco_trabalhista,
        "Rating_Credito": definir_rating(pontos),
        "Risco_Final": risco_final,
        "Indice_Juros_Sobre_Receita": round(juros_sobre_receita, 4),
        "Tendencia_Faturamento": round(tendencia, 4),
        "Margem_Liquida": round(margem_liquida, 4),
        "Indice_Processos_Trabalhistas": round(processos_por_100, 4),
    }


def _numero(empresa, campo):
    valor = empresa.get(campo)
    if pd.isna(valor) or valor == "":
        return None
    try:
        valor = float(valor)
    except (TypeError, ValueError):
        return None
    return valor if isfinite(valor) else None


def faturamento_disponivel(empresa, data_evento, ano):
    """Retorna o faturamento do exercício publicado até o evento, inclusive zero."""
    publicada = empresa.get(f"Data_Disponibilidade_Financeira_{ano}")
    # O RAW legado disponibiliza seus exercícios nas avaliações anuais de 1º de janeiro.
    disponivel_em = (
        date(ano, 1, 1) if pd.isna(publicada) or publicada == ""
        else date.fromisoformat(str(publicada))
    )
    if disponivel_em <= data_evento:
        return _numero(empresa, f"Faturamento_{ano}")
    return None


def avaliar_risco_na_data(empresa, data_evento, identificador):
    """Calcula uma avaliação ou devolve o motivo da falta de insumos."""
    ano = data_evento.year
    faturamento = faturamento_disponivel(empresa, data_evento, ano)
    if faturamento is None:
        return None, "faturamento_indisponivel"
    if faturamento <= 0:
        return None, "faturamento_sem_base_para_indices"
    anterior = faturamento_disponivel(empresa, data_evento, ano - 1) if ano > 1 else None
    juros = _numero(empresa, f"Juros_Divida_{ano}")
    lucro = _numero(empresa, f"Lucro_Liquido_{ano}")
    processos = _numero(empresa, "Processos_Trabalhistas")
    funcionarios = _numero(empresa, "Num_Total_Func")
    cenario = empresa.get("Cenario_Financeiro")
    if None in (juros, lucro, processos, funcionarios) or pd.isna(cenario) or not cenario:
        return None, "indicadores_de_risco_indisponiveis"
    if anterior is not None and anterior <= 0:
        return None, "faturamento_anterior_sem_base_para_tendencia"
    return _montar_avaliacao(
        empresa, identificador, data_evento, data_evento,
        faturamento, anterior if anterior is not None else faturamento, juros, lucro,
    ), None


def gerar_homologacoes_risco(df_empresas, data_referencia=None):
    """Cria uma avaliação anual por empresa, usando os indicadores daquele ano."""
    data_referencia = data_referencia or datetime.now(TIMEZONE).date()
    registros = []
    for _, empresa in df_empresas.iterrows():
        for ano in ANOS_AVALIACAO:
            faturamento = float(empresa[f"Faturamento_{ano}"])
            anterior = faturamento if ano == 2022 else float(
                empresa.get(f"Faturamento_{ano - 1}", faturamento)
            )
            registros.append(_montar_avaliacao(
                empresa, len(registros) + 1, date(ano, 1, 1), data_referencia,
                faturamento, anterior, float(empresa[f"Juros_Divida_{ano}"]),
                float(empresa[f"Lucro_Liquido_{ano}"]),
            ))
    return pd.DataFrame(registros)


def main():
    arquivo_empresas = localizar_arquivo_empresas()
    df_empresas = pd.read_csv(arquivo_empresas, dtype={"CNPJ": "string"})
    df_riscos = gerar_homologacoes_risco(df_empresas)
    identificador_lote = datetime.now(TIMEZONE).strftime("%Y%m%d_%H%M%S")
    arquivo_saida = data_paths().raw / f"homologacoes_risco_{identificador_lote}.csv"
    df_riscos.to_csv(arquivo_saida, index=False, encoding="utf-8-sig")
    print(f"Arquivo de risco gerado: {arquivo_saida}")
    print(f"Avaliações: {len(df_riscos)}")
    print(f"Homologações aprovadas: {(df_riscos['Resultado_Homologacao'] == 'Aprovada').sum()}")


if __name__ == "__main__":
    main()
