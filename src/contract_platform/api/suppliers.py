"""Cadastro legal, risco e métricas de fornecedores por publicação."""

import re
from datetime import date
from functools import lru_cache
from typing import Annotated

from fastapi import Query
from pydantic import BaseModel, Field, StringConstraints

from .analytics import _consultar, _linha, _linhas, _pagina
from .analytics_models import Dinheiro, Fornecedor, Pagina, RecorteCategorias
from .category_filters import chaves_categoria
from .models import Id, IdGlobal, falha_http

ATIVOS = "_metric_active_contracts(?::VARCHAR[], ?::VARCHAR[])"
DEPENDENCIA = "metric_supplier_active_dependency(?::VARCHAR[])"


class FiltroExercicio(RecorteCategorias):
    financial_year: int | None = Field(default=None, ge=1, le=9999)


class FiltroFornecedores(RecorteCategorias):
    economic_group_key: Id | None = None
    q: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] | None = None


class FiltroResumo(FiltroFornecedores, FiltroExercicio):
    pass


class FiltroLista(FiltroFornecedores):
    limit: int = Field(default=10, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=2147483647)


class FiltroCarteira(RecorteCategorias):
    limit: int = Field(default=10, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=2147483647)


class Cadastro(Fornecedor):
    supplier_hierarchy: str | None
    parent_supplier_key: str | None
    economic_group_legal_name: str | None


class Dependencia(BaseModel):
    active_contract_count: int
    active_annualized_value: Dinheiro | None
    latest_revenue_period_end_date: date | None
    latest_gross_revenue: Dinheiro | None
    active_dependency_ratio: float | None


class FornecedorAtivo(Cadastro, Dependencia):
    homologation_status: str | None
    final_risk: str | None


class Avaliacao(BaseModel):
    risk_assessment_id: str | None
    assessment_date: date | None
    expiration_date: date | None
    homologation_result: str | None
    homologation_status: str | None
    financial_risk: str | None
    labor_risk: str | None
    final_risk: str | None


class DependenciaCategoria(BaseModel):
    category_key: str | None
    category_name: str | None
    eligible_contract_count: int
    weighted_dependency_ratio: float | None


class CenarioFinanceiro(BaseModel):
    financial_scenario: str | None
    active_supplier_count: int


class HistoricoFinanceiro(BaseModel):
    financial_year: int
    gross_revenue: Dinheiro | None
    total_cost: Dinheiro | None
    net_income: Dinheiro | None
    net_margin: float | None


class ExercicioFornecedor(HistoricoFinanceiro):
    financial_period_end_date: date | None


class ResumoFornecedores(BaseModel):
    publication_id: IdGlobal
    as_of_date: date
    years: list[int]
    active_supplier_count: int
    category_dependency: list[DependenciaCategoria]
    weighted_dependency_ratio: float | None
    scenarios: list[CenarioFinanceiro]
    history: list[HistoricoFinanceiro]


class PerfilFornecedor(Cadastro):
    publication_id: IdGlobal
    as_of_date: date
    latest_assessment: Avaliacao | None
    dependency: Dependencia | None
    total_spending: Dinheiro | None
    years: list[int]
    history: list[ExercicioFornecedor]


class ContratoAtivo(BaseModel):
    contract_key: str
    contract_id: str
    contract_name: str | None
    category_name: str | None
    validity_start_date: date
    validity_end_date: date
    total_value: Dinheiro | None
    active_annualized_value: Dinheiro | None


def _selecao_fornecedores(filtros):
    sql = """
        SELECT s.* FROM vw_suppliers s
        WHERE (?::VARCHAR IS NULL OR s.supplier_key = ?)
          AND (?::VARCHAR IS NULL OR s.economic_group_key = ?)
    """
    valores = [filtros.supplier_key] * 2 + [filtros.economic_group_key] * 2
    if filtros.q:
        termo = filtros.q.lower()
        cnpj = re.sub(r"[^0-9]", "", termo) if re.fullmatch(r"[0-9. /-]+", termo) else ""
        sql += """
          AND (contains(lower(s.supplier_legal_name), ?)
               OR contains(lower(s.economic_group_legal_name), ?)
               OR contains(lower(s.economic_group_key), ?)
               OR (? <> '' AND contains(regexp_replace(s.supplier_cnpj, '[^0-9]', '', 'g'), ?)))
        """
        valores.extend([termo, termo, termo, cnpj, cnpj])
    return sql, valores


def _escopo(conexao, filtros):
    categorias = chaves_categoria(conexao, filtros)
    if filtros.supplier_key is None and filtros.economic_group_key is None and not filtros.q:
        return None, categorias
    sql, valores = _selecao_fornecedores(filtros)
    chaves = [chave for chave, in conexao.execute(
        f"SELECT supplier_key FROM ({sql})", valores,
    ).fetchall()]
    return chaves, categorias


def _cadastro(catalogo, filtros):
    sql, valores = _selecao_fornecedores(filtros)
    with catalogo.conectar_publicacao(filtros.publication_id) as conexao:
        categorias = chaves_categoria(conexao, filtros)
        if categorias is not None:
            sql += """AND EXISTS (SELECT 1 FROM vw_contracts c
                         WHERE c.supplier_key = s.supplier_key
                           AND c.category_key IN (SELECT unnest(?::VARCHAR[])))"""
            valores.append(categorias)
        return _pagina(
            conexao, "", ", ".join(Cadastro.model_fields), f"({sql})",
            "supplier_legal_name, supplier_key", valores, filtros,
        )


def _ativos(catalogo, filtros):
    with catalogo.conectar_publicacao(filtros.publication_id) as conexao:
        fornecedores, categorias = _escopo(conexao, filtros)
        fonte = f"""(
            SELECT s.*, d.active_contract_count, d.active_annualized_value,
                   d.latest_gross_revenue, d.latest_revenue_period_end_date,
                   d.active_dependency_ratio, r.homologation_status, r.final_risk
            FROM {DEPENDENCIA} d
            JOIN vw_suppliers s USING (supplier_key)
            LEFT JOIN metric_supplier_latest_rfi(?::VARCHAR[]) r USING (supplier_key)
            WHERE ?::VARCHAR[] IS NULL OR d.supplier_key IN (
                SELECT supplier_key FROM {ATIVOS}
            )
        )"""
        return _pagina(
            conexao, "", ", ".join(FornecedorAtivo.model_fields), fonte,
            "active_annualized_value DESC NULLS LAST, supplier_key",
            [fornecedores, fornecedores, categorias, fornecedores, categorias], filtros,
        )


def _resumo(catalogo, filtros):
    with catalogo.conectar_publicacao(filtros.publication_id) as conexao:
        escopo = _escopo(conexao, filtros)
        contexto = _linha(conexao, "SELECT as_of_date FROM analytics_run_context")
        dependencia = _linhas(conexao, """
            SELECT category_key, category_name, eligible_contract_count,
                   weighted_dependency_ratio, is_total
            FROM metric_category_active_dependency(?::VARCHAR[], ?::VARCHAR[])
            ORDER BY is_total DESC, weighted_dependency_ratio DESC NULLS LAST,
                     category_name, category_key
        """, escopo)
        total, *categorias = dependencia
        cenarios = _linhas(conexao, """
            SELECT * FROM metric_supplier_financial_scenarios(?::VARCHAR[], ?::VARCHAR[])
            ORDER BY active_supplier_count DESC, financial_scenario
        """, escopo)
        historico = _linhas(conexao, """
            SELECT * FROM metric_supplier_financial_history(NULL, ?::VARCHAR[], ?::VARCHAR[])
            ORDER BY financial_year
        """, escopo)
    return ResumoFornecedores(
        publication_id=filtros.publication_id, **contexto,
        years=[item["financial_year"] for item in historico],
        active_supplier_count=sum(item["active_supplier_count"] for item in cenarios),
        weighted_dependency_ratio=total["weighted_dependency_ratio"],
        category_dependency=categorias, scenarios=cenarios,
        history=[item for item in historico if filtros.financial_year in (None, item["financial_year"])],
    )


def _confirmar_fornecedor(conexao, chave):
    cadastro = _linhas(conexao, "SELECT * FROM vw_suppliers WHERE supplier_key = ?", [chave])
    if not cadastro:
        raise falha_http(404, "supplier_not_found", "Fornecedor indisponível nesta publicação.")
    return cadastro[0]


def _perfil(catalogo, chave, filtros):
    with catalogo.conectar_publicacao(filtros.publication_id) as conexao:
        cadastro = _confirmar_fornecedor(conexao, chave)
        contexto = _linha(conexao, "SELECT as_of_date FROM analytics_run_context")
        avaliacoes = _linhas(
            conexao, "SELECT * FROM metric_supplier_latest_rfi(?::VARCHAR[])", [[chave]],
        )
        dependencia = _linhas(conexao, f"SELECT * FROM {DEPENDENCIA}", [[chave]])
        gasto = _linha(conexao, """
            SELECT sum(payment_value) AS total_spending
            FROM metric_spending_payments(NULL, NULL, ?::VARCHAR[], ?::VARCHAR[])
        """, [[chave], chaves_categoria(conexao, filtros)])
        historico = _linhas(conexao, """
            SELECT financial_year, financial_period_end_date, gross_revenue, total_cost,
                   net_income, net_margin
            FROM vw_supplier_financials WHERE supplier_key = ?
            ORDER BY financial_year
        """, [chave])
    return PerfilFornecedor(
        publication_id=filtros.publication_id, **cadastro, **contexto, **gasto,
        latest_assessment=next(iter(avaliacoes), None), dependency=next(iter(dependencia), None),
        years=[item["financial_year"] for item in historico],
        history=[item for item in historico if filtros.financial_year in (None, item["financial_year"])],
    )


def _carteira(catalogo, chave, filtros):
    with catalogo.conectar_publicacao(filtros.publication_id) as conexao:
        _confirmar_fornecedor(conexao, chave)
        return _pagina(
            conexao, "", ", ".join(ContratoAtivo.model_fields), ATIVOS,
            "validity_end_date, contract_key", [[chave], chaves_categoria(conexao, filtros)], filtros,
        )


def registrar_fornecedores(app, catalogo):
    cadastro = lru_cache(maxsize=128)(lambda filtros: _cadastro(catalogo, filtros))
    ativos = lru_cache(maxsize=128)(lambda filtros: _ativos(catalogo, filtros))
    resumo = lru_cache(maxsize=128)(lambda filtros: _resumo(catalogo, filtros))
    perfil = lru_cache(maxsize=128)(lambda chave, filtros: _perfil(catalogo, chave, filtros))
    carteira = lru_cache(maxsize=128)(lambda chave, filtros: _carteira(catalogo, chave, filtros))

    @app.get("/api/supplier-dashboard/directory", response_model=Pagina[Cadastro], tags=["analytics"])
    def listar_cadastro(filtros: Annotated[FiltroLista, Query()]):
        return _consultar(cadastro, filtros)

    @app.get("/api/supplier-dashboard/active", response_model=Pagina[FornecedorAtivo], tags=["analytics"])
    def listar_ativos(filtros: Annotated[FiltroLista, Query()]):
        return _consultar(ativos, filtros)

    @app.get("/api/supplier-dashboard/summary", response_model=ResumoFornecedores, tags=["analytics"])
    def resumo_fornecedores(filtros: Annotated[FiltroResumo, Query()]):
        return _consultar(resumo, filtros)

    @app.get("/api/supplier-dashboard/{supplier_key}", response_model=PerfilFornecedor, tags=["analytics"])
    def perfil_fornecedor(supplier_key: Id, filtros: Annotated[FiltroExercicio, Query()]):
        return _consultar(perfil, supplier_key, filtros)

    @app.get("/api/supplier-dashboard/{supplier_key}/contracts", response_model=Pagina[ContratoAtivo],
             tags=["analytics"])
    def contratos_fornecedor(supplier_key: Id, filtros: Annotated[FiltroCarteira, Query()]):
        return _consultar(carteira, supplier_key, filtros)
