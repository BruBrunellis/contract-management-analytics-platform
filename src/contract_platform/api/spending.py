"""Consultas de pagamentos da publicação selecionada."""

from datetime import date
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import Query
from pydantic import BaseModel, Field

from .analytics import _consultar, _linha, _linhas, _pagina
from .analytics_models import Dinheiro, Pagamento, Pagina, RecortePeriodo
from .category_filters import Escopo, chaves_analiticas, colunas_mosaico, nivel_categoria
from .models import IdGlobal

Granularidade = Literal["year", "quarter", "month"]
INTERVALOS = {"year": "1 year", "quarter": "3 months", "month": "1 month"}
PAGAMENTOS = "metric_spending_payments(?::DATE, ?::DATE, ?::VARCHAR[], ?::VARCHAR[])"
RANKING = "metric_spending(?::DATE, ?::DATE, ?::VARCHAR[], ?::VARCHAR[])"


class FiltrosListaSpending(RecortePeriodo):
    limit: int = Field(default=10, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=2147483647)


class GastoPeriodo(BaseModel):
    period_start: date
    amount: Dinheiro | None


class GastoCategoria(BaseModel):
    name: str
    amount: Dinheiro | None


class MixCategorias(BaseModel):
    level: Escopo
    items: list[GastoCategoria]


class ResumoSpending(BaseModel):
    publication_id: IdGlobal
    years: list[int]
    date_from: date | None
    date_to: date | None
    granularity: Granularidade
    total_spending: Dinheiro | None
    payment_count: int
    series: list[GastoPeriodo]
    category_mix: MixCategorias


class FornecedorSpending(BaseModel):
    supplier_key: str
    supplier_legal_name: str | None
    economic_group_key: str | None
    payment_count: int
    total_spending: Dinheiro | None
    spending_concentration_ratio: float | None
    spending_rank: int


class PagamentoSpending(Pagamento):
    contract_id: str
    cost_center: str | None


def _granularidade(conexao, inicio, fim):
    if inicio is None:
        return "year"
    ate_um_ano, = conexao.execute(
        "SELECT ?::DATE < (?::DATE + INTERVAL '12 months')", [fim, inicio],
    ).fetchone()
    return "month" if ate_um_ano else "quarter"


def _serie(conexao, unidade, parametros, inicio, fim):
    intervalo = INTERVALOS[unidade]
    return _linhas(
        conexao,
        f"""WITH totais AS (
                SELECT date_trunc('{unidade}', payment_date)::DATE AS period_start,
                       sum(payment_value) AS amount
                FROM {PAGAMENTOS} GROUP BY period_start
            ), limites AS (
                SELECT coalesce(?::DATE, min(period_start)) AS inicio,
                       coalesce(?::DATE, max(period_start)) AS fim
                FROM totais
            )
            SELECT serie.periodo::DATE AS period_start, totais.amount
            FROM limites
            CROSS JOIN LATERAL generate_series(date_trunc('{unidade}', inicio),
                date_trunc('{unidade}', fim), INTERVAL '{intervalo}') AS serie(periodo)
            LEFT JOIN totais ON totais.period_start = serie.periodo::DATE
            ORDER BY period_start""",
        [*parametros, inicio, fim],
    )


def _resumo(catalogo, filtros):
    inicio, fim = filtros.periodo()
    with catalogo.conectar_publicacao(filtros.publication_id) as conexao:
        parametros = [inicio, fim, *chaves_analiticas(conexao, filtros)]
        unidade = _granularidade(conexao, inicio, fim)
        totais = _linha(conexao, f"""SELECT count(*) AS payment_count,
                        sum(payment_value) AS total_spending FROM {PAGAMENTOS}""", parametros)
        serie = _serie(conexao, unidade, parametros, inicio, fim)
        nivel = nivel_categoria(filtros, padrao="category_name")
        agrupamento = colunas_mosaico(nivel)
        mix = _linhas(
            conexao,
            f"""SELECT coalesce(d.{nivel}, 'Sem classificação') AS name,
                       sum(d.payment_value) AS amount
                FROM {PAGAMENTOS} d
                GROUP BY {agrupamento} ORDER BY amount DESC NULLS LAST, name, {agrupamento}""",
            parametros,
        )
        anos = [ano for ano, in conexao.execute(
            """SELECT DISTINCT year(payment_date) AS ano
               FROM metric_spending_payments() ORDER BY ano DESC""",
        ).fetchall()]
    return ResumoSpending(
        publication_id=filtros.publication_id, years=anos, date_from=inicio, date_to=fim,
        granularity=unidade, series=serie, category_mix=MixCategorias(level=nivel, items=mix), **totais,
    )


def _listar(catalogo, filtros, modelo, fonte, ordem):
    with catalogo.conectar_publicacao(filtros.publication_id) as conexao:
        parametros = [*filtros.periodo(), *chaves_analiticas(conexao, filtros)]
        return _pagina(conexao, "", ", ".join(modelo.model_fields), fonte, ordem, parametros, filtros)


def registrar_spending(app, catalogo):
    resumo = lru_cache(maxsize=128)(lambda filtros: _resumo(catalogo, filtros))
    listar = lru_cache(maxsize=128)(lambda filtros, modelo, fonte, ordem:
                                   _listar(catalogo, filtros, modelo, fonte, ordem))

    @app.get("/api/spending/summary", response_model=ResumoSpending, tags=["analytics"])
    def resumo_spending(filtros: Annotated[RecortePeriodo, Query()]):
        return _consultar(resumo, filtros)

    @app.get("/api/spending/ranking", response_model=Pagina[FornecedorSpending], tags=["analytics"])
    def ranking_spending(filtros: Annotated[FiltrosListaSpending, Query()]):
        return _consultar(listar, filtros, FornecedorSpending, RANKING, "spending_rank, supplier_key")

    @app.get("/api/spending/payments", response_model=Pagina[PagamentoSpending], tags=["analytics"])
    def pagamentos_spending(filtros: Annotated[FiltrosListaSpending, Query()]):
        return _consultar(listar, filtros, PagamentoSpending, PAGAMENTOS, "payment_date DESC, spending_key")
