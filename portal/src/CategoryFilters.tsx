import { ChevronDown, FolderTree } from 'lucide-react';
import { CATEGORY_SELECTION_FILTERS, nomeEscopo } from './api';
import type { Category } from './api';
import type { AlterarFiltros } from './Filters';

type CampoSelecao = typeof CATEGORY_SELECTION_FILTERS[number];
type Selecao = Record<CampoSelecao, string[]>;

const titulos: Record<CampoSelecao, string> = {
  category_groups: 'Grupos', category_families: 'Famílias', category_keys: 'Categorias',
};
const escopos = [
  { value: '', label: 'Todos' },
  { value: 'capex_focused', label: 'CAPEX' },
  { value: 'opex_focused', label: 'OPEX' },
];

function chaves(categoria: Category) {
  const macrogrupo = categoria.category_macro_group ?? '';
  const grupo = categoria.category_group ?? '';
  const familia = categoria.category_family ?? '';
  return {
    category_groups: grupo ? `${macrogrupo}/${grupo}` : '',
    category_families: familia ? `${macrogrupo}/${grupo}/${familia}` : '',
    category_keys: categoria.category_key,
  };
}

function opcoes(categorias: Category[], escopo: string) {
  const resultado = {
    category_groups: new Map<string, string>(),
    category_families: new Map<string, string>(),
    category_keys: new Map<string, string>(),
  };
  for (const categoria of categorias) {
    if (escopo && categoria.category_macro_group !== escopo) continue;
    const chave = chaves(categoria);
    const pai = nomeEscopo(categoria.category_macro_group ?? 'nao_classificada');
    const grupo = categoria.category_group ? `${pai} / ${nomeEscopo(categoria.category_group)}` : pai;
    const familia = categoria.category_family ? `${grupo} / ${nomeEscopo(categoria.category_family)}` : grupo;
    if (chave.category_groups) resultado.category_groups.set(chave.category_groups, grupo);
    if (chave.category_families) resultado.category_families.set(chave.category_families, familia);
    resultado.category_keys.set(chave.category_keys, `${familia} / ${categoria.category_name ?? categoria.category_key}`);
  }
  return resultado;
}

function selecaoAtual(categorias: Category[], filtros: URLSearchParams): Selecao {
  const selecao = {
    category_groups: [...new Set(filtros.getAll('category_groups'))],
    category_families: [...new Set(filtros.getAll('category_families'))],
    category_keys: [...new Set(filtros.getAll('category_keys'))],
  };
  if (Object.values(selecao).some(itens => itens.length)) return selecao;

  const macrogrupo = filtros.get('macro_group');
  const grupo = filtros.get('category_group');
  const familia = filtros.get('category_family');
  const categoria = filtros.get('category_key');
  if (!categoria && !familia && !grupo) return selecao;

  const campo = categoria ? 'category_keys' : familia ? 'category_families' : 'category_groups';
  selecao[campo] = [...new Set(categorias.filter(item =>
    (!macrogrupo || item.category_macro_group === macrogrupo)
    && (!grupo || item.category_group === grupo)
    && (!familia || item.category_family === familia)
    && (!categoria || item.category_key === categoria),
  ).map(item => chaves(item)[campo]))];
  return selecao;
}

export function CategoryFilters({ categorias, filtros, alterar, estado }: {
  categorias: Category[];
  filtros: URLSearchParams;
  alterar: AlterarFiltros;
  estado: 'loading' | 'ready' | 'error';
}) {
  const pronto = estado === 'ready';
  const escopo = filtros.get('macro_group') ?? '';
  const disponiveis = opcoes(categorias, escopo);
  const selecao = selecaoAtual(categorias, filtros);
  const quantidade = Object.values(selecao).reduce((soma, itens) => soma + itens.length, 0);

  function atualizar(novoEscopo: string, novasCategorias: Selecao) {
    alterar({
      macro_group: novoEscopo || null, category_group: null, category_family: null, category_key: null,
      category_groups: [...novasCategorias.category_groups].sort(),
      category_families: [...novasCategorias.category_families].sort(),
      category_keys: [...novasCategorias.category_keys].sort(),
    });
  }

  return <>
    <label>
      <span><FolderTree size={14} /> Escopo</span>
      <select value={escopo} disabled={!pronto} onChange={evento => {
        const novo = evento.target.value;
        const compativeis = opcoes(categorias, novo);
        atualizar(novo, {
          category_groups: selecao.category_groups.filter(chave => compativeis.category_groups.has(chave)),
          category_families: selecao.category_families.filter(chave => compativeis.category_families.has(chave)),
          category_keys: selecao.category_keys.filter(chave => compativeis.category_keys.has(chave)),
        });
      }}>
        {escopos.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
        {escopo && !escopos.some(item => item.value === escopo)
          && <option value={escopo} hidden>{nomeEscopo(escopo)}</option>}
      </select>
    </label>
    <details className="category-selection" onKeyDown={evento => {
      if (evento.key !== 'Escape' || !evento.currentTarget.open) return;
      evento.stopPropagation();
      evento.currentTarget.open = false;
      evento.currentTarget.querySelector('summary')?.focus();
    }}>
      <summary>
        <span>Categorias</span><span>{quantidade ? `${quantidade} ${quantidade === 1 ? 'seleção' : 'seleções'}` : 'Todas'}</span>
        <ChevronDown size={14} aria-hidden="true" />
      </summary>
      <div className="category-options">
        {pronto ? CATEGORY_SELECTION_FILTERS.map(campo => disponiveis[campo].size > 0 && (
          <fieldset key={campo}>
            <legend>{titulos[campo]}</legend>
            {[...disponiveis[campo]].sort(([, nomeA], [, nomeB]) => nomeA.localeCompare(nomeB, 'pt-BR'))
              .map(([chave, nome]) => <label key={chave}>
                <input type="checkbox" checked={selecao[campo].includes(chave)} onChange={evento => {
                  const itens = evento.target.checked ? [...selecao[campo], chave]
                    : selecao[campo].filter(item => item !== chave);
                  atualizar(escopo, { ...selecao, [campo]: itens });
                }} />
                {nome}
              </label>)}
          </fieldset>
        )) : <p>{estado === 'loading' ? 'Carregando categorias…' : 'Opções de categoria indisponíveis.'}</p>}
        {pronto && disponiveis.category_keys.size === 0 && <p>Nenhuma categoria neste escopo.</p>}
      </div>
    </details>
  </>;
}
