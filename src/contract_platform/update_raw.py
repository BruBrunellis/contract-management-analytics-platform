"""Evolui um snapshot RAW sem modificar o snapshot-pai."""

from __future__ import annotations

import argparse
import random
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from secrets import randbits

from .financial_horizon import ler_horizonte_financeiro
from .raw_snapshot_framework import (
    RawSnapshotError,
    carregar_fontes,
    carregar_manifesto,
    gravar_snapshot,
    novo_snapshot_id,
)
from .temporal_update import CHAVES_RAW, evoluir_fontes, resumir_alteracoes


@dataclass
class RawUpdateConfig:
    data_referencia: date
    seed: int | None = None
    probabilidade_novos_fornecedores: float = 0.10
    probabilidade_novos_contratos: float = 0.50
    probabilidade_novos_pagamentos: float = 0.75
    probabilidade_reavaliacao_risco: float = 0.50
    percentual_matrizes_grandes_com_filiais: float = 0.50


def validar_config(config, data_pai):
    if config.data_referencia <= data_pai:
        raise RawSnapshotError("A nova data de referência deve ser posterior ao snapshot-pai.")
    for nome in [
        "probabilidade_novos_fornecedores",
        "probabilidade_novos_contratos",
        "probabilidade_novos_pagamentos",
        "probabilidade_reavaliacao_risco",
        "percentual_matrizes_grandes_com_filiais",
    ]:
        if not 0 <= getattr(config, nome) <= 1:
            raise ValueError(f"{nome} deve estar entre 0 e 1.")


def atualizar_snapshot(caminho_manifesto, config, raw_dir=None, snapshot_id=None):
    """Cria um snapshot filho completo, preservando todo o RAW do pai."""
    caminho_manifesto = Path(caminho_manifesto).resolve()
    pai = carregar_manifesto(caminho_manifesto)
    horizonte = ler_horizonte_financeiro(pai)
    data_pai = date.fromisoformat(pai["as_of_date"])
    validar_config(config, data_pai)
    seed = config.seed if config.seed is not None else randbits(64)
    rng = random.Random(seed)
    fontes_pai = carregar_fontes(pai, caminho_manifesto.parent)
    _validar_integridade(fontes_pai)
    fontes, sem_avaliacao = evoluir_fontes(fontes_pai, data_pai, config, rng, horizonte=horizonte)
    _validar_integridade(fontes)
    resumo = resumir_alteracoes(fontes_pai, fontes, sem_avaliacao)
    snapshot_id = novo_snapshot_id(snapshot_id)
    raw_dir = raw_dir or caminho_manifesto.parents[2]
    parametros = asdict(config)
    parametros["data_referencia"] = config.data_referencia.isoformat()
    parametros["seed"] = seed
    arquivo, manifesto = gravar_snapshot(
        fontes,
        raw_dir=raw_dir,
        scenario_id=pai["scenario_id"],
        snapshot_id=snapshot_id,
        data_referencia=config.data_referencia,
        parent_snapshot_id=pai["snapshot_id"],
        parametros=parametros,
        tipo="update",
        update_summary=resumo,
        horizonte_financeiro=horizonte,
    )
    return {"arquivo_manifesto": arquivo, "manifesto": manifesto}


def _validar_integridade(fontes):
    contratos = set(fontes["contratos"]["Cód_Contrato"])
    empresas = set(fontes["empresas"]["CNPJ"].astype(str))
    for nome in ("contratos", "homologacoes_risco"):
        if not set(fontes[nome]["CNPJ"].astype(str)).issubset(empresas):
            raise RawSnapshotError(f"Há {nome} sem fornecedor no snapshot.")
    for nome, coluna in [("aditamentos", "Cód_Contrato"), ("pagamentos", "Cód_Contrato")]:
        if not set(fontes[nome][coluna]).issubset(contratos):
            raise RawSnapshotError(f"Há {nome} sem contrato no snapshot.")
    for nome, colunas in CHAVES_RAW.items():
        chaves = fontes[nome][colunas]
        if chaves.isna().any().any() or chaves.duplicated().any():
            raise RawSnapshotError(f"Há identificadores ausentes ou duplicados em {nome}: {', '.join(colunas)}.")


def main():
    from .job_cli import (
        argumentos_de_submissao,
        entrada_raw,
        executar_no_terminal,
        parametros_config,
    )

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-manifest")
    parser.add_argument("--scenario-id")
    parser.add_argument("--snapshot-id")
    parser.add_argument("--data-referencia", required=True, type=date.fromisoformat)
    parser.add_argument("--seed", type=int)
    parser.add_argument(
        "--probabilidade-novos-fornecedores", type=float,
        default=RawUpdateConfig.probabilidade_novos_fornecedores,
    )
    parser.add_argument(
        "--probabilidade-novos-contratos", type=float,
        default=RawUpdateConfig.probabilidade_novos_contratos,
    )
    parser.add_argument(
        "--probabilidade-novos-pagamentos", type=float,
        default=RawUpdateConfig.probabilidade_novos_pagamentos,
    )
    parser.add_argument(
        "--probabilidade-reavaliacao-risco", type=float,
        default=RawUpdateConfig.probabilidade_reavaliacao_risco,
    )
    parser.add_argument(
        "--percentual-matrizes-grandes-com-filiais", type=float,
        default=RawUpdateConfig.percentual_matrizes_grandes_com_filiais,
    )
    argumentos_de_submissao(parser)
    argumentos = parser.parse_args()
    entradas = entrada_raw(parser, argumentos, "from_manifest")
    config = RawUpdateConfig(
        data_referencia=argumentos.data_referencia,
        seed=argumentos.seed,
        probabilidade_novos_fornecedores=argumentos.probabilidade_novos_fornecedores,
        probabilidade_novos_contratos=argumentos.probabilidade_novos_contratos,
        probabilidade_novos_pagamentos=argumentos.probabilidade_novos_pagamentos,
        probabilidade_reavaliacao_risco=argumentos.probabilidade_reavaliacao_risco,
        percentual_matrizes_grandes_com_filiais=argumentos.percentual_matrizes_grandes_com_filiais,
    )
    saidas = executar_no_terminal(
        "update_raw", parametros=parametros_config(config), entradas=entradas,
        chave=argumentos.idempotency_key,
    )
    print(f"Manifesto RAW: {saidas['raw_manifest_path']}")


if __name__ == "__main__":
    main()
