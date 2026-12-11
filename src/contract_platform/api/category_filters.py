"""Resolução de recortes sobre a dimensão de categorias de uma publicação."""

from typing import Literal

from .analytics_models import RecorteCategorias, RecortePeriodo

Escopo = Literal["category_macro_group", "category_group", "category_family", "category_name"]


def nivel_categoria(filtros: RecorteCategorias, padrao: Escopo = "category_macro_group") -> Escopo:
    if filtros.category_family or filtros.category_key or filtros.category_families or filtros.category_keys:
        return "category_name"
    if filtros.category_group or filtros.category_groups:
        return "category_family"
    if filtros.macro_group:
        return "category_group"
    return padrao


def colunas_mosaico(nivel: Escopo) -> str:
    return {
        "category_group": "d.category_macro_group, d.category_group",
        "category_family": "d.category_macro_group, d.category_group, d.category_family",
        "category_name": "d.category_key, d.category_name",
    }[nivel]


def chaves_fornecedor(conexao, fornecedor, grupo):
    if fornecedor is None and grupo is None:
        return None
    return [chave for chave, in conexao.execute(
        """SELECT supplier_key FROM vw_suppliers
           WHERE (?::VARCHAR IS NULL OR supplier_key = ?)
             AND (?::VARCHAR IS NULL OR economic_group_key = ?) ORDER BY supplier_key""",
        [fornecedor, fornecedor, grupo, grupo],
    ).fetchall()]


def predicados_categoria(filtros: RecorteCategorias):
    legados = (
        ("category_macro_group", filtros.macro_group),
        ("category_group", filtros.category_group),
        ("category_family", filtros.category_family),
        ("category_key", filtros.category_key),
    )
    condicoes, valores = [], []
    for coluna, valor in legados:
        if valor is not None:
            condicoes.append(f"{coluna} = ?")
            valores.append(valor)

    # A família é qualificada pelo grupo e o grupo pelo macrogrupo.
    # Segmentos vazios representam pais sem classificação na dimensão.
    grupo = "coalesce(category_macro_group, '') || '/' || coalesce(category_group, '')"
    familia = grupo + " || '/' || coalesce(category_family, '')"
    alternativas = []
    for expressao, selecao in (
        (grupo, filtros.category_groups),
        (familia, filtros.category_families),
        ("category_key", filtros.category_keys),
    ):
        if selecao:
            alternativas.append(f"({expressao}) IN (SELECT unnest(?::VARCHAR[]))")
            valores.append(list(dict.fromkeys(selecao)))

    if alternativas:
        condicoes.append("(" + " OR ".join(alternativas) + ")")
    return condicoes, valores


def chaves_categoria(conexao, filtros: RecorteCategorias):
    condicoes, valores = predicados_categoria(filtros)
    categorias = None
    if condicoes:
        restricao = " AND ".join(condicoes)
        categorias = [chave for chave, in conexao.execute(
            f"SELECT category_key FROM src_dim_category WHERE {restricao}", valores,
        ).fetchall()]
    return categorias


def chaves_analiticas(conexao, filtros: RecortePeriodo):
    fornecedores = chaves_fornecedor(conexao, filtros.supplier_key, filtros.economic_group_key)
    return fornecedores, chaves_categoria(conexao, filtros)
