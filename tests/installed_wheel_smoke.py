"""Smoke test executado em um ambiente que contém somente a wheel e suas dependências."""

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
        assert db == data_root / "4.analytics" / "wheel-smoke" / "contract_analytics.duckdb"
        catalogo = Catalog(data_root)
        assert catalogo.publicacoes("wheel-smoke")[0]["database_path"] == db
        assert [job["status"] for job in JobQueue(catalogo).listar()] == ["succeeded"] * 3
        with duckdb.connect(str(db), read_only=True) as conexao:
            assert conexao.execute("SELECT count(*) FROM vw_contracts").fetchone()[0] > 0
            consulta = KPI_DIR.joinpath("01_contract_balance_and_consumption.sql")
            assert conexao.execute(consulta.read_text(encoding="utf-8")).fetchall()


if __name__ == "__main__":
    main()
