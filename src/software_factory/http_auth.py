"""Autenticação comum do app privado (UI e `/api`): Bearer `FACTORY_API_TOKEN` ou cookie de sessão HMAC."""

import hmac
import time
from collections.abc import Callable

from fastapi import APIRouter, HTTPException, Request, Response

SESSION_COOKIE = "factory_session"
SESSION_TTL_SECONDS = 30 * 24 * 3600
CSRF_HEADER = "x-factory-ui"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _sign(token: str, exp: int | str) -> str:
    return hmac.new(token.encode(), f"factory-ui-session:{exp}".encode(), "sha256").hexdigest()


def make_session_cookie(token: str, now: float) -> str:
    """Valor do cookie: `<exp>.<hmac>`, sem expor o token."""
    exp = int(now) + SESSION_TTL_SECONDS
    return f"{exp}.{_sign(token, exp)}"


def valid_session_cookie(token: str, value: str | None, now: float) -> bool:
    """Confere formato, expiração e assinatura; qualquer erro de parse vale como inválido."""
    try:
        if not value:
            return False
        exp, _, signature = value.partition(".")
        if not exp.isdigit() or not signature or int(exp) <= now:
            return False
        return hmac.compare_digest(signature.encode(), _sign(token, exp).encode())
    except Exception:
        return False


def _bearer_ok(token: str, request: Request) -> bool:
    given = request.headers.get("authorization", "").encode()
    return hmac.compare_digest(given, f"Bearer {token}".encode())


def auth_dependency(token: str, clock: Callable[[], float] = time.time) -> Callable[[Request], None]:
    """Dependência que aceita Bearer ou cookie de sessão; cookie em método de escrita exige `X-Factory-UI: 1`."""

    def require_auth(request: Request) -> None:
        if _bearer_ok(token, request):
            return
        if valid_session_cookie(token, request.cookies.get(SESSION_COOKIE), clock()):
            if request.method not in _SAFE_METHODS and request.headers.get(CSRF_HEADER) != "1":
                raise HTTPException(403, "cabeçalho X-Factory-UI ausente")
            return
        raise HTTPException(401, "token inválido", headers={"WWW-Authenticate": "Bearer"})

    return require_auth


def build_session_router(token: str, clock: Callable[[], float] = time.time) -> APIRouter:
    """Rotas de login, "estou logado?" e logout em `/api/session`."""
    router = APIRouter()
    check = auth_dependency(token, clock)

    @router.post("/api/session")
    async def login(request: Request) -> Response:
        try:
            body = await request.json()
        except Exception:
            body = None
        given = body.get("token") if isinstance(body, dict) else None
        if not isinstance(given, str):
            raise HTTPException(400, 'corpo inválido: envie {"token": "..."}')
        if not hmac.compare_digest(given.encode(), token.encode()):
            raise HTTPException(401, "token inválido")
        response = Response(status_code=204)
        response.set_cookie(
            SESSION_COOKIE,
            make_session_cookie(token, clock()),
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            samesite="strict",
            path="/",
        )
        return response

    @router.get("/api/session", status_code=204)
    def whoami(request: Request) -> Response:
        check(request)
        return Response(status_code=204)

    @router.delete("/api/session", status_code=204)
    def logout() -> Response:
        response = Response(status_code=204)
        response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="strict")
        return response

    return router
