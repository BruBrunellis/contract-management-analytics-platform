"""Smoke test executado em um ambiente que contém somente a wheel e suas dependências."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

import contract_platform
from contract_platform.analytics.resources import KPI_DIR
from contract_platform.catalog import Catalog
from contract_platform.config import DATA_DIR_ENV
from contract_platform.jobs import JobQueue


def executar_modulo(modulo, argumentos, prefixo, cwd, env):
    resultado = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", "-m", modulo, *argumentos],
        cwd=cwd,
        env=env,
        check=True,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    for linha in resultado.stdout.splitlines():
        if linha.startswith(prefixo):
            return Path(linha.removeprefix(prefixo))
    raise RuntimeError(f"{modulo} não publicou um caminho com o prefixo {prefixo!r}.")


def main():
    assert Path(contract_platform.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    with TemporaryDirectory(prefix="contract-platform-smoke-") as tmp:
        cwd = Path(tmp).resolve()
        data_root = cwd / "dados"
        env = os.environ | {DATA_DIR_ENV: str(data_root)}
        raw = executar_modulo(
            "contract_platform.generate_raw",
            [
                "--scenario-id", "wheel-smoke", "--qtd-empresas", "20",
                "--seed", "42", "--data-referencia", "2026-07-30",
            ],
            "Manifesto RAW: ", cwd, env,
        )
        etl = executar_modulo(
            "contract_platform.run_etl",
            ["--raw-manifest", str(raw), "--pipeline-run-id", "wheel-smoke"],
            "Manifesto ETL: ", cwd, env,
        )
        db = executar_modulo(
            "contract_platform.analytics.build_analytics",
            ["--etl-manifest", str(etl)],
            "Banco DuckDB: ", cwd, env,
        )
        catalogo = Catalog(data_root)
        ativa = catalogo.publicacao_ativa()
        assert db == data_root / "4.analytics" / ativa["publication_id"] / "contract_analytics.duckdb"
        assert catalogo.publicacoes("wheel-smoke")[0]["database_path"] == db
        fila = JobQueue(catalogo)
        jobs = fila.listar()
        assert [job["status"] for job in jobs] == ["succeeded"] * 3
        etapas = fila.consultar(jobs[1]["job_id"])["steps"]
        assert etapas[0]["stage"] == "plan_etl"
        assert etapas[-1]["stage"] == "quality"
        assert (etl.parent / "steps" / "quality.json").is_file()
        assert db.with_suffix(".duckdb.manifest.json").is_file()
        with duckdb.connect(str(db), read_only=True) as conexao:
            assert conexao.execute("SELECT count(*) FROM vw_contracts").fetchone()[0] > 0
            consulta = KPI_DIR.joinpath("01_contract_balance_and_consumption.sql")
            assert conexao.execute(consulta.read_text(encoding="utf-8")).fetchall()
        portatil = executar_modulo(
            "contract_platform.analytics.export_analytics",
            ["--output", str(cwd / "portable.duckdb")],
            "Banco DuckDB portátil: ", cwd, env,
        )
        with duckdb.connect(
            str(portatil), read_only=True, config={"enable_external_access": "false"},
        ) as conexao:
            assert conexao.execute("SELECT count(*) FROM vw_contracts").fetchone()[0] > 0
            assert conexao.execute("SELECT publication_id FROM analytics_export_context").fetchone() == (
                ativa["publication_id"],
            )
        comando = Path(sys.executable).with_name(
            "contract-platform.exe" if os.name == "nt" else "contract-platform",
        )
        consulta = subprocess.run(
            [str(comando), "data", "list", "--scenario-id", "wheel-smoke"],
            env=env | {"PYTHONUTF8": "1"}, cwd=cwd,
            capture_output=True, text=True, encoding="utf-8", check=True, timeout=60,
        )
        (snapshot,) = json.loads(consulta.stdout)
        assert snapshot["publication_id"] == ativa["publication_id"]
        assert snapshot["seed"] == 42


if __name__ == "__main__":
    main()
