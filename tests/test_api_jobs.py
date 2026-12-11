import json
from dataclasses import replace
from datetime import date
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from contract_platform import cli
from contract_platform.analytics import build_analytics
from contract_platform.api.app import criar_app
from contract_platform.catalog import Catalog
from contract_platform.etl_steps import ETAPAS
from contract_platform.generate_raw import RawGenerationConfig
from contract_platform.job_operations import executar_operacao
from contract_platform.jobs import JobQueue, lock_de_escrita
from contract_platform.operations import Operacoes
from contract_platform.raw_snapshot_framework import sha256_arquivo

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


def test_jobs_idempotentes_progresso_e_falha_do_worker(tmp_path, monkeypatch):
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

        selecao = {"scenario_id": snapshot["scenario_id"], "snapshot_id": snapshot["snapshot_id"]}
        argumentos = ["--scenario-id", selecao["scenario_id"], "--snapshot-id", selecao["snapshot_id"]]
        etapas = selecao | {"stages": ["stg_pagamentos"]}
        parser = cli.criar_parser()
        operacoes = Operacoes(JobQueue(catalogo))
        previa_cli = cli._pipeline(operacoes, parser.parse_args([
            "pipeline", "stages", *argumentos, "--stage", "stg_pagamentos", "--plan",
        ]))
        previa = cliente.post("/api/operations/stage-plan", json=etapas, headers=CREDENCIAIS)
        assert previa.status_code == 200, previa.text
        plano = previa.json()
        assert plano["fingerprint"] == previa_cli["fingerprint"]
        assert [passo["stage"] for passo in plano["steps"]] == [
            passo["stage"] for passo in previa_cli["steps"]
        ]
        assert len(cliente.get("/api/jobs").json()) == 2
        assert cliente.post("/api/operations/stage-plan", json=etapas | {"stages": ["shell"]},
                            headers=CREDENCIAIS).status_code == 422

        criacao = {**CRIACAO, "scenario_id": "outro"}
        criar = ["data", "create", "--scenario-id", "outro", "--qtd-empresas", "20",
                 "--as-of", CRIACAO["as_of_date"], "--seed", "42"]
        atualizacao = selecao | {"as_of_date": "2026-08-30", "seed": 43}
        atualizar = ["data", "update", *argumentos, "--as-of", "2026-08-30", "--seed", "43"]
        desatualizado = "0" * 64
        casos = [
            (criar, criacao),
            ([*criar, "--prepare"], criacao | {"operation": "create_dashboard"}),
            (atualizar, atualizacao | {"operation": "update_raw"}),
            ([*atualizar, "--process"], atualizacao | {"operation": "update_dashboard"}),
            (["pipeline", "run", *argumentos], selecao | {"operation": "process"}),
        ]
        monkeypatch.setattr(cli, "acompanhar", lambda _, job_id: job_id)
        with lock_de_escrita(catalogo) as livre:
            assert livre
            args = parser.parse_args([
                "pipeline", "stages", *argumentos, "--stage", "stg_pagamentos",
                "--expect-plan", desatualizado, "--idempotency-key", "stages",
            ])
            job_id = cli._pipeline(operacoes, args)
            resposta = cliente.post(
                "/api/jobs", json=etapas | {"operation": "stages", "expected_plan": desatualizado},
                headers=CREDENCIAIS | {"Idempotency-Key": "stages"},
            )
            assert resposta.status_code == 202, resposta.text
            assert resposta.json()["job_id"] == job_id

        falha_plano = _aguardar(cliente, resposta.headers["Location"])
        assert falha_plano["status"] == "failed"
        assert falha_plano["stage"] == "plan_etl"

    app_sem_executor = criar_app(root=tmp_path, token=CREDENCIAIS["X-Operation-Token"], iniciar_executor=False)
    with TestClient(app_sem_executor, base_url=BASE, client=("127.0.0.1", 12345)) as cliente:
        for comando, pedido in casos:
            chave = pedido["operation"]
            args = parser.parse_args([*comando, "--idempotency-key", chave])
            despachar = cli._dados if args.grupo == "data" else cli._pipeline
            job_id = despachar(operacoes, args)
            resposta = cliente.post(
                "/api/jobs", json=pedido, headers=CREDENCIAIS | {"Idempotency-Key": chave},
            )
            assert resposta.status_code == 202, resposta.text
            assert resposta.json()["job_id"] == job_id


def test_reinicio_preserva_publicacao_diagnosticos_e_fila(tmp_path, monkeypatch):
    catalogo = Catalog(tmp_path)
    fila = JobQueue(catalogo)
    operacoes = Operacoes(fila)

    def executar(job):
        executar_operacao(fila, job)

    inicial = operacoes.criar(RawGenerationConfig(
        scenario_id="compras", qtd_empresas=20, seed=42, data_referencia=date(2026, 7, 30),
    ), processar=True)
    assert fila.processar_proximo(executar) == inicial
    publicado = fila.consultar(inicial)
    assert publicado["status"] == "succeeded", publicado["error"]
    ativa = publicado["outputs"]["publication_id"]
    banco = catalogo.publicacao_ativa()["database_path"]
    hash_original = sha256_arquivo(banco)
    pedido = {"operation": "process", "scenario_id": "compras",
              "snapshot_id": publicado["outputs"]["snapshot_id"]}

    def submeter(cliente, chave):
        resposta = cliente.post("/api/jobs", json=pedido, headers=CREDENCIAIS | {"Idempotency-Key": chave})
        assert resposta.status_code == 202, resposta.text
        return resposta.headers["Location"]

    def falhar(*args, **kwargs):
        raise RuntimeError("Falha de teste")

    def interromper(caso):
        # Simula a saída do executor sem gravar um estado final no catálogo.
        raise SystemExit(1)

    clientes = {"base_url": BASE, "client": ("127.0.0.1", 12345)}
    app = criar_app(root=tmp_path, token="teste-local", iniciar_executor=False)
    with TestClient(app, **clientes) as cliente:
        with monkeypatch.context() as patch:
            etapa = ETAPAS["stg_pagamentos"]
            patch.setitem(ETAPAS, "stg_pagamentos", replace(etapa, executar=falhar))
            staging = submeter(cliente, "staging")
            fila.processar_proximo(executar)
            assert catalogo.id_publicacao_ativa() == ativa
        with monkeypatch.context() as patch:
            patch.setattr(build_analytics, "criar_views_de_fonte", falhar)
            analytics = submeter(cliente, "analytics")
            fila.processar_proximo(executar)
            assert catalogo.id_publicacao_ativa() == ativa
        with monkeypatch.context() as patch:
            patch.setitem(ETAPAS, "stg_pagamentos", replace(etapa, executar=interromper))
            interrompido = submeter(cliente, "interrompido")
            with pytest.raises(SystemExit):
                fila.processar_proximo(executar)
            assert cliente.get(interrompido).json()["status"] == "running"
        assert cliente.get("/api/publications/active").json()["publication_id"] == ativa

    reiniciado = criar_app(root=tmp_path, token="teste-local")
    with TestClient(reiniciado, **clientes) as cliente:
        recuperado = _aguardar(cliente, interrompido)
        assert recuperado["status"] == recuperado["steps"][-1]["status"] == "interrupted"
        assert recuperado["error"]["type"] == "WorkerInterrupted"
        for caminho, nome in [(staging, "stg_pagamentos"), (analytics, "build_analytics")]:
            job = cliente.get(caminho).json()
            assert job["status"] == job["steps"][-1]["status"] == "failed"
            assert job["stage"] == nome
            assert job["error"]["message"] == "Falha de teste"
            assert "publication_id" not in job["outputs"]
            artefatos = job["steps"][-1]["artifacts"]
            if nome == "stg_pagamentos":
                arquivo = tmp_path / artefatos["step_manifest_path"]
                assert json.loads(arquivo.read_text(encoding="utf-8"))["error"] == job["error"]
            else:
                assert (tmp_path / artefatos["input_etl_manifest_path"]).is_file()
        assert cliente.get("/api/publications/active").json()["publication_id"] == ativa
        assert sha256_arquivo(banco) == hash_original
        consulta = f"/api/contracts/summary?publication_id={ativa}"
        anterior = cliente.get(consulta)
        assert anterior.status_code == 200
        nova = _aguardar(cliente, submeter(cliente, "retomar"))
        assert nova["status"] == "succeeded", nova["error"]
        assert cliente.get("/api/publications/active").json()["publication_id"] == nova["outputs"]["publication_id"] != ativa
        assert cliente.get(consulta).json() == anterior.json()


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
        assert "stg_pagamentos" in cliente.get("/api/operations/stages").json()
        diagnostico = cliente.get("/api/operations/diagnostics").json()
        assert diagnostico["worker"] == "disabled"
        assert diagnostico["active_publication"] is None
        assert not diagnostico["catalog_error"]
        assert "data_root" not in diagnostico and "catalog" not in diagnostico
        caminho_previa = "/api/operations/stage-plan"
        assert cliente.post(caminho_previa, json={}).json()["error"]["code"] == "invalid_token"
        assert cliente.post(caminho_previa, json={}, headers=CREDENCIAIS | {
            "Origin": "http://localhost:9000",
        }).json()["error"]["code"] == "invalid_origin"
        contrato = cliente.get("/openapi.json").json()
        submissao = contrato["paths"]["/api/jobs"]["post"]
        assert {"202", "403", "409", "422"} <= submissao["responses"].keys()
        assert submissao["requestBody"]["content"]["application/json"]["schema"]["discriminator"]["propertyName"] == (
            "operation"
        )
    with TestClient(app, base_url=BASE, client=("192.0.2.10", 12345)) as remoto:
        assert remoto.get("/api/scenarios").status_code == 403
