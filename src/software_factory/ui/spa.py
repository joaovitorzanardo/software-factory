"""Serve o build da SPA (`vite build`) no app privado: assets, arquivos soltos e fallback para o index."""

import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

logger = logging.getLogger(__name__)

# O index aponta para assets com hash; cache velho aponta para arquivos que já não existem.
NO_CACHE = {"Cache-Control": "no-cache"}


def mount_spa(app: FastAPI, dist_dir: str) -> bool:
    """Monta a SPA em `app`; chamar depois de todos os `include_router`. False se não há build."""
    dist = Path(dist_dir)
    index = dist / "index.html"
    if not index.is_file():
        logger.info("UI sem build em %s: só /api/*", dist_dir)
        return False
    root = dist.resolve()
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="ui-assets")

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404)
        try:
            candidate = (root / path).resolve()
            if candidate.is_relative_to(root) and candidate.is_file():
                return FileResponse(candidate)
        except (ValueError, OSError):
            # Byte nulo ou caminho longo demais: não é arquivo do dist, cai no index.
            pass
        return FileResponse(index, headers=NO_CACHE)

    return True
