"""FastAPI local para o catálogo e a execução de jobs."""

import os
import secrets
import sqlite3
import subprocess
from asyncio import to_thread
from contextlib import asynccontextmanager
from ipaddress import ip_address
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..analytics.publication import ler_manifesto_analytics
from ..catalog import Catalog, CatalogError
from ..config import DATA_DIR_ENV
from ..etl_steps import ETAPAS
from ..financial_horizon import HorizonteFinanceiro
from ..generate_raw import RawGenerationConfig
from ..job_cli import comando_executor
from ..jobs import JobConflictError, JobQueue
from ..operations import Operacoes, diagnosticar
from ..update_raw import RawUpdateConfig
from .analytics import registrar_consultas
from .category import registrar_categoria
from .contracts import registrar_contratos
from .models import (
    Atualizar,
    Cenario,
    Criar,
    Diagnostico,
    Erro,
    ErroResposta,
    Etapas,
    Id,
    IdGlobal,
    Importar,
    JobAceito,
    JobDetalhe,
    JobResumo,
    PedidoJob,
    PlanoEtapas,
    PreviaEtapas,
    Processar,
    Publicacao,
    Snapshot,
    falha_http,
)
from .portal import registrar_portal
from .quality import registrar_qualidade
from .spending import registrar_spending
from .suppliers import registrar_fornecedores

TOKEN_ENV = "CONTRACT_PLATFORM_API_TOKEN"
HOSTS_LOCAIS = frozenset({"127.0.0.1", "::1", "localhost"})


def _resposta_erro(status, codigo, mensagem, campos=()):
    corpo = ErroResposta(error=Erro(code=codigo, message=mensagem, fields=list(campos)))
    return JSONResponse(status_code=status, content=corpo.model_dump(), headers={"Cache-Control": "no-store"})


def _loopback(host):
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def _host_local(host):
    try:
        url = urlsplit(f"http://{host}")
        return (
            url.hostname in HOSTS_LOCAIS
            and (url.port is None or url.port > 0)
            and not (url.username or url.password or url.path or url.query or url.fragment)
        )
    except ValueError:
        return False


def _origem_local(request, origem):
    if origem is None:
        return True
    try:
        url = urlsplit(origem)
        return (
            url.scheme == request.url.scheme == "http"
            and url.hostname == request.url.hostname
            and (url.port or 80) == (request.url.port or 80)
            and not (url.username or url.password or url.path or url.query or url.fragment)
        )
    except ValueError:
        return False


def _encerrar(executor):
    if executor.poll() is None:
        executor.terminate()
        try:
            executor.wait(timeout=5)
        except subprocess.TimeoutExpired:
            executor.kill()
            executor.wait()


def _publicacao(registro, ativa):
    arquivo = registro["manifest_path"]
    manifesto = ler_manifesto_analytics(arquivo) if arquivo is not None else {}
    return Publicacao(
        publication_id=registro["publication_id"], scenario_id=registro["etl"]["scenario_id"],
        source_snapshot_id=registro["etl"]["snapshot_id"], pipeline_run_id=registro["pipeline_run_id"],
        as_of_date=registro["etl"]["as_of_date"], active=registro["publication_id"] == ativa,
        approved_at=(manifesto or {}).get("approved_at"),
    )


def _caminhos_visiveis(catalogo, valores):
    dados = {}
    for chave, valor in valores.items():
        if isinstance(valor, str) and (chave == "path" or chave.endswith(("_path", "_dir"))):
            try:
                dados[chave] = catalogo.caminho_relativo(valor)
            except CatalogError:
                continue
        elif isinstance(valor, list):
            dados[chave] = [
                _caminhos_visiveis(catalogo, item) if isinstance(item, dict) else item for item in valor
            ]
        else:
            dados[chave] = valor
    return dados


def _job_visivel(catalogo, job):
    dados = job.copy()
    for chave in ("inputs", "outputs", "parameters"):
        dados[chave] = _caminhos_visiveis(catalogo, job[chave])
    dados["steps"] = [
        etapa | {"artifacts": _caminhos_visiveis(catalogo, etapa["artifacts"])}
        for etapa in job["steps"]
    ]
    if job["error"] is not None:
        erro = job["error"]
        mensagem = erro["message"].replace(str(catalogo.paths.root), "<dados>")
        if erro["type"] == "CatalogError" and "fora de " in mensagem:
            mensagem = "Caminho fora da raiz de dados."
        dados["error"] = erro | {"message": mensagem}
    return JobDetalhe.model_validate(dados)


def _submeter(operacoes, pedido, chave):
    if isinstance(pedido, Criar):
        horizonte = HorizonteFinanceiro.de_anos(
            pedido.financial_start_year, pedido.financial_end_year, pedido.financial_availability,
        )
        config = RawGenerationConfig(
            scenario_id=pedido.scenario_id, qtd_empresas=pedido.company_count,
            data_referencia=pedido.as_of_date, seed=pedido.seed, horizonte_financeiro=horizonte,
        )
        return operacoes.criar(config, processar=pedido.operation == "create_dashboard", chave=chave)
    if isinstance(pedido, Atualizar):
        config = RawUpdateConfig(pedido.as_of_date, seed=pedido.seed)
        return operacoes.atualizar(
            pedido.scenario_id, pedido.snapshot_id, config,
            processar=pedido.operation == "update_dashboard", chave=chave,
        )
    if isinstance(pedido, Processar):
        return operacoes.processar(pedido.scenario_id, pedido.snapshot_id, chave=chave)
    if isinstance(pedido, Etapas):
        return operacoes.executar_etapas(
            pedido.scenario_id, pedido.snapshot_id, pedido.stages, reusar_execucao=pedido.reuse_run_id,
            fingerprint_esperado=pedido.expected_plan, chave=chave,
        )
    if isinstance(pedido, Importar):
        return operacoes.importar(chave=chave)
    raise ValueError("Operação desconhecida.")


def criar_app(*, root=None, token=None, iniciar_executor=True, portal_dir=None):
    """Cria uma aplicação local com catálogo isolável para testes."""
    catalogo = Catalog(root)
    operacoes = Operacoes(JobQueue(catalogo))
    token = token if token is not None else os.environ.get(TOKEN_ENV)
    if token is not None and not token.strip():
        raise ValueError("O token da API deve ser um valor não vazio.")
    token = token or secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(app):
        executor = None
        if iniciar_executor:
            env = os.environ | {DATA_DIR_ENV: str(catalogo.paths.root)}
            env.pop(TOKEN_ENV, None)
            executor = await to_thread(
                subprocess.Popen, comando_executor(continuo=True), env=env,
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        app.state.executor = executor
        try:
            yield
        finally:
            if executor is not None:
                await to_thread(_encerrar, executor)

    app = FastAPI(
        title="API da Plataforma de Contratos", version="1.0.0", lifespan=lifespan,
        responses={
            403: {"model": ErroResposta}, 422: {"model": ErroResposta}, 503: {"model": ErroResposta},
        },
    )
    app.state.executor = None

    @app.middleware("http")
    async def proteger_acesso(request: Request, call_next):
        if request.client is None or not _loopback(request.client.host) or not _host_local(request.headers.get("host", "")):
            return _resposta_erro(403, "local_only", "A API aceita conexões locais.")
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if not _origem_local(request, request.headers.get("origin")):
                return _resposta_erro(403, "invalid_origin", "Origem de escrita não autorizada.")
            informado = request.headers.get("X-Operation-Token", "")
            if not secrets.compare_digest(informado.encode("utf-8"), token.encode("utf-8")):
                return _resposta_erro(403, "invalid_token", "Token de operação inválido.")
        resposta = await call_next(request)
        resposta.headers["Cache-Control"] = "no-store"
        return resposta

    @app.exception_handler(StarletteHTTPException)
    async def tratar_http(_request, erro):
        if isinstance(erro.detail, dict):
            return _resposta_erro(
                erro.status_code, erro.detail.get("code", "http_error"),
                erro.detail.get("message", "A requisição falhou."),
            )
        return _resposta_erro(erro.status_code, "http_error", str(erro.detail))

    @app.exception_handler(RequestValidationError)
    async def tratar_validacao(_request, erro):
        campos = [".".join(map(str, item["loc"])) for item in erro.errors()]
        return _resposta_erro(422, "invalid_request", "Dados da requisição inválidos.", campos)

    @app.exception_handler(sqlite3.Error)
    async def tratar_catalogo(_request, _erro):
        return _resposta_erro(503, "catalog_unavailable", "Catálogo temporariamente indisponível.")

    @app.get("/api/scenarios", response_model=list[Cenario])
    def cenarios():
        return [Cenario(scenario_id=nome) for nome in operacoes.cenarios()]

    @app.get("/api/snapshots", response_model=list[Snapshot], responses={404: {"model": ErroResposta}})
    def snapshots(scenario_id: Id):
        if scenario_id not in operacoes.cenarios():
            raise falha_http(404, "scenario_not_found", "Cenário desconhecido.")
        return operacoes.snapshots(scenario_id)

    @app.get("/api/publications", response_model=list[Publicacao], responses={404: {"model": ErroResposta}})
    def publicacoes(scenario_id: Id | None = None):
        nomes = operacoes.cenarios()
        if scenario_id is not None and scenario_id not in nomes:
            raise falha_http(404, "scenario_not_found", "Cenário desconhecido.")
        ativa = catalogo.id_publicacao_ativa()
        return [_publicacao(pub, ativa) for nome in ([scenario_id] if scenario_id else nomes)
                for pub in catalogo.publicacoes(nome)]

    @app.get("/api/publications/active", response_model=Publicacao, responses={404: {"model": ErroResposta}})
    def publicacao_ativa():
        try:
            registro = catalogo.publicacao_ativa()
        except CatalogError as erro:
            raise falha_http(404, "publication_not_found", "Nenhuma publicação ativa está disponível.") from erro
        return _publicacao(registro, registro["publication_id"])

    @app.get("/api/publications/{publication_id}", response_model=Publicacao,
             responses={404: {"model": ErroResposta}})
    def publicacao(publication_id: IdGlobal):
        try:
            registro = catalogo.publicacao(publication_id)
        except CatalogError as erro:
            raise falha_http(404, "publication_not_found", "Publicação indisponível.") from erro
        return _publicacao(registro, catalogo.id_publicacao_ativa())

    @app.get("/api/jobs", response_model=list[JobResumo])
    def jobs():
        return operacoes.jobs()

    @app.get("/api/operations/stages", response_model=list[str])
    def etapas_disponiveis():
        return list(ETAPAS)

    @app.get("/api/operations/diagnostics", response_model=Diagnostico)
    def diagnostico():
        dados = diagnosticar(catalogo.paths.root)
        ativa = dados.pop("active_publication")
        executor = app.state.executor
        if executor is None:
            estado = "disabled"
        else:
            estado = "running" if executor.poll() is None else "stopped"
        return Diagnostico(
            **dados, active_publication=ativa if isinstance(ativa, str) else None,
            catalog_error=isinstance(ativa, dict), worker=estado,
        )

    @app.post("/api/operations/stage-plan", response_model=PlanoEtapas)
    def plano_etapas(pedido: PreviaEtapas):
        try:
            return operacoes.planejar_etapas(
                pedido.scenario_id, pedido.snapshot_id, pedido.stages,
                reusar_execucao=pedido.reuse_run_id,
            )
        except (OSError, ValueError) as erro:
            mensagem = str(erro).replace(str(catalogo.paths.root), "<dados>")
            raise falha_http(422, "operation_invalid", mensagem) from erro

    @app.get("/api/jobs/{job_id}", response_model=JobDetalhe, responses={404: {"model": ErroResposta}})
    def job(job_id: IdGlobal):
        try:
            registro = operacoes.job(job_id)
        except CatalogError as erro:
            raise falha_http(404, "job_not_found", "Job desconhecido.") from erro
        return _job_visivel(catalogo, registro)

    @app.post("/api/jobs", status_code=202, response_model=JobAceito, responses={409: {"model": ErroResposta}})
    def submeter(
        pedido: PedidoJob, resposta: Response,
        chave: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
    ):
        executor = app.state.executor
        if executor is not None and executor.poll() is not None:
            raise falha_http(503, "worker_unavailable", "Executor local indisponível.")
        try:
            job_id = _submeter(operacoes, pedido, chave)
        except JobConflictError as erro:
            raise falha_http(409, "idempotency_conflict", str(erro)) from erro
        except (ValueError, OSError) as erro:
            mensagem = str(erro).replace(str(catalogo.paths.root), "<dados>")
            raise falha_http(422, "operation_invalid", mensagem) from erro
        resposta.headers["Location"] = f"/api/jobs/{job_id}"
        return JobAceito(job_id=job_id, status=operacoes.job(job_id)["status"])

    registrar_consultas(app, catalogo)
    registrar_qualidade(app, catalogo, operacoes)
    registrar_categoria(app, catalogo)
    registrar_contratos(app, catalogo)
    registrar_spending(app, catalogo)
    registrar_fornecedores(app, catalogo)
    if portal_dir is not None:
        registrar_portal(app, portal_dir)
    return app


def servir(porta, portal_dir=None):
    import uvicorn

    if not 1 <= porta <= 65535:
        raise ValueError("A porta deve estar entre 1 e 65535.")
    token = os.environ.get(TOKEN_ENV)
    if token is None:
        token = secrets.token_urlsafe(32)
        print(f"Token local de operação: {token}", flush=True)
    uvicorn.run(criar_app(token=token, portal_dir=portal_dir), host="127.0.0.1", port=porta, proxy_headers=False)
