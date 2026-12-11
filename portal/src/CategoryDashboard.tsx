import { ArrowDownRight, ArrowUpRight, ChartNoAxesCombined } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Treemap } from './Treemap';
import { Chart } from './Chart';
import { Filters } from './Filters';
import type { AlterarFiltros } from './Filters';
import { Mensagem } from './Status';
import { apiUrl, calendar, CATEGORY_FILTERS, compactMoney, integer, money, nomeEscopo, percent, useQuery } from './api';
import type { Dashboard, Money, Publication } from './api';

const azul = '#365f83';
const azulClaro = '#769bad';
const escopos = {
  category_macro_group: 'Macrogrupos', category_group: 'Grupos',
  category_family: 'Famílias', category_name: 'Categorias',
};
const nomeMes = new Intl.DateTimeFormat('pt-BR', { month: 'short', timeZone: 'UTC' });

function Montante({ valor, compacto = false }: { valor: Money; compacto?: boolean }) {
  return <span title={valor === null ? 'Sem valor no recorte' : money(valor)}>
    {compacto ? compactMoney(valor) : money(valor)}
  </span>;
}

function Carteira({ dados, filtros }: { dados: Dashboard; filtros: URLSearchParams }) {
  const atencao = new URLSearchParams(filtros);
  atencao.delete('contract_status');
  const cards = [
    { titulo: 'Valor contratado', valor: dados.position.contracted_value },
    { titulo: 'Valor consumido', valor: dados.position.paid_value },
    { titulo: 'Saldo contratual', valor: dados.position.balance_value },
  ];
  return <section aria-labelledby="carteira-title">
    <div className="section-heading">
      <h2 id="carteira-title">Posição da carteira</h2>
      <span>Até {calendar(dados.cutoff_date)}</span>
    </div>
    <div className="kpi-grid">
      {cards.map(({ titulo, valor }) => (
        <article className="kpi-card" key={titulo}>
          <h3>{titulo}</h3>
          <strong data-value={valor ?? undefined}><Montante valor={valor} compacto /></strong>
        </article>
      ))}
      <article className="kpi-card kpi-alert">
        <h3><Link to={{ pathname: '/contratos', search: atencao.toString(), hash: '#contratos-em-atencao' }}>
          Contratos em atenção
        </Link></h3>
        <strong>{integer(dados.action_count)}</strong>
        <span className="kpi-note">Vencidos ou a vencer em até 90 dias no snapshot</span>
      </article>
    </div>
  </section>;
}

function Ano({ dados }: { dados: Dashboard }) {
  const cartoes: [string, Money][] = [
    ['Contratado no ano', dados.annual.contracted_value], ['Consumido no ano', dados.annual.paid_value],
    ['Saldo em 31 de dezembro', dados.annual.closing_balance], ['Aportes no ano', dados.annual.additional_value],
  ];
  return <section className="annual card" aria-labelledby="annual-title">
    <div className="annual-heading"><ChartNoAxesCombined size={20} /><h2 id="annual-title">Visão de {dados.year}</h2></div>
    <div className="annual-values">{cartoes.map(([titulo, valor]) => (
      <div key={titulo}><h3>{titulo}</h3><strong><Montante valor={valor} compacto /></strong></div>
    ))}</div>
  </section>;
}

function Comparacao({ dados, meses, alterar }: { dados: Dashboard; meses: string; alterar: AlterarFiltros }) {
  const janela = dados.comparison;
  const crescimento = janela.growth_ratio;
  return <section className="comparison card" aria-labelledby="comparison-title">
    <div className="panel-heading">
      <div><h2 id="comparison-title">Comparação móvel</h2>
        <p>Valor contratado até a data do snapshot</p></div>
      <label className="window-control"><span className="sr-only">Janela de comparação</span>
        <select value={meses} onChange={(evento) => alterar({ window_months: evento.target.value })}>
          {[6, 12, 24, 36, 48].map((valor) => <option key={valor} value={valor}>{valor} meses</option>)}
        </select>
      </label>
    </div>
    <div className="comparison-body">
      <div>
        <h3>Janela anterior</h3><strong><Montante valor={janela.previous_contracted_value} compacto /></strong>
        <p>{calendar(janela.previous_start)} a {calendar(janela.previous_end)}</p>
      </div>
      <div>
        <h3>Janela atual</h3><strong><Montante valor={janela.current_contracted_value} compacto /></strong>
        <p>{calendar(janela.current_start)} a {calendar(janela.current_end)}</p>
      </div>
      <div>
        <h3>Variação</h3>
        <strong className={crescimento === null ? '' : crescimento >= 0 ? 'rise' : 'fall'}>
          {crescimento !== null && (crescimento >= 0 ? <ArrowUpRight size={20} /> : <ArrowDownRight size={20} />)}
          {percent(crescimento)}
        </strong>
        <p>{crescimento === null ? 'Sem base anterior positiva' : 'Em relação à janela anterior'}</p>
      </div>
    </div>
  </section>;
}

function Rankings({ dados }: { dados: Dashboard }) {
  return <div className="rank-grid">
    <section className="card ranking" aria-labelledby="contracts-ranking">
      <div className="panel-heading"><div><h2 id="contracts-ranking">Principais contratos</h2>
        <p>Por valor total no snapshot</p></div></div>
      {dados.top_contracts.length === 0 ? <p className="empty">Sem contratos no escopo selecionado.</p> : (
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Tabela dos principais contratos">
          <table aria-labelledby="contracts-ranking">
            <thead><tr><th scope="col">Contrato</th><th scope="col" className="numeric">Valor total</th>
              <th scope="col" className="numeric">Saldo</th></tr></thead>
            <tbody>{dados.top_contracts.map((contrato) => (
              <tr key={contrato.contract_id}>
                <th scope="row">
                  <div>{contrato.contract_name ?? contrato.contract_id}</div>
                  <small>{contrato.supplier_legal_name ?? '—'} · {contrato.contract_id}</small>
                  {(contrato.renewal || contrato.additional_funding) && <div className="tags">
                    {contrato.renewal && <span>Renovação</span>}
                    {contrato.additional_funding && <span>Aporte</span>}
                  </div>}
                </th>
                <td className="numeric"><Montante valor={contrato.total_value} /></td>
                <td className="numeric"><Montante valor={contrato.balance_value} /></td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
    <section className="card ranking" aria-labelledby="suppliers-ranking">
      <div className="panel-heading"><div><h2 id="suppliers-ranking">Principais fornecedores</h2>
        <p>Por pagamentos em {dados.year}</p></div></div>
      {dados.top_suppliers.length === 0 ? <p className="empty">Sem pagamentos no recorte selecionado.</p> : (
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Tabela dos principais fornecedores">
          <table aria-labelledby="suppliers-ranking">
            <thead><tr><th scope="col">Fornecedor</th><th scope="col" className="numeric">Pago</th>
              <th scope="col" className="numeric">Participação</th><th scope="col">Risco</th>
              <th scope="col" className="numeric">Dependência</th></tr></thead>
            <tbody>{dados.top_suppliers.map((fornecedor) => (
              <tr key={fornecedor.supplier_key}>
                <th scope="row">{fornecedor.supplier_legal_name ?? fornecedor.supplier_key}</th>
                <td className="numeric"><Montante valor={fornecedor.total_spending} /></td>
                <td className="numeric">{percent(fornecedor.spending_concentration_ratio)}</td>
                <td className="risk">{fornecedor.final_risk ?? '—'}</td>
                <td className="numeric">{percent(fornecedor.active_dependency_ratio)}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
  </div>;
}

export default function CategoryDashboard({ publication, filtros, alterar }: {
  publication: Publication; filtros: URLSearchParams; alterar: AlterarFiltros;
}) {
  const url = apiUrl('category-dashboard', publication.publication_id, filtros, CATEGORY_FILTERS);
  const { estado, repetir } = useQuery<Dashboard>(url);
  const dados = estado.status === 'ready' ? estado.data : null;
  return <>
    <header className="page-heading"><h1>Visão de Categoria</h1>
      <p>Acompanhe a carteira, os pagamentos e os contratos que exigem atenção.</p></header>
    <Filters publication={publication} filtros={filtros} alterar={alterar} anos={dados?.years} />
    {estado.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando indicadores" />}
    {estado.status === 'error' && <Mensagem tipo="error" titulo="Consulta indisponível"
      descricao={estado.message} acao={repetir} />}
    {dados && <>
      <Carteira dados={dados} filtros={filtros} />
      <Ano dados={dados} />
      <div className="chart-grid">
        <section className="card chart-card" aria-labelledby="spending-chart-title">
          <div className="panel-heading">
            <div><h2 id="spending-chart-title">Evolução de gastos</h2><p>Pagamentos mensais em {dados.year}</p></div>
            <span className="panel-total"><Montante valor={dados.spending_total} compacto /></span>
          </div>
          <Chart type="line" title="Evolução de gastos"
            labels={dados.monthly_spending.map((item) => nomeMes.format(new Date(item.month)).replace('.', ''))}
            series={[{ label: 'Pagamentos', color: azul, values: dados.monthly_spending.map(({ amount }) => amount) }]} />
        </section>
        <section className="card chart-card" aria-labelledby="scope-chart-title">
          <div className="panel-heading">
            <div><h2 id="scope-chart-title">Valor por escopo</h2><p>{escopos[dados.scope_level]} · posição acumulada</p></div>
          </div>
          <Chart type="bar" title="Valor por escopo" labels={dados.scopes.map(({ name }) => nomeEscopo(name))}
            series={[
              { label: 'Contratado', color: azul, values: dados.scopes.map(({ contracted_value }) => contracted_value) },
              { label: 'Consumido', color: azulClaro, values: dados.scopes.map(({ paid_value }) => paid_value) },
            ]} />
        </section>
      </div>
      <Treemap titulo="Valor contratado no ano" contexto={`${escopos[dados.annual_treemap.level]} · ${dados.year}`}
        dados={dados.annual_treemap.items.map(item => ({ name: item.name, amount: item.contracted_value }))}
        total={dados.annual.contracted_value} colunaValor="Contratado" vazio="Sem contratações neste recorte." />
      <Comparacao dados={dados} meses={filtros.get('window_months') ?? '12'} alterar={alterar} />
      <Rankings dados={dados} />
    </>}
  </>;
}
