"""Sign-in do Codex: device code da conta ChatGPT (PER-43).

O usuário abre `DEVICE_VERIFY_URL`, digita o `user_code` e autoriza; o backend consulta o poll até a
OpenAI liberar o `authorization_code` e o troca por tokens, montando o `auth.json` que a CLI grava.
Os valores abaixo vêm da spike (docs/architecture.md, "Sign-in dos provedores (PER-43)"), do
`codex-rs/login` na tag `rust-v0.173.0`. Mensagens são fixas ou só com o status HTTP: nunca incluem
`device_auth_id`, códigos, tokens nem corpo de resposta.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import httpx

from software_factory.providers.codex_auth import CLIENT_ID, REFRESH_URL, validate_codex_account
from software_factory.providers.connection_test import jwt_payload
from software_factory.providers.signin import SignInResult, SignInState, SignInUnavailable

# codex-rs/login/src/device_code_auth.rs:68 e 167 (`{issuer}/api/accounts` + `/deviceauth/usercode`);
# DEFAULT_ISSUER em server.rs:78.
DEVICE_USERCODE_URL = "https://auth.openai.com/api/accounts/deviceauth/usercode"
# codex-rs/login/src/device_code_auth.rs:107.
DEVICE_TOKEN_URL = "https://auth.openai.com/api/accounts/deviceauth/token"
# codex-rs/login/src/device_code_auth.rs:175.
DEVICE_VERIFY_URL = "https://auth.openai.com/codex/device"
# codex-rs/login/src/device_code_auth.rs:206 (`{issuer}/deviceauth/callback`).
DEVICE_REDIRECT_URI = "https://auth.openai.com/deviceauth/callback"
# Troca do código: POST form-urlencoded em /oauth/token (server.rs:714-745, oauth/client.rs:79-95),
# o mesmo endpoint da renovação em codex_auth.py.
EXCHANGE_URL = REFRESH_URL

# A CLI desiste depois de 15 min (device_code_auth.rs:108 e 155).
CODEX_FLOW_TTL = timedelta(minutes=15)
# Intervalo de poll quando a resposta não traz um válido.
DEFAULT_INTERVAL_S = 5
TIMEOUT_S = 15

_MSG_UNAVAILABLE = "OpenAI indisponível, tentando de novo"
_MSG_NETWORK = "Falha de rede ao falar com a OpenAI."
_MSG_RESPONSE = "Resposta inesperada da OpenAI."


def build_auth_json(tokens: dict[str, str], now: datetime) -> str:
    """`auth.json` como a CLI grava (server.rs:835-893, auth/storage.rs:52-77).

    `oauth_provenance` e `login_owner_id` são opcionais na CLI (`serde(default)`) e ficam de fora.
    `account_id` vem da claim `chatgpt_account_id` do `id_token` (server.rs:162-167).
    """
    out = {
        "id_token": tokens.get("id_token", ""),
        "access_token": tokens.get("access_token", ""),
        "refresh_token": tokens.get("refresh_token", ""),
    }
    auth = jwt_payload(out["id_token"]).get("https://api.openai.com/auth")
    account = auth.get("chatgpt_account_id") if isinstance(auth, dict) else None
    if isinstance(account, str) and account:
        out["account_id"] = account
    return json.dumps(
        {
            "auth_mode": "chatgpt",
            "OPENAI_API_KEY": None,
            "tokens": out,
            "last_refresh": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
        }
    )


def _interval(value: Any) -> int:
    # A API devolve texto ("5"); a CLI exige texto (device_code_auth.rs:47-53). Aceita os dois.
    if isinstance(value, bool):
        return DEFAULT_INTERVAL_S
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        return DEFAULT_INTERVAL_S
    return seconds if seconds > 0 else DEFAULT_INTERVAL_S


def _error_code(response: httpx.Response) -> str:
    """Código curto do erro, só para classificar; o corpo nunca vai para uma mensagem."""
    try:
        body = response.json()
    except ValueError:
        return ""
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        error = error.get("code")
    return error.lower() if isinstance(error, str) and len(error) <= 64 else ""


@dataclass
class CodexDeviceSignIn:
    user_code: str
    interval: int
    expires_at: datetime
    # Segredo do fluxo: fora do repr e nunca devolvido por describe().
    _device_auth_id: str = field(repr=False)
    _last_poll: datetime | None = field(default=None, repr=False)
    provider: str = "codex"
    method: str = "device_code"

    @classmethod
    async def start(cls, http: httpx.AsyncClient, now: datetime) -> "CodexDeviceSignIn":
        try:
            response = await http.post(
                DEVICE_USERCODE_URL, json={"client_id": CLIENT_ID}, timeout=TIMEOUT_S
            )
        except httpx.HTTPError as exc:
            raise SignInUnavailable(f"{_MSG_NETWORK} ({type(exc).__name__})") from None
        if response.status_code == 404:
            # codex-rs device_code_auth.rs:83-88: 404 no usercode = device code não habilitado.
            raise SignInUnavailable("login por device code não habilitado (HTTP 404)")
        if not response.is_success:
            raise SignInUnavailable(f"HTTP {response.status_code}")
        try:
            data = response.json()
            device_id = data["device_auth_id"]
            user_code = data.get("user_code") or data["usercode"]
        except (ValueError, KeyError, TypeError, AttributeError):
            raise SignInUnavailable(_MSG_RESPONSE) from None
        if not (isinstance(device_id, str) and device_id and isinstance(user_code, str) and user_code):
            raise SignInUnavailable(_MSG_RESPONSE)
        return cls(
            user_code=user_code,
            interval=_interval(data.get("interval")),
            expires_at=now + CODEX_FLOW_TTL,
            _device_auth_id=device_id,
        )

    def describe(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "url": DEVICE_VERIFY_URL,
            "user_code": self.user_code,
            "interval": self.interval,
            "expires_at": self.expires_at.isoformat(),
        }

    async def poll(self, http: httpx.AsyncClient, now: datetime) -> SignInResult:
        if now >= self.expires_at:
            return SignInResult(SignInState.EXPIRED, error="expired")
        if self._last_poll is not None and now < self._last_poll + timedelta(seconds=self.interval):
            return SignInResult(SignInState.PENDING)
        # Marcado antes da requisição de propósito: nunca consulta mais rápido que o `interval`,
        # nem depois de um erro de rede.
        self._last_poll = now
        try:
            response = await http.post(
                DEVICE_TOKEN_URL,
                json={"device_auth_id": self._device_auth_id, "user_code": self.user_code},
                timeout=TIMEOUT_S,
            )
        except httpx.HTTPError:
            return SignInResult(SignInState.PENDING, _MSG_UNAVAILABLE, error="provider_unavailable")
        status = response.status_code
        if status in (403, 404):
            return SignInResult(SignInState.PENDING)
        if status >= 500 or status == 429:
            return SignInResult(SignInState.PENDING, _MSG_UNAVAILABLE, error="provider_unavailable")
        if status != 200:
            # A CLI não define sinal de negado/expirado (qualquer outro status é falha); este
            # mapeamento pelo código de erro é best effort, a confirmar com conta real.
            code = _error_code(response)
            if "denied" in code:
                return SignInResult(SignInState.DENIED, error="denied")
            if "expired" in code:
                return SignInResult(SignInState.EXPIRED, error="expired")
            return SignInResult(SignInState.FAILED, f"HTTP {status}", error="provider_error")
        return await self._exchange(http, response, now)

    async def _exchange(
        self, http: httpx.AsyncClient, polled: httpx.Response, now: datetime
    ) -> SignInResult:
        try:
            data = polled.json()
            code = data["authorization_code"]
            verifier = data["code_verifier"]
        except (ValueError, KeyError, TypeError, AttributeError):
            return SignInResult(SignInState.FAILED, _MSG_RESPONSE, error="unexpected_response")
        if not (isinstance(code, str) and code and isinstance(verifier, str) and verifier):
            return SignInResult(SignInState.FAILED, _MSG_RESPONSE, error="unexpected_response")
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": DEVICE_REDIRECT_URI,
            "client_id": CLIENT_ID,
            "code_verifier": verifier,
        }
        try:
            response = await http.post(EXCHANGE_URL, data=form, timeout=TIMEOUT_S)
        except httpx.HTTPError as exc:
            return SignInResult(
                SignInState.FAILED, f"{_MSG_NETWORK} ({type(exc).__name__})", error="network"
            )
        if response.status_code != 200:
            return SignInResult(
                SignInState.FAILED, f"HTTP {response.status_code}", error="provider_error"
            )
        try:
            tokens = response.json()
            if not isinstance(tokens, dict):
                raise ValueError
            auth_json = build_auth_json(
                {k: v for k, v in tokens.items() if isinstance(v, str)}, now
            )
            validate_codex_account(auth_json)
        except ValueError:
            return SignInResult(SignInState.FAILED, _MSG_RESPONSE, error="unexpected_response")
        return SignInResult(SignInState.CONNECTED, credential=auth_json, expires_at=None)
