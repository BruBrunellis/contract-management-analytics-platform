"""Gera avaliações anuais de risco e homologação para fornecedores fictícios."""

from datetime import date, datetime, timedelta
from math import isfinite

import pandas as pd
from dateutil.relativedelta import relativedelta

from ..config import TIMEZONE, data_paths
from ..financial_horizon import HORIZONTE_LEGADO, coluna_disponibilidade

COLUNAS_RISCO = (
    "Id_Avaliacao_Risco", "CNPJ", "Data_Avaliacao", "Data_Ultima_Homologacao", "Data_Expiracao",
    "Resultado_Homologacao", "Status_Homologacao", "Risco_Financeiro", "Risco_Trabalhista",
    "Rating_Credito", "Risco_Final", "Indice_Juros_Sobre_Receita", "Tendencia_Faturamento",
    "Margem_Liquida", "Indice_Processos_Trabalhistas",
)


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


def data_disponibilidade(empresa, periodo):
    publicada = empresa.get(coluna_disponibilidade(periodo.ano))
    if pd.isna(publicada) or publicada == "":
        return periodo.disponivel_em
    try:
        return date.fromisoformat(str(publicada))
    except ValueError:
        return None


def faturamento_disponivel(empresa, data_evento, ano, *, horizonte=HORIZONTE_LEGADO):
    """Retorna o faturamento do exercício liberado até o evento, inclusive zero."""
    periodo = horizonte.periodo(ano)
    if periodo is not None:
        disponivel_em = data_disponibilidade(empresa, periodo)
        if disponivel_em is not None and disponivel_em <= data_evento:
            return _numero(empresa, f"Faturamento_{ano}")
    return None


def avaliar_risco_na_data(empresa, data_evento, identificador, *, horizonte=HORIZONTE_LEGADO, ano=None):
    """Calcula uma avaliação ou devolve o motivo da falta de insumos."""
    ano = data_evento.year if ano is None else ano
    return _avaliar_exercicio(empresa, ano, data_evento, data_evento, identificador, horizonte)


def _avaliar_exercicio(empresa, ano, data_evento, data_referencia, identificador, horizonte):
    faturamento = faturamento_disponivel(empresa, data_evento, ano, horizonte=horizonte)
    if faturamento is None:
        return None, "faturamento_indisponivel"
    if faturamento <= 0:
        return None, "faturamento_sem_base_para_indices"
    anterior = faturamento_disponivel(empresa, data_evento, ano - 1, horizonte=horizonte)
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
        empresa, identificador, data_evento, data_referencia,
        faturamento, anterior if anterior is not None else faturamento, juros, lucro,
    ), None


def gerar_homologacoes_risco(df_empresas, data_referencia=None, *, horizonte=HORIZONTE_LEGADO):
    """Cria avaliações usando os indicadores liberados de cada fornecedor."""
    data_referencia = data_referencia or datetime.now(TIMEZONE).date()
    registros = []
    for empresa in df_empresas.to_dict("records"):
        for periodo in horizonte.periodos:
            data_avaliacao = data_disponibilidade(empresa, periodo)
            if data_avaliacao is None or data_avaliacao > data_referencia:
                continue
            registro, _ = _avaliar_exercicio(
                empresa, periodo.ano, data_avaliacao, data_referencia, len(registros) + 1, horizonte,
            )
            if registro is not None:
                registros.append(registro)
    return pd.DataFrame(registros, columns=COLUNAS_RISCO)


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
