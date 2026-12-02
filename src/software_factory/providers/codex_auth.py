"""auth.json da conta ChatGPT do Codex no worker: renovação central e gravação de volta.

O refresh token é de uso único: duas sessões renovando com o mesmo token fariam a segunda
falhar com `refresh_token_reused`. Por isso o worker renova antes de subir o arquivo, sob um
lock, e grava de volta o que o Codex renovou dentro do sandbox (docs/codex-cli-spike.md).
"""

import asyncio
import base64
import json
import os
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from temporalio.exceptions import ApplicationError

# Protocolo conforme openai/codex, tag rust-v0.173.0:
# - codex-rs/login/src/auth/manager.rs: REFRESH_TOKEN_URL (linha 241) e CLIENT_ID (linha 1897);
#   a resposta é {id_token, access_token, refresh_token}, todos opcionais (RefreshResponse).
# - codex-rs/login/src/oauth/client.rs: `refresh` monta grant_type, client_id e refresh_token
#   (linhas 97-112) e, com TokenEncoding::Json (usado em manager.rs), envia JSON. O
#   `refresh_reason` do Codex é opcional e não é enviado aqui.
REFRESH_URL = "https://auth.openai.com/oauth/token"
CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
REQUEST_TIMEOUT_S = 45
REFRESH_MARGIN_S = 60 * 60


def _access_token_exp(tokens: dict[str, Any]) -> float | None:
    """`exp` do JWT do access_token (sem verificar assinatura); None se ilegível."""
    try:
        payload = tokens["access_token"].split(".")[1]
        payload += "=" * (-len(payload) % 4)
        exp = json.loads(base64.urlsafe_b64decode(payload)).get("exp")
    except (KeyError, IndexError, AttributeError, ValueError):
        return None
    return float(exp) if isinstance(exp, int | float) else None


def _last_refresh(data: dict[str, Any]) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(data["last_refresh"])
    except (KeyError, TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _parse(text: str) -> dict[str, Any] | None:
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


class CodexAuthFile:
    """Cópia do worker do auth.json; um lock por instância serializa renovação e escrita."""

    def __init__(
        self,
        path: Path,
        http: httpx.AsyncClient | None = None,
        now: Callable[[], float] = time.time,
    ) -> None:
        self.path = path
        self._http = http
        self._now = now
        self._lock = asyncio.Lock()

    async def current_text(self) -> str:
        async with self._lock:
            text = self.path.read_text()
            data = _parse(text)
            tokens = data.get("tokens") if data else None
            if not isinstance(tokens, dict):
                return text
            exp = _access_token_exp(tokens)
            if exp is None or exp - self._now() >= REFRESH_MARGIN_S:
                return text
            assert data is not None
            await self._refresh(data, tokens)
            text = json.dumps(data, indent=2)
            self._write(text)
            return text

    async def write_back(self, text: str) -> None:
        async with self._lock:
            new = _parse(text)
            new_tokens = new.get("tokens") if new else None
            if not isinstance(new_tokens, dict) or not new_tokens.get("refresh_token"):
                return
            new_time = _last_refresh(new)
            if new_time is None:
                return
            current = _parse(self.path.read_text()) if self.path.exists() else None
            current_time = _last_refresh(current) if current else None
            if current_time is not None and new_time <= current_time:
                return
            self._write(text)

    async def _refresh(self, data: dict[str, Any], tokens: dict[str, Any]) -> None:
        body = {
            "grant_type": "refresh_token",
            "client_id": CLIENT_ID,
            "refresh_token": tokens.get("refresh_token", ""),
        }
        try:
            if self._http is not None:
                response = await self._http.post(REFRESH_URL, json=body)
            else:
                async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S) as http:
                    response = await http.post(REFRESH_URL, json=body)
        except httpx.HTTPError as error:
            # Só o tipo do erro: a mensagem pode carregar a URL/corpo, nunca tokens.
            raise ApplicationError(
                f"renovação do auth.json do Codex falhou: {type(error).__name__}"
            ) from None
        if response.status_code >= 500 or response.status_code == 429:
            raise ApplicationError(
                f"renovação do auth.json do Codex indisponível (HTTP {response.status_code})"
            )
        if not response.is_success:
            raise ApplicationError(
                f"renovação do auth.json do Codex falhou (HTTP {response.status_code}): "
                "rode `codex login` e atualize CODEX_AUTH_FILE",
                non_retryable=True,
            )
        try:
            new = response.json()
        except ValueError:
            raise ApplicationError("renovação do auth.json do Codex devolveu corpo inválido") from None
        for key in ("id_token", "access_token", "refresh_token"):
            if isinstance(new, dict) and new.get(key):
                tokens[key] = new[key]
        data["last_refresh"] = (
            datetime.fromtimestamp(self._now(), UTC).isoformat().replace("+00:00", "Z")
        )

    def _write(self, text: str) -> None:
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as file:
            file.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)
