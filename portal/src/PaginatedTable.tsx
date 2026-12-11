import type { ReactNode } from 'react';
import { Mensagem } from './Status';
import { Pagination, usePagedQuery } from './Pagination';

export interface ColunaTabela<T> {
  campo: string;
  titulo: string;
  celula: (item: T) => ReactNode;
  numerica?: boolean;
}

export function PaginatedTable<T>({ url, nome, colunas, identificar, limite = 10, resumo, vazio }: {
  url: string; nome: string; colunas: ColunaTabela<T>[]; identificar: (item: T) => string; limite?: number;
  resumo?: (total: number) => ReactNode;
  vazio?: string;
}) {
  const { estado, repetir, offset, irPara } = usePagedQuery<T>(url, limite);
  if (estado.status === 'loading') return <Mensagem tipo="loading" titulo="Carregando registros" />;
  if (estado.status === 'error') return <Mensagem tipo="error" titulo="Consulta indisponível"
    descricao={estado.message} acao={repetir} />;
  const pagina = estado.data;
  const cabecalho = resumo?.(pagina.total);
  if (!pagina.items.length) return <>
    {cabecalho}
    <Mensagem tipo="empty" titulo={vazio ?? 'Nenhum registro neste recorte'} />
  </>;
  return <>
    {cabecalho}
    <div className="table-scroll paginated-table" tabIndex={0} role="region" aria-label={`Tabela de ${nome}`}>
      <table>
        <caption className="sr-only">{nome}</caption>
        <thead><tr>{colunas.map(coluna => <th key={coluna.campo} scope="col"
          className={coluna.numerica ? 'numeric' : undefined}>{coluna.titulo}</th>)}</tr></thead>
        <tbody>{pagina.items.map(item => <tr key={identificar(item)}>
          {colunas.map((coluna, indice) => indice === 0 ? <th key={coluna.campo} scope="row">{coluna.celula(item)}</th>
            : <td key={coluna.campo} className={coluna.numerica ? 'numeric' : undefined}>{coluna.celula(item)}</td>)}
        </tr>)}</tbody>
      </table>
    </div>
    <Pagination offset={offset} limit={pagina.limit} total={pagina.total} quantidade={pagina.items.length} irPara={irPara} />
  </>;
}
