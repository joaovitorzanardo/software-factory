"""Bearer comum das APIs JSON (`/api/providers` e a API de leitura da UI)."""

import hmac
from collections.abc import Callable

from fastapi import HTTPException, Request


def bearer_dependency(token: str) -> Callable[[Request], None]:
    """Dependência do FastAPI que exige `Authorization: Bearer <token>` (comparação em tempo constante)."""
    expected = f"Bearer {token}".encode()

    def require_token(request: Request) -> None:
        given = request.headers.get("authorization", "").encode()
        if not hmac.compare_digest(given, expected):
            raise HTTPException(401, "token inválido", headers={"WWW-Authenticate": "Bearer"})

    return require_token
