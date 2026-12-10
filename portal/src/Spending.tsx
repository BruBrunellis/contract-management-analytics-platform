import { apiUrl, calendar, compactMoney, integer, money, percent, SCOPE_FILTERS, useQuery } from './api';
import type { Money, Publication, ScopeLevel } from './api';
import { Chart } from './Chart';
import { ContractLink } from './ContractHistory';
import type { AlterarFiltros } from './Filters';
import { PaginatedTable } from './PaginatedTable';
import type { ColunaTabela } from './PaginatedTable';
import { PeriodFilters } from './PeriodFilters';
import { Mensagem } from './Status';
import { Treemap } from './Treemap';
import { useSectionAnchor } from './useSectionAnchor';

const filtrosSpending = [...SCOPE_FILTERS, 'supplier_key', 'economic_group_key', 'year', 'date_from', 'date_to'];
const niveis: Record<ScopeLevel, string> = {
  category_macro_group: 'Macrogrupos', category_group: 'Grupos',
  category_family: 'Famílias', category_name: 'Categorias',
};
const granularidades = { month: 'Por mês', quarter: 'Por trimestre', year: 'Por ano' };
const mesAno = new Intl.DateTimeFormat('pt-BR', { month: 'short', year: 'numeric', timeZone: 'UTC' });

type Granularidade = keyof typeof granularidades;

interface SpendingSummary {
  publication_id: string;
  years: number[];
  date_from: string | null;
  date_to: string | null;
  granularity: Granularidade;
  total_spending: Money;
  payment_count: number;
  series: { period_start: string; amount: Money }[];
  category_mix: { level: ScopeLevel; items: { name: string; amount: Money }[] };
}

interface FornecedorSpending {
  supplier_key: string;
  supplier_legal_name: string | null;
  payment_count: number;
  total_spending: Money;
  spending_concentration_ratio: number | null;
  spending_rank: number;
}

interface Pagamento {
  spending_key: string;
  payment_id: string;
  payment_date: string;
  payment_value: Money;
  contract_key: string;
  contract_id: string;
  supplier_legal_name: string | null;
  category_name: string | null;
}

const colunasRanking: ColunaTabela<FornecedorSpending>[] = [
  { campo: 'spending_rank', titulo: 'Posição', celula: item => integer(item.spending_rank), numerica: true },
  { campo: 'supplier_legal_name', titulo: 'Fornecedor', celula: item => item.supplier_legal_name ?? item.supplier_key },
  { campo: 'payment_count', titulo: 'Pagamentos', celula: item => integer(item.payment_count), numerica: true },
  { campo: 'total_spending', titulo: 'Gasto', celula: item => money(item.total_spending), numerica: true },
  { campo: 'spending_concentration_ratio', titulo: 'Participação',
    celula: item => percent(item.spending_concentration_ratio), numerica: true },
];

function rotuloPeriodo(inicio: string, unidade: Granularidade) {
  const [ano, mes] = inicio.split('-');
  if (unidade === 'year') return ano;
  if (unidade === 'quarter') return `${Math.ceil(Number(mes) / 3)}º tri ${ano}`;
  return mesAno.format(new Date(inicio)).replace('.', '');
}

export default function Spending({ publication, filtros, alterar }: {
  publication: Publication; filtros: URLSearchParams; alterar: AlterarFiltros;
}) {
  const id = publication.publication_id;
  useSectionAnchor(id);
  const { estado, repetir } = useQuery<SpendingSummary>(apiUrl('spending/summary', id, filtros, filtrosSpending));
  const resumo = estado.status === 'ready' ? estado.data : null;
  const periodo = resumo?.date_from && resumo.date_to
    ? `${calendar(resumo.date_from)} a ${calendar(resumo.date_to)}` : 'Todo o histórico';
  const colunasPagamentos: ColunaTabela<Pagamento>[] = [
    { campo: 'payment_id', titulo: 'Pagamento', celula: item => item.payment_id },
    { campo: 'payment_date', titulo: 'Data', celula: item => calendar(item.payment_date) },
    { campo: 'supplier_legal_name', titulo: 'Fornecedor', celula: item => item.supplier_legal_name ?? '—' },
    { campo: 'category_name', titulo: 'Categoria', celula: item => item.category_name ?? '—' },
    { campo: 'contract_id', titulo: 'Contrato', celula: item => <ContractLink
      chave={item.contract_key} nome={item.contract_id} filtros={filtros} origem="#pagamentos" voltarPara="/spending" /> },
    { campo: 'payment_value', titulo: 'Valor pago', celula: item => money(item.payment_value), numerica: true },
  ];

  return <>
    <header className="page-heading"><h1>Spending</h1></header>
    <PeriodFilters publication={publication} filtros={filtros} alterar={alterar}
      anos={resumo?.years ?? []} limpar={filtrosSpending} />
    {estado.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando indicadores de gastos" />}
    {estado.status === 'error' && <Mensagem tipo="error" titulo="Indicadores indisponíveis"
      descricao={estado.message} acao={repetir} />}
    {resumo && <>
      <section className="card panel spending-panel" aria-labelledby="spending-series-title">
        <div className="panel-heading">
          <div><h2 id="spending-series-title">Evolução de gastos</h2>
            <p>{granularidades[resumo.granularity]} · {periodo}</p></div>
          <div className="spending-total">
            <span>Gasto no recorte</span>
            <strong data-value={resumo.total_spending ?? undefined}
              title={money(resumo.total_spending)}>{compactMoney(resumo.total_spending)}</strong>
          </div>
        </div>
        <Chart type="bar" orientation="vertical" title="Evolução de gastos"
          labels={resumo.series.map(item => rotuloPeriodo(item.period_start, resumo.granularity))}
          series={[{ label: 'Pagamentos', color: '#365f83', values: resumo.series.map(item => item.amount) }]} />
      </section>
      <Treemap titulo="Gastos por categoria" contexto={`${niveis[resumo.category_mix.level]} · ${periodo}`}
        dados={resumo.category_mix.items} total={resumo.total_spending}
        colunaValor="Valor pago" vazio="Sem pagamentos neste recorte." />
    </>}
    <section className="card contract-panel" aria-labelledby="spending-ranking">
      <div className="panel-heading"><div><h2 id="spending-ranking">Concentração por fornecedor</h2>
        <p>Participação no gasto do recorte</p></div></div>
      <PaginatedTable url={apiUrl('spending/ranking', id, filtros, filtrosSpending)} nome="Concentração por fornecedor"
        colunas={colunasRanking} identificar={item => item.supplier_key} />
    </section>
    <section className="card contract-panel" id="pagamentos" tabIndex={-1} aria-labelledby="spending-payments">
      <div className="panel-heading">
        <div><h2 id="spending-payments">Pagamentos</h2>{resumo && <p>{periodo}</p>}</div>
        {resumo && <strong className="panel-total">{integer(resumo.payment_count)}</strong>}
      </div>
      <PaginatedTable url={apiUrl('spending/payments', id, filtros, filtrosSpending)} nome="Pagamentos"
        colunas={colunasPagamentos} identificar={item => item.spending_key} />
    </section>
  </>;
}
