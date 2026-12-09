import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Event

from fastapi.testclient import TestClient

from contract_platform.api import analytics
from contract_platform.api.app import criar_app
from contract_platform.catalog import Catalog
from contract_platform.financial_horizon import HORIZONTE_LEGADO, HorizonteFinanceiro
from contract_platform.generate_raw import RawGenerationConfig
from contract_platform.job_operations import executar_operacao
from contract_platform.jobs import JobQueue
from contract_platform.operations import Operacoes

BASE = "http://127.0.0.1:8000"


def _publicar(operacoes, cenario, data, seed, *, horizonte=HORIZONTE_LEGADO):
    config = RawGenerationConfig(
        scenario_id=cenario, qtd_empresas=20, seed=seed, data_referencia=data, horizonte_financeiro=horizonte,
    )
    job_id = operacoes.criar(config, processar=True)
    assert operacoes.fila.processar_proximo(lambda job: executar_operacao(operacoes.fila, job)) == job_id
    job = operacoes.job(job_id)
    assert job["status"] == "succeeded", job["error"]
    return job["outputs"]["publication_id"]


def _consultar(cliente, caminho, publication_id, **filtros):
    resposta = cliente.get(caminho, params={"publication_id": publication_id, **filtros})
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def test_consultas_e_indicadores_fixam_publicacao_durante_promocao(tmp_path, monkeypatch):
    operacoes = Operacoes(JobQueue(Catalog(tmp_path)))
    primeira = _publicar(operacoes, "primeiro", date(2026, 7, 30), 42)
    app = criar_app(root=tmp_path, token="teste-local", iniciar_executor=False)
    with TestClient(app, base_url=BASE, client=("127.0.0.1", 12345)) as cliente:
        assert cliente.get("/api/publications/active").json()["publication_id"] == primeira
        resumo = _consultar(cliente, "/api/overview", primeira)
        assert resumo["scenario_id"] == "primeiro"
        assert resumo["as_of_date"] == "2026-07-30"
        assert resumo["contract_count"] > 0
        assert re.fullmatch(r"-?\d+\.\d{2}", resumo["contracted_value"])
        esperados = _consultar(cliente, "/api/contracts", primeira, limit=100)
        assert esperados["items"]
        for dominio in ("spending", "suppliers", "categories", "renewals", "financials",
                        "risks", "quality", "quality/exceptions"):
            registros = _consultar(cliente, f"/api/{dominio}", primeira, limit=2)
            assert registros["publication_id"] == primeira
            assert len(registros["items"]) <= 2

        fornecedor = esperados["items"][0]["supplier_key"]
        with operacoes.catalogo.conectar_publicacao(primeira) as conexao:
            valores = conexao.execute(
                """SELECT contracted_value, paid_value, balance_value FROM
                   metric_contract_position(DATE '2026-07-30', ?::VARCHAR[])""",
                [[fornecedor]],
            ).fetchone()
        montantes = tuple(format(valor, ".2f") if valor is not None else None for valor in valores)
        contexto_lido, liberar = Event(), Event()
        ler_linha = analytics._linha

        def pausar_depois_do_contexto(conexao, sql, valores=()):
            dados = ler_linha(conexao, sql, valores)
            if dados.get("scenario_id") == "primeiro":
                contexto_lido.set()
                assert liberar.wait(timeout=120)
            return dados

        with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as grupo:
            patch.setattr(analytics, "_linha", pausar_depois_do_contexto)
            resumo_pendente = grupo.submit(_consultar, cliente, "/api/overview", primeira, supplier_key=fornecedor)
            try:
                assert contexto_lido.wait(timeout=30)
                horizonte = HorizonteFinanceiro.de_anos(2027, 2027, {2027: date(2027, 2, 15)})
                segunda = _publicar(operacoes, "segundo", date(2027, 2, 14), 99, horizonte=horizonte)
                assert cliente.get("/api/publications/active").json()["publication_id"] == segunda
                assert not resumo_pendente.done()
            finally:
                liberar.set()
            antigo = resumo_pendente.result(timeout=30)
        assert antigo["publication_id"] == primeira
        assert antigo["as_of_date"] == "2026-07-30"
        assert tuple(antigo[campo] for campo in ("contracted_value", "paid_value", "balance_value")) == montantes
        assert antigo["contract_count"] == sum(item["supplier_key"] == fornecedor for item in esperados["items"])
        assert _consultar(cliente, "/api/contracts", primeira, limit=2, offset=1)["items"] == esperados["items"][1:3]
        assert _consultar(cliente, "/api/overview", primeira) == resumo
        atual = _consultar(cliente, "/api/overview", segunda)
        assert atual["scenario_id"] == "segundo"
        assert atual["as_of_date"] == "2027-02-14"
        assert atual["contract_count"] == 0
        assert atual["contracted_value"] is None

        filtrados = _consultar(cliente, "/api/contracts", primeira, supplier_key=fornecedor, sort_by="total_value",
                               direction="desc")
        assert filtrados["items"]
        assert all(contrato["supplier_key"] == fornecedor for contrato in filtrados["items"])
        assert filtrados["total"] < esperados["total"]
        assert cliente.get("/api/publications", params={"scenario_id": "primeiro"}).json()[0]["active"] is False


def test_consultas_rejeitam_filtros_invalidos_e_documentam_contrato(tmp_path):
    app = criar_app(root=tmp_path, token="teste-local", iniciar_executor=False)
    with TestClient(app, base_url=BASE, client=("127.0.0.1", 12345)) as cliente:
        publication_id = "a" * 32
        assert cliente.get("/api/overview").status_code == 422
        assert cliente.get("/api/contracts", params={"publication_id": "../fora"}).status_code == 422
        assert cliente.get("/api/contracts", params={"publication_id": publication_id, "limit": 101}).status_code == 422
        assert cliente.get("/api/contracts", params={
            "publication_id": publication_id, "date_from": "2026-09-30", "date_to": "2026-07-30",
        }).status_code == 422
        resposta = cliente.get("/api/contracts", params={"publication_id": publication_id, "sort_by": "inexistente"})
        assert resposta.status_code == 422
        assert resposta.json()["error"]["code"] == "filter_invalid"
        filtro_incompativel = cliente.get("/api/quality", params={"publication_id": publication_id,
                                                               "supplier_key": "SUP-01"})
        assert filtro_incompativel.status_code == 422
        assert cliente.get("/api/contracts", params={"publication_id": publication_id}).status_code == 404
        contrato = cliente.get("/openapi.json").json()
        assert {"publication_id", "sort_by", "limit", "offset"} <= {
            item["name"] for item in contrato["paths"]["/api/contracts"]["get"]["parameters"]
        }
        assert contrato["components"]["schemas"]["Contrato"]["properties"]["total_value"]["anyOf"][0]["type"] == "string"
