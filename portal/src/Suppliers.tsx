import { Search } from 'lucide-react';
import { Link, useParams } from 'react-router-dom';
import { calendar, integer, money, nomeEscopo, percent, useQuery } from './api';
import type { Publication } from './api';
import { Chart } from './Chart';
import { Filters } from './Filters';
import type { AlterarFiltros } from './Filters';
import { PaginatedTable } from './PaginatedTable';
import type { ColunaTabela } from './PaginatedTable';
import { Mensagem } from './Status';
import { SupplierDetail } from './SupplierDetail';
import { FiscalYear, RiskValue } from './SupplierFields';
import { cnpj, FINANCIAL_YEAR, SUPPLIER_FILTERS, supplierDashboardUrl } from './suppliersApi';
import type { ActiveSupplier, SupplierRecord, SupplierSummary } from './suppliersApi';

interface Props {
  publication: Publication;
  filtros: URLSearchParams;
  alterar: AlterarFiltros;
}

function SupplierIndicators({ dados }: { dados: SupplierSummary }) {
  const historico = dados.history;
  return <>
    <div className="supplier-indicators">
      <section className="card panel" aria-labelledby="supplier-category-title">
        <div className="panel-heading"><div><h2 id="supplier-category-title">Dependência por categoria</h2>
          <p>Ponderada pelo valor anualizado dos contratos elegíveis</p></div></div>
        {dados.category_dependency.length ? <div className="table-scroll" tabIndex={0} role="region"
          aria-label="Tabela de dependência por categoria">
          <table aria-labelledby="supplier-category-title">
            <thead><tr><th scope="col">Categoria</th><th scope="col" className="numeric">Contratos elegíveis</th>
              <th scope="col" className="numeric">Dependência</th></tr></thead>
            <tbody>{dados.category_dependency.map(item => <tr key={item.category_key}>
              <th scope="row">{item.category_name ?? 'Sem classificação'}</th>
              <td className="numeric">{integer(item.eligible_contract_count)}</td>
              <td className="numeric">{percent(item.weighted_dependency_ratio)}</td>
            </tr>)}</tbody>
          </table>
        </div> : <Mensagem tipo="empty" titulo="Sem categorias com contratos ativos neste recorte" />}
      </section>
      <section className="card panel" aria-labelledby="supplier-scenario-title">
        <div className="panel-heading"><h2 id="supplier-scenario-title">Cenários financeiros</h2></div>
        {dados.scenarios.length ? <div className="table-scroll">
          <table aria-labelledby="supplier-scenario-title">
            <thead><tr><th scope="col">Cenário</th><th scope="col" className="numeric">Fornecedores ativos</th></tr>
          </thead><tbody>{dados.scenarios.map(item => <tr key={item.financial_scenario ?? ''}>
            <th scope="row">{item.financial_scenario ? nomeEscopo(item.financial_scenario) : 'Sem cenário'}</th>
            <td className="numeric">{integer(item.active_supplier_count)}</td>
          </tr>)}</tbody></table>
        </div> : <Mensagem tipo="empty" titulo="Sem fornecedores ativos neste recorte" />}
      </section>
    </div>
    <section className="card panel contract-panel" aria-labelledby="supplier-history-title">
      <div className="panel-heading"><div><h2 id="supplier-history-title">Saúde financeira histórica</h2>
        <p>Fornecedores com carteira ativa de valor positivo em {calendar(dados.as_of_date)}.
          A margem usa o lucro líquido e o faturamento totais de cada exercício.</p></div></div>
      <Chart title="Saúde financeira histórica" type="bar" orientation="vertical"
        labels={historico.map(item => String(item.financial_year))}
        series={[
          { label: 'Faturamento bruto', color: '#365f83', values: historico.map(item => item.gross_revenue) },
          { label: 'Custo total', color: '#a76e34', values: historico.map(item => item.total_cost) },
          { label: 'Margem líquida', color: '#187567', unit: 'percent', values: historico.map(item => item.net_margin) },
        ]} />
    </section>
  </>;
}

function SupplierDashboard({ publication, filtros, alterar }: Props) {
  const id = publication.publication_id;
  const { estado, repetir } = useQuery<SupplierSummary>(supplierDashboardUrl('summary', id, filtros, true));
  const resumo = estado.status === 'ready' ? estado.data : null;
  const fornecedor: ColunaTabela<SupplierRecord> = {
    campo: 'supplier_legal_name', titulo: 'Fornecedor', celula: item => <Link className="contract-link"
      to={{ pathname: `/fornecedores/${encodeURIComponent(item.supplier_key)}`, search: filtros.toString() }}>
      {item.supplier_legal_name ?? item.supplier_key}
    </Link>,
  };
  const colunasCadastro: ColunaTabela<SupplierRecord>[] = [
    fornecedor,
    { campo: 'supplier_cnpj', titulo: 'CNPJ', celula: item => cnpj(item.supplier_cnpj) },
    { campo: 'supplier_hierarchy', titulo: 'Matriz ou filial',
      celula: item => item.supplier_hierarchy ? nomeEscopo(item.supplier_hierarchy) : '—' },
    { campo: 'economic_group_legal_name', titulo: 'Grupo econômico',
      celula: item => item.economic_group_legal_name ?? item.economic_group_key ?? '—' },
  ];
  const colunasAtivos: ColunaTabela<ActiveSupplier>[] = [
    ...colunasCadastro.slice(0, 3),
    { campo: 'active_annualized_value', titulo: 'Carteira anualizada',
      celula: item => money(item.active_annualized_value), numerica: true },
    { campo: 'active_dependency_ratio', titulo: 'Dependência',
      celula: item => percent(item.active_dependency_ratio), numerica: true },
    { campo: 'latest_gross_revenue', titulo: 'Último faturamento',
      celula: item => <>{money(item.latest_gross_revenue)}
        {item.latest_revenue_period_end_date && <small className="supplier-period">
          {calendar(item.latest_revenue_period_end_date)}
        </small>}</>, numerica: true },
    { campo: 'homologation_status', titulo: 'Homologação', celula: item =>
      <RiskValue value={item.homologation_status} destaque={item.homologation_status !== 'ativa'} /> },
    { campo: 'final_risk', titulo: 'Risco final',
      celula: item => <RiskValue value={item.final_risk} destaque={item.final_risk === 'alto'} /> },
  ];
  const busca = filtros.get('supplier_q') ?? '';

  return <>
    <header className="page-heading"><h1>Fornecedores</h1></header>
    <Filters publication={publication} filtros={filtros} alterar={alterar}
      campos={{ escopo: true, fornecedor: true }} limpar={[...SUPPLIER_FILTERS, FINANCIAL_YEAR]}>
      <form className="supplier-search" key={busca} role="search" aria-label="Pesquisar fornecedores"
        onSubmit={evento => {
          evento.preventDefault();
          const pesquisa = String(new FormData(evento.currentTarget).get('supplier_q') ?? '').trim();
          alterar({ supplier_q: pesquisa || null });
        }}>
        <label><span><Search size={14} aria-hidden="true" /> CNPJ, fornecedor ou grupo</span>
          <input name="supplier_q" type="search" maxLength={120} defaultValue={busca} />
        </label>
        <button type="submit" className="primary-button">Buscar</button>
      </form>
      <FiscalYear anos={resumo?.years ?? []} value={filtros.get(FINANCIAL_YEAR) ?? ''} alterar={alterar} />
    </Filters>
    <section className="card panel contract-panel" aria-labelledby="supplier-directory-title">
      <div className="panel-heading"><h2 id="supplier-directory-title">Cadastro de fornecedores</h2></div>
      <PaginatedTable url={supplierDashboardUrl('directory', id, filtros)} nome="Cadastro de fornecedores"
        colunas={colunasCadastro} identificar={item => item.supplier_key} />
    </section>
    <section className="card panel contract-panel" aria-labelledby="supplier-active-title">
      <div className="panel-heading">
        <div><h2 id="supplier-active-title">Carteira ativa e risco</h2>
          <p>Posição em {calendar(publication.as_of_date)} · Dependência calculada sobre a carteira total de cada CNPJ</p>
        </div>
        {resumo && <div className="spending-total"><span>{integer(resumo.active_supplier_count)}{
          resumo.active_supplier_count === 1 ? ' fornecedor ativo' : ' fornecedores ativos'}</span>
          <strong>{percent(resumo.weighted_dependency_ratio)}</strong><span>Dependência ponderada</span>
        </div>}
      </div>
      <PaginatedTable url={supplierDashboardUrl('active', id, filtros)} nome="Carteira ativa e risco"
        colunas={colunasAtivos} identificar={item => item.supplier_key} />
    </section>
    {estado.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando indicadores financeiros" />}
    {estado.status === 'error' && <Mensagem tipo="error" titulo="Indicadores indisponíveis"
      descricao={estado.message} acao={repetir} />}
    {resumo && <SupplierIndicators dados={resumo} />}
  </>;
}

export default function Suppliers(props: Props) {
  const { supplierKey } = useParams();
  return supplierKey ? <SupplierDetail {...props} supplierKey={supplierKey} /> : <SupplierDashboard {...props} />;
}
