import { Link } from 'react-router-dom';
import { apiUrl, money, nomeEscopo } from './api';
import { PaginatedTable } from './PaginatedTable';
import type { ColunaTabela } from './PaginatedTable';
import { CONTRACT_FILTERS, dataContrato } from './contractsApi';
import type { ContractEvent } from './contractsApi';

export function ContractLink({ chave, nome, filtros, origem, voltarPara }: {
  chave: string; nome: string; filtros: URLSearchParams; origem: string;
  voltarPara?: '/spending' | `/fornecedores/${string}`;
}) {
  return <Link className="contract-link"
    to={{ pathname: `/contratos/${encodeURIComponent(chave)}`, search: filtros.toString(), hash: origem }}
    state={voltarPara ? { voltarPara } : undefined}>
    {nome}
  </Link>;
}

const colunas: ColunaTabela<ContractEvent>[] = [
  { campo: 'amendment_id', titulo: 'Aditamento', celula: evento => evento.amendment_id },
  { campo: 'amendment_type', titulo: 'Tipo',
    celula: evento => evento.amendment_type === 'renovacao' ? 'Renovação'
      : evento.amendment_type ? nomeEscopo(evento.amendment_type) : '—' },
  { campo: 'validity_start_date', titulo: 'Início da vigência', celula: evento => dataContrato(evento.validity_start_date) },
  { campo: 'validity_end_date', titulo: 'Fim da vigência', celula: evento => dataContrato(evento.validity_end_date) },
  { campo: 'amendment_value', titulo: 'Valor do evento', celula: evento => money(evento.amendment_value), numerica: true },
];

export function ContractHistory({ publicationId, filtros, contractKey }: {
  publicationId: string; filtros: URLSearchParams; contractKey?: string;
}) {
  const url = contractKey
    ? apiUrl(`contracts/${encodeURIComponent(contractKey)}/events`, publicationId)
    : apiUrl('contracts/renewals', publicationId, filtros, CONTRACT_FILTERS);
  const campos: ColunaTabela<ContractEvent>[] = contractKey ? colunas : [
    { campo: 'contract_id', titulo: 'Contrato', celula: evento =>
      <ContractLink chave={evento.contract_key} nome={evento.contract_id} filtros={filtros} origem="#renovacoes" /> },
    ...colunas,
  ];
  return <PaginatedTable url={url} nome={contractKey ? 'Histórico de eventos' : 'Renovações e aportes'}
    colunas={campos} identificar={evento => evento.renewal_key} />;
}
