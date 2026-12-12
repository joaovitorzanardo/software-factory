"""Teste de conexão de uma credencial direto no provedor, com uma chamada leve de leitura.

Roda no processo da API (sem sandbox nem Temporal). Nunca renova o `auth.json` do Codex: o lock
do `CodexAuth` é por processo, e renovar aqui correria contra o worker e queimaria o refresh token
(de uso único). Access token vencido só é anotado; o worker renova na próxima sessão.
"""

import base64
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from software_factory.providers.base import redact
from software_factory.providers.credentials import Credential, CredentialKind, CredentialSource
from software_factory.providers.test_store import ConnectionTest

TIMEOUT_S = 15
MESSAGE_LIMIT = 300
ANTHROPIC_MODELS_URL = "https://api.anthropic.com/v1/models?limit=1"
ANTHROPIC_PROFILE_URL = "https://api.anthropic.com/api/oauth/profile"
ANTHROPIC_VERSION = "2023-06-01"
ANTHROPIC_OAUTH_BETA = "oauth-2025-04-20"
OPENAI_MODELS_URL = "https://api.openai.com/v1/models"
CHATGPT_USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
_OPENAI_AUTH_CLAIM = "https://api.openai.com/auth"
_MASK = "••••"


class _InvalidAuth(Exception):
    """auth.json ilegível ou fora do formato esperado."""


def _codex_account(credential: Credential) -> bool:
    return credential.provider == "codex" and credential.kind is CredentialKind.ACCOUNT


def credential_text(credential: Credential) -> str:
    """O segredo; para codex `account` do ambiente, o conteúdo do arquivo em `value`."""
    if _codex_account(credential) and credential.source is CredentialSource.ENV:
        return Path(credential.value).read_text()
    return credential.value


def mask(credential: Credential) -> str:
    if _codex_account(credential):
        return "auth.json"
    text = credential.value
    return _MASK + text[-4:] if len(text) >= 12 else _MASK


def jwt_payload(token: Any) -> dict[str, Any]:
    """Payload do JWT sem verificar assinatura; {} se ilegível."""
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        payload = json.loads(base64.urlsafe_b64decode(part))
    except (AttributeError, IndexError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _auth_tokens(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except ValueError:
        raise _InvalidAuth from None
    tokens = data.get("tokens") if isinstance(data, dict) else None
    if not isinstance(tokens, dict):
        raise _InvalidAuth
    return tokens


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def fingerprint(credential: Credential) -> str:
    """Impressão digital da credencial. Para codex `account`, da conta (`account_id`, senão o
    `sub` do `id_token`): o `auth.json` muda a cada renovação, a conta não."""
    if not _codex_account(credential):
        return _hash(credential.value)
    try:
        text = credential_text(credential)
    except OSError:
        return _hash(credential.value)
    try:
        tokens = _auth_tokens(text)
    except _InvalidAuth:
        return _hash(text)
    account = tokens.get("account_id") or jwt_payload(tokens.get("id_token")).get("sub")
    return _hash(f"codex-account:{account}") if account else _hash(text)


def _error_message(response: httpx.Response) -> str:
    try:
        detail = response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        detail = None
    if isinstance(detail, str) and detail:
        return f"HTTP {response.status_code}: {detail[:MESSAGE_LIMIT]}"
    return f"HTTP {response.status_code}"


def _is_json(response: httpx.Response) -> bool:
    try:
        response.json()
    except ValueError:
        return False
    return True


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _claude_profile(data: dict[str, Any]) -> tuple[str | None, str | None]:
    account = data.get("account") if isinstance(data.get("account"), dict) else {}
    organization = data.get("organization") if isinstance(data.get("organization"), dict) else {}
    email = account.get("email") or account.get("email_address")
    if account.get("has_claude_max"):
        plan = "max"
    elif account.get("has_claude_pro"):
        plan = "pro"
    else:
        plan = organization.get("organization_type")
    return (
        email if isinstance(email, str) else None,
        plan if isinstance(plan, str) else None,
    )


class _Tester:
    def __init__(self, credential: Credential, http: httpx.AsyncClient, now: datetime) -> None:
        self.credential = credential
        self.http = http
        self.now = now
        self.secrets: list[str] = [credential.value]

    def result(
        self,
        ok: bool,
        auth_error: bool = False,
        message: str | None = None,
        account: str | None = None,
        plan: str | None = None,
        error_code: str | None = None,
        http_status: int | None = None,
    ) -> ConnectionTest:
        if message is not None:
            for secret in self.secrets:
                if secret:
                    message = message.replace(secret, "[redigido]")
            message = redact(message)
        return ConnectionTest(
            provider=self.credential.provider,
            tested_at=self.now,
            ok=ok,
            auth_error=auth_error,
            message=message,
            account=account,
            plan=plan,
            fingerprint=fingerprint(self.credential),
            error_code=error_code,
            http_status=http_status,
        )

    async def call(
        self,
        url: str,
        headers: dict[str, str],
        account: str | None = None,
        plan: str | None = None,
        profile: bool = False,
    ) -> ConnectionTest:
        try:
            response = await self.http.get(url, headers=headers, timeout=TIMEOUT_S)
        except httpx.HTTPError as error:
            return self.result(
                False, message=f"falha de rede: {type(error).__name__}", error_code="network"
            )
        if response.status_code == 403 and not _is_json(response):
            # Página de bloqueio (ex.: Cloudflare na frente do chatgpt.com): não é o provedor
            # recusando a credencial.
            return self.result(
                False,
                message="HTTP 403: bloqueado antes do provedor (resposta não JSON)",
                error_code="blocked",
                http_status=403,
            )
        status = response.status_code
        if status in (401, 403):
            return self.result(
                False, True, _error_message(response), error_code="rejected", http_status=status
            )
        if not response.is_success:
            return self.result(
                False,
                message=_error_message(response),
                error_code="provider_error",
                http_status=status,
            )
        if profile:
            account, plan = _claude_profile(_json(response))
        elif plan is None:
            found = _json(response).get("plan_type")
            plan = found if isinstance(found, str) else None
        return self.result(True, account=account, plan=plan)

    async def run(self) -> ConnectionTest:
        credential = self.credential
        if credential.provider == "claude":
            if credential.kind is CredentialKind.API_KEY:
                headers = {"x-api-key": credential.value, "anthropic-version": ANTHROPIC_VERSION}
                return await self.call(ANTHROPIC_MODELS_URL, headers)
            headers = {
                "Authorization": f"Bearer {credential.value}",
                "anthropic-beta": ANTHROPIC_OAUTH_BETA,
                "anthropic-version": ANTHROPIC_VERSION,
            }
            result = await self.call(ANTHROPIC_PROFILE_URL, headers, profile=True)
            if not result.auth_error:
                return result
            # Token sem o escopo do perfil (ex.: `claude setup-token`): confere a credencial em
            # /v1/models, sem conta nem plano.
            return await self.call(ANTHROPIC_MODELS_URL, headers)
        if credential.kind is CredentialKind.API_KEY:
            headers = {"Authorization": f"Bearer {credential.value}"}
            return await self.call(OPENAI_MODELS_URL, headers)
        return await self.codex_account()

    async def codex_account(self) -> ConnectionTest:
        try:
            text = credential_text(self.credential)
            tokens = _auth_tokens(text)
        except (OSError, _InvalidAuth):
            return self.result(False, True, "auth.json inválido", error_code="rejected")
        access = tokens.get("access_token")
        if not isinstance(access, str) or not access:
            return self.result(False, True, "auth.json inválido", error_code="rejected")
        self.secrets += [text, access, str(tokens.get("refresh_token") or "")]
        identity = jwt_payload(tokens.get("id_token"))
        email = identity.get("email")
        claim = identity.get(_OPENAI_AUTH_CLAIM)
        plan = claim.get("chatgpt_plan_type") if isinstance(claim, dict) else None
        account = email if isinstance(email, str) else None
        plan = plan if isinstance(plan, str) else None
        exp = jwt_payload(access).get("exp")
        if isinstance(exp, int | float) and exp <= self.now.timestamp():
            return self.result(
                True,
                message="access token vencido; será renovado na próxima sessão",
                account=account,
                plan=plan,
            )
        headers = {"Authorization": f"Bearer {access}"}
        account_id = tokens.get("account_id")
        if isinstance(account_id, str) and account_id:
            headers["ChatGPT-Account-Id"] = account_id
        return await self.call(CHATGPT_USAGE_URL, headers, account=account, plan=plan)


async def test_connection(
    credential: Credential, http: httpx.AsyncClient, now: datetime
) -> ConnectionTest:
    """Testa a credencial no provedor. 401/403 → `auth_error`; rede fora → `ok=False` sem
    `auth_error`. A mensagem nunca leva o segredo nem mais que `error.message` cortado."""
    return await _Tester(credential, http, now).run()


test_connection.__test__ = False  # type: ignore[attr-defined]  # não é um teste (pytest)
