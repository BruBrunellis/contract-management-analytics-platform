"""Entrega do build local do portal pela mesma origem da API."""

from pathlib import Path

from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .models import falha_http


def registrar_portal(app, diretorio):
    base = Path(diretorio).resolve()
    pagina = base / "index.html"
    assets = base / "assets"
    if not pagina.is_file() or not assets.is_dir():
        raise ValueError(f"Build do portal ausente em {base}. Execute npm run build no diretório portal.")
    app.mount("/assets", StaticFiles(directory=assets), name="portal-assets")

    @app.get("/", include_in_schema=False)
    @app.get("/{rota:path}", include_in_schema=False)
    def portal(rota: str = ""):
        if rota.split("/", 1)[0] in {"api", "assets"}:
            raise falha_http(404, "route_not_found", "Rota indisponível.")
        return FileResponse(pagina)
