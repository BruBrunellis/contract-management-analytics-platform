import { useState } from 'react';
import type { FormEvent } from 'react';
import { useQuery } from './api';
import { Mensagem } from './Status';
import { operationLabels, readStagePlan } from './operationsApi';
import type { OperationRequest, Snapshot, StagePlan, StageSelection } from './operationsApi';

type Action = OperationRequest['operation'];
const descriptions: Record<Action, string> = {
  create_dashboard: 'Gera o RAW inicial, processa os dados e publica o dashboard aprovado.',
  create_raw: 'Gera o RAW inicial de um novo cenário.',
  update_dashboard: 'Cria um snapshot filho, processa os dados e publica o dashboard aprovado.',
  update_raw: 'Cria um snapshot filho para processar depois.',
  process: 'Processa o snapshot selecionado e publica o resultado aprovado.',
  stages: 'Planeja as etapas escolhidas e as dependências do snapshot selecionado.',
};

function Plan({ plan }: { plan: StagePlan }) {
  return <section className="operation-plan" aria-label="Prévia de etapas">
    <h3>Prévia de etapas</h3>
    <ol>
      {plan.steps.map(step => <li key={step.stage}>
        <strong>{step.stage}</strong> · {step.action === 'reuse' ? 'Reutilizar' : 'Executar'}
        <p>{step.reason}</p>
        {step.dependencies.length > 0 && <p>Depende de {step.dependencies.join(', ')}</p>}
        {step.origin && <p>Execução de origem <code>{step.origin.pipeline_run_id}</code></p>}
      </li>)}
    </ol>
    <p>Impressão digital <code>{plan.fingerprint}</code></p>
  </section>;
}

function FinancialFields() {
  const [availability, setAvailability] = useState<number[]>([]);
  return <details className="operation-options">
    <summary>Horizonte e disponibilidade financeira</summary>
    <div className="operation-fields">
      <label>Ano financeiro inicial
        <input name="financial_start_year" type="number" min="1" max="9999" defaultValue="2022" required />
      </label>
      <label>Ano financeiro final
        <input name="financial_end_year" type="number" min="1" max="9999" defaultValue="2026" required />
      </label>
    </div>
    {availability.map(id => <div className="operation-fields availability-row" key={id}>
      <label>Ano do exercício
        <input name="availability_year" type="number" min="1" max="9999" required />
      </label>
      <label>Disponível em<input name="availability_date" type="date" required /></label>
      <button className="secondary-button" type="button"
        onClick={() => setAvailability(availability.filter(value => value !== id))}>Remover data</button>
    </div>)}
    <button className="secondary-button" type="button"
      onClick={() => setAvailability([...availability, (availability.at(-1) ?? 0) + 1])}>Adicionar data de disponibilidade</button>
  </details>;
}

function financialAvailability(fields: FormData) {
  const years = fields.getAll('availability_year').map(year => String(Number(year)));
  const dates = fields.getAll('availability_date');
  if (new Set(years).size !== years.length) {
    throw new Error('Informe no máximo uma data de disponibilidade por exercício.');
  }
  return Object.fromEntries(years.map((year, index) => [year, String(dates[index])]));
}

export function OperationForm({ snapshot, token, blocked, submit }: {
  snapshot: Snapshot | undefined;
  token: string;
  blocked: boolean;
  submit: (request: OperationRequest) => Promise<void>;
}) {
  const [action, setAction] = useState<Action>('create_dashboard');
  const [demo, setDemo] = useState(0);
  const [preview, setPreview] = useState<{ selection: string; snapshot: Snapshot; plan: StagePlan }>();
  const [planning, setPlanning] = useState(false);
  const [error, setError] = useState('');
  const creation = action === 'create_dashboard' || action === 'create_raw';
  const update = action === 'update_dashboard' || action === 'update_raw';
  const partial = action === 'stages';
  const currentPreview = snapshot && preview?.snapshot.snapshot_id === snapshot.snapshot_id
    && preview.snapshot.scenario_id === snapshot.scenario_id ? preview : undefined;
  const { estado: stages, repetir } = useQuery<string[]>(partial ? '/api/operations/stages' : null);

  async function operate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (blocked || planning) return;
    const fields = new FormData(event.currentTarget);
    const button = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    setError('');
    try {
      const as_of_date = String(fields.get('as_of_date') ?? '');
      const seed = String(fields.get('seed') ?? '').trim();
      if (seed && !/^-?\d+$/.test(seed)) throw new Error('A seed deve ser um número inteiro.');
      // Acima do limite exato do JavaScript, deixar a API converter o inteiro decimal.
      const parameters = { as_of_date, ...(seed && {
        seed: Number.isSafeInteger(Number(seed)) ? Number(seed) : seed,
      }) };
      if (creation) {
        const start = Number(fields.get('financial_start_year'));
        const end = Number(fields.get('financial_end_year'));
        if (start > end) throw new Error('O ano financeiro final deve ser igual ou posterior ao inicial.');
        await submit({
          operation: action, scenario_id: String(fields.get('scenario_id')).trim(), ...parameters,
          company_count: Number(fields.get('company_count')), financial_start_year: start,
          financial_end_year: end, financial_availability: financialAvailability(fields),
        });
        return;
      }
      if (!snapshot) throw new Error('Selecione o cenário e o snapshot da operação.');
      const selection = { scenario_id: snapshot.scenario_id, snapshot_id: snapshot.snapshot_id };
      if (update) {
        await submit({ operation: action, ...selection, ...parameters });
      } else if (action === 'process') {
        await submit({ operation: action, ...selection });
      } else {
        const targets = fields.getAll('stage').map(String);
        if (!targets.length) throw new Error('Selecione pelo menos uma etapa.');
        const reuse = String(fields.get('reuse_run_id') ?? '').trim();
        const request: StageSelection = { ...selection, stages: targets, ...(reuse && { reuse_run_id: reuse }) };
        const key = JSON.stringify(request);
        if (button?.value === 'preview') {
          if (!token) throw new Error('Informe o token local de operação para consultar a prévia.');
          setPreview(undefined);
          setPlanning(true);
          try {
            const plan = await readStagePlan(request, token);
            setPreview({ selection: key, snapshot, plan });
          } finally {
            setPlanning(false);
          }
        } else {
          if (!currentPreview || key !== currentPreview.selection) {
            throw new Error('Consulte a prévia antes de executar as etapas.');
          }
          await submit({ operation: action, ...request, expected_plan: currentPreview.plan.fingerprint });
        }
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Não foi possível preparar a operação.');
    }
  }

  return <form className="operation-form" onSubmit={operate} onChange={() => setPreview(undefined)}>
    <fieldset disabled={blocked || planning}>
      {action === 'create_dashboard' && <button type="button" className="secondary-button"
        onClick={() => setDemo(value => value + 1)}>Preencher demonstração</button>}
      <div className="operation-fields" key={demo}>
        <label>Operação<select value={action} onChange={event => {
          setDemo(0);
          setAction(event.target.value as Action);
          setError('');
        }}>
          {Object.entries(operationLabels).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
        </select></label>
        {creation && <label>ID do novo cenário<input name="scenario_id" maxLength={150}
          defaultValue={demo ? 'demonstracao' : ''} required /></label>}
        {(creation || update) && <>
          <label>Data de referência<input name="as_of_date" type="date" defaultValue={demo ? '2026-07-30' : ''} required /></label>
          <label>Seed (opcional)<input name="seed" inputMode="numeric" defaultValue={demo ? '42' : ''} /></label>
        </>}
        {creation && <label>Quantidade de empresas<input name="company_count" type="number"
          min="1" max={Number.MAX_SAFE_INTEGER} defaultValue={demo ? '20' : '300'} required /></label>}
      </div>
      <p className="operation-note">{descriptions[action]}</p>
      {!creation && snapshot && <p className="operation-note">Snapshot de entrada <code>{snapshot.snapshot_id}</code></p>}
      {!creation && !snapshot && <p className="operation-note">Selecione um snapshot no catálogo para executar esta ação.</p>}
      {creation && <FinancialFields key={`finance-${demo}`} />}
      {partial && <fieldset className="operation-options">
        <legend>Etapas a executar</legend>
        {stages.status === 'loading' && <Mensagem tipo="loading" titulo="Carregando etapas" />}
        {stages.status === 'error' && <Mensagem tipo="error" titulo="Etapas indisponíveis"
          descricao={stages.message} acao={repetir} />}
        {stages.status === 'ready' && <div className="stage-options">
          {stages.data.map(stage => <label key={stage}><input type="checkbox" name="stage" value={stage} />{stage}</label>)}
        </div>}
        <label>ID da execução de origem para reuso (opcional)<input name="reuse_run_id" maxLength={150} /></label>
      </fieldset>}
      {currentPreview && <Plan plan={currentPreview.plan} />}
      <div className="operation-actions">
        {partial && <button className="secondary-button" type="submit" value="preview"
          disabled={!snapshot || stages.status !== 'ready'}>{planning ? 'Consultando prévia…' : 'Consultar prévia'}</button>}
        <button className="primary-button" type="submit" value="execute"
          disabled={(!creation && !snapshot) || (partial && !currentPreview)}>Executar</button>
      </div>
    </fieldset>
    {error && <Mensagem tipo="error" titulo="Operação não preparada" descricao={error} />}
  </form>;
}
