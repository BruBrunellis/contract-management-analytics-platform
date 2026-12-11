import { ArrowLeft } from 'lucide-react';
import { Link } from 'react-router-dom';
import { apiUrl, calendar, integer, money, nomeEscopo, percent, SCOPE_FILTERS, useQuery } from './api';
import type { Publication } from './api';
import { ContractLink } from './ContractHistory';
import { Filters } from './Filters';
import type { AlterarFiltros } from './Filters';
import { PaginatedTable } from './PaginatedTable';
import type { ColunaTabela } from './PaginatedTable';
import { Mensagem } from './Status';
import { FiscalYear, RiskValue } from './SupplierFields';
import { cnpj, FINANCIAL_YEAR } from './suppliersApi';
import type { ActiveSupplierContract, SupplierProfile } from './suppliersApi';
import { useSectionAnchor } from './useSectionAnchor';

const data = (value: string | null) => value ? calendar(value) : '—';
const rotulo = (value: string | null) => value ? nomeEscopo(value) : '—';

function FinancialPeriods({ historico }: { historico: SupplierProfile['history'] }) {
  if (!historico.length) return <Mensagem tipo="empty" titulo="Sem registros financeiros neste recorte" />;
  return <div className="table-scroll paginated-table" tabIndex={0} role="region" aria-labelledby="supplier-periods">
    <table><thead><tr>
      <th scope="col">Exercício</th><th scope="col">Fim do período</th>
      <th scope="col" className="numeric">Faturamento bruto</th><th scope="col" className="numeric">Custo total</th>
      <th scope="col" className="numeric">Lucro líquido</th><th scope="col" className="numeric">Margem líquida</th>
    </tr></thead><tbody>{historico.map(item => <tr key={item.financial_year}>
      <th scope="row">{item.financial_year}</th><td>{data(item.financial_period_end_date)}</td>
      <td className="numeric">{money(item.gross_revenue)}</td><td className="numeric">{money(item.total_cost)}</td>
      <td className="numeric">{money(item.net_income)}</td><td className="numeric">{percent(item.net_margin)}</td>
    </tr>)}</tbody></table>
  </div>;
}

export function SupplierDetail({ publication, filtros, alterar, supplierKey }: {
  publication: Publication; filtros: URLSearchParams; alterar: AlterarFiltros; supplierKey: string;
}) {
  const id = publication.publication_id;
  const rota = `supplier-dashboard/${encodeURIComponent(supplierKey)}`;
  const caminho = `/fornecedores/${encodeURIComponent(supplierKey)}` as const;
  const { estado, repetir } = useQuery<SupplierProfile>(apiUrl(rota, id, filtros, [...SCOPE_FILTERS, FINANCIAL_YEAR]));
  const perfil = estado.status === 'ready' ? estado.data : null;
  useSectionAnchor(id, perfil !== null);
  const risco = perfil?.latest_assessment;
  const dependencia = perfil?.dependency;

  const colunas: ColunaTabela<ActiveSupplierContract>[] = [
    { campo: 'contract_id', titulo: 'Contrato', celula: item => <ContractLink chave={item.contract_key}
      nome={item.contract_name ?? item.contract_id} filtros={filtros}
      origem="#carteira-fornecedor" voltarPara={caminho} /> },
    { campo: 'category_name', titulo: 'Categoria', celula: item => item.category_name ?? '—' },
    { campo: 'validity_start_date', titulo: 'Início', celula: item => calendar(item.validity_start_date) },
    { campo: 'validity_end_date', titulo: 'Fim', celula: item => calendar(item.validity_end_date) },
    { campo: 'total_value', titulo: 'Valor contratado', celula: item => money(item.total_value), numerica: true },
    { campo: 'active_annualized_value', titulo: 'Valor anualizado',
      celula: item => money(item.active_annualized_value), numerica: true },
  ];

  return <>
    <Link className="contract-back" to={{ pathname: '/fornecedores', search: filtros.toString() }}>
      <ArrowLeft size={16} aria-hidden="true" /> Voltar para Fornecedores
    </Link>
    <header className="page-heading">
      <h1>{perfil?.supplier_legal_name ?? perfil?.supplier_key ?? 'Perfil do fornecedor'}</h1>
      {perfil && <p>CNPJ {cnpj(perfil.supplier_cnpj)} · {rotulo(perfil.supplier_hierarchy)}</p>}
    </header>
    <Filters publication={publication} filtros={filtros} alterar={alterar} campos={{ escopo: true }}
      limpar={[...SCOPE_FILTERS, FINANCIAL_YEAR]}>
      <FiscalYear anos={perfil?.years ?? []} value={filtros.get(FINANCIAL_YEAR) ?? ''} alterar={alterar} />
    </Filters>
    {estado.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando fornecedor" />}
    {estado.status === 'error' && <Mensagem tipo="error" titulo="Fornecedor indisponível"
      descricao={estado.message} acao={repetir} />}
    {perfil && <>
      <section className="card panel contract-panel" aria-labelledby="supplier-identification">
        <div className="panel-heading"><h2 id="supplier-identification">Identificação</h2></div>
        <dl className="contract-facts">
          <div><dt>Grupo econômico</dt><dd>{perfil.economic_group_legal_name ?? perfil.economic_group_key ?? '—'}</dd></div>
          {perfil.parent_supplier_key && <div><dt>Matriz</dt><dd><Link className="contract-link"
            to={{ pathname: `/fornecedores/${encodeURIComponent(perfil.parent_supplier_key)}`, search: filtros.toString() }}>
            Abrir perfil da matriz</Link></dd></div>}
          <div><dt>Porte</dt><dd>{rotulo(perfil.company_size)}</dd></div>
          <div><dt>Cenário financeiro</dt><dd>{rotulo(perfil.financial_scenario)}</dd></div>
          <div><dt>Pagamentos no recorte de categorias</dt><dd>{money(perfil.total_spending)}</dd></div>
        </dl>
      </section>
      <section className="card panel contract-panel" aria-labelledby="supplier-assessment">
        <div className="panel-heading"><h2 id="supplier-assessment">Avaliação mais recente</h2></div>
        {risco ? <dl className="contract-facts">
          <div><dt>Avaliação</dt><dd>{risco.risk_assessment_id ?? '—'} · {data(risco.assessment_date)}</dd></div>
          <div><dt>Vencimento da homologação</dt><dd>{data(risco.expiration_date)}</dd></div>
          <div><dt>Resultado</dt><dd>{rotulo(risco.homologation_result)}</dd></div>
          <div><dt>Homologação</dt><dd><RiskValue value={risco.homologation_status}
            destaque={risco.homologation_status !== 'ativa'} /></dd></div>
          <div><dt>Risco financeiro</dt><dd><RiskValue value={risco.financial_risk} /></dd></div>
          <div><dt>Risco trabalhista</dt><dd><RiskValue value={risco.labor_risk} /></dd></div>
          <div><dt>Risco final</dt><dd><RiskValue value={risco.final_risk} destaque={risco.final_risk === 'alto'} /></dd></div>
        </dl> : <Mensagem tipo="empty" titulo="Sem avaliação publicada para este CNPJ" />}
      </section>
      <section className="card panel contract-panel" id="carteira-fornecedor" tabIndex={-1}
        aria-labelledby="supplier-contracts">
        <div className="panel-heading"><div><h2 id="supplier-contracts">Carteira ativa</h2>
          <p>Posição em {calendar(perfil.as_of_date)}. O filtro de categorias incide sobre a lista de contratos.</p></div></div>
        {dependencia && <dl className="contract-facts">
          <div><dt>Contratos ativos do CNPJ</dt><dd>{integer(dependencia.active_contract_count)}</dd></div>
          <div><dt>Carteira anualizada total</dt><dd>{money(dependencia.active_annualized_value)}</dd></div>
          <div><dt>Último faturamento publicado</dt><dd>{money(dependencia.latest_gross_revenue)}
            {dependencia.latest_revenue_period_end_date && <small className="supplier-period">
              {calendar(dependencia.latest_revenue_period_end_date)}
            </small>}</dd></div>
          <div><dt>Dependência financeira</dt><dd>{percent(dependencia.active_dependency_ratio)}</dd></div>
        </dl>}
        <PaginatedTable url={apiUrl(`${rota}/contracts`, id, filtros, SCOPE_FILTERS)} nome="Contratos ativos"
          colunas={colunas} identificar={item => item.contract_key} />
      </section>
      <section className="card panel contract-panel" aria-labelledby="supplier-periods">
        <div className="panel-heading"><h2 id="supplier-periods">Histórico financeiro do CNPJ</h2></div>
        <FinancialPeriods historico={perfil.history} />
      </section>
    </>}
  </>;
}
