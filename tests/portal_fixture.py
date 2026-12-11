"""Serve catálogos descartáveis para os testes de navegador do portal."""

import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from quality_fixture import executar_job, snapshot_com_rejeicoes

from contract_platform.api.app import criar_app
from contract_platform.catalog import Catalog
from contract_platform.generate_raw import RawGenerationConfig
from contract_platform.job_operations import executar_operacao
from contract_platform.jobs import JobQueue
from contract_platform.operations import Operacoes


def main():
    with TemporaryDirectory(prefix="portal-categoria-") as tmp:
        portal_dir = Path(__file__).resolve().parents[1] / "portal" / "dist"
        if sys.argv[2:] == ["operations"]:
            app = criar_app(root=tmp, portal_dir=portal_dir, token="portal-e2e")
            uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), proxy_headers=False)
            return
        fila = JobQueue(Catalog(tmp))
        operacoes = Operacoes(fila)
        for nome, referencia, seed in (
            ("Compras de junho", date(2026, 6, 30), 31),
            ("Compras corporativas", date(2026, 7, 30), 42),
        ):
            job_id = operacoes.criar(RawGenerationConfig(
                scenario_id=nome, data_referencia=referencia, qtd_empresas=20, seed=seed,
            ), processar=True)
            fila.processar_proximo(lambda job: executar_operacao(fila, job))
            job = fila.consultar(job_id)
            if job["status"] != "succeeded":
                raise RuntimeError(job["error"])
        raw, _ = snapshot_com_rejeicoes(fila.catalogo.paths.raw)
        reprovado = executar_job(fila, "run_etl", {"raw_manifest_path": str(raw)}, min_curated_match_rate=1.0)
        if (reprovado["error"] or {}).get("type") != "CuratedQualityError":
            raise RuntimeError(reprovado["error"])
        app = criar_app(root=tmp, iniciar_executor=False, portal_dir=portal_dir)
        uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), proxy_headers=False)


if __name__ == "__main__":
    main()
