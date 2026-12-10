import type { Publication } from './api';
import { CONTRACT_SUMMARY_FILTERS, contractStatuses } from './contractsApi';
import type { AlterarFiltros } from './Filters';
import { PeriodFilters } from './PeriodFilters';

export function ContractFilters({ publication, filtros, alterar, anos }: {
  publication: Publication; filtros: URLSearchParams; alterar: AlterarFiltros; anos: number[];
}) {
  return <PeriodFilters publication={publication} filtros={filtros} alterar={alterar}
    anos={[Number(publication.as_of_date.slice(0, 4)), ...anos]} corte limpar={CONTRACT_SUMMARY_FILTERS}>
    <label><span>Status do contrato</span>
      <select value={filtros.get('contract_status') ?? ''}
        onChange={evento => alterar({ contract_status: evento.target.value || null })}>
        <option value="">Todos os status</option>
        {Object.entries(contractStatuses).map(([valor, texto]) => <option key={valor} value={valor}>{texto}</option>)}
      </select>
    </label>
  </PeriodFilters>;
}
