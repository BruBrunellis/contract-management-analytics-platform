import { useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Filters } from './Filters';
import type { AlterarFiltros } from './Filters';
import { Mensagem } from './Status';
import { apiUrl, calendar, money, percent, useQuery } from './api';
import type { Page, Publication } from './api';

type Valor = string | number | boolean | null;
type Registro = Record<string, Valor>;
type Coluna = [campo: string, rotulo: string, tipo?: 'money' | 'date' | 'percent'];

interface Aba {
  nome: string;
  api: string;
  colunas: Coluna[];
  data?: boolean;
  categoria?: boolean;
  fornecedor?: boolean;
}

export const DOMINIOS = {
  contratos: {
    nome: 'Contratos',
    abas: [
      { nome: 'Carteira', api: 'contracts', fornecedor: true, categoria: true, data: true,
        colunas: [['contract_name', 'Contrato'], ['supplier_legal_name', 'Fornecedor'],
          ['contract_status', 'Status'], ['validity_end_date', 'Vigência final', 'date'],
          ['total_value', 'Valor total', 'money'], ['balance_value', 'Saldo', 'money']] },
      { nome: 'Renovações', api: 'renewals', fornecedor: true, categoria: true, data: true,
        colunas: [['amendment_id', 'Aditamento'], ['amendment_type', 'Tipo'], ['contract_key', 'Contrato'],
          ['validity_start_date', 'Início da vigência', 'date'], ['amendment_value', 'Valor', 'money']] },
    ],
  },
  spending: {
    nome: 'Spending',
    abas: [
      { nome: 'Pagamentos', api: 'spending', fornecedor: true, categoria: true, data: true,
        colunas: [['payment_id', 'Pagamento'], ['payment_date', 'Data', 'date'],
          ['supplier_legal_name', 'Fornecedor'], ['category_name', 'Categoria'],
          ['payment_value', 'Valor pago', 'money']] },
    ],
  },
  fornecedores: {
    nome: 'Fornecedores',
    abas: [
      { nome: 'Cadastro', api: 'suppliers', fornecedor: true,
        colunas: [['supplier_legal_name', 'Fornecedor'], ['supplier_cnpj', 'CNPJ'], ['company_size', 'Porte'],
          ['economic_group_key', 'Grupo econômico']] },
      { nome: 'Risco', api: 'risks', fornecedor: true, data: true,
        colunas: [['supplier_legal_name', 'Fornecedor'], ['assessment_date', 'Avaliação', 'date'],
          ['homologation_status', 'Homologação'], ['final_risk', 'Risco']] },
      { nome: 'Financeiro', api: 'financials', fornecedor: true, data: true,
        colunas: [['supplier_legal_name', 'Fornecedor'], ['financial_year', 'Exercício'],
          ['gross_revenue', 'Receita', 'money'], ['annualized_contract_value', 'Valor anualizado', 'money'],
          ['financial_dependency_ratio', 'Dependência', 'percent']] },
    ],
  },
  qualidade: {
    nome: 'Qualidade',
    abas: [
      { nome: 'Reconciliação', api: 'quality',
        colunas: [['entity', 'Entidade'], ['status', 'Status'], ['source_row_count', 'Registros da fonte'],
          ['published_row_count', 'Publicados'], ['exception_row_count', 'Exceções'],
          ['match_rate', 'Correspondência', 'percent']] },
      { nome: 'Exceções', api: 'quality/exceptions',
        colunas: [['entity', 'Entidade'], ['business_key', 'Chave'], ['exception_cause', 'Causa'],
          ['source_file', 'Arquivo'], ['source_row_number', 'Linha']] },
    ],
  },
} satisfies Record<string, { nome: string; abas: Aba[] }>;

function celula(valor: Valor, tipo?: Coluna[2]) {
  if (valor === null || valor === undefined) return '—';
  if (tipo === 'money') return money(String(valor));
  if (tipo === 'date') return calendar(String(valor));
  if (tipo === 'percent') return percent(Number(valor));
  if (typeof valor === 'boolean') return valor ? 'Sim' : 'Não';
  return String(valor);
}

function Tabela({ nome, colunas, dados }: { nome: string; colunas: Coluna[]; dados: Registro[] }) {
  return <div className="table-scroll" tabIndex={0} role="region" aria-label={`Tabela de ${nome}`}>
    <table><thead><tr>{colunas.map(([campo, rotulo, tipo]) => (
      <th key={campo} scope="col" className={tipo === 'money' || tipo === 'percent' ? 'numeric' : ''}>{rotulo}</th>
    ))}</tr></thead>
      <tbody>{dados.map((registro, indice) => (
        <tr key={indice}>{colunas.map(([campo, , tipo]) => (
          <td key={campo} className={tipo === 'money' || tipo === 'percent' ? 'numeric' : ''}>
            {celula(registro[campo], tipo)}
          </td>
        ))}</tr>
      ))}</tbody>
    </table>
  </div>;
}

function parametrosDaAba(aba: Aba, filtros: URLSearchParams) {
  const parametros = new URLSearchParams();
  for (const campo of [
    ...(aba.categoria ? ['macro_group', 'category_group', 'category_family', 'category_key'] : []),
    ...(aba.fornecedor ? ['supplier_key', 'economic_group_key'] : []),
  ]) {
    const valor = filtros.get(campo);
    if (valor) parametros.set(campo, valor);
  }
  const ano = filtros.get('year');
  if (ano && aba.data) {
    const anoIso = ano.padStart(4, '0');
    parametros.set('date_from', `${anoIso}-01-01`);
    parametros.set('date_to', `${anoIso}-12-31`);
  }
  return parametros;
}

export function Dominio({ dominio, publication, filtros, alterar }: {
  dominio: keyof typeof DOMINIOS; publication: Publication; filtros: URLSearchParams; alterar: AlterarFiltros;
}) {
  const definicao = DOMINIOS[dominio];
  const [aba, setAba] = useState(0);
  const abaAtual: Aba = definicao.abas[aba];
  const parametros = parametrosDaAba(abaAtual, filtros);
  const chave = `${publication.publication_id}:${abaAtual.api}:${parametros}`;
  const [paginacao, definirPaginacao] = useState({ chave, offset: 0 });
  const offset = paginacao.chave === chave ? paginacao.offset : 0;
  parametros.set('offset', String(offset));
  const url = apiUrl(abaAtual.api, publication.publication_id, parametros, [...parametros.keys()]);
  const { estado, repetir } = useQuery<Page<Registro>>(url);
  return <>
    <header className="page-heading"><h1>{definicao.nome}</h1></header>
    {dominio !== 'qualidade' && <Filters publication={publication} filtros={filtros} alterar={alterar}
      campos={{ escopo: abaAtual.categoria, fornecedor: abaAtual.fornecedor, ano: abaAtual.data }} />}
    <section className="card panel">
      <div className="domain-tabs" aria-label="Consultas">
        {definicao.abas.map((item, indice) => (
          <button className={aba === indice ? 'current' : ''} key={item.nome} type="button"
            aria-pressed={aba === indice} onClick={() => setAba(indice)}>{item.nome}</button>
        ))}
      </div>
      {estado.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando registros" />}
      {estado.status === 'error' && <Mensagem tipo="error" titulo="Consulta indisponível" descricao={estado.message}
        acao={repetir} />}
      {estado.status === 'ready' && (estado.data.items.length ? <>
        <Tabela nome={abaAtual.nome} dados={estado.data.items} colunas={abaAtual.colunas} />
        <div className="pagination">
          <span>{offset + 1}–{offset + estado.data.items.length} de {estado.data.total} registros</span>
          <button type="button" className="icon-button" aria-label="Página anterior" disabled={offset === 0}
            onClick={() => definirPaginacao({ chave, offset: Math.max(0, offset - estado.data.limit) })}>
            <ChevronLeft size={18} />
          </button>
          <button type="button" className="icon-button" aria-label="Próxima página"
            disabled={offset + estado.data.limit >= estado.data.total}
            onClick={() => definirPaginacao({ chave, offset: offset + estado.data.limit })}>
            <ChevronRight size={18} />
          </button>
        </div>
      </> : <Mensagem tipo="empty" titulo="Nenhum registro neste recorte" />)}
    </section>
  </>;
}

export function Execucoes() {
  const { estado, repetir } = useQuery<Registro[]>('/api/jobs');
  return <>
    <header className="page-heading"><h1>Dados e execuções</h1><p>Histórico de processamento no catálogo local.</p></header>
    <section className="card panel">
      <div className="panel-heading"><h2>Histórico de jobs</h2></div>
      {estado.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando execuções" />}
      {estado.status === 'error' && <Mensagem tipo="error" titulo="Histórico indisponível" descricao={estado.message}
        acao={repetir} />}
      {estado.status === 'ready' && (estado.data.length ? (
        <Tabela nome="execuções" dados={estado.data} colunas={[
          ['job_id', 'Job'], ['operation', 'Operação'], ['stage', 'Etapa'], ['status', 'Status'], ['queued_at', 'Enfileirado em', 'date'],
        ]} />
      ) : <Mensagem tipo="empty" titulo="Nenhuma execução registrada" />)}
    </section>
  </>;
}
