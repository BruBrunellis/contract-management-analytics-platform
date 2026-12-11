import { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { calendar, integer, nomeEscopo, useQuery } from './api';
import type { Publication } from './api';
import { OperationForm } from './OperationForm';
import { Mensagem } from './Status';
import { jobStatusLabels, operationLabels, snapshotUrl, useJobSubmission } from './operationsApi';
import type { Diagnostics, JobSummary, Scenario, Snapshot } from './operationsApi';
import { jobIsFinished, useJob } from './jobQueries';
import type { JobDetail } from './jobQueries';

const estadosSnapshot: Record<Snapshot['status'], string> = {
  unprocessed: 'RAW pendente', quality_failed: 'Falha na qualidade',
  processed: 'Processado sem publicação', published: 'Publicado',
};
const estadosWorker: Record<Diagnostics['worker'], string> = {
  disabled: 'Desativado neste servidor', running: 'Disponível', stopped: 'Indisponível',
};
const nomesOperacao: Record<string, string> = {
  ...operationLabels, create: operationLabels.create_raw,
  operate_platform: 'Operação de dados', update_raw: 'Atualizar apenas RAW',
  generate_raw: 'Gerar RAW', run_etl: 'Executar etapas', run_pipeline: 'Pipeline completo',
  build_analytics: 'Publicar análise', import: 'Importar dados',
};
const nomesEtapa: Record<string, string> = {
  check_scenario: 'Verificar cenário', generate_raw: 'Gerar RAW', update_raw: 'Atualizar RAW',
  plan_etl: 'Planejar ETL', quality: 'Validar qualidade',
  build_analytics: 'Construir publicação', promote_analytics: 'Promover publicação',
};
const nomeEtapa = (stage: string) => nomesEtapa[stage] ?? nomeEscopo(stage);
const horarios = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' });
const horario = (value: string) => horarios.format(new Date(value));

function Contagens({ snapshot }: { snapshot: Snapshot }) {
  return <dl className="operation-facts" aria-label="Contagens RAW">
    {Object.entries(snapshot.row_counts).map(([name, count]) => <div key={name}>
      <dt>{nomeEscopo(name)}</dt><dd>{count === null ? '—' : integer(count)}</dd>
    </div>)}
  </dl>;
}

function Diagnostico({ data }: { data: Diagnostics }) {
  return <dl className="operation-facts">
    <div><dt>Executor</dt><dd>{estadosWorker[data.worker]}</dd></div>
    <div><dt>Catálogo</dt><dd>{data.catalog_error ? 'Erro ao ler publicação' : data.catalog_exists ? 'Disponível' : 'Ainda vazio'}</dd></div>
    <div><dt>Raiz de dados</dt><dd>{data.data_root_exists ? 'Existente' : 'Ainda não criada'} · {data.data_root_writable ? 'Gravável' : 'Sem escrita'}</dd></div>
    <div><dt>Ambiente</dt><dd>{data.platform} · Python {data.python}</dd></div>
    <div><dt>Fuso horário</dt><dd>{data.timezone}</dd></div>
    <div><dt>Consultas SQL</dt><dd>{integer(data.analytics_sql_files)}</dd></div>
    {Object.entries(data.packages).map(([name, version]) => <div key={name}>
      <dt>{name}</dt><dd>{version ?? 'Não instalado'}</dd>
    </div>)}
  </dl>;
}

function texto(value: unknown) {
  return typeof value === 'string' ? value : undefined;
}

function Progresso({ job, openPublication }: { job: JobDetail; openPublication: (publication: Publication) => void }) {
  const { search } = useLocation();
  const scenario = texto(job.outputs.scenario_id) ?? texto(job.inputs.scenario_id);
  const snapshotId = texto(job.outputs.snapshot_id) ?? texto(job.inputs.snapshot_id);
  const snapshots = useQuery<Snapshot[]>(scenario && snapshotId ? snapshotUrl(scenario) : null);
  const snapshot = snapshots.estado.status === 'ready'
    ? snapshots.estado.data.find(item => item.snapshot_id === snapshotId) : undefined;
  const publicationId = job.status === 'succeeded' ? texto(job.outputs.publication_id) : undefined;
  const publication = useQuery<Publication>(
    publicationId ? `/api/publications/${encodeURIComponent(publicationId)}` : null,
  );
  const action = texto(job.parameters.action) ?? job.operation;

  return <>
    <div className="operation-current" role="status" aria-label="Estado da execução">
      <strong>{jobStatusLabels[job.status]}</strong>
      {job.stage && <p>{jobIsFinished(job) ? 'Última etapa' : 'Etapa atual'} · {nomeEtapa(job.stage)}</p>}
    </div>
    <dl className="operation-facts">
      <div><dt>Operação</dt><dd>{nomesOperacao[action] ?? action}</dd></div>
      <div><dt>ID da execução</dt><dd><code>{job.job_id}</code></dd></div>
      <div><dt>Enfileirada em</dt><dd>{horario(job.queued_at)}</dd></div>
      {job.started_at && <div><dt>Iniciada em</dt><dd>{horario(job.started_at)}</dd></div>}
      {job.finished_at && <div><dt>Finalizada em</dt><dd>{horario(job.finished_at)}</dd></div>}
      {scenario && <div><dt>Cenário da execução</dt><dd>{scenario}</dd></div>}
      {snapshotId && <div><dt>Snapshot da execução</dt><dd><code>{snapshotId}</code></dd></div>}
    </dl>
    {job.error && <Mensagem tipo="error" titulo={job.status === 'interrupted' ? 'A execução foi interrompida'
      : 'A execução falhou'} descricao={job.error.message} />}
    {job.status === 'failed' && job.error?.type === 'CuratedQualityError' && texto(job.outputs.etl_manifest_path) &&
      <Link to={{ pathname: `/qualidade/execucoes/${encodeURIComponent(job.job_id)}`, search }}>
        Investigar qualidade da execução
      </Link>}
    {job.steps.length > 0 && <ol className="job-steps" aria-label="Etapas registradas">
      {job.steps.map((step, index) => <li key={`${step.stage}-${index}`}>
        <strong>{nomeEtapa(step.stage)}</strong>
        <span>{jobStatusLabels[step.status]}{step.action === 'reuse' && ' · Reuso'}</span>
        <p>{horario(step.started_at)}{step.finished_at && ` – ${horario(step.finished_at)}`}</p>
        {Object.keys(step.artifacts).length > 0 && <details open={step.status === 'failed' || undefined}>
          <summary>Evidências</summary>
          <ul>
            {Object.entries(step.artifacts).map(([name, path]) => <li key={name}><code>{path}</code></li>)}
          </ul>
        </details>}
      </li>)}
    </ol>}
    {snapshot && <><h3>Contagens RAW do snapshot</h3><Contagens snapshot={snapshot} /></>}
    {publicationId && publication.estado.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando publicação aprovada" />}
    {publicationId && publication.estado.status === 'error' && <Mensagem tipo="error"
      titulo="Publicação aprovada indisponível" descricao={publication.estado.message} acao={publication.repetir} />}
    {publication.estado.status === 'ready' && <div className="operation-current">
      <strong>Nova publicação aprovada</strong>
      <p>{publication.estado.data.scenario_id} · {calendar(publication.estado.data.as_of_date)}</p>
      <button className="primary-button" type="button" onClick={() => {
        if (publication.estado.status === 'ready') openPublication(publication.estado.data);
      }}>Abrir publicação</button>
    </div>}
  </>;
}

export function Execucoes({ activePublication, token, setToken, refreshPublications, openPublication }: {
  activePublication: Publication | undefined;
  token: string;
  setToken: (value: string) => void;
  refreshPublications: () => void;
  openPublication: (publication: Publication) => void;
}) {
  const [scenario, setScenario] = useState('');
  const [snapshotId, setSnapshotId] = useState('');
  const submission = useJobSubmission(token);
  const scenarios = useQuery<Scenario[]>('/api/scenarios');
  const knownScenarios = scenarios.estado.status === 'ready' ? scenarios.estado.data : [];
  const selectedScenario = scenario || activePublication?.scenario_id || knownScenarios[0]?.scenario_id || '';
  const snapshots = useQuery<Snapshot[]>(selectedScenario ? snapshotUrl(selectedScenario) : null);
  const knownSnapshots = snapshots.estado.status === 'ready' ? snapshots.estado.data : [];
  const snapshot = knownSnapshots.find(item => item.snapshot_id === snapshotId) ?? knownSnapshots[0];
  const pendingSnapshots = knownSnapshots.filter(item => item.status !== 'published');
  const history = useQuery<JobSummary[]>('/api/jobs');
  const diagnostics = useQuery<Diagnostics>('/api/operations/diagnostics');
  const refreshHistory = history.repetir;
  const refreshScenarios = scenarios.repetir;
  const refreshSnapshots = snapshots.repetir;
  const refreshDiagnostics = diagnostics.repetir;
  const latestJob = submission.receipt?.jobId;
  const [inspected, setInspected] = useState<{ jobId: string; after?: string }>();
  const detail = useRef<HTMLElement>(null);
  const jobId = inspected && inspected.after === latestJob ? inspected.jobId : latestJob;
  const result = useJob(jobId);
  const job = result?.job;
  const finishedId = job && jobIsFinished(job) ? job.job_id : undefined;

  useEffect(() => {
    if (latestJob) refreshHistory();
  }, [latestJob, refreshHistory]);

  useEffect(() => {
    if (!finishedId) return;
    refreshHistory();
    refreshScenarios();
    refreshSnapshots();
    refreshDiagnostics();
    refreshPublications();
  }, [finishedId, refreshHistory, refreshScenarios, refreshSnapshots, refreshDiagnostics, refreshPublications]);

  return <>
    <header className="page-heading"><h1>Dados e execuções</h1></header>
    <div className="operations-layout">
      <section className="card operation-panel">
        <h2>Cenários e snapshots</h2>
        {activePublication ? <div className="operation-current">
          <strong>Publicação ativa</strong>
          <p>{activePublication.scenario_id} · {calendar(activePublication.as_of_date)}</p>
          <code>{activePublication.publication_id}</code>
        </div> : <p className="operation-note">Nenhuma publicação ativa.</p>}
        {scenarios.estado.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando cenários" />}
        {scenarios.estado.status === 'error' && <Mensagem tipo="error" titulo="Cenários indisponíveis"
          descricao={scenarios.estado.message} acao={scenarios.repetir} />}
        {scenarios.estado.status === 'ready' && (knownScenarios.length ? <label>Cenário
          <select value={selectedScenario} onChange={event => {
            setScenario(event.target.value);
            setSnapshotId('');
          }}>
            {knownScenarios.map(item => <option key={item.scenario_id}>{item.scenario_id}</option>)}
          </select>
        </label> : <p className="operation-note">Crie um cenário para começar.</p>)}
        {selectedScenario && <>
          {snapshots.estado.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando snapshots" />}
          {snapshots.estado.status === 'error' && <Mensagem tipo="error" titulo="Snapshots indisponíveis"
            descricao={snapshots.estado.message} acao={snapshots.repetir} />}
          {snapshot && <>
            <label>Snapshot
              <select value={snapshot.snapshot_id} onChange={event => setSnapshotId(event.target.value)}>
                {knownSnapshots.map(item => <option key={item.snapshot_id} value={item.snapshot_id}>
                  {calendar(item.as_of_date)} · {estadosSnapshot[item.status]} · {item.snapshot_id}
                </option>)}
              </select>
            </label>
            <p className="operation-note">{integer(pendingSnapshots.length)} sem publicação aprovada neste cenário</p>
            <dl className="operation-facts">
              <div><dt>Data de referência</dt><dd>{calendar(snapshot.as_of_date)}</dd></div>
              <div><dt>Estado</dt><dd>{estadosSnapshot[snapshot.status]}</dd></div>
              <div><dt>Seed</dt><dd>{snapshot.seed ?? '—'}</dd></div>
              {snapshot.publication_id && <div>
                <dt>Publicação aprovada</dt><dd><code>{snapshot.publication_id}</code></dd>
              </div>}
            </dl>
            <h3>Contagens RAW</h3>
            <Contagens snapshot={snapshot} />
          </>}
        </>}
      </section>
      <section className="card operation-panel">
        <h2>Executar operação</h2>
        <label>Token local de operação
          <input type="password" value={token} autoComplete="off" onChange={event => setToken(event.target.value)} />
        </label>
        <p className="operation-note">Use o token exibido no terminal ou configurado ao iniciar o portal local.</p>
        {submission.error && <Mensagem tipo="error" titulo="Submissão não confirmada" descricao={submission.error} />}
        {submission.pending && <div className="operation-current" role="status">
          <p>{submission.busy ? 'Confirmando submissão…' : 'Há uma submissão aguardando confirmação.'}</p>
          {!submission.busy && <button type="button" className="secondary-button"
            onClick={() => void submission.submit()}>Retomar submissão</button>}
        </div>}
        <OperationForm snapshot={snapshot} token={token} submit={submission.submit}
          blocked={submission.pending !== null || submission.busy} />
      </section>
    </div>
    {jobId && <section className="card operation-panel" ref={detail} tabIndex={-1}
      aria-labelledby="execution-heading">
      <h2 id="execution-heading">Detalhe da execução</h2>
      {result?.error && <Mensagem tipo="error" titulo="Progresso indisponível" descricao={result.error} />}
      {!job && !result?.error && <Mensagem tipo="loading" titulo="Carregando execução" />}
      {job && <Progresso job={job} openPublication={openPublication} />}
    </section>}
    <section className="card operation-panel">
      <h2>Histórico de execuções</h2>
      {history.estado.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando execuções" />}
      {history.estado.status === 'error' && <Mensagem tipo="error" titulo="Histórico indisponível"
        descricao={history.estado.message} acao={history.repetir} />}
      {history.estado.status === 'ready' && (history.estado.data.length ? (
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Histórico de execuções">
          <table><thead><tr>
            <th scope="col">Execução</th><th scope="col">Operação</th><th scope="col">Etapa</th>
            <th scope="col">Estado</th><th scope="col">Enfileirada em</th>
          </tr></thead><tbody>
            {history.estado.data.map(job => <tr key={job.job_id}>
              <td><button className="text-button" type="button" aria-pressed={jobId === job.job_id}
                aria-label={`Consultar execução ${job.job_id}`} title={job.job_id} onClick={() => {
                  setInspected({ jobId: job.job_id, after: latestJob });
                  requestAnimationFrame(() => detail.current?.focus());
                }}><code>{job.job_id.slice(0, 8)}</code></button></td>
              <td>{nomesOperacao[job.operation] ?? job.operation}</td><td>{job.stage ? nomeEtapa(job.stage) : '—'}</td>
              <td>{jobStatusLabels[job.status]}</td><td>{horario(job.queued_at)}</td>
            </tr>)}
          </tbody></table>
        </div>
      ) : <Mensagem tipo="empty" titulo="Nenhuma execução registrada" />)}
    </section>
    <details className="card operation-panel">
      <summary>Diagnóstico do ambiente</summary>
      {diagnostics.estado.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando diagnóstico" />}
      {diagnostics.estado.status === 'error' && <Mensagem tipo="error" titulo="Diagnóstico indisponível"
        descricao={diagnostics.estado.message} acao={diagnostics.repetir} />}
      {diagnostics.estado.status === 'ready' && <Diagnostico data={diagnostics.estado.data} />}
    </details>
  </>;
}
