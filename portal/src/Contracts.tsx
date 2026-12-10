import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import { apiUrl, calendar, compactMoney, integer, money, percent, useQuery } from './api';
import type { Money, Publication } from './api';
import { ContractFilters } from './ContractFilters';
import { ContractHistory, ContractLink } from './ContractHistory';
import { ContractTable } from './ContractTable';
import type { ColunaContrato } from './ContractTable';
import {
  CONTRACT_FILTERS, CONTRACT_SUMMARY_FILTERS, CONTRACT_WINDOWS, contractStatuses,
  dataContrato, desvioAporte, prazoVencimento,
} from './contractsApi';
import type { ContractRow, ContractSummary } from './contractsApi';
import type { AlterarFiltros } from './Filters';
import { Mensagem } from './Status';

const colunasComuns: ColunaContrato<ContractRow>[] = [
  { campo: 'contract_name', titulo: 'Contrato', celula: item => item.contract_name || item.contract_id },
  { campo: 'supplier_legal_name', titulo: 'Fornecedor', celula: item => item.supplier_legal_name ?? '—' },
  { campo: 'category_name', titulo: 'Categoria', celula: item => item.category_name ?? '—' },
];
const colunasValores: ColunaContrato<ContractRow>[] = [
  { campo: 'total_value', titulo: 'Valor contratado', celula: item => money(item.total_value), numerica: true },
  { campo: 'balance_value', titulo: 'Saldo', celula: item => money(item.balance_value), numerica: true },
];
const colunaVigencia: ColunaContrato<ContractRow> = {
  campo: 'validity_end_date', titulo: 'Vigência final', celula: item => dataContrato(item.validity_end_date),
};
const colunaStatus: ColunaContrato<ContractRow> = {
  campo: 'contract_status', titulo: 'Status',
  celula: item => item.contract_status ? contractStatuses[item.contract_status] : '—',
};
const colunasCarteira: ColunaContrato<ContractRow>[] = [
  ...colunasComuns, colunaStatus, colunaVigencia, ...colunasValores,
];
const colunasAtencao: ColunaContrato<ContractRow>[] = [
  ...colunasComuns, colunaStatus, colunaVigencia,
  { campo: 'days_to_expiry', titulo: 'Prazo', celula: item => prazoVencimento(item.days_to_expiry) },
  colunasValores[1],
];
const colunasAporte: ColunaContrato<ContractRow>[] = [
  ...colunasComuns,
  { campo: 'consumption_ratio', titulo: 'Consumo', celula: item => percent(item.consumption_ratio), numerica: true },
  { campo: 'elapsed_validity_ratio', titulo: 'Vigência decorrida',
    celula: item => percent(item.elapsed_validity_ratio), numerica: true },
  { campo: 'funding_deviation', titulo: 'Desvio', celula: item => desvioAporte(item.funding_deviation), numerica: true },
  { campo: 'funding_risk', titulo: 'Risco de aporte', celula: item => item.funding_risk ?? 'Sem base' },
];
const colunasEncerrados: ColunaContrato<ContractRow>[] = [
  ...colunasComuns,
  { campo: 'risk_evaluation_date', titulo: 'Data do encerramento', celula: item => dataContrato(item.risk_evaluation_date) },
  { campo: 'closure_reason', titulo: 'Motivo', celula: item => item.closure_reason ?? '—' },
];

function Montante({ valor }: { valor: Money }) {
  return <span title={money(valor)}>{compactMoney(valor)}</span>;
}

function periodoEmTexto(filtros: URLSearchParams) {
  const ano = filtros.get('year');
  const inicio = filtros.get('date_from');
  const fim = filtros.get('date_to');
  if (inicio && fim) return `${calendar(inicio)} a ${calendar(fim)}`;
  return ano ? `Ano de ${ano}` : 'Todo o histórico';
}

function Indicadores({ resumo, filtros, alterar }: {
  resumo: ContractSummary; filtros: URLSearchParams; alterar: AlterarFiltros;
}) {
  const janela = resumo.comparison;
  const posicao: [string, Money][] = [
    ['Valor contratado', resumo.position.contracted_value],
    ['Valor consumido', resumo.position.paid_value],
    ['Saldo contratual', resumo.position.balance_value],
  ];
  const fluxos: [string, Money][] = [
    ['Contratado', resumo.period_contracted], ['Pagamentos', resumo.period_paid], ['Aportes', resumo.period_funding],
  ];
  return <>
    <section aria-labelledby="contracts-position">
      <div className="section-heading"><h2 id="contracts-position">Posição da carteira</h2>
        <span>Até {calendar(resumo.cutoff_date)}</span></div>
      <div className="kpi-grid contract-metrics">{posicao.map(([titulo, valor]) => (
        <article className="kpi-card" key={titulo}><h3>{titulo}</h3>
          <strong data-value={valor ?? undefined}><Montante valor={valor} /></strong>
        </article>
      ))}</div>
    </section>
    <section className="card annual contract-flow" aria-label="Movimentação no período">
      <div className="annual-heading"><div><h2>Movimentação no período</h2>
        <small>{periodoEmTexto(filtros)}</small></div></div>
      <div className="annual-values">{fluxos.map(([titulo, valor]) => (
        <div key={titulo}><h3>{titulo}</h3><strong data-value={valor ?? undefined}><Montante valor={valor} /></strong></div>
      ))}</div>
    </section>
    <section className="card comparison" aria-labelledby="contracts-comparison">
      <div className="panel-heading"><div><h2 id="contracts-comparison">Comparação móvel</h2>
        <p>Valor contratado até {calendar(resumo.as_of_date)}</p></div>
        <label className="window-control"><span className="sr-only">Janela de comparação</span>
          <select value={filtros.get('window_months') ?? '12'}
            onChange={evento => alterar({ window_months: evento.target.value })}>
            {CONTRACT_WINDOWS.map(meses => <option key={meses} value={meses}>{meses} meses</option>)}
          </select>
        </label>
      </div>
      <div className="comparison-body">
        <div><h3>Janela anterior</h3><strong><Montante valor={janela.previous_contracted_value} /></strong>
          <p>{calendar(janela.previous_start)} a {calendar(janela.previous_end)}</p></div>
        <div><h3>Janela atual</h3><strong><Montante valor={janela.current_contracted_value} /></strong>
          <p>{calendar(janela.current_start)} a {calendar(janela.current_end)}</p></div>
        <div><h3>Variação</h3><strong>{percent(janela.growth_ratio)}</strong>
          <p>{janela.growth_ratio === null ? 'Sem base anterior positiva' : 'Em relação à janela anterior'}</p></div>
      </div>
    </section>
  </>;
}

export function Contracts({ publication, filtros, alterar }: {
  publication: Publication; filtros: URLSearchParams; alterar: AlterarFiltros;
}) {
  const { hash } = useLocation();
  const id = publication.publication_id;
  const { estado, repetir } = useQuery<ContractSummary>(apiUrl('contracts/summary', id, filtros, CONTRACT_SUMMARY_FILTERS));
  const resumo = estado.status === 'ready' ? estado.data : null;
  const refData = calendar(publication.as_of_date);

  useEffect(() => {
    if (!hash) return;
    const frame = requestAnimationFrame(() => {
      const destino = document.getElementById(hash.slice(1));
      destino?.focus({ preventScroll: true });
      destino?.scrollIntoView({ block: 'start' });
    });
    return () => cancelAnimationFrame(frame);
  }, [hash, id]);

  return <>
    <header className="page-heading"><h1>Contratos</h1></header>
    <ContractFilters publication={publication} filtros={filtros} alterar={alterar} anos={resumo?.years ?? []} />
    {estado.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando indicadores de contratos" />}
    {estado.status === 'error' && <Mensagem tipo="error" titulo="Indicadores indisponíveis"
      descricao={estado.message} acao={repetir} />}
    {resumo && <Indicadores resumo={resumo} filtros={filtros} alterar={alterar} />}
    {([
      { id: 'contratos-em-atencao', section: 'attention', titulo: 'Contratos em atenção', colunas: colunasAtencao,
        descricao: `Vencidos ou a vencer em até 90 dias em ${refData}`, total: resumo?.counts.attention_count },
      { id: 'risco-de-aporte', section: 'funding', titulo: 'Risco de aporte', colunas: colunasAporte,
        descricao: `Contratos ativos em ${refData}` },
      { id: 'encerrados-por-risco', section: 'closed', titulo: 'Encerrados por risco alto', colunas: colunasEncerrados,
        descricao: `${periodoEmTexto(filtros)} · data da avaliação de risco`, total: resumo?.counts.high_risk_closure_count },
      { id: 'carteira', section: 'portfolio', titulo: 'Carteira', colunas: colunasCarteira,
        descricao: `Início de vigência · ${periodoEmTexto(filtros)}` },
    ] as const).map(painel => <section key={painel.id} id={painel.id} tabIndex={-1} className="card contract-panel"
      aria-labelledby={`${painel.id}-titulo`}>
      <div className="panel-heading">
        <div><h2 id={`${painel.id}-titulo`}>{painel.titulo}</h2><p>{painel.descricao}</p></div>
        {'total' in painel && painel.total !== undefined && <strong className="panel-total"
          data-total={painel.total}>{integer(painel.total)}</strong>}
      </div>
      {painel.section === 'funding' && resumo && <dl className="funding-counts">
        <div><dt>Alto</dt><dd>{integer(resumo.counts.high_funding_count)}</dd></div>
        <div><dt>Médio</dt><dd>{integer(resumo.counts.medium_funding_count)}</dd></div>
        <div><dt>Baixo</dt><dd>{integer(resumo.counts.low_funding_count)}</dd></div>
        <div><dt>Sem base</dt><dd>{integer(resumo.counts.unclassified_funding_count)}</dd></div>
      </dl>}
      <ContractTable url={`${apiUrl('contracts/worklist', id, filtros, CONTRACT_FILTERS)}&section=${painel.section}`}
        nome={painel.titulo} colunas={[
          { ...colunasComuns[0], celula: item => <ContractLink chave={item.contract_key}
            nome={item.contract_name || item.contract_id} filtros={filtros} origem={`#${painel.id}`} /> },
          ...painel.colunas.slice(1),
        ]} identificar={item => item.contract_key} />
    </section>)}
    <section id="renovacoes" tabIndex={-1} className="card contract-panel" aria-labelledby="renewals-title">
      <div className="panel-heading"><div><h2 id="renewals-title">Renovações e aportes</h2>
        <p>Início de vigência · {periodoEmTexto(filtros)}</p></div></div>
      <ContractHistory publicationId={id} filtros={filtros} />
    </section>
  </>;
}
