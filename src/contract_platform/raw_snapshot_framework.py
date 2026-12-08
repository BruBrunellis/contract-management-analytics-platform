"""Contratos e utilitários para snapshots RAW versionados por cenário."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from pathlib import Path, PureWindowsPath
from secrets import token_hex

import pandas as pd

from .config import TIMEZONE
from .contracts import MANIFEST_VERSION, RAW_MANIFEST_FILENAME, SOURCE_FILENAMES
from .financial_horizon import VERSAO_FINANCEIRA, ler_horizonte_financeiro


class RawSnapshotError(ValueError):
    """Indica manifesto ou transição RAW inválidos."""


def novo_snapshot_id(valor=None):
    """Normaliza ou cria um identificador temporal de snapshot."""
    if valor:
        return str(valor)
    instante = datetime.now(TIMEZONE).strftime("%Y%m%d_%H%M%S")
    return f"{instante}_{token_hex(8)}"


def diretorio_snapshot(raw_dir, scenario_id, snapshot_id):
    return Path(raw_dir) / str(scenario_id) / str(snapshot_id)


def sha256_arquivo(arquivo):
    digest = hashlib.sha256()
    with Path(arquivo).open("rb") as origem:
        for bloco in iter(lambda: origem.read(1024 * 1024), b""):
            digest.update(bloco)
    return digest.hexdigest()


def _data_iso(valor):
    return valor.isoformat() if isinstance(valor, (date, datetime)) else str(valor)


def gravar_snapshot(
    fontes,
    *,
    raw_dir,
    scenario_id,
    snapshot_id,
    data_referencia,
    parent_snapshot_id=None,
    parametros=None,
    tipo="initial",
    update_summary=None,
    horizonte_financeiro=None,
):
    """Materializa fontes completas e o manifesto imutável de um snapshot."""
    snapshot_dir = diretorio_snapshot(raw_dir, scenario_id, snapshot_id)
    try:
        snapshot_dir.mkdir(parents=True)
    except FileExistsError as erro:
        raise RawSnapshotError(f"O snapshot já existe e não pode ser sobrescrito: {snapshot_dir}.") from erro

    arquivos = {}
    for nome, padrao in SOURCE_FILENAMES.items():
        if nome not in fontes:
            raise RawSnapshotError(f"Fonte obrigatória ausente no snapshot: {nome}.")
        arquivo = snapshot_dir / padrao.format(snapshot_id=snapshot_id)
        fontes[nome].to_csv(arquivo, index=False, encoding="utf-8-sig")
        arquivos[nome] = {
            "path": arquivo.name,
            "row_count": len(fontes[nome]),
            "sha256": sha256_arquivo(arquivo),
        }

    manifesto = {
        "manifest_version": MANIFEST_VERSION,
        "scenario_id": str(scenario_id),
        "snapshot_id": str(snapshot_id),
        "parent_snapshot_id": parent_snapshot_id,
        "snapshot_type": tipo,
        "as_of_date": _data_iso(data_referencia),
        "created_at": datetime.now(TIMEZONE).isoformat(),
        "parameters": parametros or {},
        "sources": arquivos,
    }
    if horizonte_financeiro is not None:
        manifesto["financial_contract_version"] = VERSAO_FINANCEIRA
        manifesto["financial_horizon"] = horizonte_financeiro.serializar()
    if update_summary is not None:
        manifesto["update_summary"] = update_summary
    arquivo_manifesto = snapshot_dir / RAW_MANIFEST_FILENAME
    arquivo_manifesto.write_text(json.dumps(manifesto, ensure_ascii=False, indent=2), encoding="utf-8")
    return arquivo_manifesto, manifesto


def carregar_manifesto(caminho_manifesto, validar_hash=True):
    """Carrega e valida os artefatos declarados, sem procurar arquivos por glob."""
    caminho_manifesto = Path(caminho_manifesto).resolve()
    dados = json.loads(caminho_manifesto.read_text(encoding="utf-8"))
    campos = {"scenario_id", "snapshot_id", "as_of_date", "sources"}
    ausentes = campos.difference(dados)
    if ausentes:
        raise RawSnapshotError(f"Manifesto sem campos obrigatórios: {', '.join(sorted(ausentes))}.")
    try:
        ler_horizonte_financeiro(dados)
    except ValueError as erro:
        raise RawSnapshotError(str(erro)) from erro
    for nome, arquivo in caminhos_fontes(dados, caminho_manifesto.parent).items():
        if validar_hash and dados["sources"][nome].get("sha256") != sha256_arquivo(arquivo):
            raise RawSnapshotError(f"Checksum divergente para a fonte {nome}: {arquivo}.")
    return dados


def caminhos_fontes(manifesto, diretorio_manifesto):
    diretorio = Path(diretorio_manifesto).resolve()
    fontes = manifesto["sources"]
    for nome in SOURCE_FILENAMES:
        if nome not in fontes:
            raise RawSnapshotError(f"Manifesto sem a fonte obrigatória: {nome}.")
    caminhos = {}
    for nome, metadados in fontes.items():
        relativo = Path(metadados["path"])
        arquivo = (diretorio / relativo).resolve()
        windows = PureWindowsPath(metadados["path"])
        if relativo.anchor or windows.anchor or ".." in windows.parts or not arquivo.is_relative_to(diretorio):
            raise RawSnapshotError(f"Fonte fora do diretório do snapshot: {nome}.")
        if not arquivo.is_file():
            raise RawSnapshotError(f"Arquivo declarado não encontrado: {arquivo}.")
        caminhos[nome] = arquivo
    return caminhos


def carregar_fontes(manifesto, diretorio_manifesto):
    """Lê todas as fontes completas declaradas por um manifesto validado."""
    dtypes = {
        "empresas": {"CNPJ": "string", "CNPJ8": "string", "CNPJ_Matriz": "string"},
        "homologacoes_risco": {"Id_Avaliacao_Risco": "string", "CNPJ": "string"},
        "contratos": {"Cód_Contrato": "string", "CNPJ": "string"},
        "aditamentos": {"Cód_Contrato": "string"},
        "pagamentos": {"Cód_Pagamento": "string", "Cód_Contrato": "string", "CNPJ": "string"},
    }
    return {
        nome: pd.read_csv(arquivo, dtype=dtypes.get(nome))
        for nome, arquivo in caminhos_fontes(manifesto, diretorio_manifesto).items()
    }
