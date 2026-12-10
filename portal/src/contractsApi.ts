import { calendar, integer, SCOPE_FILTERS } from './api';
import type { Money } from './api';

export const CONTRACT_FILTERS = [
  ...SCOPE_FILTERS, 'supplier_key', 'economic_group_key', 'contract_status', 'year', 'date_from', 'date_to',
] as const;
export const CONTRACT_SUMMARY_FILTERS = [...CONTRACT_FILTERS, 'cutoff_date', 'window_months'] as const;
export const CONTRACT_WINDOWS = [6, 12, 24, 36, 48];

export const contractStatuses = {
  ativo: 'Ativo', vencido: 'Vencido', encerrado: 'Encerrado',
} as const;

export function dataContrato(valor: string | null) {
  return valor ? calendar(valor) : '—';
}

export function prazoVencimento(dias: number | null) {
  if (dias === null) return '—';
  if (dias === 0) return 'Vence hoje';
  return dias < 0 ? `Vencido há ${integer(-dias)} dias` : `Em ${integer(dias)} dias`;
}

const diferenca = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1, signDisplay: 'exceptZero' });
export function desvioAporte(valor: number | null) {
  return valor === null ? '—' : `${diferenca.format(valor * 100)} p.p.`;
}

export interface ContractSummary {
  publication_id: string;
  as_of_date: string;
  cutoff_date: string;
  years: number[];
  position: { contracted_value: Money; paid_value: Money; balance_value: Money };
  period_contracted: Money;
  period_paid: Money;
  period_funding: Money;
  comparison: {
    previous_start: string;
    previous_end: string;
    current_start: string;
    current_end: string;
    previous_contracted_value: Money;
    current_contracted_value: Money;
    growth_ratio: number | null;
  };
  counts: {
    attention_count: number;
    high_funding_count: number;
    medium_funding_count: number;
    low_funding_count: number;
    unclassified_funding_count: number;
    high_risk_closure_count: number;
  };
}

export interface ContractRow {
  contract_key: string;
  contract_id: string;
  contract_name: string | null;
  contract_status: keyof typeof contractStatuses | null;
  supplier_legal_name: string | null;
  category_name: string | null;
  validity_start_date: string | null;
  validity_end_date: string | null;
  as_of_date: string;
  original_value: Money;
  total_value: Money;
  balance_value: Money;
  final_risk: string | null;
  risk_evaluation_date: string | null;
  closure_reason: string | null;
  days_to_expiry: number | null;
  expiry_status: string | null;
  consumption_ratio: number | null;
  elapsed_validity_ratio: number | null;
  funding_deviation: number | null;
  funding_risk: string | null;
}

export interface ContractEvent {
  renewal_key: string;
  amendment_id: string;
  amendment_type: string | null;
  amendment_sequence: number | null;
  contract_key: string;
  contract_id: string;
  validity_start_date: string | null;
  validity_end_date: string | null;
  amendment_value: Money;
}
