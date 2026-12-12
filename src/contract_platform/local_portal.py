"""Serviço local da distribuição com o frontend embutido."""

import os
import secrets
import sys
import webbrowser
from pathlib import Path

import uvicorn

from .api.app import TOKEN_ENV, criar_app
from .config import data_paths

PORTAL = Path(__file__).parent / "portal"


class ServidorLocal(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if not self.started:
            return
        url = f"http://127.0.0.1:{self.config.port}/"
        print(f"Portal em {url} · Ctrl+C para encerrar.", flush=True)
        if "--no-browser" not in sys.argv:
            try:
                if webbrowser.open(url):
                    return
            except (OSError, webbrowser.Error):
                pass
            print("Abra o endereço acima no navegador.", flush=True)


def main():
    token = os.environ.get(TOKEN_ENV)
    if token is None:
        token = secrets.token_urlsafe(32)
        print(f"Token local de operação: {token}", flush=True)
    try:
        print(f"Dados em {data_paths().root}", flush=True)
        app = criar_app(token=token, portal_dir=PORTAL)
        config = uvicorn.Config(app, host="127.0.0.1", port=int(sys.argv[1]), proxy_headers=False)
        ServidorLocal(config).run()
    except (ValueError, OSError, RuntimeError) as erro:
        raise SystemExit(f"Falha ao iniciar o portal: {erro}") from erro


if __name__ == "__main__":
    main()
