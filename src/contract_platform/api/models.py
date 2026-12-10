"""Contratos HTTP de catálogo e jobs."""

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, JsonValue

from ..catalog import validar_id
from ..etl_steps import ETAPAS

Id = Annotated[str, Field(min_length=1, max_length=150), AfterValidator(validar_id)]
IdGlobal = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Fingerprint = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
JobStatus = Literal["queued", "running", "succeeded", "failed", "interrupted"]


class Erro(BaseModel):
    code: str
    message: str
    fields: list[str] = Field(default_factory=list)


class ErroResposta(BaseModel):
    error: Erro


def falha_http(status, codigo, mensagem):
    return HTTPException(status_code=status, detail={"code": codigo, "message": mensagem})


class Cenario(BaseModel):
    scenario_id: Id


class Snapshot(BaseModel):
    scenario_id: Id
    snapshot_id: Id
    parent_snapshot_id: Id | None
    as_of_date: date
    seed: int | None
    row_counts: dict[str, int | None]
    status: Literal["unprocessed", "quality_failed", "processed", "published"]
    publication_id: IdGlobal | None
    active: bool


class Publicacao(BaseModel):
    publication_id: IdGlobal
    scenario_id: Id
    source_snapshot_id: Id
    pipeline_run_id: Id
    as_of_date: date
    active: bool
    approved_at: datetime | None = None


class JobResumo(BaseModel):
    job_id: IdGlobal
    operation: str
    status: JobStatus
    stage: str | None
    queued_at: datetime
    finished_at: datetime | None


class EtapaJob(BaseModel):
    stage: str
    status: Literal["running", "succeeded", "failed", "interrupted"]
    action: str
    started_at: datetime
    finished_at: datetime | None
    artifacts: dict[str, str]


class FalhaJob(BaseModel):
    type: str
    message: str


class JobDetalhe(JobResumo):
    started_at: datetime | None
    parameters: dict[str, JsonValue]
    inputs: dict[str, JsonValue]
    outputs: dict[str, JsonValue]
    error: FalhaJob | None
    steps: list[EtapaJob]


class JobAceito(BaseModel):
    job_id: IdGlobal
    status: JobStatus


class Diagnostico(BaseModel):
    python: str
    platform: str
    timezone: str
    data_root_exists: bool
    data_root_writable: bool
    catalog_exists: bool
    catalog_error: bool
    packages: dict[str, str | None]
    analytics_sql_files: int
    active_publication: IdGlobal | None
    worker: Literal["disabled", "running", "stopped"]


class Solicitacao(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Criar(Solicitacao):
    operation: Literal["create_raw", "create_dashboard"]
    scenario_id: Id
    as_of_date: date
    company_count: Annotated[int, Field(gt=0)] = 300
    seed: int | None = None
    financial_start_year: Annotated[int, Field(ge=1, le=9999)] = 2022
    financial_end_year: Annotated[int, Field(ge=1, le=9999)] = 2026
    financial_availability: dict[int, date] = Field(default_factory=dict)


class Selecao(Solicitacao):
    scenario_id: Id
    snapshot_id: Id


class Atualizar(Selecao):
    operation: Literal["update_raw", "update_dashboard"]
    as_of_date: date
    seed: int | None = None


class Processar(Selecao):
    operation: Literal["process"]


def _validar_etapa(nome):
    if nome not in ETAPAS:
        raise ValueError(f"Etapa desconhecida: {nome}.")
    return nome


class PreviaEtapas(Selecao):
    stages: Annotated[list[Annotated[str, AfterValidator(_validar_etapa)]], Field(min_length=1)]
    reuse_run_id: Id | None = None


class Etapas(PreviaEtapas):
    operation: Literal["stages"]
    expected_plan: Fingerprint | None = None


class OrigemEtapa(BaseModel):
    pipeline_run_id: Id
    manifest_sha256: Fingerprint


class PassoPlano(BaseModel):
    stage: str
    dependencies: list[str]
    action: Literal["reuse", "execute"]
    reason: str
    origin: OrigemEtapa | None


class PlanoEtapas(BaseModel):
    targets: list[str]
    reuse_run_id: Id | None
    steps: list[PassoPlano]
    fingerprint: Fingerprint


class Importar(Solicitacao):
    operation: Literal["import"]


PedidoJob = Annotated[Criar | Atualizar | Processar | Etapas | Importar, Field(discriminator="operation")]
