import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useState } from 'react';
import { useQuery } from './api';
import type { Page } from './api';

export function usePagedQuery<T>(url: string, limite: number) {
  const [pagina, definirPagina] = useState({ url, offset: 0 });
  const offset = pagina.url === url ? pagina.offset : 0;
  const query = useQuery<Page<T>>(`${url}&limit=${limite}&offset=${offset}`);
  return { ...query, offset, irPara: (novo: number) => definirPagina({ url, offset: novo }) };
}

export function Pagination({ offset, limit, total, quantidade, irPara }: {
  offset: number; limit: number; total: number; quantidade: number; irPara: (novo: number) => void;
}) {
  if (total <= limit) return null;
  return <div className="pagination">
    <span>{offset + 1}–{offset + quantidade} de {total} registros</span>
    <button type="button" className="icon-button" aria-label="Página anterior" disabled={offset === 0}
      onClick={() => irPara(Math.max(0, offset - limit))}><ChevronLeft size={18} /></button>
    <button type="button" className="icon-button" aria-label="Próxima página" disabled={offset + limit >= total}
      onClick={() => irPara(offset + limit)}><ChevronRight size={18} /></button>
  </div>;
}
