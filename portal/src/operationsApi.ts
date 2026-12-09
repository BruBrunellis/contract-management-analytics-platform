import { useRef, useState } from 'react';
import { ApiError, apiJson } from './api';

export interface Scenario {
  scenario_id: string;
}

export interface Snapshot {
  scenario_id: string;
  snapshot_id: string;
  parent_snapshot_id: string | null;
  as_of_date: string;
  seed: number | null;
  row_counts: Record<string, number | null>;
  status: 'unprocessed' | 'quality_failed' | 'processed' | 'published';
  publication_id: string | null;
  active: boolean;
}

export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'interrupted';

export interface JobSummary {
  job_id: string;
  operation: string;
  status: JobStatus;
  stage: string | null;
  queued_at: string;
  finished_at: string | null;
}

export interface StageSelection {
  scenario_id: string;
  snapshot_id: string;
  stages: string[];
  reuse_run_id?: string;
}

export interface StagePlan {
  fingerprint: string;
  steps: {
    stage: string;
    dependencies: string[];
    action: 'execute' | 'reuse';
    reason: string;
    origin: { pipeline_run_id: string } | null;
  }[];
}

export interface Diagnostics {
  python: string;
  platform: string;
  timezone: string;
  data_root_exists: boolean;
  data_root_writable: boolean;
  catalog_exists: boolean;
  catalog_error: boolean;
  packages: Record<string, string | null>;
  analytics_sql_files: number;
  active_publication: string | null;
  worker: 'disabled' | 'running' | 'stopped';
}

type Selection = Pick<Snapshot, 'scenario_id' | 'snapshot_id'>;
type Dated = { as_of_date: string; seed?: number | string };
export type OperationRequest =
  | (Dated & {
      operation: 'create_raw' | 'create_dashboard';
      scenario_id: string;
      company_count: number;
      financial_start_year: number;
      financial_end_year: number;
      financial_availability: Record<string, string>;
    })
  | (Selection & Dated & { operation: 'update_raw' | 'update_dashboard' })
  | (Selection & { operation: 'process' })
  | (StageSelection & { operation: 'stages'; expected_plan: string });

export const jobStatusLabels: Record<JobStatus, string> = {
  queued: 'Na fila', running: 'Em execução', succeeded: 'Concluído',
  failed: 'Falhou', interrupted: 'Interrompido',
};

export const operationLabels: Record<OperationRequest['operation'], string> = {
  create_dashboard: 'Criar cenário e preparar dashboard',
  create_raw: 'Criar cenário RAW',
  update_dashboard: 'Atualizar e publicar',
  update_raw: 'Atualizar apenas RAW',
  process: 'Processar e publicar snapshot',
  stages: 'Executar etapas específicas',
};

export const snapshotUrl = (scenario: string) => `/api/snapshots?${new URLSearchParams({ scenario_id: scenario })}`;

export function readStagePlan(selection: StageSelection, token: string) {
  return apiJson<StagePlan>('/api/operations/stage-plan', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Operation-Token': token },
    body: JSON.stringify(selection),
    signal: AbortSignal.timeout(15_000),
  });
}

type Pending = { key: string; body: string };
type Receipt = { jobId: string };
type Submission = Pending | Receipt | null;
const storageKey = 'contract-platform:operation-submission';

function readSubmission(): Submission {
  try {
    const stored = sessionStorage.getItem(storageKey);
    return stored ? JSON.parse(stored) as Submission : null;
  } catch {
    return null;
  }
}

function persist(submission: Submission) {
  if (submission) sessionStorage.setItem(storageKey, JSON.stringify(submission));
  else sessionStorage.removeItem(storageKey);
}

export function useJobSubmission(token: string) {
  const [submission, setSubmission] = useState<Submission>(readSubmission);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const inFlight = useRef(false);
  const pending = submission && 'key' in submission ? submission : null;
  const receipt = submission && 'jobId' in submission ? submission : null;

  async function submit(request?: OperationRequest) {
    if (inFlight.current) return;
    if (!token) {
      setError('Informe o token local de operação para continuar.');
      return;
    }
    const previous = readSubmission();
    const saved = previous && 'key' in previous ? previous : pending;
    let attempt = saved;
    if (!attempt && request) {
      try {
        attempt = { key: crypto.randomUUID(), body: JSON.stringify(request) };
        persist(attempt);
      } catch {
        setError('Não foi possível guardar a submissão no navegador. Verifique o armazenamento da sessão.');
        return;
      }
    }
    if (!attempt) return;

    inFlight.current = true;
    setSubmission(attempt);
    setBusy(true);
    setError('');
    try {
      const { job_id } = await apiJson<{ job_id: string }>('/api/jobs', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Operation-Token': token,
          'Idempotency-Key': attempt.key,
        },
        body: attempt.body,
        signal: AbortSignal.timeout(15_000),
      });
      // Só substitui o pedido persistido depois de receber o ID.
      const accepted = { jobId: job_id };
      persist(accepted);
      setSubmission(accepted);
    } catch (failure) {
      if (failure instanceof ApiError && (failure.status === 422 || failure.status === 409)) {
        persist(null);
        setSubmission(null);
        setError(failure.message);
      } else {
        setError(failure instanceof ApiError ? failure.message
          : 'A API ainda não confirmou a submissão. Retome o mesmo pedido para verificar o resultado.');
      }
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  return { pending, receipt, busy, error, submit };
}
