"""Referência do Playwright calculada sem views de negócio, API ou junções fato a fato."""

from collections import defaultdict
from decimal import Decimal
from math import isclose


def _dependencia(ativos, receitas, selecionados):
    # O filtro limita os pesos, mas a dependência do CNPJ usa a carteira inteira.
    carteira = defaultdict(Decimal)
    for fornecedor, valor in ativos.values():
        carteira[fornecedor] += valor
    pesos = defaultdict(Decimal)
    for chave in selecionados & ativos.keys():
        fornecedor, valor = ativos[chave]
        if receitas.get(fornecedor) and valor > 0:
            pesos[fornecedor] += valor
    ponderado = sum(peso * carteira[f] / Decimal(str(receitas[f])) for f, peso in pesos.items())
    principal = min(pesos, key=lambda f: (-carteira[f], f))
    return ponderado / sum(pesos.values()), principal


def calcular_matriz(db, referencia, linhas_raw):
    datas = dict(db.execute("SELECT calendar_key, calendar_date FROM src_dim_calendar").fetchall())
    grupos = dict(db.execute("SELECT category_key, category_macro_group FROM src_dim_category").fetchall())
    receitas = dict(db.execute("""
        SELECT supplier_key, gross_revenue FROM src_fact_supplier_financial
        ORDER BY financial_year, financial_snapshot_key
    """).fetchall())
    riscos = {}
    for fornecedor, data, avaliacao, risco in db.execute("""
        SELECT supplier_key, assessment_calendar_key, risk_assessment_id, final_risk FROM src_fact_rfi
    """).fetchall():
        atual = riscos.get(fornecedor)
        if atual is None or (datas[data], avaliacao) > atual[:2]:
            riscos[fornecedor] = (datas[data], avaliacao, risco)
    assert dict(db.execute("SELECT supplier_key, final_risk FROM metric_supplier_latest_rfi()").fetchall()) == {
        fornecedor: item[2] for fornecedor, item in riscos.items()
    }
    contratos = {}
    ativos = {}
    atencao = set()
    valores = []
    for chave, fornecedor, categoria, status, inicio, fim, original, total in db.execute("""
        SELECT contract_key, supplier_key, category_key, contract_status,
               validity_start_calendar_key, validity_end_calendar_key, original_value, total_value
        FROM src_dim_contract
    """).fetchall():
        assert chave not in contratos
        contratos[chave] = (fornecedor, categoria)
        valores.append((chave, datas[inicio], original))
        if (datas[fim] - referencia).days <= 90:
            atencao.add(chave)
        if status == "ativo" and datas[inicio] <= referencia <= datas[fim]:
            dias = (datas[fim] - datas[inicio]).days + 1
            ativos[chave] = (fornecedor, total * Decimal("365.25") / dias)

    eventos = db.execute("""
        SELECT contract_key, validity_start_calendar_key, amendment_value FROM src_fact_renewal
    """).fetchall()
    valores.extend((chave, datas[inicio], valor) for chave, inicio, valor in eventos)
    pagamentos = db.execute("""
        SELECT contract_key, payment_calendar_key, payment_value FROM src_fact_spending
    """).fetchall()
    assert len(pagamentos) == linhas_raw
    assert db.execute("""
        SELECT source_row_count, published_row_count, exception_row_count
        FROM vw_quality_reconciliation WHERE layer = 'curated' AND entity = 'fact_spending'
    """).fetchall() == [(linhas_raw, linhas_raw, 0)]

    casos = []
    for escopo in (None, "opex_focused"):
        categorias = [c for c, grupo in grupos.items() if grupo == escopo] if escopo else None
        chaves = {c for c, (_, cat) in contratos.items() if categorias is None or cat in categorias}
        contratado = sum(v for c, d, v in valores if c in chaves and d <= referencia)
        anual = sum(v for c, d, v in valores if c in chaves and d.year == 2025)
        aditamentos = sum(c in chaves and datas[d].year == 2025 for c, d, _ in eventos)
        consumido = sum(v for c, d, v in pagamentos if c in chaves and datas[d] <= referencia)
        gastos = defaultdict(Decimal)
        quantidade = 0
        for c, d, valor in pagamentos:
            if c in chaves and datas[d].year == 2025:
                gastos[contratos[c][0]] += valor
                quantidade += 1
        pago = sum(gastos.values())
        lider = min(gastos, key=lambda f: (-gastos[f], f))
        fornecedores = len({ativos[c][0] for c in chaves & ativos.keys()})
        dependencia, principal = _dependencia(ativos, receitas, chaves)

        assert db.execute("""
            SELECT contracted_value, paid_value, balance_value
            FROM metric_contract_position(?::DATE, NULL, ?::VARCHAR[])
        """, [referencia, categorias]).fetchone() == (contratado, consumido, contratado - consumido)
        assert db.execute("""
            SELECT contracted_value, paid_value FROM metric_contract_annual_flow([2025], NULL, ?::VARCHAR[])
        """, [categorias]).fetchone() == (anual, pago)
        assert db.execute("""
            SELECT count(*) FROM metric_contract_expiry(NULL, ?::VARCHAR[]) WHERE days_to_expiry <= 90
        """, [categorias]).fetchone() == (len(atencao & chaves),)
        ranking = db.execute("""
            SELECT supplier_key, total_spending, spending_concentration_ratio, payment_count
            FROM metric_spending(DATE '2025-01-01', DATE '2025-12-31', NULL, ?::VARCHAR[])
            ORDER BY spending_rank, supplier_key
        """, [categorias]).fetchall()
        assert {f: valor for f, valor, _, _ in ranking} == gastos
        assert sum(n for _, _, _, n in ranking) == quantidade
        assert ranking[0][0] == lider
        assert all(isclose(taxa, float(valor / pago)) for _, valor, taxa, _ in ranking)
        assert db.execute("""
            SELECT sum(active_supplier_count) FROM metric_supplier_financial_scenarios(NULL, ?::VARCHAR[])
        """, [categorias]).fetchone() == (fornecedores,)
        taxa, = db.execute("""
            SELECT weighted_dependency_ratio FROM metric_category_active_dependency(NULL, ?::VARCHAR[])
            WHERE is_total
        """, [categorias]).fetchone()
        assert isclose(taxa, float(dependencia), rel_tol=1e-10)
        casos.append({
            "escopo": escopo, "contratado": f"{contratado:.2f}", "consumido": f"{consumido:.2f}",
            "saldo": f"{contratado - consumido:.2f}", "anual": f"{anual:.2f}", "pago": f"{pago:.2f}",
            "eventos": aditamentos, "pagamentos": quantidade, "lider": lider,
            "participacao": float(gastos[lider] / pago), "fornecedores": fornecedores,
            "dependencia": float(dependencia), "linhas": linhas_raw,
            "atencao": len(atencao & chaves), "principal": principal, "risco": riscos[principal][2],
        })
    return casos
