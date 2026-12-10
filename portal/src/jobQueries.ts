import { useEffect, useState } from 'react';
import { ApiError, apiJson } from './api';
import type { JobStatus, JobSummary } from './operationsApi';

export interface JobDetail extends JobSummary {
  started_at: string | null;
  parameters: Record<string, unknown>;
  inputs: Record<string, unknown>;
  outputs: Record<string, unknown>;
  error: { type: string; message: string } | null;
  steps: {
    stage: string;
    status: Exclude<JobStatus, 'queued'>;
    action: string;
    started_at: string;
    finished_at: string | null;
    artifacts: Record<string, string>;
  }[];
}

export const jobIsFinished = (job: JobSummary) => job.status !== 'queued' && job.status !== 'running';

export function useJob(id: string | undefined) {
  const [result, setResult] = useState<{ id: string; job?: JobDetail; error?: string }>();

  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;

    async function poll(jobId: string) {
      try {
        const job = await apiJson<JobDetail>(`/api/jobs/${encodeURIComponent(jobId)}`, {
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]),
        });
        if (controller.signal.aborted) return;
        setResult({ id: jobId, job });
        if (jobIsFinished(job)) return;
      } catch (failure) {
        if (controller.signal.aborted) return;
        const error = failure instanceof ApiError ? failure.message : 'Não foi possível atualizar a execução.';
        setResult(previous => ({ id: jobId, job: previous?.id === jobId ? previous.job : undefined, error }));
        if (failure instanceof ApiError && failure.status === 404) return;
      }
      timer = setTimeout(() => void poll(jobId), 1_000);
    }

    void poll(id);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [id]);

  return result?.id === id ? result : undefined;
}
