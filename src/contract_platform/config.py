"""Configuração compartilhada pelos pontos de entrada da plataforma."""

import os
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

DATA_DIR_ENV = "CONTRACT_PLATFORM_DATA_DIR"
TIMEZONE = ZoneInfo("America/Sao_Paulo")


@dataclass(frozen=True)
class DataPaths:
    root: Path

    @property
    def raw(self):
        return self.root / "1.raw"

    @property
    def staging(self):
        return self.root / "2.staging"

    @property
    def curated(self):
        return self.root / "3.curated"

    @property
    def analytics(self):
        return self.root / "4.analytics"

    @property
    def operational(self):
        return self.root / "operations"

    @property
    def staging_exceptions(self):
        return self.staging / "exceptions"

    @property
    def curated_exceptions(self):
        return self.curated / "exceptions"


def data_paths():
    configured = os.environ.get(DATA_DIR_ENV)
    root = Path(configured).expanduser() if configured else Path.home() / ".contract-platform"
    if not root.is_absolute():
        raise ValueError(f"{DATA_DIR_ENV} deve ser um caminho absoluto.")
    return DataPaths(root)


def today():
    return datetime.now(TIMEZONE).date()


def parametros_config(config):
    parametros = asdict(config)
    parametros["data_referencia"] = config.data_referencia.isoformat()
    if "horizonte_financeiro" in parametros:
        parametros["horizonte_financeiro"] = config.horizonte_financeiro.serializar()
    return parametros


@dataclass
class GenerationPreset:
    """Valores padrão do cenário inicial usados pela geração e pelo pipeline."""

    qtd_empresas: int = 300
    seed: int | None = None
    data_referencia: date = field(default_factory=today)
    percentual_matrizes_grandes_com_filiais: float = 0.50
    probabilidade_outlier: float = 0.10
    probabilidade_aporte: float = 0.35
    probabilidade_outlier_qtd_contratos: float = 0.12
    limite_exposicao_normal_min: float = 0.20
    limite_exposicao_normal_max: float = 0.45
    limite_exposicao_outlier_min: float = 0.45
    limite_exposicao_outlier_max: float = 0.90
