"""Entrada legada para `contract_platform.curated.dim_calendario_categoria`."""

from pathlib import Path
from runpy import run_path

if __name__ == "__main__":
    run = run_path(str(Path(__file__).resolve().parents[1] / "_legacy.py"))["run"]
    run("contract_platform.curated.dim_calendario_categoria")
