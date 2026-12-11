import { apiUrl, SCOPE_FILTERS } from './api';
import type { Money, Supplier } from './api';

export const SUPPLIER_FILTERS = [...SCOPE_FILTERS, 'supplier_key', 'economic_group_key', 'supplier_q'];
export const FINANCIAL_YEAR = 'financial_year';

export interface SupplierRecord extends Supplier {
  supplier_cnpj: string;
  supplier_hierarchy: string | null;
  company_size: string | null;
  parent_supplier_key: string | null;
  economic_group_legal_name: string | null;
  financial_scenario: string | null;
}

export interface Dependency {
  active_contract_count: number;
  active_annualized_value: Money;
  latest_revenue_period_end_date: string | null;
  latest_gross_revenue: Money;
  active_dependency_ratio: number | null;
}

export interface ActiveSupplier extends SupplierRecord, Dependency {
  homologation_status: string | null;
  final_risk: string | null;
}

export interface FinancialHistory {
  financial_year: number;
  gross_revenue: Money;
  total_cost: Money;
  net_income: Money;
  net_margin: number | null;
}

export interface SupplierSummary {
  as_of_date: string;
  years: number[];
  active_supplier_count: number;
  weighted_dependency_ratio: number | null;
  category_dependency: {
    category_key: string | null;
    category_name: string | null;
    eligible_contract_count: number;
    weighted_dependency_ratio: number | null;
  }[];
  scenarios: { financial_scenario: string | null; active_supplier_count: number }[];
  history: FinancialHistory[];
}

export interface SupplierProfile extends SupplierRecord {
  as_of_date: string;
  latest_assessment: {
    risk_assessment_id: string | null;
    assessment_date: string | null;
    expiration_date: string | null;
    homologation_result: string | null;
    homologation_status: string | null;
    financial_risk: string | null;
    labor_risk: string | null;
    final_risk: string | null;
  } | null;
  dependency: Dependency | null;
  total_spending: Money;
  years: number[];
  history: (FinancialHistory & { financial_period_end_date: string | null })[];
}

export interface ActiveSupplierContract {
  contract_key: string;
  contract_id: string;
  contract_name: string | null;
  category_name: string | null;
  validity_start_date: string;
  validity_end_date: string;
  total_value: Money;
  active_annualized_value: Money;
}

export function supplierDashboardUrl(route: string, id: string, filtros: URLSearchParams, historico = false) {
  const parametros = new URLSearchParams(filtros);
  const busca = parametros.get('supplier_q')?.trim();
  if (busca) parametros.set('q', busca);
  return apiUrl(`supplier-dashboard/${route}`, id, parametros, [
    ...SCOPE_FILTERS, 'supplier_key', 'economic_group_key', 'q',
    ...(historico ? [FINANCIAL_YEAR] : []),
  ]);
}

export function cnpj(value: string) {
  return value.replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, '$1.$2.$3/$4-$5');
}
