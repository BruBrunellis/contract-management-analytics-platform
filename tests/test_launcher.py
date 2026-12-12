import asyncio
import os
import runpy
import subprocess
import sys
import venv
from pathlib import Path
from types import SimpleNamespace

import pytest

from contract_platform import local_portal

preparar = runpy.run_path(str(Path(__file__).parents[1] / "tools" / "launch.py"))["preparar"]


def test_exige_python_compativel_e_distribuicao_completa(tmp_path, monkeypatch):
    with pytest.raises(RuntimeError, match="Distribuição incompleta"):
        preparar(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(sys, "version_info", (3, 11))
        with pytest.raises(RuntimeError, match="CPython"):
            preparar(tmp_path)


def test_reusa_instalacao_e_isola_atualizacao_e_falha(tmp_path, monkeypatch):
    wheel = tmp_path / "contract_platform-0.1.0-py3-none-any.whl"
    wheel.write_bytes(b"primeira")
    lock = tmp_path / "requirements.txt"
    lock.write_text("lock", encoding="utf-8")
    comandos = []

    def criar(pasta, *, with_pip):
        assert with_pip
        python = pasta / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        python.parent.mkdir(parents=True, exist_ok=True)
        python.touch()

    def executar(comando, *, check):
        assert check
        comandos.append(comando)

    monkeypatch.setattr(venv, "create", criar)
    monkeypatch.setattr(subprocess, "run", executar)
    primeira = preparar(tmp_path)
    assert preparar(tmp_path) == primeira
    assert len(comandos) == 3
    assert "--require-hashes" in comandos[0]
    assert str(wheel) in comandos[1]
    assert comandos[2][-1] == "check"
    wheel.write_bytes(b"segunda")
    segunda = preparar(tmp_path)
    assert segunda != primeira and primeira.exists()
    lock.write_text("lock novo", encoding="utf-8")

    def falhar(comando, *, check):
        raise subprocess.CalledProcessError(1, comando)

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "run", falhar)
        with pytest.raises(subprocess.CalledProcessError):
            preparar(tmp_path)
    assert preparar(tmp_path) != segunda
    assert len(comandos) == 9


def test_abre_navegador_apenas_apos_escutar(monkeypatch, capsys):
    urls = []
    servidor = local_portal.ServidorLocal(local_portal.uvicorn.Config(None, port=8011))

    async def iniciar(self, sockets=None):
        self.started = bool(sockets)

    monkeypatch.setattr(local_portal.uvicorn.Server, "startup", iniciar)
    monkeypatch.setattr(local_portal.webbrowser, "open", urls.append)
    monkeypatch.setattr(sys, "argv", ["portal", "8011"])
    asyncio.run(servidor.startup())
    assert not urls
    asyncio.run(servidor.startup([SimpleNamespace()]))
    assert urls == ["http://127.0.0.1:8011/"]
    assert "Abra o endereço" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["portal", "8011", "--no-browser"])
    asyncio.run(servidor.startup([SimpleNamespace()]))
    assert len(urls) == 1
