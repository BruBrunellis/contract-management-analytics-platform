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


def _verificar_painel_contratos(cliente, catalogo, publicacao):
    inicio, fim = "2026-01-01", "2026-07-10"
    with catalogo.conectar_publicacao(publicacao) as conexao:
        posicao = conexao.execute(
            """SELECT contracted_value, paid_value, balance_value
               FROM metric_contract_position(DATE '2026-07-10')""",
        ).fetchone()
        fluxo = conexao.execute(
            """SELECT contracted_value, paid_value, additional_value
               FROM _metric_summarize_events(?, ?, NULL, NULL, NULL)""", [inicio, fim],
        ).fetchone()
        janela = conexao.execute(
            """SELECT previous_contracted_value, current_contracted_value
               FROM metric_contract_rolling(6)""",
        ).fetchone()
        encerrados = conexao.execute(
            """SELECT c.contract_key, d.closure_reason FROM vw_contracts c
               JOIN src_dim_contract d USING (contract_key)
               WHERE c.contract_status = 'encerrado'
                 AND lower(d.closure_reason) = 'homologação negada por risco final alto'
               ORDER BY c.risk_evaluation_date DESC NULLS LAST, c.contract_key""",
        ).fetchall()
        risco_esperado = dict(conexao.execute(
            "SELECT contract_key, funding_risk FROM metric_contract_funding_risk()",
        ).fetchall())
        chave, = conexao.execute(
            """SELECT contract_key FROM vw_renewals GROUP BY contract_key
               ORDER BY count(*) DESC, contract_key LIMIT 1""",
        ).fetchone()
        eventos_esperados = conexao.execute(
            """SELECT amendment_id, validity_start_date FROM vw_renewals WHERE contract_key = ?
               ORDER BY validity_start_date NULLS LAST, amendment_sequence, renewal_key""",
            [chave],
        ).fetchall()
        sem_evento, = conexao.execute(
            """SELECT c.contract_key FROM vw_contracts c WHERE NOT EXISTS (
                   SELECT 1 FROM vw_renewals r WHERE r.contract_key = c.contract_key
               ) ORDER BY c.contract_key LIMIT 1""",
        ).fetchone()
        vencimentos = dict(conexao.execute(
            "SELECT contract_key, days_to_expiry FROM metric_contract_expiry()",
        ).fetchall())
    def moeda(valores):
        return tuple(format(valor, ".2f") if valor is not None else None for valor in valores)

    resumo = _consultar(cliente, "/api/contracts/summary", publicacao,
                        date_from=inicio, date_to=fim, cutoff_date=fim, window_months=6)
    assert tuple(resumo["position"][chave] for chave in ("contracted_value", "paid_value", "balance_value")) == (
        moeda(posicao)
    )
    assert tuple(resumo[chave] for chave in ("period_contracted", "period_paid", "period_funding")) == moeda(fluxo)
    assert tuple(resumo["comparison"][chave] for chave in (
        "previous_contracted_value", "current_contracted_value",
    )) == moeda(janela)
    categoria = _consultar(cliente, "/api/category-dashboard", publicacao)
    atencao = _consultar(cliente, "/api/contracts/worklist", publicacao, section="attention", limit=2)
    assert atencao["total"] == categoria["action_count"] == resumo["counts"]["attention_count"]
    assert all(item["days_to_expiry"] == vencimentos[item["contract_key"]] <= 90 for item in atencao["items"])
    aporte = _consultar(cliente, "/api/contracts/worklist", publicacao, section="funding", limit=100)
    assert {item["contract_key"]: item["funding_risk"] for item in aporte["items"]} == risco_esperado
    fechados = _consultar(cliente, "/api/contracts/worklist", publicacao, section="closed", limit=100)
    assert [(item["contract_key"], item["closure_reason"]) for item in fechados["items"]] == encerrados
    assert resumo["as_of_date"] == "2026-07-30"
    ativos = _consultar(cliente, "/api/contracts/summary", publicacao, year=2026, contract_status="ativo")
    assert ativos["counts"]["high_risk_closure_count"] == 0
    detalhe = _consultar(cliente, f"/api/contracts/{chave}", publicacao)
    carteira = _consultar(cliente, "/api/contracts/worklist", publicacao, limit=100)
    assert [item["total_value"] for item in carteira["items"] if item["contract_key"] == chave] == [
        detalhe["total_value"],
    ]
    eventos = _consultar(cliente, f"/api/contracts/{chave}/events", publicacao, limit=100)
    assert len(eventos_esperados) > 1
    assert [item["amendment_id"] for item in eventos["items"]] == [item[0] for item in eventos_esperados]
    data_evento = eventos_esperados[0][1].isoformat()
    renovacoes = _consultar(cliente, "/api/contracts/renewals", publicacao,
                           date_from=data_evento, date_to=data_evento, limit=100)
    assert eventos_esperados[0][0] in {item["amendment_id"] for item in renovacoes["items"]}
    assert all(item["validity_start_date"] == data_evento for item in renovacoes["items"])
    assert _consultar(cliente, f"/api/contracts/{sem_evento}/events", publicacao)["total"] == 0
    ausente = cliente.get("/api/contracts/inexistente", params={"publication_id": publicacao})
    assert ausente.status_code == 404 and ausente.json()["error"]["code"] == "contract_not_found"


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

        _verificar_painel_contratos(cliente, operacoes.catalogo, primeira)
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
        for filtros_contratos in (
            {"year": 2026, "date_from": "2026-01-01", "date_to": "2026-02-01"},
            {"date_from": "2026-01-01"}, {"date_from": "2026-02-01", "date_to": "2026-01-01"},
            {"window_months": 9}, {"contract_status": "inexistente"},
        ):
            assert cliente.get("/api/contracts/summary", params={
                "publication_id": publication_id, **filtros_contratos,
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
