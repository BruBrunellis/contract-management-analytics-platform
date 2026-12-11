import { ArrowLeft } from 'lucide-react';
import { Link, useLocation, useParams } from 'react-router-dom';
import { apiUrl, compactMoney, money, nomeEscopo, percent, useQuery } from './api';
import type { Money, Publication } from './api';
import { ContractHistory } from './ContractHistory';
import { contractStatuses, dataContrato, desvioAporte, prazoVencimento } from './contractsApi';
import type { ContractRow } from './contractsApi';
import { Mensagem } from './Status';

export function ContractDetail({ publication, filtros }: { publication: Publication; filtros: URLSearchParams }) {
  const { contractKey } = useParams();
  const { hash, state } = useLocation();
  const veioDoSpending = state?.voltarPara === '/spending';
  const perfilFornecedor = typeof state?.voltarPara === 'string'
    && state.voltarPara.startsWith('/fornecedores/') ? state.voltarPara : null;
  const { estado, repetir } = useQuery<ContractRow>(contractKey
    ? apiUrl(`contracts/${encodeURIComponent(contractKey)}`, publication.publication_id) : null);
  const contrato = estado.status === 'ready' ? estado.data : null;
  const valores: [string, Money][] = contrato ? [
    ['Valor original', contrato.original_value],
    ['Valor contratado', contrato.total_value],
    ['Saldo contratual', contrato.balance_value],
  ] : [];

  return <>
    <Link className="contract-back" to={{
      pathname: perfilFornecedor ?? (veioDoSpending ? '/spending' : '/contratos'),
      search: filtros.toString(), hash: hash || (veioDoSpending ? '#pagamentos' : '#carteira'),
    }}>
      <ArrowLeft size={16} aria-hidden="true" />
      {perfilFornecedor ? 'Voltar para o fornecedor' : veioDoSpending ? 'Voltar para Spending' : 'Voltar para Contratos'}
    </Link>
    {estado.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando contrato" />}
    {estado.status === 'error' && <Mensagem tipo="error" titulo="Contrato indisponível"
      descricao={estado.message} acao={repetir} />}
    {contrato && <>
      <header className="page-heading">
        <h1>{contrato.contract_name || contrato.contract_id}</h1>
        <p>Contrato {contrato.contract_id} · Snapshot de {dataContrato(contrato.as_of_date)}</p>
      </header>
      <div className="kpi-grid contract-metrics" aria-label="Valores do contrato">
        {valores.map(([titulo, valor]) => <article className="kpi-card" key={titulo}>
          <h3>{titulo}</h3><strong data-value={valor ?? undefined} title={money(valor)}>{compactMoney(valor)}</strong>
        </article>)}
      </div>
      <section className="card contract-panel" aria-labelledby="contract-info">
        <div className="panel-heading"><h2 id="contract-info">Dados do contrato</h2></div>
        <dl className="contract-facts">
          <div><dt>Fornecedor</dt><dd>{contrato.supplier_legal_name ?? '—'}</dd></div>
          <div><dt>Categoria</dt><dd>{contrato.category_name ?? '—'}</dd></div>
          <div><dt>Status</dt><dd>{contrato.contract_status ? contractStatuses[contrato.contract_status] : '—'}</dd></div>
          <div><dt>Vigência inicial</dt><dd>{dataContrato(contrato.validity_start_date)}</dd></div>
          <div><dt>Vigência final</dt><dd>{dataContrato(contrato.validity_end_date)}</dd></div>
          <div><dt>Prazo no snapshot</dt><dd>{prazoVencimento(contrato.days_to_expiry)}</dd></div>
          <div><dt>Risco final</dt><dd>{contrato.final_risk ? nomeEscopo(contrato.final_risk) : '—'}</dd></div>
          {contrato.closure_reason && <>
            <div><dt>Data do encerramento</dt><dd>{dataContrato(contrato.risk_evaluation_date)}</dd></div>
            <div><dt>Motivo do encerramento</dt><dd>{contrato.closure_reason}</dd></div>
          </>}
        </dl>
      </section>
      <section className="card contract-panel" aria-labelledby="contract-tracking">
        <div className="panel-heading"><div><h2 id="contract-tracking">Consumo e risco de aporte</h2>
          <p>Posição em {dataContrato(contrato.as_of_date)}</p></div></div>
        <dl className="contract-facts">
          <div><dt>Consumo</dt><dd>{percent(contrato.consumption_ratio)}</dd></div>
          <div><dt>Vigência decorrida</dt><dd>{percent(contrato.elapsed_validity_ratio)}</dd></div>
          <div><dt>Desvio</dt><dd>{desvioAporte(contrato.funding_deviation)}</dd></div>
          <div><dt>Risco de aporte</dt><dd>{contrato.funding_risk ?? 'Sem base'}</dd></div>
        </dl>
      </section>
      <section className="card contract-panel" aria-labelledby="contract-history">
        <div className="panel-heading"><div><h2 id="contract-history">Histórico de eventos</h2>
          <p>Renovações e aportes por início de vigência</p></div></div>
        <ContractHistory publicationId={publication.publication_id} filtros={filtros} contractKey={contrato.contract_key} />
      </section>
    </>}
  </>;
}
