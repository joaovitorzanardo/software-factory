"""Log legível de cada sessão de IA: JSONL em append, com flush a cada escrita, redação de
segredos e gzip no fim. Nunca levanta exceção: falha de disco desliga o log e a sessão segue."""

from __future__ import annotations

import gzip
import json
import logging
import re
import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import IO

from software_factory.providers.base import redact

logger = logging.getLogger(__name__)

LINE_TEXT_CAP = 500
OUTPUTS_CAP = 50
_MIN_SECRET_LEN = 8
_JWT_RE = re.compile(r"eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}")
_JSON_SECRET_RE = re.compile(
    r'("(?:access_token|refresh_token|id_token|api_key|password|secret)"\s*:\s*")[^"]*(")'
)


class LogLevel(StrEnum):
    INFO = "INFO"
    WARN = "WARN"
    ERROR = "ERROR"
    RUN = "RUN"


@dataclass(frozen=True)
class LogEntry:
    level: LogLevel
    text: str


def redact_log(text: str, secrets: Iterable[str] = ()) -> str:
    """Valores exatos de `secrets` (8+ caracteres), depois os padrões conhecidos de token."""
    for secret in secrets:
        if len(secret) >= _MIN_SECRET_LEN:
            text = text.replace(secret, "[redigido]")
    text = redact(text)
    text = _JWT_RE.sub("[redigido]", text)
    return _JSON_SECRET_RE.sub(r"\1[redigido]\2", text)


def clip(text: str, cap: int = LINE_TEXT_CAP) -> str:
    text = text.replace("\r", " ").replace("\n", " ").strip()
    if len(text) <= cap:
        return text
    return text[: cap - 1] + "…"


def compact_count(n: int) -> str:
    if n < 1000:
        return str(n)
    if n < 999_950:
        return f"{n / 1000:.1f}K"
    return f"{n / 1_000_000:.1f}M"


def _now() -> datetime:
    return datetime.now(UTC)


class SessionLogWriter:
    def __init__(
        self,
        log_dir: str,
        key: str,
        *,
        secrets: Iterable[str] = (),
        raw: bool = True,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._secrets = tuple(secrets)
        self._clock = clock
        self._log_file: IO[str] | None = None
        self._raw_file: IO[str] | None = None
        self._raw_buffer = ""
        self._closed = False
        self._final: tuple[str | None, str | None] | None = None
        self.log_path: str | None = None
        self.raw_path: str | None = None
        try:
            day_dir = Path(log_dir) / clock().astimezone(UTC).strftime("%Y-%m-%d")
            day_dir.mkdir(parents=True, exist_ok=True)
            self._log_file = self._open(day_dir / f"{key}.jsonl")
            self.log_path = str(day_dir / f"{key}.jsonl")
            if raw:
                self._raw_file = self._open(day_dir / f"{key}.raw.jsonl")
                self.raw_path = str(day_dir / f"{key}.raw.jsonl")
        except OSError as exc:
            self._disable(exc)

    @staticmethod
    def _open(path: Path) -> IO[str]:
        return open(path, "a", encoding="utf-8", errors="replace")

    def _disable(self, exc: Exception) -> None:
        if self._final is None:
            logger.warning("Log de sessão desligado: %s", exc)
        for f in (self._log_file, self._raw_file):
            if f is not None:
                try:
                    f.close()
                except OSError:
                    pass
        self._log_file = self._raw_file = None
        self.log_path = self.raw_path = None
        self._raw_buffer = ""
        self._closed = True
        self._final = (None, None)

    def write(self, entry: LogEntry) -> None:
        if self._log_file is None:
            return
        try:
            text = clip(redact_log(entry.text, self._secrets))
            line = json.dumps(
                {
                    "ts": self._clock().astimezone(UTC).isoformat(timespec="milliseconds"),
                    "level": str(entry.level),
                    "text": text,
                },
                ensure_ascii=False,
            )
            self._log_file.write(line + "\n")
            self._log_file.flush()
        except (OSError, ValueError) as exc:
            self._disable(exc)

    def write_raw(self, chunk: str) -> None:
        if self._raw_file is None:
            return
        try:
            self._raw_buffer += chunk
            if "\n" not in self._raw_buffer:
                return
            complete, _, self._raw_buffer = self._raw_buffer.rpartition("\n")
            self._raw_file.write(redact_log(complete, self._secrets) + "\n")
            self._raw_file.flush()
        except (OSError, ValueError) as exc:
            self._disable(exc)

    def close(self) -> tuple[str | None, str | None]:
        if self._final is not None:
            return self._final
        try:
            if self._raw_file is not None and self._raw_buffer:
                self._raw_file.write(redact_log(self._raw_buffer, self._secrets) + "\n")
                self._raw_buffer = ""
        except (OSError, ValueError) as exc:
            self._disable(exc)
            return self._final or (None, None)
        for f in (self._log_file, self._raw_file):
            if f is not None:
                try:
                    f.close()
                except OSError:
                    pass
        self._log_file = self._raw_file = None
        self._final = (self._gzip(self.log_path), self._gzip(self.raw_path))
        self.log_path, self.raw_path = self._final
        return self._final

    @staticmethod
    def _gzip(path: str | None) -> str | None:
        if path is None:
            return None
        try:
            with open(path, "rb") as src, gzip.open(path + ".gz", "wb") as dst:
                shutil.copyfileobj(src, dst)
            Path(path).unlink()
            return path + ".gz"
        except OSError as exc:
            logger.warning("Falha ao comprimir o log %s: %s", path, exc)
            return path
