from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from contract_platform.api.app import criar_app
from contract_platform.catalog import Catalog
from contract_platform.generate_raw import RawGenerationConfig
from contract_platform.job_operations import executar_operacao
from contract_platform.jobs import JobQueue
from contract_platform.operations import Operacoes


def test_visao_categoria_reconcilia_posicao_ano_spending_e_filtros(tmp_path):
    catalogo = Catalog(tmp_path)
    operacoes = Operacoes(JobQueue(catalogo))
    config = RawGenerationConfig(
        scenario_id="categoria", qtd_empresas=20, seed=42, data_referencia=date(2026, 7, 30),
    )
    job_id = operacoes.criar(config, processar=True)
    fila = operacoes.fila
    assert fila.processar_proximo(lambda job: executar_operacao(fila, job)) == job_id
    job = operacoes.job(job_id)
    assert job["status"] == "succeeded", job["error"]
    publication_id = job["outputs"]["publication_id"]
    app = criar_app(root=tmp_path, token="teste-local", iniciar_executor=False)
    with catalogo.conectar_publicacao(publication_id) as conexao:
        categoria, fornecedor = conexao.execute(
            """SELECT category_key, supplier_key FROM vw_spending
               WHERE year(payment_date) = 2026 LIMIT 1"""
        ).fetchone()
        selecionados = [[fornecedor], [categoria]]
        parametros = ["2026-06-30", *selecionados]
        posicao = conexao.execute(
            """SELECT contracted_value, paid_value, balance_value
               FROM metric_contract_position(?::DATE, ?::VARCHAR[], ?::VARCHAR[])""", parametros,
        ).fetchone()
        fechamento, = conexao.execute(
            "SELECT balance_value FROM metric_contract_year_close([2026], ?::VARCHAR[], ?::VARCHAR[])",
            selecionados,
        ).fetchone()
        gasto, = conexao.execute(
            """SELECT SUM(payment_value) FROM metric_spending_payments(
                   DATE '2026-01-01', DATE '2026-12-31', ?::VARCHAR[], ?::VARCHAR[])""",
            selecionados,
        ).fetchone()
    with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 12345)) as cliente:
        filtro = {"publication_id": publication_id, "category_key": categoria,
                  "supplier_key": fornecedor, "cutoff_date": "2026-06-30", "year": 2026}
        resposta = cliente.get("/api/category-dashboard", params=filtro | {"window_months": 6})
        assert resposta.status_code == 200, resposta.text
        dados = resposta.json()
        assert dados["publication_id"] == publication_id
        assert dados["as_of_date"] == "2026-07-30"
        assert dados["cutoff_date"] == "2026-06-30"
        assert tuple(dados["position"][campo] for campo in ("contracted_value", "paid_value", "balance_value")) == (
            tuple(format(valor, ".2f") if valor is not None else None for valor in posicao)
        )
        assert Decimal(dados["annual"]["closing_balance"]) == fechamento
        assert Decimal(dados["spending_total"]) == gasto
        assert sum(Decimal(item["amount"]) for item in dados["monthly_spending"] if item["amount"] is not None) == gasto
        assert dados["comparison"]["current_end"] == "2026-07-30"
        assert dados["top_suppliers"][0]["supplier_key"] == fornecedor
        agrupados = cliente.get("/api/contracts", params={
            "publication_id": publication_id, "macro_group": "sem-macrogrupo",
        })
        assert agrupados.status_code == 200, agrupados.text
        assert agrupados.json()["total"] == 0
        assert cliente.get("/api/category-dashboard", params=filtro | {"window_months": 4}).status_code == 422
        assert cliente.get("/api/category-dashboard", params=filtro | {"cutoff_date": "2026-07-31"}).status_code == 422
        vazio = cliente.get("/api/category-dashboard", params=filtro | {"category_key": "sem-categoria"})
        assert vazio.status_code == 200, vazio.text
        assert vazio.json()["spending_total"] is None
        assert vazio.json()["top_contracts"] == []
