import { Building2, CalendarDays, SlidersHorizontal } from 'lucide-react';
import type { ReactNode } from 'react';
import { apiUrl, CATEGORY_FILTERS, useCollection } from './api';
import type { Category, Publication, Supplier } from './api';
import { CategoryFilters } from './CategoryFilters';

export type AlterarFiltros = (alteracoes: Record<string, string | readonly string[] | null>) => void;
const campoFornecedor = ['supplier_key', 'economic_group_key'] as const;

interface Campos {
  escopo?: boolean;
  fornecedor?: boolean;
  ano?: boolean;
  corte?: boolean;
}

export function Filters({ publication, filtros, alterar, anos,
  campos = { escopo: true, fornecedor: true, ano: true, corte: true },
  limpar = CATEGORY_FILTERS, children }: {
  publication: Publication;
  filtros: URLSearchParams;
  alterar: AlterarFiltros;
  anos?: number[];
  campos?: Campos;
  limpar?: readonly string[];
  children?: ReactNode;
}) {
  const id = publication.publication_id;
  const categorias = useCollection<Category>(campos.escopo ? apiUrl('categories', id) : null);
  const fornecedores = useCollection<Supplier>(campos.fornecedor ? apiUrl('suppliers', id) : null);
  const listaCategorias = categorias.estado.status === 'ready' ? categorias.estado.data : [];
  const listaFornecedores = fornecedores.estado.status === 'ready' ? fornecedores.estado.data : [];
  const grupos = Array.from(new Set(listaFornecedores.flatMap(({ economic_group_key }) =>
    economic_group_key ? [economic_group_key] : []))).sort();
  const fornecedoresSelecionados = campoFornecedor.find((campo) => filtros.get(campo));
  const fornecedorAtivo = fornecedoresSelecionados
    ? `${fornecedoresSelecionados}=${filtros.get(fornecedoresSelecionados)}` : '';
  const anoReferencia = Number(publication.as_of_date.slice(0, 4));
  const anoSelecionado = filtros.get('year') ?? String(anoReferencia);
  const anosDisponiveis = String(anoSelecionado) === String(anoReferencia)
    ? (anos ?? [anoReferencia]) : Array.from(new Set([Number(anoSelecionado), ...(anos ?? [anoReferencia])]));
  const temFiltros = limpar.some((key) => filtros.has(key));
  const erro = [categorias, fornecedores].find(({ estado }) => estado.status === 'error');

  return (
    <section className="filter-card" aria-labelledby="filters-title">
      <div className="filter-heading">
        <h2 id="filters-title"><SlidersHorizontal size={17} /> Filtros</h2>
        <button className="text-button" type="button" disabled={!temFiltros}
          onClick={() => alterar(Object.fromEntries(limpar.map((campo) => [campo, null])))}>
          Limpar filtros
        </button>
      </div>
      <div className={`filter-fields${campos.escopo ? ' with-category-selection' : ''}`}>
        {campos.escopo && <CategoryFilters categorias={listaCategorias} filtros={filtros} alterar={alterar}
          estado={categorias.estado.status} />}
        {campos.fornecedor && <label>
          <span><Building2 size={14} /> Fornecedor ou grupo</span>
          <select value={fornecedorAtivo} onChange={(evento) => {
            const [tipo, valor] = evento.target.value.split('=');
            alterar({ supplier_key: tipo === 'supplier_key' ? valor : null,
              economic_group_key: tipo === 'economic_group_key' ? valor : null });
          }}>
            <option value="">Todos os fornecedores</option>
            {fornecedoresSelecionados && !listaFornecedores.some((item) =>
              item[fornecedoresSelecionados] === filtros.get(fornecedoresSelecionados)) && (
              <option value={fornecedorAtivo}>{filtros.get(fornecedoresSelecionados)}</option>
            )}
            <optgroup label="Fornecedores">{listaFornecedores.map((item) => (
              <option key={item.supplier_key} value={`supplier_key=${item.supplier_key}`}>
                {item.supplier_legal_name ?? item.supplier_key}
              </option>
            ))}</optgroup>
            <optgroup label="Grupos econômicos">{grupos.map((grupo) => (
              <option key={grupo} value={`economic_group_key=${grupo}`}>{grupo}</option>
            ))}</optgroup>
          </select>
        </label>}
        {campos.ano && <label>
          <span><CalendarDays size={14} /> Ano de análise</span>
          {campos.corte ? (
            <select value={anoSelecionado} onChange={(evento) => alterar({ year: evento.target.value })}>
              {anosDisponiveis.map((ano) => <option key={ano} value={ano}>{ano}</option>)}
            </select>
          ) : <input type="number" min={1} max={9999} placeholder="Todos os anos"
            key={filtros.get('year') ?? 'todos'} defaultValue={filtros.get('year') ?? ''}
            onBlur={(evento) => {
              if (evento.target.validity.valid) alterar({ year: evento.target.value || null });
            }}
            onKeyDown={(evento) => { if (evento.key === 'Enter') evento.currentTarget.blur(); }} />}
        </label>}
        {campos.corte && <label className="filter-cutoff">
          <span><CalendarDays size={14} /> Data de corte da carteira</span>
          <input type="date" max={publication.as_of_date} value={filtros.get('cutoff_date') ?? publication.as_of_date}
            onChange={(evento) => alterar({ cutoff_date: evento.target.value || null })} />
        </label>}
        {children}
      </div>
      {erro && <p className="filter-error" role="status">Não foi possível carregar as opções de filtro.{' '}
        <button type="button" className="text-button" onClick={() => erro.repetir()}>Tentar novamente</button>
      </p>}
    </section>
  );
}
