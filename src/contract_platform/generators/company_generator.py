"""Gera empresas fictícias com relações coerentes entre receita, custos e equipe."""

import random
from datetime import datetime

import pandas as pd

from ..config import TIMEZONE, data_paths
from ..financial_horizon import HORIZONTE_LEGADO, INDICADORES_FINANCEIROS, coluna_disponibilidade

ATIVIDADES = [
    "Tecnologia", "Serviços", "Comércio", "Inteligência", "Rede", "Logística",
    "Soluções", "Engenharia", "Consultoria",
]
PERFIS_ATIVIDADE = {
    "Tecnologia": {"receita_func": (450_000, 1_300_000), "custo_func": (105_000, 250_000), "custo_operacional": (0.15, 0.32), "clt": (0.65, 0.90)},
    "Serviços": {"receita_func": (260_000, 650_000), "custo_func": (65_000, 155_000), "custo_operacional": (0.12, 0.28), "clt": (0.55, 0.85)},
    "Comércio": {"receita_func": (550_000, 1_800_000), "custo_func": (55_000, 135_000), "custo_operacional": (0.30, 0.60), "clt": (0.50, 0.80)},
    "Inteligência": {"receita_func": (350_000, 900_000), "custo_func": (100_000, 240_000), "custo_operacional": (0.10, 0.24), "clt": (0.65, 0.92)},
    "Rede": {"receita_func": (350_000, 1_000_000), "custo_func": (75_000, 180_000), "custo_operacional": (0.18, 0.38), "clt": (0.55, 0.85)},
    "Logística": {"receita_func": (300_000, 850_000), "custo_func": (55_000, 135_000), "custo_operacional": (0.25, 0.50), "clt": (0.60, 0.90)},
    "Soluções": {"receita_func": (350_000, 950_000), "custo_func": (80_000, 190_000), "custo_operacional": (0.15, 0.35), "clt": (0.55, 0.88)},
    "Engenharia": {"receita_func": (320_000, 900_000), "custo_func": (85_000, 200_000), "custo_operacional": (0.20, 0.42), "clt": (0.60, 0.90)},
    "Consultoria": {"receita_func": (300_000, 800_000), "custo_func": (95_000, 220_000), "custo_operacional": (0.10, 0.25), "clt": (0.65, 0.92)},
}
PREFIXOS = [
    "Alpha", "Beta", "Nexus", "Inovação", "Global", "Vanguarda", "Horizonte", "Prime",
    "Apex", "Eco", "Quantum", "Nova", "Orion", "Zenith", "Spectra", "Integra", "Altus",
    "Matrix", "Summit", "Synapse", "Stellar", "Omega", "Vertex", "Titan", "Atlas", "Infinity",
    "Synergy", "Pulse", "Aegis", "Vektor", "Luanda", "Camargo", "Mendes", "Castelo Brando",
    "Brado", "Cubo", "Equinox", "Vitta", "Estratta", "Safra", "Insper", "Positivo", "Avante",
    "Ascenty", "Kyndryl", "Sonda", "Lumina", "Helios", "Aether", "Paradigm", "Sentinel",
    "Stratos", "Chronos", "Prisma", "Genesis", "Optima", "Helix", "Solstice", "Astral",
    "Hyperion", "Kinetic", "Synthex", "Veloce", "Aeterna", "Valora", "Momentum", "Alvorada",
    "Pinnacle", "Beacon", "Dominium", "Virtus", "Crest", "Venture", "Ignite", "Conecta",
    "Prossiga", "Andrade", "Magalhães", "Pinheiro", "Faria", "Algar", "Stefanini", "Tivit", "Locaweb",
]


def gerar_cnpj_ficticio(*, rng=random):
    """Gera um CNPJ fictício no formato de matriz."""
    raiz = "".join(str(rng.randint(0, 9)) for _ in range(8))
    return f"{raiz[:2]}.{raiz[2:5]}.{raiz[5:]}/0001-{rng.randint(10, 99):02d}"


def gerar_cnpj_filial(cnpj_matriz, numero_filial):
    """Gera uma filial que preserva a raiz econômica da matriz."""
    digitos = "".join(filter(str.isdigit, cnpj_matriz))
    raiz, verificadores = digitos[:8], digitos[-2:]
    return f"{raiz[:2]}.{raiz[2:5]}.{raiz[5:]}/{numero_filial:04d}-{verificadores}"


def gerar_razao_social(atividade, *, rng=random):
    return f"{rng.choice(PREFIXOS)} {atividade} {rng.choice(['Ltda.', 'S.A.'])}"


def classificar_porte(faturamento):
    if faturamento < 360_000:
        return "Microempresa"
    if faturamento < 3_600_000:
        return "Pequeno"
    if faturamento < 10_000_000:
        return "Médio"
    return "Grande"


def definir_estagio(idade):
    if idade <= 7:
        return "Jovem"
    if idade <= 15:
        return "Em crescimento"
    if idade <= 35:
        return "Madura"
    return "Consolidada"


def definir_cenario(idade, *, rng=random):
    """Define um cenário financeiro; unicórnios são restritos a empresas jovens."""
    sorteio = rng.random()
    if idade <= 12 and sorteio < 0.03:
        return "Unicórnio"
    if sorteio < 0.15:
        return "Expansão"
    if sorteio < 0.23:
        return "Estagnada"
    if sorteio < 0.30:
        return "Em decadência"
    return "Normal"


def fator_faturamento_inicial(estagio, cenario, *, rng=random):
    faixas_estagio = {
        "Jovem": (0.8, 8.0),
        "Em crescimento": (3.0, 18.0),
        "Madura": (8.0, 45.0),
        "Consolidada": (15.0, 90.0),
    }
    fator = rng.uniform(*faixas_estagio[estagio])
    if cenario == "Unicórnio":
        fator *= rng.uniform(4.0, 10.0)
    elif cenario == "Expansão":
        fator *= rng.uniform(1.2, 2.0)
    elif cenario == "Em decadência":
        fator *= rng.uniform(0.5, 0.9)
    return fator


def taxa_crescimento(cenario, estagio, *, rng=random):
    if cenario == "Unicórnio":
        return rng.uniform(0.35, 0.80)
    if cenario == "Expansão":
        return rng.uniform(0.12, 0.35)
    if cenario == "Estagnada":
        return rng.uniform(-0.03, 0.03)
    if cenario == "Em decadência":
        return rng.uniform(-0.18, -0.05)
    if estagio == "Jovem":
        return rng.uniform(0.05, 0.18)
    if estagio == "Em crescimento":
        return rng.uniform(0.03, 0.12)
    return rng.uniform(-0.02, 0.08)


def gerar_indicadores_financeiros(capital, perfil, estagio, cenario, *, rng=random, horizonte=HORIZONTE_LEGADO):
    """Gera receita, custos e lucro conectando produtividade e estrutura de pessoal."""
    faturamentos = [round(capital * fator_faturamento_inicial(estagio, cenario, rng=rng), 2)]
    for _ in horizonte.periodos[1:]:
        crescimento = taxa_crescimento(cenario, estagio, rng=rng) + rng.uniform(-0.025, 0.025)
        faturamentos.append(round(max(faturamentos[-1] * (1 + crescimento), 50_000), 2))

    receita_por_funcionario = rng.uniform(*perfil["receita_func"])
    custo_anual_funcionario = rng.uniform(*perfil["custo_func"])
    custos, folhas, lucros_brutos, juros, lucros_liquidos = [], [], [], [], []
    for faturamento in faturamentos:
        funcionarios_ano = max(1, round(faturamento / receita_por_funcionario))
        folha = round(funcionarios_ano * custo_anual_funcionario, 2)
        custo_operacional = faturamento * rng.uniform(*perfil["custo_operacional"])
        custo_total = round(min(folha + custo_operacional, faturamento * 0.98), 2)
        lucro_bruto = round(faturamento - custo_total, 2)
        juros_divida = round(min(faturamento * rng.uniform(0.01, 0.05), lucro_bruto * 0.65), 2)
        custos.append(custo_total)
        folhas.append(folha)
        lucros_brutos.append(lucro_bruto)
        juros.append(juros_divida)
        lucros_liquidos.append(round(lucro_bruto - juros_divida, 2))
    return faturamentos, custos, folhas, lucros_brutos, juros, lucros_liquidos, receita_por_funcionario


def _raiz_cnpj(cnpj):
    return "".join(filter(str.isdigit, cnpj))[:8]


def _ano_de_perfil(horizonte, data_referencia):
    if data_referencia is None:
        return horizonte.periodos[-1].ano
    anos_liberados = (periodo.ano for periodo in horizonte.periodos if periodo.disponivel_em <= data_referencia)
    return max(anos_liberados, default=horizonte.periodos[0].ano)


def gerar_empresa_matriz(
    cnpjs_existentes, *, rng=random, raizes_reservadas=None,
    horizonte=HORIZONTE_LEGADO, data_referencia=None,
):
    """Gera uma matriz com dimensões operacionais derivadas da receita."""
    if raizes_reservadas is None:
        raizes_reservadas = {_raiz_cnpj(cnpj) for cnpj in cnpjs_existentes}
    cnpj = gerar_cnpj_ficticio(rng=rng)
    raiz = _raiz_cnpj(cnpj)
    while raiz in raizes_reservadas:
        cnpj = gerar_cnpj_ficticio(rng=rng)
        raiz = _raiz_cnpj(cnpj)
    cnpjs_existentes.add(cnpj)
    raizes_reservadas.add(raiz)

    atividade = rng.choice(ATIVIDADES)
    perfil = PERFIS_ATIVIDADE[atividade]
    ano_perfil = _ano_de_perfil(horizonte, data_referencia)
    ultima_fundacao = max(1, ano_perfil - 2)
    ano_fundacao = rng.randint(min(1970, ultima_fundacao), ultima_fundacao)
    idade = ano_perfil - ano_fundacao
    estagio = definir_estagio(idade)
    cenario = definir_cenario(idade, rng=rng)
    capital = round(rng.uniform(50_000, 8_000_000), 2)
    faturamentos, custos, folhas, lucros_brutos, juros, lucros_liquidos, receita_por_funcionario = gerar_indicadores_financeiros(
        capital, perfil, estagio, cenario, rng=rng, horizonte=horizonte
    )
    faturamento_perfil = faturamentos[ano_perfil - horizonte.periodos[0].ano]
    total_funcionarios = max(1, round(faturamento_perfil / receita_por_funcionario))
    funcionarios_clt = round(total_funcionarios * rng.uniform(*perfil["clt"]))

    empresa = {
        "CNPJ": cnpj,
        "CNPJ8": raiz,
        "CNPJ_Matriz": cnpj,
        "Razao_Social": gerar_razao_social(atividade, rng=rng),
        "Atividade_Economica": atividade,
        "Ano_Fundacao": ano_fundacao,
        "Idade_Empresa": idade,
        "Estagio_Empresa": estagio,
        "Cenario_Financeiro": cenario,
        "Hierarquia": "Matriz",
        "Capital_Social": capital,
        "Porte_Empresa": classificar_porte(faturamento_perfil),
        "Receita_Por_Funcionario": round(faturamento_perfil / total_funcionarios, 2),
        "Num_Func_CLT": funcionarios_clt,
        "Num_Func_PJ": total_funcionarios - funcionarios_clt,
        "Num_Total_Func": total_funcionarios,
        "Processos_Trabalhistas": round(total_funcionarios * rng.uniform(0.0, 0.12)),
    }
    for ano, faturamento, custo, folha, lucro_bruto, juros_divida, lucro_liquido in zip(
        horizonte.anos, faturamentos, custos, folhas, lucros_brutos, juros, lucros_liquidos
    ):
        empresa[f"Faturamento_{ano}"] = faturamento
        empresa[f"Custo_{ano}"] = custo
        empresa[f"Custo_Folha_{ano}"] = folha
        empresa[f"Lucro_Bruto_{ano}"] = lucro_bruto
        empresa[f"Juros_Divida_{ano}"] = juros_divida
        empresa[f"Lucro_Liquido_{ano}"] = lucro_liquido
    return empresa


def gerar_filiais(matriz, *, rng=random, horizonte=HORIZONTE_LEGADO, data_referencia=None):
    """Gera de uma a três filiais, sempre menores que sua matriz."""
    ano_perfil = _ano_de_perfil(horizonte, data_referencia)
    campos_monetarios = [
        "Capital_Social",
        *[
            f"{indicador}_{ano}"
            for indicador in INDICADORES_FINANCEIROS
            for ano in horizonte.anos
        ],
    ]
    filiais = []
    for numero_filial in range(2, rng.randint(2, 4) + 1):
        fator = rng.uniform(0.10, 0.40)
        total_funcionarios = max(1, round(matriz["Num_Total_Func"] * fator))
        funcionarios_clt = min(total_funcionarios, round(matriz["Num_Func_CLT"] * fator))
        filial = {
            "CNPJ": gerar_cnpj_filial(matriz["CNPJ"], numero_filial),
            "CNPJ8": matriz["CNPJ8"],
            "CNPJ_Matriz": matriz["CNPJ"],
            "Razao_Social": f"{matriz['Razao_Social']} - Filial {numero_filial:04d}",
            "Atividade_Economica": matriz["Atividade_Economica"],
            "Ano_Fundacao": matriz["Ano_Fundacao"],
            "Idade_Empresa": matriz["Idade_Empresa"],
            "Estagio_Empresa": matriz["Estagio_Empresa"],
            "Cenario_Financeiro": matriz["Cenario_Financeiro"],
            "Hierarquia": "Filial",
            "Porte_Empresa": classificar_porte(matriz[f"Faturamento_{ano_perfil}"] * fator),
            "Receita_Por_Funcionario": matriz["Receita_Por_Funcionario"],
            "Num_Func_CLT": funcionarios_clt,
            "Num_Func_PJ": total_funcionarios - funcionarios_clt,
            "Num_Total_Func": total_funcionarios,
            "Processos_Trabalhistas": round(matriz["Processos_Trabalhistas"] * fator),
        }
        filial.update({campo: round(matriz[campo] * fator, 2) for campo in campos_monetarios})
        for ano in horizonte.anos:
            coluna = coluna_disponibilidade(ano)
            if coluna in matriz:
                filial[coluna] = matriz[coluna]
        filiais.append(filial)
    return filiais


def gerar_tabela_empresas(
    qtd=300,
    percentual_matrizes_grandes_com_filiais=0.50,
    *,
    rng=random,
    cnpjs_reservados=(),
    horizonte=HORIZONTE_LEGADO,
    data_referencia=None,
):
    """Gera matrizes e filiais conforme o percentual informado."""
    if qtd <= 0:
        raise ValueError("A quantidade de empresas deve ser positiva.")
    if not 0 <= percentual_matrizes_grandes_com_filiais <= 1:
        raise ValueError("O percentual de matrizes com filiais deve estar entre 0 e 1.")
    cnpjs_existentes = set(cnpjs_reservados)
    raizes_reservadas = {_raiz_cnpj(cnpj) for cnpj in cnpjs_existentes}
    matrizes = [
        gerar_empresa_matriz(
            cnpjs_existentes, rng=rng, raizes_reservadas=raizes_reservadas,
            horizonte=horizonte, data_referencia=data_referencia,
        )
        for _ in range(qtd)
    ]
    matrizes_grandes = [matriz for matriz in matrizes if matriz["Porte_Empresa"] == "Grande"]
    qtd_selecionadas = round(len(matrizes_grandes) * percentual_matrizes_grandes_com_filiais)
    selecionadas = rng.sample(matrizes_grandes, qtd_selecionadas)
    filiais = [
        filial
        for matriz in selecionadas
        for filial in gerar_filiais(matriz, rng=rng, horizonte=horizonte, data_referencia=data_referencia)
    ]
    return pd.DataFrame([*matrizes, *filiais])


def main():
    df_empresas = gerar_tabela_empresas(qtd=300)
    raw_dir = data_paths().raw
    raw_dir.mkdir(parents=True, exist_ok=True)
    identificador_lote = datetime.now(TIMEZONE).strftime("%Y%m%d_%H%M%S")
    arquivo_saida = raw_dir / f"empresas_{identificador_lote}.csv"
    df_empresas.to_csv(arquivo_saida, index=False, encoding="utf-8-sig")
    print(f"Arquivo gerado: {arquivo_saida}")
    print(f"Matrizes: {(df_empresas['Hierarquia'] == 'Matriz').sum()}")
    print(f"Filiais: {(df_empresas['Hierarquia'] == 'Filial').sum()}")


if __name__ == "__main__":
    main()
