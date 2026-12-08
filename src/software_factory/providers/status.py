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
from software_factory.providers.credentials import Credential, CredentialKind, CredentialSource
from software_factory.providers.limit_store import ProviderLimit
from software_factory.providers.test_store import ConnectionTest


class ProviderStatus(StrEnum):
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    EXPIRED = "expired"
    TEST_FAILED = "test_failed"


class StatusReason(StrEnum):
    """Por que o status não é `connected` (com credencial): a UI escolhe o texto pelo código."""

    CREDENTIAL_EXPIRED = "credential_expired"  # `expires_at` da credencial já passou
    TEST_REJECTED = "test_rejected"  # o último teste foi recusado (401/403)
    TEST_FAILED = "test_failed"  # o último teste falhou por outro motivo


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
    env_var: str | None = None  # nome da variável de ambiente da credencial, nunca o valor
    status_reason: StatusReason | None = None
    expired_at: datetime | None = None  # quando passou a valer `expired`
    renewal: str | None = None  # "auto" (o worker renova), "expires" (tem data) ou None
    account_display: str | None = None
    plan_label: str | None = None


def account_display(account: str | None) -> str | None:
    """Conta mascarada para a UI: `j•••@gmail.com`. Sem `@`, devolve como veio."""
    if account is None:
        return None
    local, at, domain = account.partition("@")
    if not at or not local:
        return account
    return f"{local[0]}•••@{domain}"


def plan_label(plan: str | None) -> str | None:
    """`max` → `Max plan`, `claude_team` → `Team plan`."""
    if plan is None:
        return None
    name = plan.removeprefix("claude_").replace("_", " ").strip()
    if not name:
        return None
    return f"{name[0].upper()}{name[1:]} plan"


def _renewal(credential: Credential | None) -> str | None:
    if credential is None:
        return None
    if credential.provider == "codex" and credential.kind is CredentialKind.ACCOUNT:
        return "auto"
    if credential.expires_at is not None:
        return "expires"
    return None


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
    *,
    env_var: str | None = None,
) -> ProviderView:
    if credential is not None and last_test is not None:
        if last_test.fingerprint != fingerprint(credential):
            last_test = None
    else:
        last_test = None
    reason: StatusReason | None = None
    expired_at: datetime | None = None
    if credential is None:
        status = ProviderStatus.DISCONNECTED
    elif credential.expires_at is not None and credential.expires_at <= now:
        status = ProviderStatus.EXPIRED
        reason, expired_at = StatusReason.CREDENTIAL_EXPIRED, credential.expires_at
    elif last_test is not None and not last_test.ok:
        if last_test.auth_error:
            status = ProviderStatus.EXPIRED
            reason, expired_at = StatusReason.TEST_REJECTED, last_test.tested_at
        else:
            status, reason = ProviderStatus.TEST_FAILED, StatusReason.TEST_FAILED
    else:
        status = ProviderStatus.CONNECTED
    from_env = credential is not None and credential.source is CredentialSource.ENV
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
        env_var=env_var if from_env else None,
        status_reason=reason,
        expired_at=expired_at,
        renewal=_renewal(credential),
        account_display=account_display(last_test.account if last_test else None),
        plan_label=plan_label(last_test.plan if last_test else None),
    )
