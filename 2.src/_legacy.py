"""Executa as entradas antigas com o pacote e os dados do checkout."""

import os
import sys
from importlib import import_module
from pathlib import Path


def run(module_name):
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "src"))
    config = import_module("contract_platform.config")
    os.environ.setdefault(config.DATA_DIR_ENV, str(root / "1.data"))
    import_module(module_name).main()
