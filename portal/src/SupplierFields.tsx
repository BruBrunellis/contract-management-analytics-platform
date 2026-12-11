import { CalendarDays } from 'lucide-react';
import { nomeEscopo } from './api';
import type { AlterarFiltros } from './Filters';
import { FINANCIAL_YEAR } from './suppliersApi';

export function FiscalYear({ anos, value, alterar }: {
  anos: number[]; value: string; alterar: AlterarFiltros;
}) {
  const disponiveis = [...new Set([...anos, ...(value ? [Number(value)] : [])])].sort((a, b) => b - a);
  return <label>
    <span><CalendarDays size={14} aria-hidden="true" /> Exercício financeiro</span>
    <select value={value} onChange={evento => alterar({ [FINANCIAL_YEAR]: evento.target.value || null })}>
      <option value="">Todos os exercícios</option>
      {disponiveis.map(ano => <option key={ano} value={ano}>{ano}</option>)}
    </select>
  </label>;
}

const rotulos: Record<string, string> = { medio: 'Médio' };

export function RiskValue({ value, destaque = false }: { value: string | null; destaque?: boolean }) {
  if (!value) return '—';
  return <span className={destaque ? 'supplier-alert' : undefined}>{rotulos[value] ?? nomeEscopo(value)}</span>;
}
