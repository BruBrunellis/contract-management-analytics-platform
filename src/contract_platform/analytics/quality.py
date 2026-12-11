"""Compatibilidade dos contratos de qualidade com artefatos curated legados."""

COLUNAS_LEGADAS = {
    "quality_reconciliation": {
        "layer": "'curated'::VARCHAR",
        "target_table": "curated_table",
        "target_monetary_total": "curated_monetary_total",
        "min_match_rate": "NULL::DOUBLE",
        "financial_tolerance": "NULL::VARCHAR",
    },
    "quality_exceptions": {
        "layer": "'curated'::VARCHAR",
        "exception_file": "NULL::VARCHAR",
    },
}


def completar_colunas_qualidade(conexao, nome, consulta):
    colunas = {campo for campo, *_ in conexao.execute(f"DESCRIBE {consulta}").fetchall()}
    adicionais = [f"{expressao} AS {campo}" for campo, expressao in COLUNAS_LEGADAS[nome].items()
                  if campo not in colunas]
    return f"SELECT *, {', '.join(adicionais)} FROM ({consulta})" if adicionais else consulta
