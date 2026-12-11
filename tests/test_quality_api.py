from decimal import Decimal

from fastapi.testclient import TestClient
from quality_fixture import executar_job, snapshot_com_rejeicoes

from contract_platform.analytics.resources import KPI_DIR
from contract_platform.api.app import criar_app
from contract_platform.catalog import Catalog
from contract_platform.jobs import JobQueue
from contract_platform.raw_snapshot_framework import sha256_arquivo


def _consultar(cliente, caminho, **params):
    resposta = cliente.get(caminho, params=params)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def test_qualidade_publicada_e_evidencias_de_job_reprovado(tmp_path):
    catalogo = Catalog(tmp_path)
    fila = JobQueue(catalogo)
    raw, manifesto = snapshot_com_rejeicoes(catalogo.paths.raw)
    entrada = {"raw_manifest_path": str(raw)}
    aprovado = executar_job(fila, "run_etl", entrada, pipeline_run_id="etl_aprovado")
    assert aprovado["status"] == "succeeded", aprovado["error"]
    publicacao = executar_job(fila, "build_analytics", {"pipeline_run_id": "etl_aprovado"})
    assert publicacao["status"] == "succeeded", publicacao["error"]
    pub_id = publicacao["outputs"]["publication_id"]
    banco = catalogo.publicacao(pub_id)["database_path"]
    hash_banco = sha256_arquivo(banco)

    reprovado = executar_job(fila, "run_etl", entrada, pipeline_run_id="etl_reprovado", min_curated_match_rate=1.0)
    assert reprovado["error"]["type"] == "CuratedQualityError"
    assert reprovado["outputs"].get("publication_id") is None
    assert catalogo.id_publicacao_ativa() == pub_id

    app = criar_app(root=tmp_path, iniciar_executor=False)
    with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 12345)) as cliente:
        qualificacao = f"/api/jobs/{reprovado['job_id']}/quality"
        resumo = _consultar(cliente, "/api/quality/summary", publication_id=pub_id)
        falha = _consultar(cliente, f"{qualificacao}/summary")
        assert resumo["quality_passed"] and not falha["quality_passed"]
        assert resumo["source_snapshot_id"] == falha["source_snapshot_id"] == manifesto["snapshot_id"]
        assert falha["pipeline_run_id"] == "etl_reprovado"
        assert {item["layer"] for item in resumo["entities"]} == {"staging", "curated"}

        filtros_staging = {"layer": "staging", "entity": "stg_pagamentos"}
        controle, = _consultar(cliente, "/api/quality", publication_id=pub_id, **filtros_staging)["items"]
        assert controle["source_row_count"] == manifesto["sources"]["pagamentos"]["row_count"]
        assert controle["source_row_count"] == controle["published_row_count"] + 12
        assert controle["exception_row_count"] == 12
        assert controle["row_count_delta"] == 0
        assert controle["status"] == "approved"
        assert controle["min_match_rate"] is None
        assert controle["exception_monetary_total"] == "277.75"
        assert Decimal(controle["source_monetary_total"]) == Decimal(controle["target_monetary_total"]) + Decimal("277.75")
        assert controle["monetary_delta"] == "0.00"

        excecoes = "/api/quality/exceptions"
        pagina = _consultar(cliente, excecoes, publication_id=pub_id, limit=10, **filtros_staging)
        restante = _consultar(cliente, excecoes, publication_id=pub_id, limit=10, offset=10, **filtros_staging)
        assert pagina["total"] == restante["total"] == controle["exception_row_count"]
        itens = pagina["items"] + restante["items"]
        assert len(itens) == 12
        assert {item["source_row_number"] for item in itens} == set(range(2, 14))
        assert {item["source_file"] for item in itens} == {manifesto["sources"]["pagamentos"]["path"]}
        duplicados = [item for item in itens if "payment_id duplicado" in item["exception_cause"]]
        assert len(duplicados) == 2
        assert len({item["business_key"] for item in duplicados}) == 1
        assert _consultar(cliente, excecoes, publication_id=pub_id, q="duplicado", **filtros_staging)["total"] == 2
        vazio = _consultar(cliente, excecoes, publication_id=pub_id, layer="staging", entity="stg_empresas")
        assert vazio["total"] == 0 and vazio["items"] == []

        filtros_curated = {"layer": "curated", "entity": "fact_spending"}
        rejeicao = _consultar(cliente, qualificacao, status="failed", **filtros_curated)
        assert rejeicao["job_id"] == reprovado["job_id"]
        assert "publication_id" not in rejeicao
        falha_curated, = rejeicao["items"]
        assert falha_curated["min_match_rate"] == 1.0
        assert falha_curated["source_row_count"] == controle["published_row_count"]
        assert falha_curated["exception_monetary_total"] == "50.50"
        assert falha_curated["monetary_delta"] == "0.00"
        assert falha_curated["exception_row_count"] == 1
        rejeitada, = _consultar(cliente, f"{qualificacao}/exceptions", **filtros_curated)["items"]
        assert rejeitada["source_row_number"] == 14
        assert "supplier_cnpj não encontrado" in rejeitada["exception_cause"]
        assert _consultar(cliente, "/api/publications/active")["publication_id"] == pub_id
        assert _consultar(cliente, "/api/overview", publication_id=pub_id)["publication_id"] == pub_id
        assert cliente.get(f"/api/jobs/{aprovado['job_id']}/quality").status_code == 404

    with catalogo.conectar_publicacao(pub_id) as conexao:
        kpi = KPI_DIR.joinpath("06_data_quality.sql").read_text(encoding="utf-8")
        assert conexao.execute(f"""SELECT layer, entity, exception_count FROM ({kpi.rstrip().removesuffix(';')})
            WHERE entity IN ('stg_pagamentos', 'fact_spending') ORDER BY layer""").fetchall() == [
                ("curated", "fact_spending", 1), ("staging", "stg_pagamentos", 12),
            ]
    assert sha256_arquivo(banco) == hash_banco
