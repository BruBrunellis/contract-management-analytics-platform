import { useCallback, useEffect, useState } from 'react';

export type Money = string | null;

export interface Publication {
  publication_id: string;
  scenario_id: string;
  source_snapshot_id: string;
  pipeline_run_id: string;
  as_of_date: string;
  active: boolean;
  approved_at: string | null;
}

export interface Category {
  category_key: string;
  category_name: string | null;
  category_macro_group: string | null;
  category_group: string | null;
  category_family: string | null;
}

export interface Supplier {
  supplier_key: string;
  supplier_legal_name: string | null;
  economic_group_key: string | null;
}

export interface Page<T> {
  publication_id: string;
  total: number;
  limit: number;
  offset: number;
  items: T[];
}

export interface Position {
  contracted_value: Money;
  paid_value: Money;
  balance_value: Money;
}

export interface TopContract {
  contract_id: string;
  contract_name: string | null;
  supplier_legal_name: string | null;
  category_name: string | null;
  total_value: Money;
  balance_value: Money;
  renewal: boolean;
  additional_funding: boolean;
}

export interface TopSupplier {
  supplier_key: string;
  supplier_legal_name: string | null;
  total_spending: Money;
  spending_concentration_ratio: number | null;
  final_risk: string | null;
  active_dependency_ratio: number | null;
}

export type ScopeLevel = 'category_macro_group' | 'category_group' | 'category_family' | 'category_name';

export interface AnnualTreemap {
  level: ScopeLevel;
  items: { name: string; contracted_value: Money }[];
}

export interface Dashboard {
  publication_id: string;
  as_of_date: string;
  cutoff_date: string;
  year: number;
  years: number[];
  position: Position;
  annual: {
    contracted_value: Money;
    paid_value: Money;
    closing_balance: Money;
    additional_value: Money;
  };
  comparison: {
    current_start: string;
    current_end: string;
    previous_start: string;
    previous_end: string;
    current_contracted_value: Money;
    previous_contracted_value: Money;
    growth_ratio: number | null;
  };
  spending_total: Money;
  action_count: number;
  monthly_spending: { month: string; amount: Money }[];
  scope_level: ScopeLevel;
  scopes: (Position & { name: string })[];
  annual_treemap: AnnualTreemap;
  top_contracts: TopContract[];
  top_suppliers: TopSupplier[];
}

export const LEGACY_SCOPE_FILTERS = [
  'macro_group', 'category_group', 'category_family', 'category_key',
] as const;
export const CATEGORY_SELECTION_FILTERS = ['category_groups', 'category_families', 'category_keys'] as const;
export const SCOPE_FILTERS = [...LEGACY_SCOPE_FILTERS, ...CATEGORY_SELECTION_FILTERS] as const;
export const COMMON_FILTERS = [
  ...SCOPE_FILTERS,
  'supplier_key', 'economic_group_key', 'year', 'cutoff_date',
] as const;
export const CATEGORY_FILTERS = [...COMMON_FILTERS, 'window_months'] as const;

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function apiJson<T>(url: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set('Accept', 'application/json');
  const response = await fetch(url, { ...init, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, body?.error?.message ?? 'A API não concluiu a requisição.');
  }
  return response.json() as Promise<T>;
}

const get = <T,>(url: string, signal: AbortSignal) => apiJson<T>(url, { signal });

export function apiUrl(route: string, publication: string, filtros?: URLSearchParams, keys: readonly string[] = []) {
  const consulta = new URLSearchParams({ publication_id: publication });
  if (filtros) {
    for (const key of new Set(keys)) {
      const values = CATEGORY_SELECTION_FILTERS.some(campo => campo === key) ? filtros.getAll(key) : [filtros.get(key)];
      for (const value of values) {
        if (value) consulta.append(key, value);
      }
    }
  }
  return `/api/${route}?${consulta}`;
}

async function getAll<T>(url: string, signal: AbortSignal): Promise<T[]> {
  const [caminho, consulta] = url.split('?');
  const parametros = new URLSearchParams(consulta);
  parametros.set('limit', '100');
  const registros: T[] = [];
  while (true) {
    parametros.set('offset', String(registros.length));
    const pagina = await get<Page<T>>(`${caminho}?${parametros}`, signal);
    registros.push(...pagina.items);
    if (registros.length >= pagina.total || pagina.items.length === 0) return registros;
  }
}

type Estado<T> = { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; data: T };
export function useQuery<T>(url: string | null, carregar = get<T>) {
  const [chave, setChave] = useState(0);
  const [resultado, definir] = useState<{ url: string; chave: number; estado: Estado<T> }>();
  const repetir = useCallback(() => setChave((valor) => valor + 1), []);
  useEffect(() => {
    if (!url) return;
    const controller = new AbortController();
    carregar(url, controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) definir({ url, chave, estado: { status: 'ready', data } });
      },
      (erro) => {
        if (!controller.signal.aborted) {
          const message = erro instanceof ApiError ? erro.message : 'Não foi possível conectar à API local.';
          definir({ url, chave, estado: { status: 'error', message } });
        }
      },
    );
    return () => controller.abort();
  }, [url, chave, carregar]);
  const estado: Estado<T> = resultado && resultado.url === url && resultado.chave === chave
    ? resultado.estado : { status: 'loading' };
  return { estado, repetir };
}

export function useCollection<T>(url: string | null) {
  return useQuery(url, getAll<T>);
}

const reais = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });
const compactos = new Intl.NumberFormat('pt-BR', {
  style: 'currency', currency: 'BRL', notation: 'compact', maximumFractionDigits: 2,
});
const percentuais = new Intl.NumberFormat('pt-BR', { style: 'percent', maximumFractionDigits: 1 });
export const money = (value: Money | number) => value === null ? '—' : reais.format(Number(value));
export const compactMoney = (value: Money | number) => value === null ? '—' : compactos.format(Number(value));
export const percent = (value: number | null) => value === null ? '—' : percentuais.format(value);
export const integer = (value: number) => value.toLocaleString('pt-BR');
const nomesEscopo: Record<string, string> = {
  capex_focused: 'CAPEX', opex_focused: 'OPEX', nao_classificada: 'Sem classificação',
  operacoes_e_suprimentos: 'Operações e suprimentos', servicos_profissionais: 'Serviços profissionais',
  software_e_licencas: 'Software e licenças', servicos_de_ti: 'Serviços de TI',
  infraestrutura_tecnologica: 'Infraestrutura tecnológica', suporte_tecnologico: 'Suporte tecnológico',
  treinamento_e_capacitacao: 'Treinamento e capacitação', logistica: 'Logística',
};
export function nomeEscopo(value: string) {
  return nomesEscopo[value] ?? value.replaceAll('_', ' ').replace(/^./, (letra) => letra.toLocaleUpperCase('pt-BR'));
}
export const calendar = (value: string) => {
  const partes = value.slice(0, 10).split('-');
  return `${partes[2]}/${partes[1]}/${partes[0]}`;
};
