import { useEffect, useState } from 'react';
import { calendar, integer, nomeEscopo, useQuery } from './api';
import type { Publication } from './api';
import { OperationForm } from './OperationForm';
import { Mensagem } from './Status';
import { jobStatusLabels, snapshotUrl, useJobSubmission } from './operationsApi';
import type { Diagnostics, JobSummary, Scenario, Snapshot } from './operationsApi';

const estadosSnapshot: Record<Snapshot['status'], string> = {
  unprocessed: 'RAW pendente', quality_failed: 'Falha na qualidade',
  processed: 'Processado sem publicação', published: 'Publicado',
};
const estadosWorker: Record<Diagnostics['worker'], string> = {
  disabled: 'Desativado neste servidor', running: 'Disponível', stopped: 'Indisponível',
};
const nomesOperacao: Record<string, string> = {
  operate_platform: 'Operação de dados', update_raw: 'Atualizar apenas RAW',
  generate_raw: 'Gerar RAW', run_etl: 'Executar etapas', run_pipeline: 'Pipeline completo',
  build_analytics: 'Publicar análise', import: 'Importar dados',
};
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

export function Execucoes({ activePublication, token, setToken }: {
  activePublication: Publication | undefined;
  token: string;
  setToken: (value: string) => void;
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
  const jobId = submission.receipt?.jobId;

  useEffect(() => {
    if (jobId) refreshHistory();
  }, [jobId, refreshHistory]);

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
        {jobId && <p className="operation-note" role="status">Execução registrada <code>{jobId}</code></p>}
      </section>
    </div>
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
              <td><code title={job.job_id}>{job.job_id.slice(0, 8)}</code></td>
              <td>{nomesOperacao[job.operation] ?? job.operation}</td><td>{job.stage ?? '—'}</td>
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
