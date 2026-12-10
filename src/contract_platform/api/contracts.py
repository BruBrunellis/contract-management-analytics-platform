"""Consultas operacionais para Contratos e Renovações na publicação selecionada."""

from datetime import date
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .analytics import _consultar, _linha
from .analytics_models import (
    Contrato,
    Dinheiro,
    Janela,
    MesesJanela,
    Pagina,
    Posicao,
    RecorteCategorias,
    Renovacao,
)
from .category_filters import chaves_fornecedor, predicados_categoria
from .models import Id, IdGlobal, falha_http

EM_ATENCAO = "expiry_status IN ('expired', 'expires_in_30_days', 'expires_in_60_days', 'expires_in_90_days')"
MOTIVO_RISCO_ALTO = "homologação negada por risco final alto"
Situacao = Literal["ativo", "vencido", "encerrado"]
Secao = Literal["portfolio", "attention", "funding", "closed"]


class RecorteContratos(RecorteCategorias):
    economic_group_key: Id | None = None
    contract_status: Situacao | None = None
    year: int | None = Field(default=None, ge=1, le=9999)
    date_from: date | None = None
    date_to: date | None = None

    @model_validator(mode="after")
    def validar_periodo(self):
        if self.year is not None and (self.date_from is not None or self.date_to is not None):
            raise ValueError("Escolha um ano ou um período personalizado.")
        if (self.date_from is None) != (self.date_to is None):
            raise ValueError("Informe as duas datas do período personalizado.")
        if self.date_from is not None and self.date_to is not None and self.date_from > self.date_to:
            raise ValueError("A data inicial deve ser anterior ou igual à data final.")
        return self

    def periodo(self):
        if self.year is not None:
            return date(self.year, 1, 1), date(self.year, 12, 31)
        return self.date_from, self.date_to


class FiltrosResumoContratos(RecorteContratos):
    cutoff_date: date | None = None
    window_months: MesesJanela = 12


class FiltrosListagemContratos(RecorteContratos):
    limit: int = Field(default=10, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=2147483647)


class FiltrosCarteira(FiltrosListagemContratos):
    section: Secao = "portfolio"


class FiltrosDetalhe(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    publication_id: IdGlobal


class FiltrosEventos(FiltrosDetalhe):
    limit: int = Field(default=10, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=2147483647)


class ContagensContratos(BaseModel):
    attention_count: int
    high_funding_count: int
    medium_funding_count: int
    low_funding_count: int
    unclassified_funding_count: int
    high_risk_closure_count: int


class ResumoContratos(BaseModel):
    publication_id: IdGlobal
    as_of_date: date
    cutoff_date: date
    years: list[int]
    position: Posicao
    period_contracted: Dinheiro | None
    period_paid: Dinheiro | None
    period_funding: Dinheiro | None
    comparison: Janela
    counts: ContagensContratos


class ContratoOperacional(Contrato):
    as_of_date: date
    final_risk: str | None
    risk_evaluation_date: date | None
    closure_reason: str | None
    days_to_expiry: int | None
    expiry_status: str | None
    consumption_ratio: float | None
    elapsed_validity_ratio: float | None
    funding_deviation: float | None
    funding_risk: str | None


class EventoContratual(Renovacao):
    contract_id: str
    amendment_sequence: int | None


class DetalheContrato(ContratoOperacional):
    publication_id: IdGlobal


def _chaves(conexao, filtros):
    fornecedores = chaves_fornecedor(conexao, filtros.supplier_key, filtros.economic_group_key)
    condicoes, valores = predicados_categoria(filtros)
    categorias = None
    if condicoes:
        restricao = " AND ".join(condicoes)
        categorias = [chave for chave, in conexao.execute(
            f"SELECT category_key FROM src_dim_category WHERE {restricao}", valores,
        ).fetchall()]
    return fornecedores, categorias


def _carteira(conexao):
    tem_motivo, = conexao.execute(
        """SELECT EXISTS (SELECT 1 FROM information_schema.columns
                           WHERE table_schema = 'main' AND table_name = 'src_dim_contract'
                             AND column_name = 'closure_reason')""",
    ).fetchone()
    motivo = "d.closure_reason" if tem_motivo else "NULL::VARCHAR"
    return f"""
        carteira AS (
            SELECT c.*, {motivo} AS closure_reason,
                   f.elapsed_validity_ratio, f.funding_deviation, f.funding_risk,
                   (c.total_value - c.balance_value) / nullif(c.total_value, 0) AS consumption_ratio
            FROM metric_contract_expiry(?::VARCHAR[], ?::VARCHAR[]) c
            LEFT JOIN src_dim_contract d USING (contract_key)
            LEFT JOIN metric_contract_funding_risk(?::VARCHAR[], ?::VARCHAR[]) f USING (contract_key)
            WHERE (?::VARCHAR IS NULL OR c.contract_status = ?)
        )
    """


def _entre_datas(coluna):
    return f"(?::DATE IS NULL OR {coluna} >= ?) AND (?::DATE IS NULL OR {coluna} <= ?)"


ENCERRADO_POR_RISCO = "contract_status = 'encerrado' AND lower(trim(closure_reason)) = ?"
COLUNAS_CARTEIRA = ", ".join(ContratoOperacional.model_fields)
COLUNAS_EVENTOS = ", ".join(f"r.{campo}" for campo in EventoContratual.model_fields)


def _resumo(catalogo, filtros):
    inicio, fim = filtros.periodo()
    with catalogo.conectar_publicacao(filtros.publication_id) as conexao:
        referencia, = conexao.execute("SELECT as_of_date FROM analytics_run_context").fetchone()
        corte = filtros.cutoff_date or referencia
        if corte > referencia:
            raise ValueError("A data de corte deve ser igual ou anterior à data do snapshot.")
        chaves = _chaves(conexao, filtros)
        recorte = [*chaves, *chaves, filtros.contract_status, filtros.contract_status]
        cfg = _carteira(conexao)
        contagens = _linha(
            conexao,
            f"""WITH {cfg}
                SELECT count(*) FILTER ({EM_ATENCAO}) AS attention_count,
                       count(*) FILTER (funding_risk = 'Alto') AS high_funding_count,
                       count(*) FILTER (funding_risk = 'Médio') AS medium_funding_count,
                       count(*) FILTER (funding_risk = 'Baixo') AS low_funding_count,
                       count(*) FILTER (contract_status = 'ativo' AND funding_risk IS NULL)
                           AS unclassified_funding_count,
                       count(*) FILTER ({ENCERRADO_POR_RISCO} AND {_entre_datas("risk_evaluation_date")})
                           AS high_risk_closure_count
                FROM carteira""",
            [*recorte, MOTIVO_RISCO_ALTO, inicio, inicio, fim, fim],
        )
        valores = _linha(
            conexao,
            f"""WITH {cfg},
                    janela AS (
                        SELECT previous_start, previous_end, current_start, current_end
                        FROM metric_contract_rolling(?::INTEGER, []::VARCHAR[], []::VARCHAR[])
                    ),
                    eventos AS (
                        SELECT e.* FROM _metric_events(?::VARCHAR[], ?::VARCHAR[]) e
                        JOIN carteira USING (contract_key) WHERE event_date IS NOT NULL
                    ),
                    totais AS (
                        SELECT sum(event_value) FILTER (event_kind <> 'payment' AND event_date <= ?)
                                   AS contracted_value,
                               sum(event_value) FILTER (event_kind = 'payment' AND event_date <= ?)
                                   AS paid_value,
                               sum(event_value) FILTER (event_kind <> 'payment' AND no_periodo)
                                   AS period_contracted,
                               sum(event_value) FILTER (event_kind = 'payment' AND no_periodo)
                                   AS period_paid,
                               sum(event_value) FILTER (
                                   event_kind = 'amendment' AND event_type = 'aporte' AND no_periodo
                               ) AS period_funding,
                               sum(event_value) FILTER (
                                   event_kind <> 'payment' AND event_date BETWEEN previous_start AND previous_end
                               ) AS previous_contracted_value,
                               sum(event_value) FILTER (
                                   event_kind <> 'payment' AND event_date BETWEEN current_start AND current_end
                               ) AS current_contracted_value
                        FROM janela CROSS JOIN LATERAL (
                            SELECT *, {_entre_datas("event_date")} AS no_periodo FROM eventos
                        ) e
                    )
                SELECT janela.*, totais.*, _metric_net(contracted_value, paid_value) AS balance_value,
                       CASE WHEN previous_contracted_value > 0 THEN
                           _metric_net(current_contracted_value, previous_contracted_value)
                               / previous_contracted_value
                       END AS growth_ratio
                FROM janela CROSS JOIN totais""",
            [*recorte, filtros.window_months, *chaves, corte, corte, inicio, inicio, fim, fim],
        )
        anos = conexao.execute(
            """SELECT fiscal_year FROM _metric_years(NULL)
               UNION SELECT year(risk_evaluation_date) FROM vw_contracts WHERE risk_evaluation_date IS NOT NULL
               UNION SELECT year(as_of_date) FROM analytics_run_context ORDER BY 1 DESC""",
        ).fetchall()
    return ResumoContratos(
        publication_id=filtros.publication_id, as_of_date=referencia, cutoff_date=corte,
        years=[ano for ano, in anos], position=Posicao.model_validate(valores),
        comparison=Janela.model_validate(valores), counts=ContagensContratos.model_validate(contagens),
        period_contracted=valores["period_contracted"], period_paid=valores["period_paid"],
        period_funding=valores["period_funding"],
    )


def _pagina(conexao, cte, colunas, fonte, ordem, valores, filtros):
    total, = conexao.execute(f"{cte} SELECT count(*) FROM {fonte}", valores).fetchone()
    consulta = conexao.execute(
        f"""{cte} SELECT {colunas} FROM {fonte} ORDER BY {ordem}
            LIMIT ? OFFSET ?""",
        [*valores, filtros.limit, filtros.offset],
    )
    campos = [coluna[0] for coluna in consulta.description]
    return {
        "publication_id": filtros.publication_id, "limit": filtros.limit, "offset": filtros.offset,
        "total": total, "items": [dict(zip(campos, linha, strict=True)) for linha in consulta.fetchall()],
    }


def _listar(catalogo, filtros):
    inicio, fim = filtros.periodo()
    datas = [inicio, inicio, fim, fim]
    where, ordem, parametros = {
        "portfolio": (_entre_datas("validity_start_date"), "validity_end_date NULLS LAST", datas),
        "attention": (EM_ATENCAO, "days_to_expiry", []),
        "funding": ("contract_status = 'ativo'", "funding_deviation DESC NULLS LAST", []),
        "closed": (f"{ENCERRADO_POR_RISCO} AND {_entre_datas('risk_evaluation_date')}",
                   "risk_evaluation_date DESC NULLS LAST", [MOTIVO_RISCO_ALTO, *datas]),
    }[filtros.section]
    with catalogo.conectar_publicacao(filtros.publication_id) as conexao:
        chaves = _chaves(conexao, filtros)
        valores = [*chaves, *chaves, filtros.contract_status, filtros.contract_status, *parametros]
        return _pagina(
            conexao, f"WITH {_carteira(conexao)}", COLUNAS_CARTEIRA, f"carteira WHERE {where}",
            f"{ordem}, contract_key", valores, filtros,
        )


def _renovacoes(catalogo, filtros):
    inicio, fim = filtros.periodo()
    with catalogo.conectar_publicacao(filtros.publication_id) as conexao:
        chaves = _chaves(conexao, filtros)
        fonte = f"""vw_renewals r JOIN _metric_contract_scope(?::VARCHAR[], ?::VARCHAR[]) c USING (contract_key)
                    WHERE (?::VARCHAR IS NULL OR c.contract_status = ?)
                      AND {_entre_datas("r.validity_start_date")}"""
        valores = [*chaves, filtros.contract_status, filtros.contract_status, inicio, inicio, fim, fim]
        return _pagina(
            conexao, "", COLUNAS_EVENTOS, fonte,
            "r.validity_start_date DESC NULLS LAST, r.contract_key, r.amendment_sequence, r.renewal_key",
            valores, filtros,
        )


def _verificar_contrato(conexao, chave):
    existe = conexao.execute("SELECT 1 FROM vw_contracts WHERE contract_key = ?", [chave]).fetchone()
    if existe is None:
        raise falha_http(404, "contract_not_found", "Contrato indisponível nesta publicação.")


def _detalhe(catalogo, filtros, chave):
    with catalogo.conectar_publicacao(filtros.publication_id) as conexao:
        _verificar_contrato(conexao, chave)
        dados = _linha(
            conexao,
            f"WITH {_carteira(conexao)} SELECT {COLUNAS_CARTEIRA} FROM carteira WHERE contract_key = ?",
            [None, None, None, None, None, None, chave],
        )
    return DetalheContrato(publication_id=filtros.publication_id, **dados)


def _eventos(catalogo, filtros, chave):
    with catalogo.conectar_publicacao(filtros.publication_id) as conexao:
        _verificar_contrato(conexao, chave)
        return _pagina(
            conexao, "", COLUNAS_EVENTOS, "vw_renewals r WHERE r.contract_key = ?",
            "r.validity_start_date NULLS LAST, r.amendment_sequence, r.renewal_key", [chave], filtros,
        )


def registrar_contratos(app, catalogo):
    resumo = lru_cache(maxsize=128)(lambda filtros: _resumo(catalogo, filtros))
    listar = lru_cache(maxsize=128)(lambda filtros: _listar(catalogo, filtros))
    renovacoes = lru_cache(maxsize=128)(lambda filtros: _renovacoes(catalogo, filtros))
    detalhe = lru_cache(maxsize=128)(lambda filtros, chave: _detalhe(catalogo, filtros, chave))
    eventos = lru_cache(maxsize=128)(lambda filtros, chave: _eventos(catalogo, filtros, chave))

    @app.get("/api/contracts/summary", response_model=ResumoContratos, tags=["analytics"])
    def resumo_contratos(filtros: Annotated[FiltrosResumoContratos, Query()]):
        return _consultar(resumo, filtros)

    @app.get("/api/contracts/worklist", response_model=Pagina[ContratoOperacional], tags=["analytics"])
    def carteira_contratos(filtros: Annotated[FiltrosCarteira, Query()]):
        return _consultar(listar, filtros)

    @app.get("/api/contracts/renewals", response_model=Pagina[EventoContratual], tags=["analytics"])
    def renovacoes_contratos(filtros: Annotated[FiltrosListagemContratos, Query()]):
        return _consultar(renovacoes, filtros)

    @app.get("/api/contracts/{contract_key}", response_model=DetalheContrato, tags=["analytics"])
    def detalhe_contrato(contract_key: Id, filtros: Annotated[FiltrosDetalhe, Query()]):
        return _consultar(detalhe, filtros, contract_key)

    @app.get("/api/contracts/{contract_key}/events", response_model=Pagina[EventoContratual], tags=["analytics"])
    def eventos_contrato(contract_key: Id, filtros: Annotated[FiltrosEventos, Query()]):
        return _consultar(eventos, filtros, contract_key)
