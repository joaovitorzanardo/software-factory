"""API REST dos provedores de IA (`/api/providers`), autenticada por `FACTORY_API_TOKEN` (Bearer).

Lista provedores com status, salva ordem + failover, define/remove credencial e testa a conexão.
Nunca devolve o valor da credencial (só a máscara) e nunca renova o `auth.json` do Codex: o teste
de conexão só lê (`connection_test.py`). As rotas que só tocam o SQLite são `def` (threadpool do
FastAPI); a de teste é `async` e leva o banco para `asyncio.to_thread`.
"""

import asyncio
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response

from software_factory.config import PROVIDERS, Settings
from software_factory.orchestration.activities import REPO_DIR
from software_factory.orchestration.token_store import TokenStore
from software_factory.providers.config_store import MasterKeyMissing, ProviderConfig, ProviderStore
from software_factory.providers.connection_test import test_connection
from software_factory.providers.credentials import Credential, CredentialKind, EnvCredentials
from software_factory.providers.limit_store import ProviderLimitStore
from software_factory.providers.registry import (
    MASTER_KEY_MISSING,
    UNDECRYPTABLE,
    EnvManagedCredential,
    ProviderRegistry,
)
from software_factory.providers.secrets import SecretBox, SecretDecryptError
from software_factory.providers.status import ProviderView, provider_view
from software_factory.providers.test_store import ConnectionTest, ProviderTestStore

PREFIX = "/api/providers"


@dataclass
class ProvidersBackend:
    registry: ProviderRegistry
    tests: ProviderTestStore
    tokens: TokenStore
    limits: ProviderLimitStore
    # None = um cliente por teste de conexão.
    http: httpx.AsyncClient | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> "ProvidersBackend":
        box = SecretBox(settings.credentials_key) if settings.credentials_key else None
        path = settings.token_usage_db
        registry = ProviderRegistry(
            EnvCredentials.from_env(), ProviderStore(path, box), REPO_DIR, settings.codex_model
        )
        return cls(registry, ProviderTestStore(path), TokenStore(path), ProviderLimitStore(path))


def _iso(epoch: int | None) -> str | None:
    return None if epoch is None else datetime.fromtimestamp(epoch, UTC).isoformat()


def _view_json(view: ProviderView) -> dict[str, Any]:
    return {
        "id": view.id,
        "label": view.label,
        "role": view.role,
        "status": str(view.status),
        "auth_method": view.auth_method,
        "credential_source": view.credential_source,
        "mask": view.mask,
        "managed_by_env": view.managed_by_env,
        "account": view.account,
        "plan": view.plan,
        "expires_at": view.expires_at.astimezone(UTC).isoformat() if view.expires_at else None,
        "window": (
            {"utilization": view.window.last, "resets_at": _iso(view.window.resets_at)}
            if view.window
            else None
        ),
        "limit": (
            {"reason": str(view.limit.reason), "resets_at": _iso(view.limit.resets_at)}
            if view.limit
            else None
        ),
        "last_test": (
            {
                "tested_at": view.last_test.tested_at.astimezone(UTC).isoformat(),
                "ok": view.last_test.ok,
                "message": view.last_test.message,
            }
            if view.last_test
            else None
        ),
        "error": view.error,
    }


def _config_json(config: ProviderConfig) -> dict[str, Any]:
    return {"primary": config.primary, "fallback": config.fallback, "failover": config.failover}


def _test_json(test: ConnectionTest) -> dict[str, Any]:
    return {
        "ok": test.ok,
        "auth_error": test.auth_error,
        "message": test.message,
        "tested_at": test.tested_at.astimezone(UTC).isoformat(),
        "account": test.account,
        "plan": test.plan,
    }


def _check_provider(provider: str) -> None:
    if provider not in PROVIDERS:
        raise HTTPException(404, f"provedor desconhecido: {provider}")


def _read_credential(registry: ProviderRegistry, provider: str) -> tuple[Credential | None, str | None]:
    try:
        return registry.credential(provider), None
    except MasterKeyMissing:
        return None, MASTER_KEY_MISSING
    except SecretDecryptError:
        return None, UNDECRYPTABLE


def _invalid(message: str) -> HTTPException:
    return HTTPException(422, message)


def _parse_config(body: Any) -> ProviderConfig:
    if not isinstance(body, dict):
        raise _invalid("corpo deve ser um objeto {primary, fallback, failover}")
    primary, fallback, failover = body.get("primary"), body.get("fallback"), body.get("failover", False)
    if not isinstance(primary, str) or not isinstance(fallback, str | None):
        raise _invalid("primary deve ser texto e fallback texto ou null")
    if not isinstance(failover, bool):
        raise _invalid("failover deve ser booleano")
    try:
        return ProviderConfig(primary, fallback, failover)
    except ValueError as error:
        raise _invalid(str(error)) from None


def _parse_credential(body: Any) -> tuple[CredentialKind, str]:
    """Validação à mão: o 422 padrão do FastAPI ecoaria o corpo, e o corpo tem o segredo."""
    if not isinstance(body, dict):
        raise _invalid('corpo deve ser um objeto {kind: "api_key" | "account", value}')
    try:
        kind = CredentialKind(body.get("kind"))
    except ValueError:
        raise _invalid('kind deve ser "api_key" ou "account"') from None
    value = body.get("value")
    if not isinstance(value, str) or not value:
        raise _invalid("value deve ser um texto não vazio")
    return kind, value


def build_router(token: str, backend: ProvidersBackend) -> APIRouter:
    expected = f"Bearer {token}".encode()

    def require_token(request: Request) -> None:
        given = request.headers.get("authorization", "").encode()
        if not hmac.compare_digest(given, expected):
            raise HTTPException(401, "token inválido", headers={"WWW-Authenticate": "Bearer"})

    router = APIRouter(prefix=PREFIX, dependencies=[Depends(require_token)])
    registry = backend.registry

    def view(provider: str, config: ProviderConfig, now: datetime) -> dict[str, Any]:
        credential, error = _read_credential(registry, provider)
        return _view_json(
            provider_view(
                provider,
                config,
                credential,
                error,
                registry.credentials.manages(provider),
                backend.tests.last(provider),
                backend.tokens.latest_window(provider, now),
                backend.limits.active(provider, now),
                now,
            )
        )

    def listing() -> dict[str, Any]:
        config = registry.config()
        now = datetime.now(UTC)
        return {
            "config": _config_json(config),
            "providers": [view(p, config, now) for p in sorted(PROVIDERS)],
        }

    @router.get("")
    def list_providers() -> dict[str, Any]:
        return listing()

    @router.put("/config")
    def save_config(body: Any = Body(None)) -> dict[str, Any]:
        registry.save_config(_parse_config(body))
        return listing()

    @router.put("/{provider}/credential")
    def set_credential(provider: str, body: Any = Body(None)) -> dict[str, Any]:
        _check_provider(provider)
        kind, value = _parse_credential(body)
        try:
            registry.set_credential(provider, kind, value)
        except EnvManagedCredential as error:
            raise HTTPException(409, str(error)) from None
        except MasterKeyMissing:
            raise HTTPException(
                503, "FACTORY_CREDENTIALS_KEY não definida: não dá para gravar credencial"
            ) from None
        except ValueError as error:
            raise _invalid(str(error)) from None
        return view(provider, registry.config(), datetime.now(UTC))

    @router.delete("/{provider}/credential", status_code=204)
    def delete_credential(provider: str) -> Response:
        _check_provider(provider)
        try:
            registry.delete_credential(provider)
        except EnvManagedCredential as error:
            raise HTTPException(409, str(error)) from None
        return Response(status_code=204)

    @router.post("/{provider}/test")
    async def test(provider: str) -> dict[str, Any]:
        _check_provider(provider)
        credential, error = await asyncio.to_thread(_read_credential, registry, provider)
        if credential is None:
            raise HTTPException(409, error or "configure a credencial antes de testar")
        now = datetime.now(UTC)
        if backend.http is not None:
            result = await test_connection(credential, backend.http, now)
        else:
            async with httpx.AsyncClient() as http:
                result = await test_connection(credential, http, now)
        await asyncio.to_thread(backend.tests.record, result)
        return _test_json(result)

    return router
