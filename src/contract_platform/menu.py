"""Menu interativo para selecionar cenários e acompanhar operações."""

import json
from datetime import date

from .config import today
from .etl_steps import ETAPAS
from .generate_raw import RawGenerationConfig
from .update_raw import RawUpdateConfig

ESTADOS_SNAPSHOT = {
    "unprocessed": "sem processamento",
    "quality_failed": "reprovado na qualidade",
    "processed": "processado",
    "published": "publicado",
}


def _escolher(titulo, alternativas):
    if not alternativas:
        raise ValueError(f"{titulo} indisponível. Importe manifestos ou crie um cenário.")
    print(f"\n{titulo}")
    for numero, alternativa in enumerate(alternativas, 1):
        print(f"{numero}. {alternativa}")
    indice = int(input("Número da opção: ").strip()) - 1
    if not 0 <= indice < len(alternativas):
        raise ValueError("Selecione um número da lista.")
    return indice


def _descricao_snapshot(snapshot):
    contagens = ", ".join(f"{nome}={total}" for nome, total in snapshot["row_counts"].items())
    estado = ESTADOS_SNAPSHOT[snapshot["status"]]
    seed = snapshot["seed"] if snapshot["seed"] is not None else "indisponível"
    publicacao = snapshot["publication_id"]
    descricao = f"{snapshot['snapshot_id']} | {snapshot['as_of_date']} | seed {seed} | {estado}"
    if publicacao:
        selecao = " (ativa)" if snapshot["active"] else ""
        descricao += f" | publicação {publicacao}{selecao}"
    return f"{descricao} | {contagens}"


def _snapshot(operacoes):
    cenarios = operacoes.cenarios()
    cenario = cenarios[_escolher("Cenários", cenarios)]
    snapshots = operacoes.snapshots(cenario)
    indice = _escolher("Snapshots", [_descricao_snapshot(snapshot) for snapshot in snapshots])
    return cenario, snapshots[indice]["snapshot_id"]


def _seed():
    valor = input("Seed (opcional): ").strip()
    return int(valor) if valor else None


def _criar(operacoes, processar):
    cenario = input("ID do novo cenário: ").strip()
    referencia = input(f"Data de referência [{today().isoformat()}]: ").strip()
    empresas = input(f"Quantidade de empresas [{RawGenerationConfig.qtd_empresas}]: ").strip()
    config = RawGenerationConfig(
        scenario_id=cenario, data_referencia=date.fromisoformat(referencia) if referencia else today(),
        qtd_empresas=int(empresas) if empresas else RawGenerationConfig.qtd_empresas, seed=_seed(),
    )
    return operacoes.criar(config, processar=processar)


def _atualizar(operacoes, processar):
    cenario, snapshot = _snapshot(operacoes)
    referencia = date.fromisoformat(input("Nova data de referência (AAAA-MM-DD): ").strip())
    return operacoes.atualizar(cenario, snapshot, RawUpdateConfig(referencia, seed=_seed()), processar=processar)


def _executar_etapas(operacoes):
    cenario, snapshot = _snapshot(operacoes)
    etapas = list(ETAPAS)
    print("\nEtapas disponíveis")
    for numero, etapa in enumerate(etapas, 1):
        print(f"{numero}. {etapa}")
    indices = [int(valor.strip()) - 1 for valor in input("Números das etapas, separados por vírgula: ").split(",")]
    if any(not 0 <= indice < len(etapas) for indice in indices):
        raise ValueError("Selecione números da lista de etapas.")
    alvos = [etapas[indice] for indice in indices]
    origem = input("ID da execução para reuso (opcional): ").strip() or None
    plano = operacoes.planejar_etapas(cenario, snapshot, alvos, reusar_execucao=origem)
    for passo in plano["steps"]:
        print(f"{passo['stage']} | {passo['action']} | {passo['reason']}")
    if input("Executar este plano? [s/N]: ").strip().lower() == "s":
        return operacoes.executar_etapas(
            cenario, snapshot, alvos, reusar_execucao=origem, fingerprint_esperado=plano["fingerprint"],
        )
    return None


def _historico(operacoes):
    jobs = operacoes.jobs()
    if not jobs:
        print("Ainda não há execuções.")
        return
    indice = _escolher("Histórico", [
        f"{job['job_id']} | {job['operation']} | {job['status']} | {job['stage'] or '-'}" for job in jobs
    ])
    print(json.dumps(operacoes.job(jobs[indice]["job_id"]), ensure_ascii=False, indent=2))


def abrir_menu(operacoes, acompanhar, diagnosticar):
    acoes = (
        ("Criar cenário RAW", lambda: _criar(operacoes, False)),
        ("Atualizar apenas RAW", lambda: _atualizar(operacoes, False)),
        ("Executar etapas específicas do ETL", lambda: _executar_etapas(operacoes)),
        ("Processar snapshot e publicar", lambda: operacoes.processar(*_snapshot(operacoes))),
        ("Atualizar RAW e publicar o filho", lambda: _atualizar(operacoes, True)),
        ("Criar cenário e preparar dashboard", lambda: _criar(operacoes, True)),
        ("Importar manifestos existentes", operacoes.importar),
    )
    try:
        while True:
            print("\nPlataforma de contratos")
            for numero, (rotulo, _) in enumerate(acoes, 1):
                print(f"{numero}. {rotulo}")
            print("8. Histórico de execuções\n9. Diagnóstico do ambiente\n0. Sair")
            try:
                escolha = int(input("Ação: ").strip())
                if escolha == 0:
                    return
                if escolha == 8:
                    _historico(operacoes)
                elif escolha == 9:
                    print(json.dumps(diagnosticar(), ensure_ascii=False, indent=2))
                elif 1 <= escolha <= len(acoes):
                    _, executar = acoes[escolha - 1]
                    job = executar()
                    if job is not None:
                        print(json.dumps(acompanhar(operacoes, job), ensure_ascii=False, indent=2))
                else:
                    raise ValueError("Selecione um número do menu.")
            except (ValueError, OSError, RuntimeError) as erro:
                print(erro)
    except EOFError:
        return
