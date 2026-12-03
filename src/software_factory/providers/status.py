"""Status de cada provedor para a API: credencial, último teste, janela e limite (função pura).

"Expirada" vem da data de expiração da credencial (sign-in pela API) já vencida, ou de um teste
de conexão recusado (401/403) da mesma credencial (mesma impressão digital).
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from software_factory.orchestration.token_usage import WindowSample, provider_label
from software_factory.providers.config_store import ProviderConfig
from software_factory.providers.connection_test import fingerprint, mask
from software_factory.providers.credentials import Credential
from software_factory.providers.limit_store import ProviderLimit
from software_factory.providers.test_store import ConnectionTest


class ProviderStatus(StrEnum):
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    EXPIRED = "expired"
    TEST_FAILED = "test_failed"


@dataclass(frozen=True)
class ProviderView:
    id: str
    label: str
    role: str | None  # "primary", "fallback" ou None
    status: ProviderStatus
    auth_method: str | None
    credential_source: str | None
    mask: str | None
    managed_by_env: bool
    account: str | None
    plan: str | None
    window: WindowSample | None
    limit: ProviderLimit | None
    last_test: ConnectionTest | None  # só o teste da credencial atual
    error: str | None
    expires_at: datetime | None = None


def _role(provider: str, config: ProviderConfig) -> str | None:
    if provider == config.primary:
        return "primary"
    if provider == config.fallback:
        return "fallback"
    return None


def provider_view(
    provider: str,
    config: ProviderConfig,
    credential: Credential | None,
    credential_error: str | None,
    managed_by_env: bool,
    last_test: ConnectionTest | None,
    window: WindowSample | None,
    limit: ProviderLimit | None,
    now: datetime,
) -> ProviderView:
    if credential is not None and last_test is not None:
        if last_test.fingerprint != fingerprint(credential):
            last_test = None
    else:
        last_test = None
    if credential is None:
        status = ProviderStatus.DISCONNECTED
    elif credential.expires_at is not None and credential.expires_at <= now:
        status = ProviderStatus.EXPIRED
    elif last_test is not None and not last_test.ok:
        status = ProviderStatus.EXPIRED if last_test.auth_error else ProviderStatus.TEST_FAILED
    else:
        status = ProviderStatus.CONNECTED
    return ProviderView(
        id=provider,
        label=provider_label(provider),
        role=_role(provider, config),
        status=status,
        auth_method=str(credential.kind) if credential else None,
        credential_source=str(credential.source) if credential else None,
        mask=mask(credential) if credential else None,
        managed_by_env=managed_by_env,
        account=last_test.account if last_test else None,
        plan=last_test.plan if last_test else None,
        window=window,
        limit=limit,
        last_test=last_test,
        error=credential_error,
        expires_at=credential.expires_at if credential else None,
    )
