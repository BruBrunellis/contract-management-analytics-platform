from time import monotonic, sleep

from fastapi.testclient import TestClient

from contract_platform.api.app import criar_app
from contract_platform.catalog import Catalog
from contract_platform.jobs import lock_de_escrita

BASE = "http://127.0.0.1:8000"
CREDENCIAIS = {"X-Operation-Token": "teste-local", "Origin": BASE, "Idempotency-Key": "primeira"}
CRIACAO = {"operation": "create_raw", "scenario_id": "aquisicoes", "as_of_date": "2026-07-30",
           "company_count": 20, "seed": 42}


def _aguardar(cliente, caminho):
    limite = monotonic() + 90
    while monotonic() < limite:
        resposta = cliente.get(caminho)
        assert resposta.status_code == 200
        job = resposta.json()
        if job["status"] in {"succeeded", "failed", "interrupted"}:
            return job
        sleep(0.2)
    raise AssertionError(f"Job pendente: {caminho}")


def test_jobs_idempotentes_progresso_e_falha_do_worker(tmp_path):
    app = criar_app(root=tmp_path, token=CREDENCIAIS["X-Operation-Token"])
    catalogo = Catalog(tmp_path)
    with TestClient(app, base_url=BASE, client=("127.0.0.1", 12345)) as cliente:
        with lock_de_escrita(catalogo) as livre:
            assert livre
            aceite = cliente.post("/api/jobs", json=CRIACAO, headers=CREDENCIAIS)
            assert aceite.status_code == 202, aceite.text
            caminho = aceite.headers["Location"]
            assert cliente.get(caminho).json()["status"] == "queued"
            duplicado = cliente.post("/api/jobs", json=CRIACAO, headers=CREDENCIAIS)
            assert duplicado.json()["job_id"] == aceite.json()["job_id"]
            conflito = cliente.post("/api/jobs", json=CRIACAO | {"seed": 7}, headers=CREDENCIAIS)
            assert conflito.status_code == 409
            assert conflito.json()["error"]["code"] == "idempotency_conflict"
            assert len(cliente.get("/api/jobs").json()) == 1

        concluido = _aguardar(cliente, caminho)
        assert concluido["status"] == "succeeded", concluido["error"]
        assert concluido["steps"][-1]["stage"] == "generate_raw"
        assert concluido["steps"][-1]["status"] == "succeeded"
        assert "idempotency_key" not in concluido
        assert concluido["outputs"]["raw_manifest_path"].startswith("1.raw/aquisicoes/")
        assert cliente.get("/api/scenarios").json() == [{"scenario_id": "aquisicoes"}]
        snapshot, = cliente.get("/api/snapshots", params={"scenario_id": "aquisicoes"}).json()
        assert snapshot["snapshot_id"] == concluido["outputs"]["snapshot_id"]
        assert snapshot["status"] == "unprocessed"

        nova = cliente.post("/api/jobs", json=CRIACAO, headers=CREDENCIAIS | {"Idempotency-Key": "nova"})
        assert nova.status_code == 202
        falha = _aguardar(cliente, nova.headers["Location"])
        assert falha["status"] == "failed"
        assert falha["steps"][-1]["stage"] == "check_scenario"
        assert falha["steps"][-1]["artifacts"]["raw_scenario_dir"] == "1.raw/aquisicoes"


def test_rejeita_acesso_de_rede_origem_token_e_ids_com_caminho(tmp_path):
    app = criar_app(root=tmp_path, token=CREDENCIAIS["X-Operation-Token"], iniciar_executor=False)
    with TestClient(app, base_url=BASE, client=("127.0.0.1", 12345)) as cliente:
        assert cliente.get("/api/scenarios", headers={"Host": "example.test"}).status_code == 403
        assert cliente.get("/api/scenarios", headers={"Host": "[malformado"}).status_code == 403
        bloqueada = cliente.post("/api/jobs", json=CRIACAO, headers=CREDENCIAIS | {"Origin": "http://localhost:9000"})
        assert bloqueada.status_code == 403
        assert bloqueada.json()["error"]["code"] == "invalid_origin"
        assert cliente.post("/api/jobs", json=CRIACAO).json()["error"]["code"] == "invalid_token"
        invalido = cliente.post("/api/jobs", json=CRIACAO | {"scenario_id": "../fora"}, headers=CREDENCIAIS)
        assert invalido.status_code == 422
        assert invalido.json()["error"]["code"] == "invalid_request"
        arquivo = cliente.post("/api/jobs", json=CRIACAO | {"raw_manifest_path": "arquivo.json"}, headers=CREDENCIAIS)
        assert arquivo.status_code == 422
        assert cliente.get("/api/jobs").json() == []
        assert cliente.get("/api/publications/active").status_code == 404
        contrato = cliente.get("/openapi.json").json()
        submissao = contrato["paths"]["/api/jobs"]["post"]
        assert {"202", "403", "409", "422"} <= submissao["responses"].keys()
        assert submissao["requestBody"]["content"]["application/json"]["schema"]["discriminator"]["propertyName"] == (
            "operation"
        )
    with TestClient(app, base_url=BASE, client=("192.0.2.10", 12345)) as remoto:
        assert remoto.get("/api/scenarios").status_code == 403
