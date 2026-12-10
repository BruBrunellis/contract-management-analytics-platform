"""Consultas paginadas em uma publicação DuckDB fixada por ID."""

import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated

import duckdb
from fastapi import Query
from pydantic import BaseModel

from ..catalog import CatalogError
from .analytics_models import (
    Categoria,
    Contrato,
    Excecao,
    Filtros,
    Financeiro,
    Fornecedor,
    Pagamento,
    Pagina,
    Qualidade,
    Recorte,
    Renovacao,
    Resumo,
    Risco,
)
from .category_filters import predicados_categoria
from .models import ErroResposta, falha_http

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Dominio:
    view: str
    modelo: type[BaseModel]
    ordem: tuple[str, ...]
    busca: tuple[str, ...]
    data: str | None = None

    @property
    def campos(self):
        return tuple(self.modelo.model_fields)


DOMINIOS = {
    "contracts": Dominio("vw_contracts", Contrato, ("contract_key",), ("contract_id", "contract_name"),
                         "validity_start_date"),
    "spending": Dominio("vw_spending", Pagamento, ("spending_key",), ("payment_id", "supplier_legal_name"),
                        "payment_date"),
    "suppliers": Dominio("vw_suppliers", Fornecedor, ("supplier_key",), ("supplier_cnpj", "supplier_legal_name")),
    "categories": Dominio("src_dim_category", Categoria, ("category_key",), ("category_code", "category_name")),
    "renewals": Dominio("vw_renewals", Renovacao, ("renewal_key",), ("amendment_id",), "validity_start_date"),
    "financials": Dominio("vw_supplier_financials", Financeiro, ("financial_snapshot_key",),
                          ("supplier_legal_name",), "financial_period_end_date"),
    "risks": Dominio("vw_rfi", Risco, ("rfi_key",), ("risk_assessment_id", "supplier_legal_name"), "assessment_date"),
    "quality": Dominio("vw_quality_reconciliation", Qualidade, ("entity", "reconciliation_type"), ("entity",)),
    "quality/exceptions": Dominio(
        "vw_quality_exceptions", Excecao, ("entity", "business_key", "exception_cause", "source_file", "source_row_number"),
        ("entity", "business_key", "exception_cause"),
    ),
}


def _restricoes(dominio, filtros):
    condicoes, valores = [], []
    if filtros.supplier_key is not None:
        if "supplier_key" not in dominio.campos:
            raise ValueError("O filtro supplier_key não se aplica a este domínio.")
        condicoes.append("supplier_key = ?")
        valores.append(filtros.supplier_key)

    escopo, chaves = predicados_categoria(filtros)
    if escopo:
        if "category_key" not in dominio.campos:
            raise ValueError("O filtro de categorias não se aplica a este domínio.")
        selecao = " AND ".join(escopo)
        condicoes.append(f"""EXISTS (SELECT 1 FROM src_dim_category
                          WHERE category_key = origem.category_key AND {selecao})""")
        valores.extend(chaves)
    if filtros.economic_group_key is not None:
        if "supplier_key" not in dominio.campos:
            raise ValueError("O filtro de grupo econômico não se aplica a este domínio.")
        condicoes.append("""EXISTS (SELECT 1 FROM vw_suppliers s
                            WHERE s.supplier_key = origem.supplier_key AND s.economic_group_key = ?)""")
        valores.append(filtros.economic_group_key)
    for campo, operador in (("date_from", ">="), ("date_to", "<=")):
        valor = getattr(filtros, campo)
        if valor is not None:
            if dominio.data is None:
                raise ValueError(f"O filtro {campo} não se aplica a este domínio.")
            condicoes.append(f"{dominio.data} {operador} ?")
            valores.append(valor)
    if filtros.q is not None:
        condicoes.append("(" + " OR ".join(
            f"contains(lower(coalesce({campo}, '')), lower(?))" for campo in dominio.busca
        ) + ")")
        valores.extend([filtros.q] * len(dominio.busca))
    return (" WHERE " + " AND ".join(condicoes) if condicoes else ""), valores


def _linha(conexao, sql, valores=()):
    resultado = conexao.execute(sql, valores)
    campos = [coluna[0] for coluna in resultado.description]
    return dict(zip(campos, resultado.fetchone(), strict=True))


def _linhas(conexao, sql, valores=()):
    consulta = conexao.execute(sql, valores)
    campos = [coluna[0] for coluna in consulta.description]
    return [dict(zip(campos, linha, strict=True)) for linha in consulta.fetchall()]


def _pagina(conexao, cte, colunas, fonte, ordem, valores, filtros):
    total, = conexao.execute(f"{cte} SELECT count(*) FROM {fonte}", valores).fetchone()
    itens = _linhas(
        conexao, f"{cte} SELECT {colunas} FROM {fonte} ORDER BY {ordem} LIMIT ? OFFSET ?",
        [*valores, filtros.limit, filtros.offset],
    )
    return {
        "publication_id": filtros.publication_id, "limit": filtros.limit, "offset": filtros.offset,
        "total": total, "items": itens,
    }


class Consultas:
    def __init__(self, catalogo):
        self.catalogo = catalogo
        self.listar = lru_cache(maxsize=128)(self._listar)
        self.resumo = lru_cache(maxsize=128)(self._resumo)

    def _listar(self, nome, filtros):
        dominio = DOMINIOS[nome]
        campo = filtros.sort_by or dominio.ordem[0]
        if campo not in dominio.campos:
            raise ValueError(f"Ordenação inválida para {nome}.")
        ordem = ", ".join([
            f"{campo} {filtros.direction} NULLS LAST",
            *(f"{desempate} ASC NULLS LAST" for desempate in dominio.ordem if desempate != campo),
        ])
        where, valores = _restricoes(dominio, filtros)
        relacao = f"{dominio.view} AS origem" + where
        colunas = ", ".join(dominio.campos)
        with self.catalogo.conectar_publicacao(filtros.publication_id) as conexao:
            return _pagina(conexao, "", colunas, relacao, ordem, valores, filtros)

    def _resumo(self, recorte):
        escopo = [[recorte.supplier_key] if recorte.supplier_key else None,
                  [recorte.category_key] if recorte.category_key else None]
        with self.catalogo.conectar_publicacao(recorte.publication_id) as conexao:
            contexto = _linha(conexao, "SELECT scenario_id, source_snapshot_id, as_of_date FROM analytics_run_context")
            posicao = _linha(
                conexao,
                """SELECT contracted_value, paid_value, balance_value
                   FROM metric_contract_position(?::DATE, ?::VARCHAR[], ?::VARCHAR[])""",
                [contexto["as_of_date"], *escopo],
            )
            carteira = _linha(
                conexao,
                """SELECT contract_count, active_contract_count, expired_contract_count,
                          closed_contract_count, active_expiring_in_90_days_count
                   FROM metric_contract_snapshot(?::VARCHAR[], ?::VARCHAR[])""",
                escopo,
            )
            janela = _linha(
                conexao,
                """SELECT current_contracted_value, previous_contracted_value, growth_ratio
                   FROM metric_contract_rolling(12, ?::VARCHAR[], ?::VARCHAR[])""",
                escopo,
            )
        return Resumo(publication_id=recorte.publication_id, **(contexto | posicao | carteira | janela))


def _consultar(funcao, *args):
    try:
        return funcao(*args)
    except CatalogError as erro:
        raise falha_http(404, "publication_not_found", "Publicação indisponível.") from erro
    except ValueError as erro:
        raise falha_http(422, "filter_invalid", str(erro)) from erro
    except (duckdb.Error, OSError) as erro:
        LOGGER.exception("Consulta analítica falhou.")
        raise falha_http(503, "analytics_unavailable", "Consulta analítica indisponível.") from erro


def registrar_consultas(app, catalogo):
    consultas = Consultas(catalogo)
    erros = {404: {"model": ErroResposta}}

    @app.get("/api/overview", response_model=Resumo, responses=erros, tags=["analytics"])
    def resumo(filtros: Annotated[Recorte, Query()]):
        return _consultar(consultas.resumo, filtros)

    def rota(nome):
        def listar(filtros: Annotated[Filtros, Query()]):
            return _consultar(consultas.listar, nome, filtros)

        return listar

    for nome, dominio in DOMINIOS.items():
        app.add_api_route(
            f"/api/{nome}", rota(nome), methods=["GET"], response_model=Pagina[dominio.modelo],
            operation_id=f"list_{nome.replace('/', '_')}", responses=erros, tags=["analytics"],
        )
