import os
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from contract_platform.api.app import criar_app
from contract_platform.catalog import Catalog, CatalogError
from contract_platform.config import DATA_DIR_ENV
from contract_platform.jobs import JobQueue, lock_de_escrita


def argumentos_geracao(*extras):
    return [
        "-m", "contract_platform.generate_raw", "--scenario-id", "cenario",
        "--qtd-empresas", "20", "--seed", "42", "--data-referencia", "2026-07-30", *extras,
    ]


@contextmanager
def processo(root, *argumentos):
    with subprocess.Popen(
        [sys.executable, "-X", "utf8", *argumentos],
        env=os.environ | {DATA_DIR_ENV: str(root)},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
    ) as filho:
        try:
            yield filho
        finally:
            if filho.poll() is None:
                filho.kill()


def esperar(condicao, *filhos):
    limite = monotonic() + 30
    while not condicao():
        for filho in filhos:
            if filho.poll() is not None:
                pytest.fail(f"Processo terminou antes do esperado: {filho.communicate()[0]}")
        if monotonic() >= limite:
            pytest.fail("Tempo esgotado aguardando o processo.")
        sleep(0.05)


def test_clis_concorrentes_reutilizam_job_e_recuperam_executor_interrompido(tmp_path):
    executor = """
from time import sleep
from contract_platform.jobs import JobQueue

fila = JobQueue()
def executar(job):
    parcial = fila.catalogo.paths.operational / "parcial.txt"
    with fila.etapa(job["job_id"], "generate_raw", raw_manifest_path=parcial):
        parcial.write_text("evidência", encoding="utf-8")
        sleep(60)

fila.processar_proximo(executar)
"""
    fila = JobQueue(Catalog(tmp_path))
    interrompido = fila.submeter(
        "generate_raw", parametros={"scenario_id": "cenario", "seed": 1}, chave="interromper",
    )
    parcial = tmp_path / "operations" / "parcial.txt"
    with processo(tmp_path, "-c", executor) as primeiro:
        esperar(parcial.exists, primeiro)
        args = argumentos_geracao("--idempotency-key", "criar-cenario")
        with processo(tmp_path, *args) as segundo, processo(tmp_path, *args) as terceiro:
            esperar(lambda: len(fila.listar()) == 2, primeiro, segundo, terceiro)
            pendente = fila.listar()[0]["job_id"]
            assert fila.consultar(pendente)["status"] == "queued"
            assert fila.consultar(interrompido)["status"] == "running"
            assert fila.processar_proximo(lambda _: pytest.fail("Lock não foi respeitado")) is None
            assert fila.catalogo.cenarios() == []
            primeiro.kill()
            primeiro.wait(timeout=10)
            for filho in (segundo, terceiro):
                saida, _ = filho.communicate(timeout=60)
                assert filho.returncode == 0, saida
                assert f"Job: {pendente}" in saida

    job = fila.consultar(interrompido)
    assert job["status"] == "interrupted"
    assert job["steps"][0]["status"] == "interrupted"
    assert job["steps"][0]["artifacts"]["raw_manifest_path"] == "operations/parcial.txt"
    assert job["started_at"] <= job["steps"][0]["started_at"] <= job["finished_at"]
    assert job["parameters"]["seed"] == 1
    assert parcial.read_text(encoding="utf-8") == "evidência"
    sucesso = fila.consultar(pendente)
    assert sucesso["status"] == "succeeded"
    assert sucesso["steps"][0]["status"] == "succeeded"
    assert sucesso["outputs"]["snapshot_id"] == fila.catalogo.snapshots("cenario")[0]["snapshot_id"]
    assert len(fila.listar()) == 2


def test_cli_e_api_disputam_a_mesma_criacao(tmp_path):
    fila = JobQueue(Catalog(tmp_path))
    app = criar_app(root=tmp_path, token="teste-local")
    base = "http://127.0.0.1:8000"
    comando = (
        "-m", "contract_platform", "data", "create", "--scenario-id", "compras",
        "--qtd-empresas", "20", "--as-of", "2026-07-30", "--seed", "42",
        "--idempotency-key", "mesma-criacao",
    )
    with ExitStack() as recursos:
        # Os dois executores só podem retirar o job após as duas submissões.
        with lock_de_escrita(fila.catalogo) as livre:
            assert livre
            cliente = recursos.enter_context(TestClient(app, base_url=base, client=("127.0.0.1", 12345)))
            terminal = recursos.enter_context(processo(tmp_path, *comando))
            esperar(lambda: fila.listar(), terminal)
            pendente, = fila.listar()
            assert pendente["status"] == "queued"
            resposta = cliente.post("/api/jobs", json={
                "operation": "create_raw", "scenario_id": "compras",
                "company_count": 20, "as_of_date": "2026-07-30", "seed": 42,
            }, headers={"X-Operation-Token": "teste-local", "Idempotency-Key": "mesma-criacao"})
            assert resposta.status_code == 202, resposta.text
            assert resposta.json()["job_id"] == pendente["job_id"]
        saida, _ = terminal.communicate(timeout=90)
        assert terminal.returncode == 0, saida
        job, = cliente.get("/api/jobs").json()
        assert job["status"] == "succeeded"
        assert f"Job: {job['job_id']}" in saida
        assert len(cliente.get("/api/snapshots?scenario_id=compras").json()) == 1


def test_falha_preserva_erro_e_permite_nova_tentativa(tmp_path):
    fila = JobQueue(Catalog(tmp_path))
    parametros = {"scenario_id": "cenario", "qtd_empresas": 0, "data_referencia": "2026-07-30"}
    job_id = fila.submeter("generate_raw", parametros=parametros, chave="original")
    with processo(tmp_path, "-m", "contract_platform.job_cli", "worker") as filho:
        saida, _ = filho.communicate(timeout=60)
        assert filho.returncode == 0, saida
    falha = fila.consultar(job_id)
    assert falha["status"] == "failed"
    assert falha["steps"][0]["status"] == "failed"
    assert "qtd_empresas" in falha["error"]["message"]
    assert fila.submeter("generate_raw", parametros=parametros, chave="original") == job_id
    novos = parametros | {"qtd_empresas": 20, "seed": 42}
    with pytest.raises(CatalogError, match="Chave de idempotência"):
        fila.submeter("generate_raw", parametros=novos, chave="original")
    outro = fila.submeter("generate_raw", parametros=novos, chave="nova-tentativa")
    with processo(tmp_path, "-m", "contract_platform.job_cli", "worker") as filho:
        saida, _ = filho.communicate(timeout=60)
        assert filho.returncode == 0, saida
    assert outro != job_id
    assert fila.consultar(outro)["status"] == "succeeded"
