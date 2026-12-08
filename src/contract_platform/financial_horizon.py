"""Contrato do horizonte e da disponibilidade dos indicadores financeiros."""

from dataclasses import dataclass
from datetime import date

VERSAO_FINANCEIRA_LEGADA = "1.0"
VERSAO_FINANCEIRA = "2.0"
INDICADORES_FINANCEIROS = {
    "Faturamento": "gross_revenue",
    "Custo": "total_cost",
    "Custo_Folha": "payroll_cost",
    "Lucro_Bruto": "gross_profit",
    "Juros_Divida": "debt_interest",
    "Lucro_Liquido": "net_income",
}


@dataclass(frozen=True)
class PeriodoFinanceiro:
    ano: int
    disponivel_em: date

    @property
    def fechamento(self):
        return date(self.ano, 12, 31)


@dataclass(frozen=True)
class HorizonteFinanceiro:
    periodos: tuple[PeriodoFinanceiro, ...]

    def __post_init__(self):
        anos = self.anos
        if not anos or anos != tuple(range(anos[0], anos[-1] + 1)):
            raise ValueError("O horizonte financeiro exige exercícios consecutivos em ordem crescente.")
        for periodo in self.periodos:
            date(periodo.ano, 1, 1)
            if type(periodo.disponivel_em) is not date:
                raise ValueError("A disponibilidade financeira deve ser uma data.")

    @property
    def anos(self):
        return tuple(periodo.ano for periodo in self.periodos)

    @classmethod
    def de_anos(cls, ano_inicial, ano_final, disponibilidades=None):
        date(ano_inicial, 1, 1)
        date(ano_final, 1, 1)
        anos = range(ano_inicial, ano_final + 1)
        disponibilidades = disponibilidades or {}
        if set(disponibilidades).difference(anos):
            raise ValueError("Há datas de disponibilidade fora dos exercícios do horizonte.")
        return cls(tuple(
            PeriodoFinanceiro(ano, disponibilidades.get(ano, date(ano, 1, 1)))
            for ano in anos
        ))

    @classmethod
    def de_manifesto(cls, dados):
        try:
            return cls(tuple(
                PeriodoFinanceiro(item["year"], date.fromisoformat(item["available_on"]))
                for item in dados["periods"]
            ))
        except (KeyError, TypeError, ValueError) as erro:
            raise ValueError("Horizonte financeiro inválido no manifesto.") from erro

    def serializar(self):
        return {"periods": [
            {"year": periodo.ano, "available_on": periodo.disponivel_em.isoformat()}
            for periodo in self.periodos
        ]}

    def periodo(self, ano):
        return next((periodo for periodo in self.periodos if periodo.ano == ano), None)


HORIZONTE_LEGADO = HorizonteFinanceiro.de_anos(2022, 2026)


def coluna_disponibilidade(ano):
    return f"Data_Disponibilidade_Financeira_{ano}"


def ler_horizonte_financeiro(manifesto):
    """Resolve o contrato explícito ou o horizonte fixo dos manifestos legados."""
    versao = manifesto.get("financial_contract_version", VERSAO_FINANCEIRA_LEGADA)
    horizonte = manifesto.get("financial_horizon")
    if versao == VERSAO_FINANCEIRA_LEGADA and horizonte is None:
        return HORIZONTE_LEGADO
    if versao != VERSAO_FINANCEIRA or horizonte is None:
        raise ValueError(f"Versão de contrato financeiro ou horizonte inválido: {versao}.")
    return HorizonteFinanceiro.de_manifesto(horizonte)
