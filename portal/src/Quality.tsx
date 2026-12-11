import { useState } from 'react';
import { Link, useLocation, useParams } from 'react-router-dom';
import { calendar, integer, money, percent, useQuery } from './api';
import type { Money } from './api';
import { PaginatedTable } from './PaginatedTable';
import type { ColunaTabela } from './PaginatedTable';
import { Mensagem } from './Status';

type Camada = 'staging' | 'curated';
type Estado = 'approved' | 'failed';

interface Entidade {
  layer: Camada;
  entity: string;
}

interface Resumo {
  scenario_id: string;
  source_snapshot_id: string;
  pipeline_run_id: string;
  quality_passed: boolean;
  entities: Entidade[];
}

interface Controle extends Entidade {
  reconciliation_type: 'direct' | 'derived';
  source_table: string;
  target_table: string;
  status: Estado;
  failure_reasons: string | null;
  source_row_count: number | null;
  published_row_count: number | null;
  exception_row_count: number | null;
  row_count_delta: number | null;
  match_rate: number | null;
  min_match_rate: number | null;
  source_monetary_total: Money;
  target_monetary_total: Money;
  exception_monetary_total: Money;
  monetary_delta: Money;
  financial_tolerance: Money;
}

interface Excecao extends Entidade {
  business_key_type: string | null;
  business_key: string | null;
  exception_cause: string | null;
  exception_file: string | null;
  source_file: string | null;
  source_row_number: number | null;
  source_batch_id: string | null;
  load_date: string | null;
}

const camadas: Record<Camada, string> = { staging: 'RAW → STAGING', curated: 'STAGING → CURATED' };
const estados: Record<Estado, string> = { approved: 'Aprovado', failed: 'Reprovado' };
const contagem = (valor: number | null) => valor === null ? '—' : integer(valor);
const urlFiltrada = (caminho: string, parametros: URLSearchParams) =>
  parametros.size ? `${caminho}?${parametros}` : caminho;

const controles: ColunaTabela<Controle>[] = [
  { campo: 'entity', titulo: 'Entidade', celula: item => <code>{item.entity}</code> },
  { campo: 'layer', titulo: 'Controle', celula: item => <>
    {item.reconciliation_type === 'derived' ? 'Invariante CURATED' : camadas[item.layer]}
    <small>{item.source_table} → {item.target_table}</small>
  </> },
  { campo: 'source_row_count', titulo: 'Origem', numerica: true, celula: item => contagem(item.source_row_count) },
  { campo: 'published_row_count', titulo: 'Destino', numerica: true, celula: item => contagem(item.published_row_count) },
  { campo: 'exception_row_count', titulo: 'Exceções', numerica: true, celula: item => contagem(item.exception_row_count) },
  { campo: 'row_count_delta', titulo: 'Delta', numerica: true, celula: item => contagem(item.row_count_delta) },
  { campo: 'match_rate', titulo: 'Match rate', numerica: true, celula: item => <>
    {percent(item.match_rate)}
    {item.min_match_rate !== null && <small>Mín. {percent(item.min_match_rate)}</small>}
  </> },
  { campo: 'monetary_delta', titulo: 'Delta monetário', numerica: true,
    celula: item => item.monetary_delta === null ? '—' : <details>
      <summary>{money(item.monetary_delta)}</summary>
      <dl className="quality-amounts">
        <div><dt>Origem</dt><dd>{money(item.source_monetary_total)}</dd></div>
        <div><dt>Destino</dt><dd>{money(item.target_monetary_total)}</dd></div>
        <div><dt>Exceções</dt><dd>{money(item.exception_monetary_total)}</dd></div>
        <div><dt>Tolerância</dt><dd>{money(item.financial_tolerance)}</dd></div>
      </dl>
    </details> },
  { campo: 'status', titulo: 'Status', celula: item => <>
    <strong className={`quality-${item.status}`}>{estados[item.status]}</strong>
    {item.failure_reasons && <small>{item.failure_reasons}</small>}
  </> },
];

const excecoes: ColunaTabela<Excecao>[] = [
  { campo: 'entity', titulo: 'Entidade', celula: item => <code>{item.entity}</code> },
  { campo: 'layer', titulo: 'Controle', celula: item => camadas[item.layer] },
  { campo: 'business_key', titulo: 'Chave', celula: item => <>
    <code>{item.business_key || '—'}</code><small>{item.business_key_type}</small>
  </> },
  { campo: 'exception_cause', titulo: 'Causa', celula: item => item.exception_cause ?? '—' },
  { campo: 'source_file', titulo: 'Arquivo RAW', celula: item => <code>{item.source_file ?? '—'}</code> },
  { campo: 'source_row_number', titulo: 'Linha RAW', numerica: true, celula: item => contagem(item.source_row_number) },
  { campo: 'load_date', titulo: 'Carga', celula: item => item.load_date ? calendar(item.load_date) : '—' },
  { campo: 'exception_file', titulo: 'Evidência', celula: item => <code>{item.exception_file ?? '—'}</code> },
];

function Investigacao({ caminho, publicationId, jobId, resumo }: {
  caminho: string; publicationId?: string; jobId?: string; resumo: Resumo;
}) {
  const [camada, setCamada] = useState<Camada | ''>('');
  const [entidade, setEntidade] = useState('');
  const [status, setStatus] = useState('');
  const [busca, setBusca] = useState('');
  const opcoes = resumo.entities.filter(item => !camada || item.layer === camada);
  const entidades = [...new Set(opcoes.map(item => item.entity))].sort();
  const controlesParams = new URLSearchParams();
  if (publicationId) controlesParams.set('publication_id', publicationId);
  if (camada) controlesParams.set('layer', camada);
  if (entidade) controlesParams.set('entity', entidade);
  const excecoesParams = new URLSearchParams(controlesParams);
  if (status) controlesParams.set('status', status);
  if (busca.trim()) excecoesParams.set('q', busca.trim());

  return <>
    <section className="card operation-panel" aria-labelledby="quality-gate">
      <h2 id="quality-gate">Gate de qualidade</h2>
      <dl className="operation-facts">
        <div><dt>Status</dt><dd className={resumo.quality_passed ? 'quality-approved' : 'quality-failed'}>
          {resumo.quality_passed ? 'Aprovado' : 'Reprovado'}
        </dd></div>
        <div><dt>Origem da consulta</dt><dd>{jobId ? 'Evidências do job' : 'Publicação aprovada'}</dd></div>
        <div><dt>Cenário</dt><dd>{resumo.scenario_id}</dd></div>
        <div><dt>Snapshot</dt><dd><code>{resumo.source_snapshot_id}</code></dd></div>
        <div><dt>Execução ETL</dt><dd><code>{resumo.pipeline_run_id}</code></dd></div>
        {jobId && <div><dt>Job</dt><dd><code>{jobId}</code></dd></div>}
      </dl>
      {!resumo.entities.some(item => item.layer === 'staging') &&
        <p className="operation-note">Esta execução registrou controles CURATED. A cobertura RAW → STAGING está indisponível.</p>}
    </section>
    <section className="card operation-panel" aria-labelledby="quality-filters">
      <h2 id="quality-filters">Filtros de qualidade</h2>
      <div className="operation-fields">
        <label>Camada
          <select value={camada} onChange={evento => {
            const selecionada = evento.target.value as Camada | '';
            setCamada(selecionada);
            if (selecionada && !resumo.entities.some(item => item.layer === selecionada && item.entity === entidade)) {
              setEntidade('');
            }
          }}>
            <option value="">Todas as camadas</option>
            {Object.entries(camadas).filter(([valor]) => resumo.entities.some(item => item.layer === valor))
              .map(([valor, rotulo]) => <option key={valor} value={valor}>{rotulo}</option>)}
          </select>
        </label>
        <label>Entidade
          <select value={entidade} onChange={evento => setEntidade(evento.target.value)}>
            <option value="">Todas as entidades</option>
            {entidades.map(item => <option key={item}>{item}</option>)}
          </select>
        </label>
      </div>
    </section>
    <section className="card operation-panel quality-panel" aria-labelledby="quality-controls">
      <h2 id="quality-controls">Reconciliações</h2>
      <label>Status do controle
        <select value={status} onChange={evento => setStatus(evento.target.value)}>
          <option value="">Todos os status</option>
          {Object.entries(estados).map(([valor, rotulo]) => <option key={valor} value={valor}>{rotulo}</option>)}
        </select>
      </label>
      <details className="operation-note">
        <summary>Como o match rate é calculado</summary>
        <p>RAW → STAGING usa linhas aceitas sobre linhas RAW. STAGING → CURATED usa linhas publicadas sobre linhas elegíveis em staging.
          Invariantes usam chaves esperadas encontradas sobre chaves esperadas distintas. Uma origem vazia tem match rate de 100%.</p>
      </details>
      <PaginatedTable url={urlFiltrada(caminho, controlesParams)} nome="reconciliações" colunas={controles}
        identificar={item => `${item.layer}/${item.entity}/${item.reconciliation_type}`} />
    </section>
    <section className="card operation-panel quality-panel" aria-labelledby="quality-exceptions">
      <h2 id="quality-exceptions">Exceções</h2>
      <label>Buscar por chave, causa ou arquivo
        <input type="search" value={busca} maxLength={120} onChange={evento => setBusca(evento.target.value)} />
      </label>
      <PaginatedTable url={urlFiltrada(`${caminho}/exceptions`, excecoesParams)} nome="exceções" colunas={excecoes}
        identificar={item => JSON.stringify([item.layer, item.entity, item.source_file, item.source_row_number,
          item.business_key, item.exception_cause, item.exception_file])}
        resumo={total => <div className="kpi-card quality-exception-count" role="status">
          <h3>Exceções no recorte</h3><strong>{integer(total)}</strong>
        </div>}
        vazio="Nenhuma exceção neste recorte" />
    </section>
  </>;
}

export function Quality({ publicationId, jobId }: { publicationId?: string; jobId?: string }) {
  const { search } = useLocation();
  const caminho = jobId ? `/api/jobs/${encodeURIComponent(jobId)}/quality` : '/api/quality';
  const sufixo = publicationId ? `?${new URLSearchParams({ publication_id: publicationId })}` : '';
  const chave = `${caminho}/summary${sufixo}`;
  const { estado, repetir } = useQuery<Resumo>(chave);
  return <>
    <header className="page-heading"><h1>{jobId ? 'Qualidade da execução' : 'Qualidade'}</h1>
      {jobId && <Link to={{ pathname: '/dados-e-execucoes', search }}>Dados e execuções</Link>}
    </header>
    {estado.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando evidências de qualidade" />}
    {estado.status === 'error' && <Mensagem tipo="error" titulo="Evidências indisponíveis"
      descricao={estado.message} acao={repetir} />}
    {estado.status === 'ready' && <Investigacao key={chave} caminho={caminho}
      publicationId={publicationId} jobId={jobId} resumo={estado.data} />}
  </>;
}

export function QualityJob() {
  const { jobId } = useParams();
  return <Quality jobId={jobId} />;
}
