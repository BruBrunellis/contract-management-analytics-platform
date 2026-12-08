"""Planejamento do ETL e evidências para reutilização de artefatos."""

import json
from dataclasses import dataclass, replace
from hashlib import sha256
from importlib.metadata import version
from importlib.resources import files
from shutil import copyfile

from .catalog import json_canonico, validar_id
from .contracts import ETL_MANIFEST_FILENAME
from .etl_steps import ETAPAS, dependencias, ordenar_etapas
from .financial_horizon import VERSAO_FINANCEIRA_LEGADA
from .raw_snapshot_framework import sha256_arquivo

VERSAO_ETAPA = 1
PLANO_FILENAME = "pipeline_plan.json"


def assinatura_codigo(arquivos, pastas, dependencias_python):
    pacote = files("contract_platform")
    caminhos = list(arquivos)
    for pasta, sufixo in pastas:
        caminhos.extend(
            f"{pasta}/{arquivo.name}" for arquivo in pacote.joinpath(*pasta.split("/")).iterdir()
            if arquivo.name.endswith(sufixo)
        )
    hashes = {
        nome: sha256(pacote.joinpath(*nome.split("/")).read_text(encoding="utf-8")
                     .replace("\r\n", "\n").encode("utf-8")).hexdigest()
        for nome in sorted(caminhos)
    }
    bibliotecas = {nome: version(nome) for nome in dependencias_python}
    return sha256(json_canonico({"code": hashes, "packages": bibliotecas}).encode("utf-8")).hexdigest()


def gravar_json(arquivo, dados):
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    temporario = arquivo.with_suffix(".tmp")
    temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    temporario.replace(arquivo)


def _caminho_proprio(arquivo):
    if arquivo != arquivo.resolve():
        raise ValueError(f"Caminho redirecionado: {arquivo}.")
    return arquivo


def _ler_json(arquivo):
    return json.loads(_caminho_proprio(arquivo).read_text(encoding="utf-8"))


def manifesto_etapa(caso, nome):
    return caso.curated / "steps" / f"{nome}.json"


def identidade(caso):
    return {
        "scenario_id": caso.raw["scenario_id"],
        "source_snapshot_id": caso.snapshot_id,
        "raw_manifest_sha256": sha256_arquivo(caso.manifesto_raw),
    }


def configuracao(caso, nome):
    dados = {
        "as_of_date": caso.raw["as_of_date"],
        "source_financial_contract_version": caso.raw.get(
            "financial_contract_version", VERSAO_FINANCEIRA_LEGADA,
        ),
        "financial_horizon": caso.horizonte.serializar(),
    }
    if nome == "quality":
        dados.update(
            min_curated_match_rate=caso.min_curated_match_rate,
            financial_reconciliation_tolerance=caso.financial_reconciliation_tolerance,
        )
    return dados


def hashes_artefatos(caso, artefatos):
    caminhos = {nome: caso.caminho(nome) for nome in artefatos}
    return {
        nome: sha256_arquivo(caminho if nome.startswith("raw/") else _caminho_proprio(caminho))
        for nome, caminho in caminhos.items()
    }


@dataclass(frozen=True)
class Reuso:
    manifesto: dict
    hash_manifesto: str


@dataclass(frozen=True)
class Passo:
    nome: str
    dependencias: tuple[str, ...]
    motivo: str
    reuso: Reuso | None = None

    def descrever(self):
        origem = None
        if self.reuso is not None:
            origem = {
                "pipeline_run_id": self.reuso.manifesto["pipeline_run_id"],
                "manifest_sha256": self.reuso.hash_manifesto,
            }
        return {
            "stage": self.nome,
            "dependencies": self.dependencias,
            "action": "reuse" if origem else "execute",
            "reason": self.motivo,
            "origin": origem,
        }


@dataclass(frozen=True)
class Plano:
    entrada: dict
    codigo: str
    configuracao: dict
    alvos: tuple[str, ...]
    origem_id: str | None
    passos: tuple[Passo, ...]

    def descrever(self):
        dados = self.entrada | {
            "manifest_version": VERSAO_ETAPA,
            "code_sha256": self.codigo,
            "configuration": self.configuracao,
            "targets": self.alvos,
            "reuse_run_id": self.origem_id,
            "steps": [passo.descrever() for passo in self.passos],
        }
        return dados | {"fingerprint": sha256(json_canonico(dados).encode("utf-8")).hexdigest()}


def _contexto_origem(caso, origem_id):
    return replace(caso, pipeline_run_id=origem_id, staging=caso.staging.with_name(origem_id),
                   curated=caso.curated.with_name(origem_id))


def _verificar_origem(origem, entrada):
    plano = _caminho_proprio(origem.curated / PLANO_FILENAME)
    legado = _caminho_proprio(origem.curated / ETL_MANIFEST_FILENAME)
    if plano.is_file():
        dados = _ler_json(plano)
        campos = entrada
    elif legado.is_file():
        dados = _ler_json(legado)
        campos = {chave: valor for chave, valor in entrada.items() if chave != "raw_manifest_sha256"}
    else:
        raise ValueError(f"Execução de origem desconhecida: {origem.pipeline_run_id}.")
    if (
        not isinstance(dados, dict)
        or dados.get("pipeline_run_id") != origem.pipeline_run_id
        or any(dados.get(chave) != valor for chave, valor in campos.items())
    ):
        raise ValueError(f"Cenário, snapshot ou manifesto RAW incompatível: {origem.pipeline_run_id}.")


def _avaliar_etapa(origem, nome, entradas, identidade_raw, config, codigo):
    caminho = manifesto_etapa(origem, nome)
    esperados = identidade_raw | {
        "manifest_version": VERSAO_ETAPA,
        "stage": nome,
        "pipeline_run_id": origem.pipeline_run_id,
        "status": "succeeded",
        "code_sha256": codigo,
        "configuration": config,
        "inputs": entradas,
    }
    try:
        dados = _ler_json(caminho)
        if not isinstance(dados, dict) or not isinstance(dados.get("summary"), dict):
            return "Manifesto da etapa inválido.", None
        if any(dados.get(chave) != valor for chave, valor in esperados.items()):
            return "Linhagem, configuração, versão ou hashes de entrada incompatíveis.", None
        if dados.get("outputs") != hashes_artefatos(origem, ETAPAS[nome].saidas):
            return "Hash de saída divergente.", None
        return "Manifesto e hashes compatíveis.", Reuso(dados, sha256_arquivo(caminho))
    except FileNotFoundError:
        return "Manifesto da etapa ou artefato ausente.", None
    except (OSError, ValueError):
        return "Manifesto ou caminho de origem inválido.", None


def planejar(caso, alvos=("quality",), origem_id=None):
    alvos = tuple(dict.fromkeys(alvos))
    if not alvos:
        raise ValueError("Informe pelo menos uma etapa.")
    grafo = dependencias()
    ordem = ordenar_etapas(alvos, grafo)
    entrada = identidade(caso)
    codigo = assinatura_codigo(
        ("config.py", "contracts.py", "etl_steps.py", "etl_manifests.py", "financial_horizon.py",
         "raw_snapshot_framework.py", "run_etl.py"),
        (("staging", ".py"), ("curated", ".py")),
        ("pandas", "pyarrow", "numpy", "python-dateutil"),
    )
    origem = None
    if origem_id is not None:
        origem = _contexto_origem(caso, validar_id(origem_id))
        _verificar_origem(origem, entrada)
    disponiveis = {f"raw/{nome}": dados["sha256"] for nome, dados in caso.raw["sources"].items()}
    passos = []
    for nome in ordem:
        etapa = ETAPAS[nome]
        reuso = None
        if nome in alvos:
            motivo = "Etapa solicitada."
        elif origem is None:
            motivo = "Pré-requisito sem execução de origem."
        elif not all(chave in disponiveis for chave in etapa.entradas):
            motivo = "Uma entrada será recalculada."
        else:
            entradas = {chave: disponiveis[chave] for chave in etapa.entradas}
            motivo, reuso = _avaliar_etapa(origem, nome, entradas, entrada, configuracao(caso, nome), codigo)
            if reuso is not None:
                disponiveis.update(reuso.manifesto["outputs"])
        passos.append(Passo(nome, grafo[nome], motivo, reuso))
    return Plano(entrada, codigo, configuracao(caso, "quality"), alvos, origem_id, tuple(passos))


def reutilizar(caso, passo, entradas):
    reuso = passo.reuso.manifesto
    if reuso["inputs"] != entradas:
        raise ValueError(f"As entradas de {passo.nome} mudaram após o planejamento.")
    origem = _contexto_origem(caso, reuso["pipeline_run_id"])
    for nome in ETAPAS[passo.nome].saidas:
        entrada = _caminho_proprio(origem.caminho(nome))
        destino = _caminho_proprio(caso.caminho(nome))
        destino.parent.mkdir(parents=True, exist_ok=True)
        copyfile(entrada, destino)
    return reuso["summary"].copy()
