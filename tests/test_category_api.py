from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from contract_platform.api.app import criar_app
from contract_platform.catalog import Catalog
from contract_platform.generate_raw import RawGenerationConfig
from contract_platform.job_operations import executar_operacao
from contract_platform.jobs import JobQueue
from contract_platform.operations import Operacoes


def _reconciliar_mosaico(dados, nivel):
    mosaico = dados["annual_treemap"]
    assert mosaico["level"] == nivel
    valores = [Decimal(item["contracted_value"]) for item in mosaico["items"]
               if item["contracted_value"] is not None]
    total = dados["annual"]["contracted_value"]
    assert (Decimal(total) if total is not None else None) == (sum(valores) if valores else None)
    return mosaico["items"]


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
        folha, fornecedor_opex, macrogrupo, grupo, familia = conexao.execute(
            """SELECT category_key, supplier_key, category_macro_group, category_group, category_family
               FROM vw_contracts WHERE category_macro_group = 'opex_focused'
               ORDER BY contract_key LIMIT 1""",
        ).fetchone()
        outra, = conexao.execute(
            """SELECT category_key FROM vw_contracts
               WHERE category_macro_group = ? AND category_group <> ?
               ORDER BY contract_key LIMIT 1""",
            [macrogrupo, grupo],
        ).fetchone()
        uniao = [chave for chave, in conexao.execute(
            """SELECT category_key FROM src_dim_category
               WHERE category_macro_group = ? AND (category_group = ? OR category_key = ?)""",
            [macrogrupo, grupo, outra],
        ).fetchall()]
        posicao_uniao, = conexao.execute(
            """SELECT contracted_value FROM
               metric_contract_position(DATE '2026-07-30', ?::VARCHAR[], ?::VARCHAR[])""",
            [[fornecedor_opex], uniao],
        ).fetchone()
        contratos_uniao = conexao.execute(
            """SELECT contract_key FROM vw_contracts
               WHERE category_key IN (SELECT unnest(?::VARCHAR[])) ORDER BY contract_key""",
            [uniao],
        ).fetchall()
        contratado_por_ano = conexao.execute(
            """WITH eventos AS (
                   SELECT category_name, year(validity_start_date) AS ano, original_value AS valor
                   FROM vw_contracts
                   UNION ALL
                   SELECT c.category_name, year(r.validity_start_date), r.amendment_value
                   FROM vw_renewals r JOIN vw_contracts c USING (contract_key)
               )
               SELECT ano, category_name, sum(valor) FROM eventos
               WHERE ano IN (2025, 2026) GROUP BY ano, category_name""",
        ).fetchall()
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
        _reconciliar_mosaico(dados, "category_name")
        for ano in (2025, 2026):
            valores_esperados = {nome: valor for periodo, nome, valor in contratado_por_ano if periodo == ano}
            ano_api = cliente.get("/api/category-dashboard", params={"publication_id": publication_id, "year": ano})
            assert ano_api.status_code == 200, ano_api.text
            itens = _reconciliar_mosaico(ano_api.json(), "category_name")
            valores_mosaico = {item["name"]: Decimal(item["contracted_value"]) for item in itens}
            assert valores_mosaico == valores_esperados
            assert list(valores_mosaico.values()) == sorted(valores_esperados.values(), reverse=True)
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
        assert _reconciliar_mosaico(vazio.json(), "category_name") == []

        recorte = {
            "publication_id": publication_id, "macro_group": macrogrupo,
            "category_groups": [f"{macrogrupo}/{grupo}"] * 2,
            "category_families": [f"{macrogrupo}/{grupo}/{familia}"],
            "category_keys": [folha, outra],
        }
        resposta = cliente.get("/api/category-dashboard", params=recorte | {"supplier_key": fornecedor_opex})
        assert resposta.status_code == 200, resposta.text
        assert Decimal(resposta.json()["position"]["contracted_value"]) == posicao_uniao
        _reconciliar_mosaico(resposta.json(), "category_name")
        for filtros, nivel in (
            ({}, "category_group"),
            ({"category_groups": [f"{macrogrupo}/{grupo}"]}, "category_family"),
        ):
            por_nivel = cliente.get("/api/category-dashboard", params={
                "publication_id": publication_id, "macro_group": macrogrupo, **filtros,
            })
            assert por_nivel.status_code == 200, por_nivel.text
            assert _reconciliar_mosaico(por_nivel.json(), nivel)
        contratos = cliente.get("/api/contracts", params=recorte | {"limit": 100})
        assert contratos.status_code == 200, contratos.text
        assert contratos.json()["total"] == len(contratos_uniao)
        assert [item["contract_key"] for item in contratos.json()["items"]] == [
            chave for chave, in contratos_uniao
        ]
        mudanca_escopo = cliente.get(
            "/api/category-dashboard", params=recorte | {"macro_group": "capex_focused"},
        )
        assert mudanca_escopo.status_code == 200, mudanca_escopo.text
        assert mudanca_escopo.json()["position"]["contracted_value"] is None
        assert mudanca_escopo.json()["top_contracts"] == []

        filtros_legados = {"publication_id": publication_id, "macro_group": macrogrupo,
                          "category_group": grupo, "category_family": familia, "category_key": folha}
        legado = cliente.get("/api/contracts", params=filtros_legados)
        por_chave = cliente.get("/api/contracts", params={
            "publication_id": publication_id, "category_keys": [folha],
        })
        assert legado.status_code == por_chave.status_code == 200
        assert legado.json() == por_chave.json()
        assert cliente.get("/api/contracts", params=recorte | {"category_families": ["sem-pais"]}).status_code == 422
