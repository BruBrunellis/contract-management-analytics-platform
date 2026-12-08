import json
import os
import subprocess
import sys

from contract_platform.catalog import Catalog
from contract_platform.config import DATA_DIR_ENV


def executar(root, *argumentos, entrada=None, check=True):
    return subprocess.run(
        [sys.executable, "-I", "-X", "utf8", "-m", "contract_platform", *argumentos],
        env=os.environ | {DATA_DIR_ENV: str(root)}, input=entrada,
        capture_output=True, text=True, encoding="utf-8", check=check, timeout=150,
    )


def test_doctor_consulta_ambiente_sem_criar_catalogo(tmp_path):
    dados = tmp_path / "dados"
    resultado = json.loads(executar(dados, "doctor").stdout)
    assert not resultado["catalog_exists"]
    assert resultado["analytics_sql_files"] > 0
    assert resultado["packages"]["duckdb"]
    assert not dados.exists()


def test_menu_e_subcomandos_operam_pelos_mesmos_ids(tmp_path):
    resposta = executar(tmp_path, "menu", entrada="6\ncompras\n2026-07-30\n20\n42\n0\n")
    assert "Criar cenário e preparar dashboard" in resposta.stdout
    assert "promote_analytics: succeeded" in resposta.stderr
    catalogo = Catalog(tmp_path)
    ativa = catalogo.publicacao_ativa()

    snapshots = json.loads(executar(tmp_path, "data", "list", "--scenario-id", "compras").stdout)
    (pai,) = snapshots
    assert pai["publication_id"] == ativa["publication_id"]
    assert pai["seed"] == 42
    assert pai["row_counts"]["empresas"] > 0
    executado = executar(
        tmp_path, "menu", entrada="2\n1\n1\n2026-09-30\n99\n0\n",
    )
    assert "seed 42" in executado.stdout
    assert "update_raw: succeeded" in executado.stderr
    (filho, original) = json.loads(executar(tmp_path, "data", "list", "--scenario-id", "compras").stdout)
    assert filho["parent_snapshot_id"] == original["snapshot_id"] == pai["snapshot_id"]
    assert filho["status"] == "unprocessed"
    assert catalogo.publicacao_ativa()["publication_id"] == pai["publication_id"]

    selecao = ("--scenario-id", "compras", "--snapshot-id", filho["snapshot_id"])
    parcial = ("pipeline", "stages", *selecao, "--stage", "stg_pagamentos")
    previa = json.loads(executar(tmp_path, *parcial, "--plan").stdout)
    assert [etapa["stage"] for etapa in previa["steps"]] == ["stg_contratos", "stg_pagamentos"]
    recorte = json.loads(executar(tmp_path, *parcial, "--expect-plan", previa["fingerprint"]).stdout)
    assert "pipeline_plan_path" in recorte["outputs"]
    assert catalogo.publicacao_ativa()["publication_id"] == pai["publication_id"]

    completo = json.loads(executar(tmp_path, "pipeline", "run", *selecao).stdout)
    assert catalogo.publicacao_ativa()["publication_id"] == completo["outputs"]["publication_id"]
    job = json.loads(executar(tmp_path, "jobs", "status", completo["job_id"]).stdout)
    assert job["inputs"]["snapshot_id"] == filho["snapshot_id"]
    assert job["steps"][-1]["stage"] == "promote_analytics"

    falha = executar(tmp_path, "data", "create", "--scenario-id", "compras", check=False)
    assert falha.returncode != 0
    assert "etapa check_scenario" in falha.stderr
    assert "1.raw/compras" in falha.stderr
    assert catalogo.publicacao_ativa()["publication_id"] == completo["outputs"]["publication_id"]
