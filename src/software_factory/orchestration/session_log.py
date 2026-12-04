"""Log legível de cada sessão de IA: JSONL em append, com flush a cada escrita, redação de
segredos e gzip no fim. Nunca levanta exceção: falha de disco desliga o log e a sessão segue."""

from __future__ import annotations

import gzip
import json
import logging
import re
import shutil
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from pathlib import Path
from typing import IO

from software_factory.orchestration.log_store import SessionStatus
from software_factory.orchestration.token_usage import SessionUsage
from software_factory.providers.base import redact

logger = logging.getLogger(__name__)

LINE_TEXT_CAP = 500
OUTPUTS_CAP = 50
TEST_LOG_HEAD_LINES = 3000
TEST_LOG_TAIL_LINES = 1000
_MIN_SECRET_LEN = 8
_JWT_RE = re.compile(r"eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}")
_SECRET_KEYS = r"(?:access_token|refresh_token|id_token|api_key|password|secret)"
# Valor de chave JSON sensível. Forma simples: `"refresh_token": "..."`, com `\"` dentro do valor.
_JSON_SECRET_RE = re.compile(rf'("{_SECRET_KEYS}"\s*:\s*")(?:[^"\\]|\\.)*')
# Forma escapada, do JSON dentro de uma string JSON (o bruto: ex. `cat auth.json` num evento do
# Codex): `\"refresh_token\": \"...\"`. Dentro do valor, `\\\"` é aspa, `\\\\` é barra e `\\x`
# é outro escape; o valor acaba no `\"` seguinte.
_ESCAPED_JSON_SECRET_RE = re.compile(
    rf'(\\"{_SECRET_KEYS}\\"\s*:\s*\\")(?:\\\\\\"|\\\\\\\\|\\\\[^"\\]|[^"\\])*'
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
    text = _ESCAPED_JSON_SECRET_RE.sub(r"\1[redigido]", text)
    return _JSON_SECRET_RE.sub(r"\1[redigido]", text)


def clip(text: str, cap: int = LINE_TEXT_CAP) -> str:
    text = text.replace("\r", " ").replace("\n", " ").strip()
    if len(text) <= cap:
        return text
    return text[: cap - 1] + "…"


class JsonLines:
    """Remonta em linhas o stdout que chega em chunks e devolve os objetos JSON das linhas
    completas; linha que não é JSON (ou não é objeto) fica de fora."""

    def __init__(self) -> None:
        self._pending = ""

    def feed(self, chunk: str) -> list[dict[str, Any]]:
        *lines, self._pending = (self._pending + chunk).split("\n")
        events: list[dict[str, Any]] = []
        for line in lines:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict):
                events.append(event)
        return events


def strings(value: Any) -> list[str]:
    """Todas as strings de um valor JSON aninhado."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in strings(v)]
    return []


class SessionTrace:
    """Skills usadas e arquivos escritos de uma sessão, em ordem de primeira aparição; caminhos
    relativos ao repo."""

    def __init__(self, repo_dir: str, skills_dir: str) -> None:
        self._repo_prefix = repo_dir.rstrip("/") + "/"
        self._skills_re = re.compile(re.escape(skills_dir.rstrip("/")) + r"/([\w.-]+)/")
        self._skills: dict[str, None] = {}
        self._outputs: dict[str, None] = {}

    def path(self, path: str) -> str:
        return path.removeprefix(self._repo_prefix)

    def skill(self, name: str) -> None:
        self._skills.setdefault(name)

    def skills_in(self, texts: Iterable[str]) -> None:
        for text in texts:
            for name in self._skills_re.findall(text):
                self.skill(name)

    def output(self, shown: str) -> None:
        if len(self._outputs) < OUTPUTS_CAP:
            self._outputs.setdefault(shown)

    def skills(self) -> tuple[str, ...]:
        return tuple(self._skills)

    def outputs(self) -> tuple[str, ...]:
        return tuple(self._outputs)


def compact_count(n: int) -> str:
    if n < 1000:
        return str(n)
    if n < 999_950:
        return f"{n / 1000:.1f}K"
    return f"{n / 1_000_000:.1f}M"


def finish_line(status: SessionStatus, usage: SessionUsage | None, error: str | None) -> LogEntry:
    """Última linha do log da sessão: o desfecho e, quando medidos, tokens e custo."""
    if status == SessionStatus.FAILED:
        parts, level = ["Session failed", error or "error"], LogLevel.ERROR
    elif status == SessionStatus.TIMEOUT:
        parts, level = ["Session timed out"], LogLevel.ERROR
    elif status == SessionStatus.INTERRUPTED:
        parts, level = ["Session interrupted"], LogLevel.WARN
    else:
        parts, level = ["Session finished"], LogLevel.INFO
    if usage is not None:
        t = usage.tokens
        tokens_in = t.input_tokens + t.cache_creation_tokens + t.cache_read_tokens
        parts += [f"{compact_count(tokens_in)} in", f"{compact_count(t.output_tokens)} out"]
        if usage.cost_usd is not None:
            parts.append(f"${usage.cost_usd:.2f}")
    return LogEntry(level, " · ".join(parts))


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

    def line_text(self, text: str) -> str:
        """O texto como vai para o disco: redigido e só depois cortado, para um segredo que
        atravessa o limite de `LINE_TEXT_CAP` não sobrar como pedaço que os padrões não casam."""
        return clip(redact_log(text, self._secrets))

    def write(self, entry: LogEntry) -> None:
        if self._log_file is None:
            return
        try:
            text = self.line_text(entry.text)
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


class TestOutputLog:
    """Saída do comando de testes no log: as primeiras `head` linhas ao vivo e só as últimas
    `tail` do resto (`finish` escreve o aviso de omitidas e a cauda). stdout e stderr têm cada
    um o próprio buffer de linha."""

    __test__ = False  # não é uma classe de teste para o unittest/pytest

    def __init__(
        self,
        writer: SessionLogWriter,
        head: int = TEST_LOG_HEAD_LINES,
        tail: int = TEST_LOG_TAIL_LINES,
    ) -> None:
        self._writer = writer
        self._head = head
        self._tail: deque[str] = deque(maxlen=tail)
        self._buffers = {"stdout": "", "stderr": ""}
        self._lines = 0

    def feed(self, stream: str, chunk: str) -> None:
        *complete, rest = (self._buffers[stream] + chunk).replace("\r\n", "\n").split("\n")
        # Uma linha sem fim (barra de progresso) não cresce sem limite: o log corta em LINE_TEXT_CAP.
        self._buffers[stream] = rest[: 2 * LINE_TEXT_CAP]
        for line in complete:
            self._line(line)

    def _line(self, line: str) -> None:
        self._lines += 1
        if self._lines <= self._head:
            self._writer.write(LogEntry(LogLevel.INFO, line))
        else:
            # Redige antes de cortar (como o `write`); a cauda guarda no máximo `tail` linhas curtas.
            self._tail.append(self._writer.line_text(line))

    def finish(self) -> None:
        for stream, rest in self._buffers.items():
            self._buffers[stream] = ""
            if rest:
                self._line(rest)
        omitted = self._lines - self._head - len(self._tail)
        if omitted > 0:
            self._writer.write(LogEntry(LogLevel.WARN, f"… {omitted} lines omitted"))
        for line in self._tail:
            self._writer.write(LogEntry(LogLevel.INFO, line))
        self._tail.clear()
