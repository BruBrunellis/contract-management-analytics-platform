"""Contrato analítico da Visão de Categoria."""

from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import Query
from pydantic import BaseModel, Field, field_validator

from .analytics import _consultar, _linha
from .analytics_models import Dinheiro, RecorteCategorias
from .category_filters import predicados_categoria
from .models import ErroResposta, Id, IdGlobal

Escopo = Literal["category_macro_group", "category_group", "category_family", "category_name"]


class FiltrosCategoria(RecorteCategorias):
    economic_group_key: Id | None = None
    cutoff_date: date | None = None
    year: int | None = Field(default=None, ge=1, le=9999)
    window_months: int = 12

    @field_validator("window_months")
    @classmethod
    def validar_janela(cls, meses):
        if meses not in {6, 12, 24, 36, 48}:
            raise ValueError("A janela deve ter 6, 12, 24, 36 ou 48 meses.")
        return meses


class Posicao(BaseModel):
    contracted_value: Dinheiro | None
    paid_value: Dinheiro | None
    balance_value: Dinheiro | None


class Ano(BaseModel):
    contracted_value: Dinheiro | None
    paid_value: Dinheiro | None
    closing_balance: Dinheiro | None
    additional_value: Dinheiro | None


class Janela(BaseModel):
    current_start: date
    current_end: date
    previous_start: date
    previous_end: date
    current_contracted_value: Dinheiro | None
    previous_contracted_value: Dinheiro | None
    growth_ratio: float | None


class MesSpending(BaseModel):
    month: date
    amount: Dinheiro | None


class GrupoCategoria(Posicao):
    name: str


class ValorAnualCategoria(BaseModel):
    name: str
    contracted_value: Dinheiro | None


class MosaicoAnual(BaseModel):
    level: Escopo
    items: list[ValorAnualCategoria]


class ContratoPrincipal(BaseModel):
    contract_id: str
    contract_name: str | None
    supplier_legal_name: str | None
    category_name: str | None
    total_value: Dinheiro | None
    balance_value: Dinheiro | None
    renewal: bool
    additional_funding: bool


class FornecedorPrincipal(BaseModel):
    supplier_key: str
    supplier_legal_name: str | None
    total_spending: Dinheiro | None
    spending_concentration_ratio: float | None
    final_risk: str | None
    active_dependency_ratio: float | None


class VisaoCategoria(BaseModel):
    publication_id: IdGlobal
    as_of_date: date
    cutoff_date: date
    year: int
    years: list[int]
    position: Posicao
    annual: Ano
    comparison: Janela
    spending_total: Dinheiro | None
    action_count: int
    monthly_spending: list[MesSpending]
    scope_level: Escopo
    scopes: list[GrupoCategoria]
    annual_treemap: MosaicoAnual
    top_contracts: list[ContratoPrincipal]
    top_suppliers: list[FornecedorPrincipal]


def _linhas(conexao, sql, parametros=()):
    consulta = conexao.execute(sql, parametros)
    campos = [coluna[0] for coluna in consulta.description]
    return [dict(zip(campos, linha, strict=True)) for linha in consulta.fetchall()]


def _escopo(filtros):
    if filtros.category_family or filtros.category_key or filtros.category_families or filtros.category_keys:
        return "category_name"
    if filtros.category_group or filtros.category_groups:
        return "category_family"
    if filtros.macro_group:
        return "category_group"
    return "category_macro_group"


def _dimensoes(conexao, filtros, nivel):
    condicoes, valores = predicados_categoria(filtros)
    restricao = " WHERE " + " AND ".join(condicoes) if condicoes else ""
    grupos = conexao.execute(
        f"""SELECT coalesce({nivel}, 'Sem classificação') AS name, list(category_key ORDER BY category_key)
            FROM src_dim_category{restricao} GROUP BY name ORDER BY name""",
        valores,
    ).fetchall()
    categorias = [chave for _, chaves in grupos for chave in chaves] if condicoes else None
    fornecedores = None
    if filtros.supplier_key or filtros.economic_group_key:
        fornecedores = [chave for chave, in conexao.execute(
            """SELECT supplier_key FROM vw_suppliers
               WHERE (?::VARCHAR IS NULL OR supplier_key = ?)
                 AND (?::VARCHAR IS NULL OR economic_group_key = ?) ORDER BY supplier_key""",
            [filtros.supplier_key, filtros.supplier_key, filtros.economic_group_key, filtros.economic_group_key],
        ).fetchall()]
    return fornecedores, categorias, grupos


def _posicao(conexao, corte, fornecedores, categorias):
    return _linha(
        conexao,
        """SELECT contracted_value, paid_value, balance_value
           FROM metric_contract_position(?::DATE, ?::VARCHAR[], ?::VARCHAR[])""",
        [corte, fornecedores, categorias],
    )


def _mosaico_anual(conexao, nivel, fornecedores, categorias, ano):
    identidade = {
        "category_group": "d.category_macro_group",
        "category_family": "d.category_macro_group, d.category_group",
        "category_name": "d.category_key",
    }[nivel]
    itens = _linhas(
        conexao,
        f"""SELECT coalesce(d.{nivel}, 'Sem classificação') AS name,
                   sum(e.event_value) AS contracted_value
            FROM _metric_events(?::VARCHAR[], ?::VARCHAR[]) e
            JOIN src_dim_category d USING (category_key)
            WHERE e.event_kind <> 'payment' AND year(e.event_date) = ?
            GROUP BY {identidade}, d.{nivel}
            ORDER BY contracted_value DESC NULLS LAST, name, {identidade}""",
        [fornecedores, categorias, ano],
    )
    return MosaicoAnual(level=nivel, items=itens)


def _principais_contratos(conexao, fornecedores, categorias):
    return _linhas(
        conexao,
        """SELECT c.contract_id, c.contract_name, c.supplier_legal_name, c.category_name,
                  c.total_value, c.balance_value,
                  EXISTS (SELECT 1 FROM vw_renewals r
                          WHERE r.contract_key = c.contract_key AND r.amendment_type = 'renovacao') AS renewal,
                  EXISTS (SELECT 1 FROM vw_renewals r
                          WHERE r.contract_key = c.contract_key AND r.amendment_type = 'aporte') AS additional_funding
           FROM _metric_contract_scope(?::VARCHAR[], ?::VARCHAR[]) c
           ORDER BY c.total_value DESC NULLS LAST, c.contract_id LIMIT 5""",
        [fornecedores, categorias],
    )


def _principais_fornecedores(conexao, inicio, fim, fornecedores, categorias):
    return _linhas(
        conexao,
        """WITH ranking AS (
               SELECT supplier_key, supplier_legal_name, total_spending, spending_concentration_ratio
               FROM metric_spending(?::DATE, ?::DATE, ?::VARCHAR[], ?::VARCHAR[])
               ORDER BY total_spending DESC NULLS LAST, supplier_key LIMIT 5
           )
           SELECT r.*, risco.final_risk, dep.active_dependency_ratio
           FROM ranking r
           LEFT JOIN metric_supplier_latest_rfi(?::VARCHAR[]) risco USING (supplier_key)
           LEFT JOIN metric_supplier_active_dependency(?::VARCHAR[]) dep USING (supplier_key)
           ORDER BY r.total_spending DESC NULLS LAST, r.supplier_key""",
        [inicio, fim, fornecedores, categorias, fornecedores, fornecedores],
    )


def _calcular(catalogo, filtros):
    with catalogo.conectar_publicacao(filtros.publication_id) as conexao:
        referencia, = conexao.execute("SELECT as_of_date FROM analytics_run_context").fetchone()
        corte = filtros.cutoff_date or referencia
        if corte > referencia:
            raise ValueError("A data de corte deve ser igual ou anterior à data do snapshot.")
        ano = filtros.year or referencia.year
        inicio, fim = date(ano, 1, 1), date(ano, 12, 31)
        anos = {ano, referencia.year}
        anos.update(row[0] for row in conexao.execute("SELECT fiscal_year FROM _metric_years(NULL)").fetchall())
        nivel = _escopo(filtros)
        nivel_mosaico = "category_name" if nivel == "category_macro_group" else nivel
        fornecedores, categorias, grupos = _dimensoes(conexao, filtros, nivel)
        selecionados = [fornecedores, categorias]
        posicao = _posicao(conexao, corte, *selecionados)
        anual = _linha(
            conexao,
            """SELECT contratado.contracted_value, contratado.paid_value, contratado.additional_value,
                      fechamento.balance_value AS closing_balance
               FROM metric_contract_annual_flow(?::INTEGER[], ?::VARCHAR[], ?::VARCHAR[]) contratado
               CROSS JOIN metric_contract_year_close(?::INTEGER[], ?::VARCHAR[], ?::VARCHAR[]) fechamento""",
            [[ano], *selecionados] * 2,
        )
        comparacao = _linha(
            conexao,
            """SELECT current_start, current_end, previous_start, previous_end,
                      current_contracted_value, previous_contracted_value, growth_ratio
               FROM metric_contract_rolling(?::INTEGER, ?::VARCHAR[], ?::VARCHAR[])""",
            [filtros.window_months, *selecionados],
        )
        total, = conexao.execute(
            "SELECT sum(payment_value) FROM metric_spending_payments(?::DATE, ?::DATE, ?::VARCHAR[], ?::VARCHAR[])",
            [inicio, fim, *selecionados],
        ).fetchone()
        meses = _linhas(
            conexao,
            """WITH totais AS (
                   SELECT date_trunc('month', payment_date)::DATE AS month, sum(payment_value) AS amount
                   FROM metric_spending_payments(?::DATE, ?::DATE, ?::VARCHAR[], ?::VARCHAR[]) GROUP BY month
               )
               SELECT datas.mes::DATE AS month, totais.amount
               FROM generate_series(?::DATE, ?::DATE, INTERVAL '1 month') AS datas(mes)
               LEFT JOIN totais ON totais.month = datas.mes ORDER BY month""",
            [inicio, fim, *selecionados, inicio, fim],
        )
        atencao, = conexao.execute(
            """SELECT count(*) FROM metric_contract_expiry(?::VARCHAR[], ?::VARCHAR[])
               WHERE expiry_status IN ('expired', 'expires_in_30_days', 'expires_in_60_days', 'expires_in_90_days')""",
            selecionados,
        ).fetchone()
        escopos = [dict(name=nome, **_posicao(conexao, corte, fornecedores, chaves)) for nome, chaves in grupos]
        escopos.sort(key=lambda grupo: (grupo["contracted_value"] is None,
                                        -(grupo["contracted_value"] or Decimal(0)), grupo["name"]))
        mosaico = _mosaico_anual(conexao, nivel_mosaico, *selecionados, ano)
        contratos = _principais_contratos(conexao, *selecionados)
        ranking = _principais_fornecedores(conexao, inicio, fim, *selecionados)
    return VisaoCategoria(
        publication_id=filtros.publication_id, as_of_date=referencia, cutoff_date=corte, year=ano,
        years=sorted(anos, reverse=True), position=posicao, annual=anual, comparison=comparacao,
        spending_total=total, action_count=atencao, monthly_spending=meses,
        scope_level=nivel, scopes=escopos, annual_treemap=mosaico,
        top_contracts=contratos, top_suppliers=ranking,
    )


def registrar_categoria(app, catalogo):
    calcular = lru_cache(maxsize=128)(lambda filtros: _calcular(catalogo, filtros))

    @app.get("/api/category-dashboard", response_model=VisaoCategoria, tags=["analytics"],
             responses={404: {"model": ErroResposta}})
    def visao_categoria(filtros: Annotated[FiltrosCategoria, Query()]):
        return _consultar(calcular, filtros)
