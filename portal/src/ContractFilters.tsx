import { useState } from 'react';
import type { FormEvent } from 'react';
import { Filters } from './Filters';
import type { AlterarFiltros } from './Filters';
import type { Publication } from './api';
import { CONTRACT_SUMMARY_FILTERS, contractStatuses } from './contractsApi';

function Periodo({ inicio, fim, alterar }: {
  inicio: string; fim: string; alterar: AlterarFiltros;
}) {
  const [erro, definirErro] = useState(false);

  function aplicar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    const campos = new FormData(evento.currentTarget);
    const de = String(campos.get('date_from'));
    const ate = String(campos.get('date_to'));
    if (de > ate) {
      definirErro(true);
      return;
    }
    alterar({ year: null, date_from: de, date_to: ate });
  }

  return <form className="contract-period" onSubmit={aplicar} onChange={() => definirErro(false)}>
    <label><span>Data inicial</span><input name="date_from" type="date" defaultValue={inicio} required /></label>
    <label><span>Data final</span><input name="date_to" type="date" defaultValue={fim} required /></label>
    <button type="submit" className="secondary-button">Aplicar período</button>
    {erro && <p className="filter-error" role="alert">A data inicial deve ser anterior ou igual à data final.</p>}
  </form>;
}

export function ContractFilters({ publication, filtros, alterar, anos }: {
  publication: Publication; filtros: URLSearchParams; alterar: AlterarFiltros; anos: number[];
}) {
  const ano = filtros.get('year') ?? '';
  const inicio = filtros.get('date_from') ?? '';
  const fim = filtros.get('date_to') ?? '';
  const [escolhendoPeriodo, definirEscolhendoPeriodo] = useState(false);
  const personalizado = Boolean(inicio || fim || escolhendoPeriodo);
  const opcoes = [...new Set([ano, ...anos.map(String), publication.as_of_date.slice(0, 4)].filter(Boolean))]
    .sort((a, b) => Number(b) - Number(a));

  return <Filters publication={publication} filtros={filtros} alterar={mudancas => {
    if (mudancas.date_from === null && mudancas.date_to === null) definirEscolhendoPeriodo(false);
    alterar(mudancas);
  }}
    campos={{ escopo: true, fornecedor: true, corte: true }} limpar={CONTRACT_SUMMARY_FILTERS}>
    <label><span>Status do contrato</span>
      <select value={filtros.get('contract_status') ?? ''}
        onChange={evento => alterar({ contract_status: evento.target.value || null })}>
        <option value="">Todos os status</option>
        {Object.entries(contractStatuses).map(([valor, texto]) => <option key={valor} value={valor}>{texto}</option>)}
      </select>
    </label>
    <label><span>Ano de análise</span>
      <select value={personalizado ? 'periodo' : ano} onChange={evento => {
        const valor = evento.target.value;
        definirEscolhendoPeriodo(valor === 'periodo');
        if (valor !== 'periodo') alterar({ year: valor || null, date_from: null, date_to: null });
      }}>
        <option value="">Todo o histórico</option>
        {opcoes.map(valor => <option key={valor} value={valor}>{valor}</option>)}
        <option value="periodo">Período personalizado</option>
      </select>
    </label>
    {personalizado && <Periodo key={`${inicio}/${fim}`} inicio={inicio} fim={fim} alterar={mudancas => {
      definirEscolhendoPeriodo(false);
      alterar(mudancas);
    }} />}
  </Filters>;
}
