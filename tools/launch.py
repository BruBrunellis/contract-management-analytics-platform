"""Inicializador da distribuição local. Usa somente a biblioteca padrão."""

import argparse
import hashlib
import os
import subprocess
import sys
import venv
from pathlib import Path


def preparar(pasta):
    if sys.implementation.name != "cpython" or not (3, 12) <= sys.version_info[:2] < (3, 16):
        raise RuntimeError("Use CPython 3.12 a 3.15 com venv e pip.")
    pacotes = list(pasta.glob("contract_platform-*.whl"))
    requisitos = pasta / "requirements.txt"
    if len(pacotes) != 1 or not requisitos.is_file():
        raise RuntimeError("Distribuição incompleta. Extraia o ZIP inteiro em uma pasta nova.")
    pacote, = pacotes
    assinatura = hashlib.sha256(str((sys.version, sys.executable, pasta)).encode())
    for arquivo in (pacote, requisitos):
        assinatura.update(arquivo.read_bytes())
    ambiente = pasta / ".runtime" / assinatura.hexdigest()[:16]
    python = ambiente / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    pronto = ambiente / ".ready"
    if not pronto.exists() or not python.is_file():
        print("Preparando o portal. A primeira instalação requer acesso à internet.", flush=True)
        venv.create(ambiente, with_pip=True)
        pip = [str(python), "-I", "-m", "pip", "--disable-pip-version-check"]
        subprocess.run([*pip, "install", "--require-hashes", "-r", str(requisitos)], check=True)
        subprocess.run([*pip, "install", "--no-deps", "--force-reinstall", str(pacote)], check=True)
        subprocess.run([*pip, "check"], check=True)
        pronto.touch()
    return python


def main():
    parser = argparse.ArgumentParser(description="Inicia o portal local de contratos.")
    parser.add_argument("--port", type=int, default=8000, help="Porta local (padrão 8000)")
    parser.add_argument("--no-browser", action="store_true", help="Não abrir o navegador")
    parser.add_argument("--prepare-only", action="store_true", help="Somente preparar o ambiente")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Escolha uma porta entre 1 e 65535.")
    try:
        python = preparar(Path(__file__).resolve().parent)
        if args.prepare_only:
            print(python)
            return
        comando = [str(python), "-I", "-X", "utf8", "-m", "contract_platform.local_portal", str(args.port)]
        if args.no_browser:
            comando.append("--no-browser")
        raise SystemExit(subprocess.call(comando))
    except subprocess.CalledProcessError:
        parser.exit(1, "Falha ao instalar. Confira a conexão e as mensagens do pip.\n")
    except (RuntimeError, OSError) as erro:
        parser.exit(1, f"Falha ao preparar o portal: {erro}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Portal interrompido.\n")


if __name__ == "__main__":
    main()
