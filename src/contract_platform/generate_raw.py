"""Gera o snapshot RAW inicial e um manifesto de cenário reproduzível."""

from __future__ import annotations

import argparse
import random
from dataclasses import asdict, dataclass, field
from datetime import date

from .config import GenerationPreset, data_paths, today
from .financial_horizon import HORIZONTE_LEGADO, HorizonteFinanceiro
from .generators import company_generator, contract_generator, risk_generator, spending_generator
from .raw_snapshot_framework import gravar_snapshot, novo_snapshot_id


@dataclass
class RawGenerationConfig:
    scenario_id: str
    qtd_empresas: int = GenerationPreset.qtd_empresas
    seed: int | None = None
    data_referencia: date = field(default_factory=today)
    percentual_matrizes_grandes_com_filiais: float = (
        GenerationPreset.percentual_matrizes_grandes_com_filiais
    )
    probabilidade_outlier: float = GenerationPreset.probabilidade_outlier
    probabilidade_aporte: float = GenerationPreset.probabilidade_aporte
    probabilidade_outlier_qtd_contratos: float = GenerationPreset.probabilidade_outlier_qtd_contratos
    limite_exposicao_normal_min: float = GenerationPreset.limite_exposicao_normal_min
    limite_exposicao_normal_max: float = GenerationPreset.limite_exposicao_normal_max
    limite_exposicao_outlier_min: float = GenerationPreset.limite_exposicao_outlier_min
    limite_exposicao_outlier_max: float = GenerationPreset.limite_exposicao_outlier_max
    horizonte_financeiro: HorizonteFinanceiro = HORIZONTE_LEGADO


def validar_config(config):
    if not config.scenario_id.strip():
        raise ValueError("scenario_id é obrigatório.")
    if config.qtd_empresas <= 0:
        raise ValueError("qtd_empresas deve ser positiva.")
    for nome in [
        "percentual_matrizes_grandes_com_filiais",
        "probabilidade_outlier",
        "probabilidade_aporte",
        "probabilidade_outlier_qtd_contratos",
        "limite_exposicao_normal_min",
        "limite_exposicao_normal_max",
        "limite_exposicao_outlier_min",
        "limite_exposicao_outlier_max",
    ]:
        if not 0 <= getattr(config, nome) <= 1:
            raise ValueError(f"{nome} deve estar entre 0 e 1.")


def gerar_snapshot_inicial(config, raw_dir=None, snapshot_id=None):
    """Gera fontes completas e coerentes de um cenário inicial."""
    validar_config(config)
    if config.seed is not None:
        random.seed(config.seed)
    snapshot_id = novo_snapshot_id(snapshot_id)
    empresas = company_generator.gerar_tabela_empresas(
        config.qtd_empresas, config.percentual_matrizes_grandes_com_filiais,
        horizonte=config.horizonte_financeiro, data_referencia=config.data_referencia,
    )
    riscos = risk_generator.gerar_homologacoes_risco(
        empresas, config.data_referencia, horizonte=config.horizonte_financeiro,
    )
    contratos, aditamentos = contract_generator.gerar_tabelas_contratos(
        empresas,
        riscos,
        config.data_referencia,
        config.probabilidade_outlier,
        config.probabilidade_aporte,
        config.probabilidade_outlier_qtd_contratos,
        (config.limite_exposicao_normal_min, config.limite_exposicao_normal_max),
        (config.limite_exposicao_outlier_min, config.limite_exposicao_outlier_max),
        horizonte=config.horizonte_financeiro,
    )
    pagamentos = spending_generator.gerar_tabela_spending(
        contratos, aditamentos, config.data_referencia, config.data_referencia
    )
    parametros = asdict(config)
    parametros.pop("horizonte_financeiro")
    parametros["data_referencia"] = config.data_referencia.isoformat()
    arquivo_manifesto, manifesto = gravar_snapshot(
        {
            "empresas": empresas,
            "homologacoes_risco": riscos,
            "contratos": contratos,
            "aditamentos": aditamentos,
            "pagamentos": pagamentos,
        },
        raw_dir=raw_dir if raw_dir is not None else data_paths().raw,
        scenario_id=config.scenario_id,
        snapshot_id=snapshot_id,
        data_referencia=config.data_referencia,
        parametros=parametros,
        horizonte_financeiro=config.horizonte_financeiro,
    )
    return {"arquivo_manifesto": arquivo_manifesto, "manifesto": manifesto}


def _ler_disponibilidade(valor):
    try:
        ano, dia = valor.split("=", 1)
        return int(ano), date.fromisoformat(dia)
    except ValueError as erro:
        raise argparse.ArgumentTypeError("Informe a disponibilidade como ANO=AAAA-MM-DD.") from erro


def adicionar_argumentos_financeiros(parser):
    parser.add_argument("--ano-financeiro-inicial", type=int, help="Primeiro exercício do horizonte.")
    parser.add_argument("--ano-financeiro-final", type=int, help="Último exercício do horizonte.")
    parser.add_argument(
        "--disponibilidade-financeira", action="append", type=_ler_disponibilidade, metavar="ANO=AAAA-MM-DD",
        help="Data de liberação de um exercício. Pode ser usada para vários exercícios.",
    )


def horizonte_dos_argumentos(argumentos, padrao=HORIZONTE_LEGADO):
    inicio = argumentos.ano_financeiro_inicial
    fim = argumentos.ano_financeiro_final
    inicio = padrao.anos[0] if inicio is None else inicio
    fim = padrao.anos[-1] if fim is None else fim
    datas = {
        periodo.ano: periodo.disponivel_em
        for periodo in padrao.periodos if inicio <= periodo.ano <= fim
    }
    overrides = argumentos.disponibilidade_financeira or []
    if len(dict(overrides)) != len(overrides):
        raise ValueError("Informe uma única data de disponibilidade por exercício.")
    datas.update(overrides)
    return HorizonteFinanceiro.de_anos(inicio, fim, datas)


def main():
    from .config import parametros_config
    from .job_cli import argumentos_de_submissao, executar_no_terminal

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario-id", required=True)
    parser.add_argument("--qtd-empresas", type=int, default=RawGenerationConfig.qtd_empresas)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--data-referencia", type=date.fromisoformat, default=today())
    adicionar_argumentos_financeiros(parser)
    argumentos_de_submissao(parser)
    argumentos = parser.parse_args()
    try:
        horizonte = horizonte_dos_argumentos(argumentos)
    except ValueError as erro:
        parser.error(str(erro))
    config = RawGenerationConfig(
        scenario_id=argumentos.scenario_id,
        qtd_empresas=argumentos.qtd_empresas,
        seed=argumentos.seed,
        data_referencia=argumentos.data_referencia,
        horizonte_financeiro=horizonte,
    )
    saidas = executar_no_terminal(
        "generate_raw", parametros=parametros_config(config), chave=argumentos.idempotency_key,
    )
    print(f"Manifesto RAW: {saidas['raw_manifest_path']}")


if __name__ == "__main__":
    main()
