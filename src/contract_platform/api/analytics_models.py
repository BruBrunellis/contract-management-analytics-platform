"""Tipos de filtros, paginação e resultados da API analítica."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, PlainSerializer, model_validator

from .models import Id, IdGlobal


def _formatar_dinheiro(valor: Decimal) -> str:
    return format(valor, ".2f")


Dinheiro = Annotated[Decimal, PlainSerializer(_formatar_dinheiro, return_type=str, when_used="json")]


def _validar_meses(meses):
    if meses not in {6, 12, 24, 36, 48}:
        raise ValueError("A janela deve ter 6, 12, 24, 36 ou 48 meses.")
    return meses


MesesJanela = Annotated[int, AfterValidator(_validar_meses)]


class Posicao(BaseModel):
    contracted_value: Dinheiro | None
    paid_value: Dinheiro | None
    balance_value: Dinheiro | None


class Janela(BaseModel):
    current_start: date
    current_end: date
    previous_start: date
    previous_end: date
    current_contracted_value: Dinheiro | None
    previous_contracted_value: Dinheiro | None
    growth_ratio: float | None


class Recorte(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    publication_id: IdGlobal
    supplier_key: Id | None = None
    category_key: Id | None = None


GrupoCategoria = Annotated[str, Field(max_length=301, pattern=r"^[^/]*/[^/]+$")]
FamiliaCategoria = Annotated[str, Field(max_length=452, pattern=r"^[^/]*/[^/]*/[^/]+$")]


class RecorteCategorias(Recorte):
    macro_group: Id | None = None
    category_group: Id | None = None
    category_family: Id | None = None
    category_groups: tuple[GrupoCategoria, ...] = ()
    category_families: tuple[FamiliaCategoria, ...] = ()
    category_keys: tuple[Id, ...] = ()


class RecortePeriodo(RecorteCategorias):
    economic_group_key: Id | None = None
    year: int | None = Field(default=None, ge=1, le=9999)
    date_from: date | None = None
    date_to: date | None = None

    @model_validator(mode="after")
    def validar_periodo(self):
        if self.year is not None and (self.date_from is not None or self.date_to is not None):
            raise ValueError("Escolha um ano ou um período personalizado.")
        if (self.date_from is None) != (self.date_to is None):
            raise ValueError("Informe as duas datas do período personalizado.")
        if self.date_from is not None and self.date_to is not None and self.date_from > self.date_to:
            raise ValueError("A data inicial deve ser anterior ou igual à data final.")
        return self

    def periodo(self):
        if self.year is not None:
            return date(self.year, 1, 1), date(self.year, 12, 31)
        return self.date_from, self.date_to


class Paginacao(BaseModel):
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=2147483647)
    sort_by: str | None = Field(default=None, min_length=1, max_length=70)
    direction: Literal["asc", "desc"] = "asc"
    q: str | None = Field(default=None, min_length=1, max_length=120)


class Filtros(RecorteCategorias, Paginacao):
    date_from: date | None = None
    date_to: date | None = None
    economic_group_key: Id | None = None

    @model_validator(mode="after")
    def validar_periodo(self):
        if self.date_from is not None and self.date_to is not None and self.date_from > self.date_to:
            raise ValueError("date_from deve ser anterior ou igual a date_to.")
        return self


class RegistrosPaginados[T](BaseModel):
    total: int
    limit: int
    offset: int
    items: list[T]


class Pagina[T](RegistrosPaginados[T]):
    publication_id: IdGlobal


class Resumo(BaseModel):
    publication_id: IdGlobal
    scenario_id: str
    source_snapshot_id: str
    as_of_date: date
    contract_count: int
    active_contract_count: int
    expired_contract_count: int
    closed_contract_count: int
    active_expiring_in_90_days_count: int
    contracted_value: Dinheiro | None
    paid_value: Dinheiro | None
    balance_value: Dinheiro | None
    current_contracted_value: Dinheiro | None
    previous_contracted_value: Dinheiro | None
    growth_ratio: float | None


class Contrato(BaseModel):
    contract_key: str
    contract_id: str
    contract_name: str | None
    contract_status: str | None
    supplier_key: str
    supplier_legal_name: str | None
    category_key: str
    category_name: str | None
    validity_start_date: date | None
    validity_end_date: date | None
    original_value: Dinheiro | None
    total_value: Dinheiro | None
    balance_value: Dinheiro | None


class Pagamento(BaseModel):
    spending_key: str
    payment_id: str
    contract_key: str
    supplier_key: str
    supplier_legal_name: str | None
    category_key: str
    category_name: str | None
    payment_date: date | None
    payment_value: Dinheiro | None


class Fornecedor(BaseModel):
    supplier_key: str
    supplier_cnpj: str
    supplier_legal_name: str | None
    company_size: str | None
    economic_group_key: str | None
    financial_scenario: str | None


class Categoria(BaseModel):
    category_key: str
    category_code: str
    category_name: str | None
    category_macro_group: str | None
    category_group: str | None
    category_family: str | None


class Renovacao(BaseModel):
    renewal_key: str
    amendment_id: str
    amendment_type: str | None
    is_renewal: bool | None
    contract_key: str
    supplier_key: str
    category_key: str
    validity_start_date: date | None
    validity_end_date: date | None
    amendment_value: Dinheiro | None


class Financeiro(BaseModel):
    financial_snapshot_key: str
    financial_year: int
    financial_period_end_date: date | None
    supplier_key: str
    supplier_legal_name: str | None
    gross_revenue: Dinheiro | None
    net_income: Dinheiro | None
    annualized_contract_value: Dinheiro | None
    financial_dependency_ratio: float | None


class Risco(BaseModel):
    rfi_key: str
    risk_assessment_id: str
    supplier_key: str
    supplier_legal_name: str | None
    assessment_date: date | None
    expiration_date: date | None
    homologation_status: str | None
    final_risk: str | None


Camada = Literal["staging", "curated"]


class EntidadeQualidade(BaseModel):
    layer: Camada
    entity: str


class Qualidade(EntidadeQualidade):
    reconciliation_type: str
    source_table: str
    target_table: str
    source_row_count: int | None
    published_row_count: int | None
    exception_row_count: int | None
    row_count_delta: int | None
    match_rate: float | None
    min_match_rate: float | None
    source_monetary_total: Dinheiro | None
    target_monetary_total: Dinheiro | None
    exception_monetary_total: Dinheiro | None
    monetary_delta: Dinheiro | None
    financial_tolerance: Dinheiro | None
    status: str
    failure_reasons: str | None


class Excecao(EntidadeQualidade):
    business_key_type: str | None
    business_key: str | None
    exception_cause: str | None
    exception_file: str | None
    source_file: str | None
    source_row_number: int | None
    source_snapshot_id: str
    source_batch_id: str | None
    load_date: date | None
