"""Padroniza e valida a fonte RAW de empresas para a camada STAGING."""

import re
from pathlib import Path

import pandas as pd

from ..config import data_paths
from ..financial_horizon import HORIZONTE_LEGADO, INDICADORES_FINANCEIROS, coluna_disponibilidade
from .staging_framework import (
    adicionar_erro,
    adicionar_linhagem,
    construir_resultado_staging,
    escrever_parquet,
    localizar_arquivo_versionado,
    validar_colunas_obrigatorias,
)

RENOMEAR_COLUNAS = {
    "CNPJ": "cnpj",
    "CNPJ8": "cnpj8",
    "CNPJ_Matriz": "cnpj_matriz",
    "Razao_Social": "razao_social",
    "Hierarquia": "hierarquia",
    "Capital_Social": "capital_social",
    "Porte_Empresa": "porte_empresa",
    "Num_Func_CLT": "num_func_clt",
    "Num_Func_PJ": "num_func_pj",
    "Num_Total_Func": "num_total_func",
    "Processos_Trabalhistas": "processos_trabalhistas",
}
COLUNAS_INTEIRAS = ["num_func_clt", "num_func_pj", "num_total_func", "processos_trabalhistas"]
COLUNAS_NUMERICAS = ["capital_social", *COLUNAS_INTEIRAS]
COLUNAS_COMPARAR_MATRIZ = ["capital_social", "num_total_func"]


def normalizar_identificador(valor):
    """Remove formatação de CNPJ e preserva nulos como texto vazio."""
    if pd.isna(valor):
        return ""
    return re.sub(r"\D", "", str(valor))


def localizar_arquivo_empresas():
    """Retorna a versão mais recente da fonte RAW de empresas."""
    return localizar_arquivo_versionado(data_paths().raw, "empresas_*.csv", "empresas")


def preparar_dataframe(
    arquivo_origem, data_carga=None, identificador_lote=None, *, horizonte=HORIZONTE_LEGADO,
):
    """Lê a origem, padroniza nomes, tipos e colunas de linhagem."""
    bruto = pd.read_csv(
        arquivo_origem,
        dtype={"CNPJ": "string", "CNPJ8": "string", "CNPJ_Matriz": "string"},
    )
    validar_colunas_obrigatorias(bruto.columns, RENOMEAR_COLUNAS, "empresas")
    df = bruto.rename(columns=RENOMEAR_COLUNAS)
    df.columns = [coluna.lower() for coluna in df.columns]

    for coluna in ("cnpj", "cnpj8", "cnpj_matriz"):
        df[coluna] = df[coluna].map(normalizar_identificador).astype("string")
    for coluna in ("razao_social", "hierarquia", "porte_empresa"):
        df[coluna] = df[coluna].astype("string").str.strip()
    df["capital_social"] = pd.to_numeric(df["capital_social"], errors="coerce")
    for coluna in COLUNAS_INTEIRAS:
        df[coluna] = pd.to_numeric(df[coluna], errors="coerce").astype("Int64")
    df = preparar_indicadores_financeiros(df, horizonte)
    return adicionar_linhagem(df, arquivo_origem, data_carga, identificador_lote)


def preparar_indicadores_financeiros(df, horizonte):
    """Tipa indicadores e isola problemas financeiros no exercício correspondente."""
    matriz = df["hierarquia"].eq("Matriz") & ~df["cnpj"].duplicated(keep=False)
    filial = df["hierarquia"].eq("Filial")
    ausentes = pd.Series(pd.NA, index=df.index, dtype="string")
    colunas = {}
    for periodo in horizonte.periodos:
        ano = periodo.ano
        erros = pd.Series("", index=df.index, dtype="string")
        coluna = coluna_disponibilidade(ano).lower()
        origem = df.get(coluna, ausentes)
        datas = pd.to_datetime(origem, format="%Y-%m-%d", errors="coerce")
        adicionar_erro(erros, origem.notna() & datas.isna(), "disponibilidade financeira inválida")
        colunas[coluna] = datas.fillna(pd.Timestamp(periodo.disponivel_em)).dt.date
        for indicador in INDICADORES_FINANCEIROS:
            coluna = f"{indicador.lower()}_{ano}"
            origem = df.get(coluna, ausentes)
            valores = pd.to_numeric(origem, errors="coerce").astype("Float64")
            invalidos = origem.notna() & (valores.isna() | valores.isin([float("inf"), -float("inf")]))
            adicionar_erro(erros, invalidos, f"{coluna} inválido")
            valores = valores.mask(invalidos)
            valores_matriz = pd.Series(valores[matriz].array, index=df.loc[matriz, "cnpj"])
            referencia = df["cnpj_matriz"].map(valores_matriz)
            adicionar_erro(erros, filial & valores.gt(referencia).fillna(False), f"{coluna} maior que o valor da matriz")
            colunas[coluna] = valores
        colunas[f"erro_financeiro_{ano}"] = erros
    return pd.concat([df.drop(columns=list(colunas), errors="ignore"), pd.DataFrame(colunas)], axis=1)


def validar_empresas(df):
    """Retorna erros técnicos por linha, sem alterar a fonte de origem."""
    erros = pd.Series("", index=df.index, dtype="string")

    adicionar_erro(erros, df["cnpj"].eq(""), "cnpj ausente")
    adicionar_erro(erros, ~df["cnpj"].str.fullmatch(r"\d{14}", na=False), "cnpj deve conter 14 dígitos")
    adicionar_erro(erros, df["cnpj"].duplicated(keep=False) & df["cnpj"].ne(""), "cnpj duplicado")
    adicionar_erro(erros, df["cnpj8"].eq(""), "cnpj8 ausente")
    adicionar_erro(erros, ~df["cnpj8"].str.fullmatch(r"\d{8}", na=False), "cnpj8 deve conter 8 dígitos")
    adicionar_erro(erros, df["cnpj8"].ne(df["cnpj"].str[:8]), "cnpj8 divergente do cnpj")
    adicionar_erro(erros, df["razao_social"].isna() | df["razao_social"].eq(""), "razao_social ausente")
    adicionar_erro(erros, ~df["hierarquia"].isin(["Matriz", "Filial"]), "hierarquia inválida")
    adicionar_erro(erros, ~df["porte_empresa"].isin(["Microempresa", "Pequeno", "Médio", "Grande"]), "porte_empresa inválido")

    for coluna in COLUNAS_NUMERICAS:
        adicionar_erro(erros, df[coluna].isna(), f"{coluna} ausente ou inválido")
        adicionar_erro(erros, df[coluna].lt(0), f"{coluna} não pode ser negativo")
    adicionar_erro(
        erros,
        (df["num_func_clt"] + df["num_func_pj"]).ne(df["num_total_func"]),
        "total de funcionários divergente de clt + pj",
    )

    mascaras_matriz = df["hierarquia"].eq("Matriz")
    mascaras_filial = df["hierarquia"].eq("Filial")
    adicionar_erro(erros, mascaras_matriz & df["cnpj_matriz"].ne(df["cnpj"]), "matriz deve referenciar o próprio cnpj")
    adicionar_erro(erros, mascaras_filial & df["cnpj_matriz"].eq(""), "filial sem cnpj_matriz")

    matrizes = df.loc[mascaras_matriz, ["cnpj", *COLUNAS_COMPARAR_MATRIZ]].copy()
    matrizes = matrizes.rename(columns={"cnpj": "cnpj_matriz", **{coluna: f"matriz_{coluna}" for coluna in COLUNAS_COMPARAR_MATRIZ}})
    matrizes = matrizes.loc[~matrizes["cnpj_matriz"].duplicated(keep=False)]
    filiais = df.loc[mascaras_filial, ["cnpj_matriz", *COLUNAS_COMPARAR_MATRIZ]].merge(
        matrizes,
        on="cnpj_matriz",
        how="left",
    )
    indices_filiais = df.index[mascaras_filial]
    adicionar_erro(erros, mascaras_filial & ~df["cnpj_matriz"].isin(matrizes["cnpj_matriz"]), "cnpj_matriz não encontrado ou não é matriz")
    for coluna in COLUNAS_COMPARAR_MATRIZ:
        maior_que_matriz = filiais[coluna].gt(filiais[f"matriz_{coluna}"]).fillna(False)
        mascara_global = pd.Series(False, index=df.index)
        mascara_global.loc[indices_filiais] = maior_que_matriz.to_numpy()
        adicionar_erro(erros, mascara_global, f"{coluna} maior que o valor da matriz")
    return erros


def executar_staging(
    arquivo_origem=None,
    identificador_lote=None,
    data_carga=None,
    staging_dir=None,
    exceptions_dir=None,
    *,
    horizonte=HORIZONTE_LEGADO,
):
    """Executa a transformação RAW → STAGING de empresas."""
    if staging_dir is None:
        staging_dir = data_paths().staging
    if exceptions_dir is None:
        exceptions_dir = data_paths().staging_exceptions
    arquivo_origem = arquivo_origem or localizar_arquivo_empresas()
    df = preparar_dataframe(arquivo_origem, data_carga, identificador_lote, horizonte=horizonte)
    erros = validar_empresas(df)
    df["validation_errors"] = erros

    sufixo = f"_{identificador_lote}" if identificador_lote else ""
    arquivo_staging = Path(staging_dir) / f"stg_empresas{sufixo}.parquet"
    arquivo_excecoes = Path(exceptions_dir) / f"stg_empresas_invalidas{sufixo}.parquet"
    validas = df.loc[df["validation_errors"].eq("")].drop(columns="validation_errors")
    invalidas = df.loc[df["validation_errors"].ne("")]
    schema = escrever_parquet(validas, arquivo_staging)
    escrever_parquet(invalidas, arquivo_excecoes)

    print(f"Fonte RAW: {Path(arquivo_origem).name}")
    print(f"Registros válidos: {len(validas)}")
    print(f"Registros com exceção: {len(invalidas)}")
    return construir_resultado_staging(
        tabela="stg_empresas",
        arquivo_origem=arquivo_origem,
        arquivo_staging=arquivo_staging,
        arquivo_excecoes=arquivo_excecoes,
        total_origem=len(df),
        total_validos=len(validas),
        total_invalidos=len(invalidas),
        schema=schema,
        erros=erros,
    )


def main():
    executar_staging()


if __name__ == "__main__":
    main()
