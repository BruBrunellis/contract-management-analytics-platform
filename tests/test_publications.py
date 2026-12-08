import json
import os
import subprocess
import sys
from dataclasses import replace
from datetime import date

import duckdb
import pytest

from contract_platform.analytics import build_analytics
from contract_platform.analytics.export_analytics import exportar
from contract_platform.analytics.publication import COLUNAS_PUBLICAS
from contract_platform.catalog import Catalog
from contract_platform.config import DATA_DIR_ENV
from contract_platform.financial_horizon import HorizonteFinanceiro
from contract_platform.generate_raw import RawGenerationConfig, gerar_snapshot_inicial
from contract_platform.job_operations import executar_operacao
from contract_platform.jobs import JobQueue
from contract_platform.raw_snapshot_framework import sha256_arquivo
from contract_platform.run_etl import executar_etl


@pytest.fixture
def catalogo(tmp_path):
    return Catalog(tmp_path)


def preparar_etl(catalogo, cenario, *, antes_da_liberacao=False):
    config = RawGenerationConfig(
        scenario_id=cenario, qtd_empresas=20, seed=42, data_referencia=date(2026, 7, 30),
    )
    if antes_da_liberacao:
        config = replace(
            config, data_referencia=date(2027, 2, 14),
            horizonte_financeiro=HorizonteFinanceiro.de_anos(2027, 2027, {2027: date(2027, 2, 15)}),
        )
    raw = gerar_snapshot_inicial(config, catalogo.paths.raw)["arquivo_manifesto"]
    catalogo.registrar_snapshot(raw)
    etl = executar_etl(raw, data_dir=catalogo.paths.root, pipeline_run_id=cenario)["arquivo_manifesto"]
    return catalogo.registrar_etl(etl)


def publicar(catalogo, run_id):
    fila = JobQueue(catalogo)
    job = fila.submeter("build_analytics", entradas={"pipeline_run_id": run_id})
    fila.processar_proximo(lambda trabalho: executar_operacao(fila, trabalho))
    return fila.consultar(job)


def assert_mesmos_resultados(atual, esperado):
    for linha_atual, linha_esperada in zip(atual, esperado, strict=True):
        for valor, referencia in zip(linha_atual, linha_esperada, strict=True):
            if isinstance(referencia, float):
                assert valor == pytest.approx(referencia, rel=1e-12, abs=1e-12, nan_ok=True)
            else:
                assert valor == referencia


def test_promocao_mantem_leitor_na_versao_anterior_e_permite_fixar_id(catalogo):
    primeiro = preparar_etl(catalogo, "primeiro")
    segundo = preparar_etl(catalogo, "segundo")
    job = publicar(catalogo, primeiro)
    assert job["status"] == "succeeded", job["error"]
    ativa = catalogo.publicacao_ativa()
    anterior = ativa["publication_id"]
    manifesto = json.loads(ativa["manifest_path"].read_text(encoding="utf-8"))
    assert ativa["database_path"].parent.name == anterior == manifesto["publication_id"]
    assert manifesto["status"] == "approved"
    assert (manifesto["scenario_id"], manifesto["pipeline_run_id"]) == (primeiro, primeiro)
    assert manifesto["source_snapshot_id"] == ativa["etl"]["snapshot_id"]
    assert manifesto["outputs"][ativa["database_path"].name] == sha256_arquivo(ativa["database_path"])
    assert "vw_contracts" in manifesto["validation"]["view_schemas"]

    consulta = "SELECT scenario_id FROM analytics_run_context"
    with catalogo.conectar_publicacao() as leitor:
        assert leitor.execute(consulta).fetchone() == (primeiro,)
        job = publicar(catalogo, segundo)
        assert job["status"] == "succeeded", job["error"]
        assert catalogo.publicacao_ativa()["publication_id"] != anterior
        assert leitor.execute(consulta).fetchone() == (primeiro,)
        with catalogo.conectar_publicacao() as novo:
            assert novo.execute(consulta).fetchone() == (segundo,)
        with pytest.raises(duckdb.Error, match="read-only"):
            leitor.execute("CREATE TABLE alteracao (id INTEGER)")
        script = """
import sys
from contract_platform.catalog import Catalog

with Catalog(sys.argv[1], somente_leitura=True).conectar_publicacao(sys.argv[2]) as banco:
    print(banco.execute("SELECT scenario_id FROM analytics_run_context").fetchone()[0])
"""
        leitor_externo = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", "-c", script, str(catalogo.paths.root), anterior],
            capture_output=True, text=True, encoding="utf-8", check=True, timeout=60,
        )
        assert leitor_externo.stdout.strip() == primeiro
    assert manifesto["outputs"][ativa["database_path"].name] == sha256_arquivo(ativa["database_path"])


def test_falhas_preservam_referencia_ativa_e_banco_anterior(catalogo, monkeypatch):
    run = preparar_etl(catalogo, "cenario")
    job = publicar(catalogo, run)
    assert job["status"] == "succeeded", job["error"]
    ativa = catalogo.publicacao_ativa()
    hash_antes = sha256_arquivo(ativa["database_path"])

    def falhar(*_):
        raise RuntimeError("Falha durante a construção.")

    with monkeypatch.context() as patch:
        patch.setattr(build_analytics, "criar_views_de_fonte", falhar)
        construcao = publicar(catalogo, run)
        assert construcao["status"] == "failed"
        assert "construção" in construcao["error"]["message"]

    sql_invalido = catalogo.paths.root / "view_invalida.sql"
    sql_invalido.write_text("CREATE OR REPLACE VIEW vw_contracts AS SELECT 1 AS contract_key;", encoding="utf-8")
    sql_original = build_analytics.arquivos_sql
    with monkeypatch.context() as patch:
        patch.setattr(build_analytics, "arquivos_sql", lambda pasta: [*sql_original(pasta), sql_invalido])
        validacao = publicar(catalogo, run)
        assert validacao["status"] == "failed"
        assert "Schema incompatível" in validacao["error"]["message"]

    with catalogo.conexao() as conexao:
        conexao.executescript("""
            CREATE TRIGGER bloquear_promocao BEFORE UPDATE ON active_publication
            BEGIN SELECT RAISE(ABORT, 'Falha ao promover'); END;
        """)
    promocao = publicar(catalogo, run)
    assert promocao["status"] == "failed"
    assert promocao["steps"][-1]["stage"] == "promote_analytics"
    assert catalogo.publicacao_ativa() == ativa
    assert catalogo.publicacoes("cenario") == [ativa]
    assert sha256_arquivo(ativa["database_path"]) == hash_antes


@pytest.mark.parametrize("antes_da_liberacao", [False, True])
def test_exportacao_movel_consulta_todas_as_views_sem_os_parquets(catalogo, antes_da_liberacao):
    run = preparar_etl(catalogo, "cenario", antes_da_liberacao=antes_da_liberacao)
    job = publicar(catalogo, run)
    assert job["status"] == "succeeded", job["error"]
    publicacao = catalogo.publicacao_ativa()
    id_publicacao = publicacao["publication_id"]
    with catalogo.conectar_publicacao(id_publicacao) as conexao:
        esperados = {
            nome: conexao.execute(f"SELECT * FROM {nome} ORDER BY ALL").fetchall()
            for nome in COLUNAS_PUBLICAS
        }
        schema_esperado = {
            nome: conexao.execute(f"DESCRIBE {nome}").fetchall() for nome in COLUNAS_PUBLICAS
        }
        metrica = conexao.execute("SELECT * FROM metric_contract_rolling()").fetchall()

    raiz = catalogo.paths.root
    destino = raiz / "exports" / "contratos.duckdb"
    resultado = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", "-m", "contract_platform.analytics.export_analytics",
         "--publication-id", id_publicacao, "--output", str(destino)],
        env=os.environ | {DATA_DIR_ENV: str(raiz)},
        capture_output=True, text=True, encoding="utf-8", check=True, timeout=60,
    )
    assert "Banco DuckDB portátil:" in resultado.stdout
    com_hash = sha256_arquivo(destino)
    with pytest.raises(FileExistsError):
        exportar(catalogo, destino, publication_id=id_publicacao)
    assert sha256_arquivo(destino) == com_hash
    assert catalogo.publicacao_ativa() == publicacao

    movido = raiz / "distribuicao" / destino.name
    movido.parent.mkdir()
    destino.rename(movido)
    catalogo.paths.curated.rename(raiz / "curated-arquivado")
    with duckdb.connect(
        str(movido), read_only=True, config={"enable_external_access": "false"},
    ) as conexao:
        for nome in COLUNAS_PUBLICAS:
            assert_mesmos_resultados(conexao.execute(f"SELECT * FROM {nome} ORDER BY ALL").fetchall(), esperados[nome])
            assert conexao.execute(f"DESCRIBE {nome}").fetchall() == schema_esperado[nome]
        assert_mesmos_resultados(conexao.execute("SELECT * FROM metric_contract_rolling()").fetchall(), metrica)
        assert conexao.execute("SELECT publication_id FROM analytics_export_context").fetchone() == (
            id_publicacao,
        )
