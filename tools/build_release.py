"""Monta a distribuição Python usando o build de produção do Vite."""

import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def main():
    portal = ROOT / "portal" / "dist"
    if not (portal / "index.html").is_file() or not list((portal / "assets").glob("*.js")):
        raise SystemExit("Execute npm --prefix portal run build antes de empacotar.")
    destino = ROOT / "dist"
    destino.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        for arquivo in ("pyproject.toml", "README.md"):
            shutil.copy2(ROOT / arquivo, base)
        pacote = base / "src" / "contract_platform"
        shutil.copytree(ROOT / "src" / "contract_platform", pacote,
                        ignore=shutil.ignore_patterns("__pycache__", "portal"))
        shutil.copytree(portal, pacote / "portal")
        subprocess.run(["uv", "build", "--wheel", "--no-sources"], cwd=base, check=True)
        wheel, = (base / "dist").glob("*.whl")
        lock = base / "requirements.txt"
        subprocess.run(["uv", "export", "--quiet", "--locked", "--no-header", "--no-dev", "--no-emit-project",
                        "--format", "requirements.txt", "--output-file", str(lock)], cwd=ROOT, check=True)
        with ZipFile(wheel) as zip_wheel:
            nomes = zip_wheel.namelist()
            for recurso in ("portal/index.html", "portal/assets/*.js", "portal/assets/*.css",
                            "analytics/sql/*.sql", "analytics/kpis/*.sql"):
                if not any(Path(nome).match("contract_platform/" + recurso) for nome in nomes):
                    raise SystemExit(f"Recurso ausente na wheel: {recurso}")
        arquivo = destino / "contract-platform-local.zip"
        with ZipFile(arquivo, "w", ZIP_DEFLATED) as saida:
            for item in (wheel, lock, ROOT / "tools" / "launch.py", ROOT / "docs" / "portal_local.md"):
                saida.write(item, item.name)
        print(arquivo)


if __name__ == "__main__":
    main()
