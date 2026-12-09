from datetime import date

from contract_platform.catalog import Catalog
from contract_platform.generate_raw import RawGenerationConfig
from contract_platform.job_operations import executar_operacao
from contract_platform.jobs import JobQueue
from contract_platform.operations import Operacoes
from contract_platform.raw_snapshot_framework import sha256_arquivo
from contract_platform.update_raw import RawUpdateConfig


def _executar(operacoes, job_id, *, sucesso=True):
    fila = operacoes.fila
    assert fila.processar_proximo(lambda job: executar_operacao(fila, job)) == job_id
    job = operacoes.job(job_id)
    if sucesso:
        assert job["status"] == "succeeded", job["error"]
    return job


def _config(cenario):
    return RawGenerationConfig(
        scenario_id=cenario, qtd_empresas=20, seed=42, data_referencia=date(2026, 7, 30),
    )


def test_fachada_cria_atualiza_e_reprocessa_cenarios_sem_misturar_raw(tmp_path):
    operacoes = Operacoes(JobQueue(Catalog(tmp_path)))
    criado = _executar(operacoes, operacoes.criar(_config("cenario"), processar=True))
    pai = criado["outputs"]["snapshot_id"]
    primeira = criado["outputs"]["publication_id"]
    catalogo = operacoes.catalogo
    hash_pai = sha256_arquivo(catalogo.snapshot("cenario", pai)["manifest_path"])
    assert catalogo.publicacao_ativa()["publication_id"] == primeira
    assert criado["steps"][-1]["stage"] == "promote_analytics"
    assert operacoes.snapshots("cenario")[0]["active"]

    outro = _executar(operacoes, operacoes.criar(_config("outro")))
    assert operacoes.snapshots("outro")[0]["status"] == "unprocessed"
    assert operacoes.snapshots("outro")[0]["snapshot_id"] == outro["outputs"]["snapshot_id"]
    assert catalogo.publicacao_ativa()["publication_id"] == primeira

    atualizado = _executar(operacoes, operacoes.atualizar(
        "cenario", pai, RawUpdateConfig(date(2026, 9, 30), seed=99), processar=True,
    ))
    filho = atualizado["outputs"]["snapshot_id"]
    assert operacoes.snapshots("cenario")[0]["parent_snapshot_id"] == pai
    assert catalogo.publicacao_ativa()["etl"]["snapshot_id"] == filho
    assert {item["snapshot_id"] for item in operacoes.snapshots("cenario")} == {pai, filho}
    assert [item["scenario_id"] for item in operacoes.snapshots("outro")] == ["outro"]

    antes = {
        arquivo: sha256_arquivo(arquivo)
        for arquivo in catalogo.paths.raw.rglob("*") if arquivo.is_file()
    }
    reprocessado = _executar(operacoes, operacoes.processar("cenario", pai))
    assert reprocessado["steps"][0]["stage"] == "plan_etl"
    assert catalogo.publicacao_ativa()["etl"]["snapshot_id"] == pai
    assert antes == {
        arquivo: sha256_arquivo(arquivo)
        for arquivo in catalogo.paths.raw.rglob("*") if arquivo.is_file()
    }
    assert sha256_arquivo(catalogo.snapshot("cenario", pai)["manifest_path"]) == hash_pai
    assert catalogo.publicacao(primeira)["etl"]["snapshot_id"] == pai

    duplicado = _executar(operacoes, operacoes.criar(_config("cenario")), sucesso=False)
    assert duplicado["steps"][-1]["stage"] == "check_scenario"
    assert "Cenário já existente" in duplicado["error"]["message"]
    assert catalogo.publicacao_ativa()["publication_id"] == reprocessado["outputs"]["publication_id"]
