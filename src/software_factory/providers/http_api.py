"""API REST dos provedores de IA (`/api/providers`), autenticada por Bearer ou cookie de sessão (`http_auth.auth_dependency`).

Lista provedores com status, salva ordem + failover, define/remove credencial e testa a conexão.
Nunca devolve o valor da credencial (só a máscara) e nunca renova o `auth.json` do Codex: o teste
de conexão só lê (`connection_test.py`). As rotas que só tocam o SQLite são `def` (threadpool do
FastAPI); a de teste é `async` e leva o banco para `asyncio.to_thread`.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from software_factory.config import PROVIDERS, Settings
from software_factory.http_auth import auth_dependency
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
from software_factory.providers.selection import choose_provider
from software_factory.providers.signin import (
    InvalidCode,
    PendingSignIn,
    PendingSignIns,
    SignInResult,
    SignInState,
    SignInUnavailable,
)
from software_factory.providers.signin_claude import ClaudeSignIn
from software_factory.providers.signin_codex import CodexDeviceSignIn
from software_factory.providers.status import ProviderStatus, ProviderView, provider_view
from software_factory.providers.task_summary import (
    TaskSummary,
    connector,
    disconnect_impact,
    task_summary,
)
from software_factory.providers.test_store import ConnectionTest, ProviderTestStore

PREFIX = "/api/providers"

logger = logging.getLogger(__name__)


@dataclass
class ProvidersBackend:
    registry: ProviderRegistry
    tests: ProviderTestStore
    tokens: TokenStore
    limits: ProviderLimitStore
    # None = um cliente por teste de conexão.
    http: httpx.AsyncClient | None = None
    # Todo "agora" da API sai daqui (testes injetam um relógio falso).
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    # None = fluxos de sign-in em memória que usam o mesmo `clock`.
    signins: PendingSignIns | None = None

    def __post_init__(self) -> None:
        if self.signins is None:
            self.signins = PendingSignIns(self.clock)

    @classmethod
    def from_settings(cls, settings: Settings) -> "ProvidersBackend":
        box = SecretBox(settings.credentials_key) if settings.credentials_key else None
        path = settings.token_usage_db
        registry = ProviderRegistry(
            EnvCredentials.from_env(),
            ProviderStore(path, box),
            REPO_DIR,
            settings.codex_model,
            claude_models=settings.claude_models,
            codex_models=settings.codex_models,
        )
        return cls(registry, ProviderTestStore(path), TokenStore(path), ProviderLimitStore(path))


class ApiError(HTTPException):
    """Erro de `/api/providers*` com código estável em `error`, ao lado do `detail` de sempre."""

    def __init__(self, status_code: int, error: str, detail: Any) -> None:
        super().__init__(status_code, detail)
        self.error = error


class _ErrorRoute(APIRoute):
    """Devolve `ApiError` como `{detail, error}`. A `HTTPException` comum (o 401 de
    `auth_dependency`) passa direto e mantém o formato `{detail}`."""

    def get_route_handler(self) -> Callable[[Request], Any]:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                return await original(request)
            except ApiError as exc:
                return JSONResponse(
                    {"detail": exc.detail, "error": exc.error},
                    exc.status_code,
                    headers=exc.headers,
                )

        return handler


def _iso(epoch: int | None) -> str | None:
    return None if epoch is None else datetime.fromtimestamp(epoch, UTC).isoformat()


def _view_json(view: ProviderView, config: ProviderConfig) -> dict[str, Any]:
    impact = (
        None
        if view.status is ProviderStatus.DISCONNECTED or view.managed_by_env
        else disconnect_impact(view.id, config)
    )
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
                "error_code": view.last_test.error_code,
                "http_status": view.last_test.http_status,
            }
            if view.last_test
            else None
        ),
        "error": view.error,
        "env_var": view.env_var,
        "status_reason": str(view.status_reason) if view.status_reason else None,
        "expired_at": view.expired_at.astimezone(UTC).isoformat() if view.expired_at else None,
        "renewal": view.renewal,
        "account_display": view.account_display,
        "plan_label": view.plan_label,
        "disconnect_impact": {"code": impact.code, "text": impact.text} if impact else None,
    }


def _tasks_json(summary: TaskSummary) -> dict[str, Any]:
    return {
        "state": summary.state,
        "active_provider": summary.active_provider,
        "failover_from": summary.failover_from,
        "text": summary.text,
        "resumes_at": _iso(summary.resumes_at),
    }


def _connector_json(config: ProviderConfig, usable: Callable[[str], bool]) -> dict[str, Any]:
    c = connector(config, usable)
    return {"title": c.title, "detail": c.detail, "can_toggle": c.can_toggle}


def _config_json(config: ProviderConfig) -> dict[str, Any]:
    return {"primary": config.primary, "fallback": config.fallback, "failover": config.failover}


def _test_json(test: ConnectionTest) -> dict[str, Any]:
    return {
        "ok": test.ok,
        "auth_error": test.auth_error,
        "error_code": test.error_code,
        "http_status": test.http_status,
        "message": test.message,
        "tested_at": test.tested_at.astimezone(UTC).isoformat(),
        "account": test.account,
        "plan": test.plan,
    }


_MSG_NO_KEY = "FACTORY_CREDENTIALS_KEY não definida: não dá para gravar credencial"
_MSG_SIGNIN_UNAVAILABLE = "O provedor está indisponível agora. Tente de novo em instantes."
_MSG_SIGNIN_GONE = "sign-in desconhecido ou expirado"
_MSG_SIGNIN_EXPIRED = "O sign-in expirou. Comece de novo."
_MSG_CODE_BODY = 'corpo deve ser um objeto {code: "<código>#<state>"}'
_MSG_CODE_VALUE = "code deve ser um texto não vazio"


@contextmanager
def _write_errors() -> Iterator[None]:
    """Erros de quem não pode gravar a credencial, iguais no PUT /credential e no sign-in."""
    try:
        yield
    except EnvManagedCredential as error:
        raise ApiError(409, "env_managed", str(error)) from None
    except MasterKeyMissing:
        raise ApiError(503, "master_key_missing", _MSG_NO_KEY) from None


@asynccontextmanager
async def _http(backend: "ProvidersBackend") -> AsyncIterator[httpx.AsyncClient]:
    if backend.http is not None:
        yield backend.http
    else:
        async with httpx.AsyncClient() as http:
            yield http


# Erro de leitura da credencial (`_read_credential`) → código do 409 do POST /test.
_READ_ERROR_CODES = {MASTER_KEY_MISSING: "master_key_missing", UNDECRYPTABLE: "undecryptable"}


def _check_provider(provider: str) -> None:
    if provider not in PROVIDERS:
        raise ApiError(404, "unknown_provider", f"provedor desconhecido: {provider}")


def _read_credential(registry: ProviderRegistry, provider: str) -> tuple[Credential | None, str | None]:
    try:
        return registry.credential(provider), None
    except MasterKeyMissing:
        return None, MASTER_KEY_MISSING
    except SecretDecryptError:
        return None, UNDECRYPTABLE


def _invalid(message: str) -> ApiError:
    return ApiError(422, "invalid_body", message)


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


def _parse_code(body: Any) -> str:
    """Validação à mão: o 422 padrão do FastAPI ecoaria o código colado."""
    if not isinstance(body, dict):
        raise _invalid(_MSG_CODE_BODY)
    code = body.get("code")
    if not isinstance(code, str) or not code.strip():
        raise _invalid(_MSG_CODE_VALUE)
    return code


def build_router(token: str, backend: ProvidersBackend) -> APIRouter:
    router = APIRouter(
        prefix=PREFIX, dependencies=[Depends(auth_dependency(token))], route_class=_ErrorRoute
    )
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
                env_var=registry.credentials.var_name(provider),
            ),
            config,
        )

    def listing() -> dict[str, Any]:
        config = registry.config()
        now = backend.clock()
        # Mesma escolha do worker (`activities._choose`), só para mostrar onde as tarefas rodam.
        relevant = [p for p in (config.primary, config.fallback) if p is not None]
        limits = {p: backend.limits.active(p, now) for p in relevant}
        choice = choose_provider(config, limits, now, usable=registry.usable)
        return {
            "config": _config_json(config),
            "tasks": _tasks_json(task_summary(config, choice, registry.usable)),
            "connector": _connector_json(config, registry.usable),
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
            with _write_errors():
                registry.set_credential(provider, kind, value)
        except ValueError as error:
            raise _invalid(str(error)) from None
        return view(provider, registry.config(), backend.clock())

    @router.delete("/{provider}/credential", status_code=204)
    def delete_credential(provider: str) -> Response:
        _check_provider(provider)
        try:
            registry.delete_credential(provider)
        except EnvManagedCredential as error:
            raise ApiError(409, "env_managed", str(error)) from None
        return Response(status_code=204)

    @router.post("/{provider}/test")
    async def test(provider: str) -> dict[str, Any]:
        _check_provider(provider)
        credential, error = await asyncio.to_thread(_read_credential, registry, provider)
        if credential is None:
            code = _READ_ERROR_CODES.get(error or "", "no_credential")
            raise ApiError(409, code, error or "configure a credencial antes de testar")
        async with _http(backend) as http:
            result = await test_connection(credential, http, backend.clock())
        await asyncio.to_thread(backend.tests.record, result)
        return _test_json(result)

    signins = backend.signins
    assert signins is not None  # __post_init__

    def view_now(provider: str) -> dict[str, Any]:
        return view(provider, registry.config(), backend.clock())

    async def current(provider: str, signin_id: str) -> PendingSignIn:
        pending = await signins.find(provider, signin_id)
        if pending is None:
            raise ApiError(404, "signin_not_found", _MSG_SIGNIN_GONE)
        return pending

    async def save(
        pending: PendingSignIn, provider: str, result: SignInResult, http: httpx.AsyncClient
    ) -> SignInResult:
        """Grava a credencial do sign-in e roda o teste de conexão (cujo resultado não muda o
        estado). Devolve o resultado sem a credencial."""
        # Janela residual: um DELETE ou POST /signin que chegue durante este `to_thread` ainda vê
        # a credencial do fluxo antigo gravada (o re-find acima não cobre a gravação em si).
        try:
            await asyncio.to_thread(
                registry.set_credential,
                provider,
                CredentialKind.ACCOUNT,
                result.credential or "",
                result.expires_at,
            )
        except EnvManagedCredential as error:
            return SignInResult(SignInState.FAILED, str(error), error="env_managed")
        except MasterKeyMissing:
            return SignInResult(SignInState.FAILED, _MSG_NO_KEY, error="master_key_missing")
        except ValueError:
            return SignInResult(
                SignInState.FAILED, "credencial recebida inválida", error="invalid_credential"
            )
        done = replace(result, credential=None)
        # Já gravou: o estado terminal vale mesmo que o teste de conexão estoure.
        pending.outcome = done
        try:
            credential, _ = await asyncio.to_thread(_read_credential, registry, provider)
            if credential is not None:
                tested = await test_connection(credential, http, backend.clock())
                await asyncio.to_thread(backend.tests.record, tested)
        except Exception as error:
            logger.warning("teste de conexão após o sign-in falhou (%s)", type(error).__name__)
        return done

    async def advance(
        provider: str,
        signin_id: str,
        step: Callable[[Any, httpx.AsyncClient, datetime], Any],
    ) -> dict[str, Any]:
        """Uma operação num fluxo, serializada por `pending.lock` (só ele é segurado durante a
        rede). Estado terminal fica em `outcome` e é devolvido sem rede nem gravação."""
        pending = await current(provider, signin_id)
        async with pending.lock:
            # O fluxo pode ter sido substituído ou cancelado enquanto esperava o lock ou durante
            # a chamada ao provedor; um fluxo trocado nunca grava credencial.
            if await signins.find(provider, signin_id) is not pending:
                raise ApiError(404, "signin_not_found", _MSG_SIGNIN_GONE)
            if pending.outcome is None:
                if pending.flow.expires_at <= backend.clock():
                    pending.outcome = SignInResult(
                        SignInState.EXPIRED, _MSG_SIGNIN_EXPIRED, error="expired"
                    )
                else:
                    async with _http(backend) as http:
                        try:
                            result = await step(pending.flow, http, backend.clock())
                        except SignInUnavailable as error:
                            raise ApiError(
                                502, "provider_unavailable", f"{_MSG_SIGNIN_UNAVAILABLE} ({error})"
                            ) from None
                        if result.state is SignInState.CONNECTED:
                            if await signins.find(provider, signin_id) is not pending:
                                raise ApiError(404, "signin_not_found", _MSG_SIGNIN_GONE)
                            result = await save(pending, provider, result, http)
                    if result.state is SignInState.PENDING:
                        return await signin_json(provider, result)
                    pending.outcome = replace(result, credential=None)
            return await signin_json(provider, pending.outcome)

    async def signin_json(provider: str, result: SignInResult) -> dict[str, Any]:
        body: dict[str, Any] = {
            "state": str(result.state),
            "message": result.message,
            "error": result.error,
        }
        if result.state is SignInState.CONNECTED:
            body["provider"] = await asyncio.to_thread(view_now, provider)
        return body

    @router.post("/{provider}/signin")
    async def start_signin(provider: str) -> dict[str, Any]:
        _check_provider(provider)
        with _write_errors():
            await asyncio.to_thread(registry.ensure_writable, provider)
        now = backend.clock()
        if provider == "claude":
            flow: ClaudeSignIn | CodexDeviceSignIn = ClaudeSignIn.start(now)
        else:
            try:
                async with _http(backend) as http:
                    flow = await CodexDeviceSignIn.start(http, now)
            except SignInUnavailable as error:
                raise ApiError(
                    502, "provider_unavailable", f"{_MSG_SIGNIN_UNAVAILABLE} ({error})"
                ) from None
        pending = await signins.open(flow)
        return {"signin_id": pending.id, **flow.describe()}

    @router.get("/{provider}/signin/{signin_id}")
    async def get_signin(provider: str, signin_id: str) -> dict[str, Any]:
        _check_provider(provider)

        async def step(flow: Any, http: httpx.AsyncClient, now: datetime) -> SignInResult:
            if isinstance(flow, CodexDeviceSignIn):
                return await flow.poll(http, now)
            return SignInResult(SignInState.PENDING)  # Claude espera o código em /code

        return await advance(provider, signin_id, step)

    @router.post("/{provider}/signin/{signin_id}/code")
    async def submit_signin_code(
        provider: str, signin_id: str, body: Any = Body(None)
    ) -> dict[str, Any]:
        _check_provider(provider)
        if provider != "claude":
            raise ApiError(404, "code_not_supported", "este provedor não usa código colado")
        code = _parse_code(body)

        async def step(flow: Any, http: httpx.AsyncClient, now: datetime) -> SignInResult:
            try:
                return await flow.submit_code(http, code, now)
            except InvalidCode as error:
                raise ApiError(
                    400,
                    "invalid_code",
                    {"state": "pending", "error": "invalid_code", "message": str(error)},
                ) from None

        return await advance(provider, signin_id, step)

    @router.delete("/{provider}/signin/{signin_id}", status_code=204)
    async def cancel_signin(provider: str, signin_id: str) -> Response:
        _check_provider(provider)
        if not await signins.cancel(provider, signin_id):
            raise ApiError(404, "signin_not_found", _MSG_SIGNIN_GONE)
        return Response(status_code=204)

    return router
