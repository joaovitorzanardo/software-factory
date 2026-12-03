"""Sign-in do Claude: OAuth com PKCE e código colado (PER-43).

O usuário abre `url`, autoriza e cola `<code>#<state>` mostrado pela página de callback. O backend
troca o código por um token de longa duração. Os valores abaixo vêm da spike (docs/architecture.md,
"Sign-in dos provedores (PER-43)"). Mensagens de erro são fixas: nunca incluem código, state,
verifier nem corpo de resposta.
"""

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx

from software_factory.providers.signin import (
    InvalidCode,
    SignInResult,
    SignInState,
    SignInUnavailable,
)

# Claude Code CLI 2.1.335, config OAuth `prod` (CLIENT_ID).
CLAUDE_CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
# Claude Code CLI 2.1.335, CLAUDE_AI_AUTHORIZE_URL (usado pelo `setup-token`).
CLAUDE_AUTHORIZE_URL = "https://claude.com/cai/oauth/authorize"
# Claude Code CLI 2.1.335, TOKEN_URL.
CLAUDE_TOKEN_URL = "https://platform.claude.com/v1/oauth/token"
# Claude Code CLI 2.1.335, MANUAL_REDIRECT_URL (modo manual).
CLAUDE_REDIRECT_URI = "https://platform.claude.com/oauth/code/callback"
# Claude Code CLI 2.1.335, `setup-token` (inferenceOnly: [user:inference]).
CLAUDE_SCOPES = "user:inference"
# Claude Code CLI 2.1.335, X5e (365 dias; enviado como `expires_in` na troca).
CLAUDE_TOKEN_TTL_S = 31536000

# Validade do fluxo pendente; TTL real do código ainda a confirmar com conta real.
CLAUDE_FLOW_TTL = timedelta(minutes=10)
TIMEOUT_S = 15

_MSG_FORMAT = "Cole o código completo exibido pelo Claude (no formato código#state)."
_MSG_REFUSED = "O Claude recusou o código. Gere um novo link e tente de novo."
_MSG_NETWORK = "Falha de rede ao falar com o Claude."
_MSG_RESPONSE = "Resposta inesperada do Claude."


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


@dataclass
class ClaudeSignIn:
    url: str
    expires_at: datetime
    # Segredos do fluxo: fora do repr e nunca devolvidos por describe().
    _verifier: str = field(repr=False)
    _state: str = field(repr=False)
    provider: str = "claude"
    method: str = "oauth_code"

    @classmethod
    def start(cls, now: datetime) -> "ClaudeSignIn":
        verifier = secrets.token_urlsafe(64)
        state = secrets.token_urlsafe(32)
        query = urlencode(
            {
                "code": "true",
                "client_id": CLAUDE_CLIENT_ID,
                "response_type": "code",
                "redirect_uri": CLAUDE_REDIRECT_URI,
                "scope": CLAUDE_SCOPES,
                "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()),
                "code_challenge_method": "S256",
                "state": state,
            }
        )
        return cls(
            url=f"{CLAUDE_AUTHORIZE_URL}?{query}",
            expires_at=now + CLAUDE_FLOW_TTL,
            _verifier=verifier,
            _state=state,
        )

    def describe(self) -> dict[str, Any]:
        return {"method": self.method, "url": self.url, "expires_at": self.expires_at.isoformat()}

    def _parse(self, pasted: str) -> str:
        code, sep, state = pasted.strip().partition("#")
        if not sep or not code or not state:
            raise InvalidCode(_MSG_FORMAT)
        if not hmac.compare_digest(state.encode(), self._state.encode()):
            raise InvalidCode(_MSG_FORMAT)
        return code

    async def submit_code(
        self, http: httpx.AsyncClient, pasted: str, now: datetime
    ) -> SignInResult:
        code = self._parse(pasted)
        body = {
            "grant_type": "authorization_code",
            "code": code,
            "state": self._state,
            "code_verifier": self._verifier,
            "client_id": CLAUDE_CLIENT_ID,
            "redirect_uri": CLAUDE_REDIRECT_URI,
            "expires_in": CLAUDE_TOKEN_TTL_S,
        }
        try:
            response = await http.post(CLAUDE_TOKEN_URL, json=body, timeout=TIMEOUT_S)
        except httpx.HTTPError as exc:
            raise SignInUnavailable(f"{_MSG_NETWORK} ({type(exc).__name__})") from None
        status = response.status_code
        if status in (400, 401, 403):
            raise InvalidCode(_MSG_REFUSED)
        if status != 200:
            raise SignInUnavailable(f"HTTP {status}")
        try:
            data = response.json()
            token = data["access_token"]
            expires_in = data.get("expires_in")
        except (ValueError, KeyError, TypeError, AttributeError):
            raise SignInUnavailable(_MSG_RESPONSE) from None
        if not isinstance(token, str) or not token:
            raise SignInUnavailable(_MSG_RESPONSE)
        if (
            isinstance(expires_in, bool)
            or not isinstance(expires_in, int | float)
            or not 0 < expires_in <= 2 * CLAUDE_TOKEN_TTL_S  # também descarta NaN e infinito
        ):
            expires_in = CLAUDE_TOKEN_TTL_S
        return SignInResult(
            SignInState.CONNECTED,
            credential=token,
            expires_at=now + timedelta(seconds=expires_in),
        )
