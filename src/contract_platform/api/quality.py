"""Investiga qualidade em publicações e nas evidências de jobs reprovados."""

import json
from contextlib import contextmanager
from functools import lru_cache
from typing import Annotated, Literal

import duckdb
from fastapi import Query
from pydantic import BaseModel, ConfigDict, Field

from ..analytics.analytics_framework import literal_sql
from ..analytics.quality import completar_colunas_qualidade
from ..analytics.resources import SQL_DIR
from ..catalog import CatalogError
from ..contracts import ETL_MANIFEST_VERSION, nome_artefato_curated
from ..raw_snapshot_framework import sha256_arquivo
from .analytics import Dominio, _consultar, _linhas, _ordenar, _registros_paginados, _restricoes
from .analytics_models import (
    Camada,
    EntidadeQualidade,
    Excecao,
    Filtros,
    Pagina,
    Paginacao,
    Qualidade,
    RegistrosPaginados,
)
from .models import ErroResposta, IdGlobal, falha_http

CONTROLES = Dominio("vw_quality_reconciliation", Qualidade, ("entity", "layer", "reconciliation_type"), ("entity",))
EXCECOES = Dominio(
    "vw_quality_exceptions", Excecao,
    ("entity", "layer", "business_key", "exception_cause", "source_file", "source_row_number", "exception_file"),
    ("entity", "business_key", "exception_cause", "source_file"),
)
VIEWS_QUALIDADE = {
    "quality_reconciliation": "05_vw_quality_reconciliation.sql",
    "quality_exceptions": "06_vw_quality_exceptions.sql",
}


class FiltrosEvidencia(Paginacao):
    model_config = ConfigDict(extra="forbid", frozen=True)

    layer: Camada | None = None
    entity: str | None = Field(default=None, min_length=1, max_length=150)
    status: Literal["approved", "failed"] | None = None


class FiltrosQualidade(Filtros, FiltrosEvidencia):
    publication_id: IdGlobal | None = None


class FiltrosQualidadePublicada(FiltrosQualidade):
    publication_id: IdGlobal


class PaginaEvidencias[T](RegistrosPaginados[T]):
    job_id: IdGlobal


class ResumoQualidade(BaseModel):
    scenario_id: str
    source_snapshot_id: str
    pipeline_run_id: str
    quality_passed: bool
    entities: list[EntidadeQualidade]


def _fonte(conexao, dominio):
    nome = dominio.view.removeprefix("vw_")
    return completar_colunas_qualidade(conexao, nome, f"SELECT * FROM {dominio.view}")


def _preparar_consulta(dominio, filtros):
    condicoes, valores = [], []
    for campo in ("layer", "entity", "status"):
        valor = getattr(filtros, campo)
        if valor is not None:
            if campo not in dominio.campos:
                raise ValueError(f"O filtro {campo} não se aplica a esta consulta.")
            condicoes.append(f"{campo} = ?")
            valores.append(valor)
    where, valores = _restricoes(dominio, filtros, condicoes=condicoes, valores=valores)
    return where, valores, _ordenar(dominio, filtros, "qualidade")


def _listar(conexao, dominio, filtros, consulta):
    where, valores, ordem = consulta
    relacao = f"({_fonte(conexao, dominio)}) AS origem{where}"
    return _registros_paginados(conexao, "", ", ".join(dominio.campos), relacao, ordem, valores, filtros)


def _resumo(conexao, scenario_id, snapshot_id, run_id, *, aprovado):
    fonte = _fonte(conexao, CONTROLES)
    return ResumoQualidade(
        scenario_id=scenario_id, source_snapshot_id=snapshot_id, pipeline_run_id=run_id,
        quality_passed=aprovado,
        entities=_linhas(conexao, f"SELECT DISTINCT layer, entity FROM ({fonte}) ORDER BY layer, entity"),
    )


@contextmanager
def _evidencias_job(catalogo, operacoes, job_id):
    try:
        job = operacoes.job(job_id)
    except CatalogError as erro:
        raise falha_http(404, "job_not_found", "Job desconhecido.") from erro
    run_id = job["outputs"].get("pipeline_run_id")
    caminho = job["outputs"].get("etl_manifest_path")
    if job["status"] != "failed" or not run_id or not caminho:
        raise falha_http(404, "quality_evidence_not_found", "A execução não tem evidências de reprovação no gate.")
    try:
        etl = catalogo.etl(run_id, verificar_raw=False)
        if etl["quality_passed"] or catalogo.resolver_caminho(caminho) != etl["manifest_path"]:
            raise CatalogError("Execução sem evidências de reprovação no gate.")
    except CatalogError as erro:
        raise falha_http(404, "quality_evidence_not_found", "A execução não tem evidências de reprovação no gate.") from erro

    manifesto = json.loads(etl["manifest_path"].read_text(encoding="utf-8"))
    hashes = manifesto.get("curated_artifact_sha256")
    with duckdb.connect(":memory:") as conexao:
        for nome, sql in VIEWS_QUALIDADE.items():
            arquivo = catalogo.resolver_caminho(nome_artefato_curated(nome, etl["snapshot_id"]),
                                               base=etl["manifest_path"].parent)
            if (hashes is not None or manifesto.get("etl_manifest_version") == ETL_MANIFEST_VERSION) and (
                not isinstance(hashes, dict) or hashes.get(arquivo.name) != sha256_arquivo(arquivo)
            ):
                raise OSError("Hash de evidência de qualidade divergente do manifesto ETL.")
            consulta = completar_colunas_qualidade(conexao, nome,
                                                    f"SELECT * FROM read_parquet({literal_sql(arquivo.as_posix())})")
            conexao.execute(f"CREATE VIEW src_{nome} AS {consulta}")
            conexao.execute(SQL_DIR.joinpath(sql).read_text(encoding="utf-8"))
        yield conexao, etl


def registrar_qualidade(app, catalogo, operacoes):
    opcoes = {"responses": {404: {"model": ErroResposta}}, "tags": ["quality"]}

    @lru_cache(maxsize=128)
    def listar_publicacao(dominio, filtros):
        consulta = _preparar_consulta(dominio, filtros)
        with catalogo.conectar_publicacao(filtros.publication_id) as conexao:
            return _listar(conexao, dominio, filtros, consulta) | {"publication_id": filtros.publication_id}

    def resumo_publicacao(publication_id):
        with catalogo.conectar_publicacao(publication_id) as conexao:
            contexto = conexao.execute(
                "SELECT scenario_id, source_snapshot_id, pipeline_run_id FROM analytics_run_context",
            ).fetchone()
            return _resumo(conexao, *contexto, aprovado=True)

    def resumo_job(job_id):
        with _evidencias_job(catalogo, operacoes, job_id) as (conexao, etl):
            return _resumo(conexao, etl["scenario_id"], etl["snapshot_id"], etl["pipeline_run_id"], aprovado=False)

    @app.get("/api/quality/summary", response_model=ResumoQualidade, **opcoes)
    def ler_resumo_publicacao(publication_id: IdGlobal):
        return _consultar(resumo_publicacao, publication_id)

    @app.get("/api/jobs/{job_id}/quality/summary", response_model=ResumoQualidade, **opcoes)
    def ler_resumo_job(job_id: IdGlobal):
        return _consultar(resumo_job, job_id)

    def rota_publicacao(dominio):
        def consultar(filtros: Annotated[FiltrosQualidadePublicada, Query()]):
            return _consultar(listar_publicacao, dominio, filtros)

        return consultar

    def listar_job(job_id, dominio, filtros):
        filtros = FiltrosQualidade(**filtros.model_dump())
        consulta = _preparar_consulta(dominio, filtros)
        with _evidencias_job(catalogo, operacoes, job_id) as (conexao, _etl):
            return _listar(conexao, dominio, filtros, consulta) | {"job_id": job_id}

    def rota_job(dominio):
        def consultar(job_id: IdGlobal, filtros: Annotated[FiltrosEvidencia, Query()]):
            return _consultar(listar_job, job_id, dominio, filtros)

        return consultar

    for sufixo, nome, dominio in (("", "quality", CONTROLES), ("/exceptions", "quality_exceptions", EXCECOES)):
        app.add_api_route(f"/api/quality{sufixo}", rota_publicacao(dominio), methods=["GET"],
                          response_model=Pagina[dominio.modelo], operation_id=f"list_{nome}", **opcoes)
        app.add_api_route(f"/api/jobs/{{job_id}}/quality{sufixo}", rota_job(dominio), methods=["GET"],
                          response_model=PaginaEvidencias[dominio.modelo], operation_id=f"list_job_{nome}", **opcoes)
