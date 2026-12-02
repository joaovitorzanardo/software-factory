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

from software_factory.providers.base import not_configured_error
from software_factory.providers.config_store import ProviderStore
from software_factory.providers.credentials import CredentialKind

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


def validate_codex_account(text: str) -> None:
    """`ValueError` se não for um auth.json com `tokens.refresh_token` (sem ecoar o conteúdo)."""
    data = _parse(text)
    tokens = data.get("tokens") if data else None
    if not isinstance(tokens, dict) or not tokens.get("refresh_token"):
        raise ValueError("auth.json inválido: esperado um objeto JSON com tokens.refresh_token")


class CodexAuth:
    """Renovação central e write-back do auth.json; o armazenamento fica nas subclasses."""

    def __init__(
        self,
        http: httpx.AsyncClient | None = None,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._http = http
        self._now = now
        self._lock = asyncio.Lock()

    # Dica de recuperação quando a renovação é recusada (4xx); cada armazenamento diz o seu.
    _RELOGIN_HINT = "rode `codex login` e atualize o auth.json"

    async def _load(self) -> str | None:
        raise NotImplementedError

    async def _save(self, text: str) -> bool:
        """Grava o texto; `False` quando não gravou."""
        raise NotImplementedError

    def _note_handed(self, text: str) -> None:
        """Gancho: o texto que `current_text` leu e vai entregar a uma sessão."""

    def _missing_error(self) -> ApplicationError:
        return ApplicationError(
            "auth.json do Codex não encontrado: configure a credencial da conta",
            non_retryable=True,
        )

    async def current_text(self) -> str:
        async with self._lock:
            text = await self._load()
            if text is None:
                raise self._missing_error()
            self._note_handed(text)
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
            await self._save(text)
            self._note_handed(text)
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
            stored = await self._load()
            current = _parse(stored) if stored else None
            current_time = _last_refresh(current) if current else None
            if current_time is not None and new_time <= current_time:
                return
            await self._save(text)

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
                + self._RELOGIN_HINT,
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


class CodexAuthFile(CodexAuth):
    """Cópia do worker do auth.json (`CODEX_AUTH_FILE`); um lock por instância serializa tudo."""

    _RELOGIN_HINT = "rode `codex login` e atualize CODEX_AUTH_FILE"

    def __init__(
        self,
        path: Path,
        http: httpx.AsyncClient | None = None,
        now: Callable[[], float] = time.time,
    ) -> None:
        super().__init__(http, now)
        self.path = path

    async def _load(self) -> str | None:
        return self.path.read_text() if self.path.exists() else None

    async def _save(self, text: str) -> bool:
        self._write(text)
        return True

    def _write(self, text: str) -> None:
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as file:
            file.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)


class StoredCodexAuth(CodexAuth):
    """auth.json da conta ChatGPT guardado cifrado no `ProviderStore` (credencial `codex`/`account`)."""

    _RELOGIN_HINT = (
        "rode `codex login` e grave de novo com "
        "software-factory-providers set-credential codex --kind account"
    )

    def __init__(
        self,
        store: ProviderStore,
        http: httpx.AsyncClient | None = None,
        now: Callable[[], float] = time.time,
    ) -> None:
        super().__init__(http, now)
        self._store = store
        # refresh_token lido ou gravado por último por este objeto: identifica a conta quando o auth.json
        # não traz `tokens.account_id` (ver `_same_account`).
        self._handed_refresh: str | None = None

    def _missing_error(self) -> ApplicationError:
        return not_configured_error(
            "codex",
            "sem credencial de conta; grave com "
            "software-factory-providers set-credential codex --kind account",
        )

    async def _load(self) -> str | None:
        credential = await asyncio.to_thread(self._store.get_credential, "codex")
        if credential is None or credential.kind is not CredentialKind.ACCOUNT:
            return None
        return credential.value

    def _note_handed(self, text: str) -> None:
        tokens = (_parse(text) or {}).get("tokens")
        if isinstance(tokens, dict):
            self._handed_refresh = tokens.get("refresh_token")

    async def _save(self, text: str) -> bool:
        # Checar e gravar numa só chamada síncrona: sem await entre os dois, a credencial não é
        # recriada se foi removida ou trocada por api_key durante a sessão.
        def save() -> bool:
            current = self._store.get_credential("codex")
            if current is None or current.kind is not CredentialKind.ACCOUNT:
                return False
            if not self._same_account(current.value, text):
                return False
            self._store.set_credential("codex", CredentialKind.ACCOUNT, text)
            return True

        return await asyncio.to_thread(save)

    def _same_account(self, stored: str, new: str) -> bool:
        """Conta guardada e texto a gravar são a mesma conta? Evita que o write-back de uma
        sessão sobrescreva uma conta que o operador trocou durante ela.

        Com `tokens.account_id` nos dois, compara-se ele. Sem, o refresh token guardado tem de
        ser o que este objeto leu ou gravou por último: uma conta trocada tem outro refresh token.
        """

        def tokens(raw: str) -> dict[str, Any]:
            data = _parse(raw)
            value = data.get("tokens") if data else None
            return value if isinstance(value, dict) else {}

        stored_tokens, new_tokens = tokens(stored), tokens(new)
        stored_id, new_id = stored_tokens.get("account_id"), new_tokens.get("account_id")
        if stored_id and new_id:
            same = stored_id == new_id
        else:
            same = (
                self._handed_refresh is None
                or stored_tokens.get("refresh_token") == self._handed_refresh
            )
        if same:
            self._handed_refresh = new_tokens.get("refresh_token")
        return same
