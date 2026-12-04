"""Leitura do JSONL do Codex CLI (`codex exec --json` e rollout): resumo, tokens, custo, janela e limite."""

import json
import math
import shlex
from typing import Any

from temporalio.exceptions import ApplicationError

from software_factory.orchestration.models import SessionResult, UsageAlert
from software_factory.orchestration.session_log import LogEntry, LogLevel, SessionTrace, clip
from software_factory.orchestration.token_usage import SessionUsage, TokenCounts, WindowSample
from software_factory.providers.base import SESSION_SUMMARY_CAP, LimitReason, redact

# (entrada, entrada em cache, saída) em USD por 1M de tokens. Modelo fora da tabela: sem custo.
PRICES_USD_PER_MTOK: dict[str, tuple[float, float, float]] = {"gpt-6.2-sol": (2.00, 0.10, 10.00)}

SESSION_WINDOW = "five_hour"
SESSION_ALERT_THRESHOLD = 0.8
LIMIT_PREFIXES = ("You’ve hit your usage limit", "You've hit your usage limit")
LIMIT_MARKERS = ("Quota exceeded", "has reached its spend limit")


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _events(text: str) -> list[dict[str, Any]]:
    events = []
    for line in text.split("\n"):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _token_count(event: dict[str, Any]) -> dict[str, Any] | None:
    """O payload de um `token_count` do rollout (`event_msg`); None para outros eventos."""
    payload = event.get("payload")
    if event.get("type") != "event_msg" or not isinstance(payload, dict):
        return None
    return payload if payload.get("type") == "token_count" else None


def _primary(payload: dict[str, Any]) -> tuple[float, int] | None:
    """`(utilização 0-1, resets_at)` da janela `primary`; None se faltar ou for inválida."""
    limits = payload.get("rate_limits")
    primary = limits.get("primary") if isinstance(limits, dict) else None
    if not isinstance(primary, dict):
        return None
    used, resets_at = primary.get("used_percent"), primary.get("resets_at")
    if not _number(used) or not _number(resets_at):
        return None
    return used / 100, int(resets_at)


def _counts(usage: Any) -> TokenCounts | None:
    if not isinstance(usage, dict):
        return None

    def field(name: str) -> int:
        value = usage.get(name)
        return int(value) if _number(value) else 0

    cached = field("cached_input_tokens")
    return TokenCounts(
        max(field("input_tokens") - cached, 0),
        field("output_tokens"),
        field("cache_write_input_tokens"),
        cached,
    )


def _cost(model: str, tokens: TokenCounts) -> float | None:
    prices = PRICES_USD_PER_MTOK.get(model)
    if prices is None:
        return None
    price_in, price_cached, price_out = prices
    return (
        tokens.input_tokens * price_in
        + tokens.cache_read_tokens * price_cached
        + tokens.output_tokens * price_out
    ) / 1_000_000


class UsageWatcher:
    """Remonta as linhas em chunks e emite no máximo um alerta por janela."""

    def __init__(self, source: str) -> None:
        self.source = source
        self._pending = ""
        self._seen: set[int] = set()

    def feed(self, chunk: str) -> list[UsageAlert]:
        *lines, self._pending = (self._pending + chunk).split("\n")
        alerts: list[UsageAlert] = []
        for event in _events("\n".join(lines)):
            payload = _token_count(event)
            window = _primary(payload) if payload is not None else None
            if window is None or window[0] < SESSION_ALERT_THRESHOLD or window[1] in self._seen:
                continue
            self._seen.add(window[1])
            alerts.append(UsageAlert(SESSION_WINDOW, window[0], window[1], self.source, provider="codex"))
        return alerts


class TokenMeter:
    """Remonta as linhas (stdout e rollout) em chunks e acumula tokens, custo e utilização da janela."""

    def __init__(self, model: str) -> None:
        self._model = model
        self._pending = ""
        self._thread_id: str | None = None
        self._completed: TokenCounts | None = None
        self._rollout: TokenCounts | None = None
        self._windows: dict[int, WindowSample] = {}

    @property
    def thread_id(self) -> str | None:
        return self._thread_id

    def feed(self, chunk: str) -> None:
        *lines, self._pending = (self._pending + chunk).split("\n")
        for line in lines:
            self._parse(line)

    def _parse(self, line: str) -> bool:
        """False se a linha não é JSON válido (pode estar incompleta)."""
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return False
        if isinstance(event, dict):
            self._handle(event)
        return True

    def _handle(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "thread.started":
            thread_id = event.get("thread_id")
            self._thread_id = thread_id if isinstance(thread_id, str) else self._thread_id
        elif kind == "turn.completed":
            self._completed = _counts(event.get("usage")) or self._completed
        payload = _token_count(event)
        if payload is None:
            return
        info = payload.get("info")
        if isinstance(info, dict):
            self._rollout = _counts(info.get("total_token_usage")) or self._rollout
        window = _primary(payload)
        if window is not None:
            utilization, resets_at = window
            seen = self._windows.get(resets_at)
            first = seen.first if seen else utilization
            self._windows[resets_at] = WindowSample(resets_at, first, utilization)

    def usage(self) -> SessionUsage | None:
        if self._pending and self._parse(self._pending):
            self._pending = ""
        if self._completed is None and self._rollout is None and not self._windows:
            return None
        if self._completed is not None:
            tokens, complete = self._completed, True
        else:
            tokens, complete = self._rollout or TokenCounts(), False
        return SessionUsage(
            tokens=tokens,
            cost_usd=_cost(self._model, tokens),
            model=self._model,
            complete=complete,
            windows=tuple(self._windows.values()),
        )


def _failures(events: list[dict[str, Any]]) -> list[str]:
    """Mensagens de falha, em ordem: todo `turn.failed` e os `error` sem `turn.completed` depois.

    O exec emite `error` não fatal (ex.: "stream disconnected, retrying") e segue; esses
    não derrubam uma sessão que terminou."""
    found: list[tuple[str, bool]] = []  # (mensagem, fatal)
    for event in events:
        kind = event.get("type")
        if kind == "turn.completed":
            found = [item for item in found if item[1]]
            continue
        if kind not in ("error", "turn.failed"):
            continue
        raw = event.get("message")
        if raw is None and isinstance(event.get("error"), dict):
            raw = event["error"].get("message")
        found.append((raw if isinstance(raw, str) else "erro desconhecido", kind == "turn.failed"))
    return [message for message, _ in found]


def _failure(events: list[dict[str, Any]]) -> str | None:
    """Mensagem da última falha; None se não houve falha."""
    failures = _failures(events)
    return failures[-1] if failures else None


def parse_result(stdout: str) -> str:
    """Texto do último `agent_message`; ApplicationError se a sessão falhou ou não terminou."""
    events = _events(stdout)
    failure = _failure(events)
    if failure is not None:
        raise ApplicationError(f"Codex falhou: {failure}")
    if not any(event.get("type") == "turn.completed" for event in events):
        raise ApplicationError("Codex terminou sem turn.completed")
    text: str | None = None
    for event in events:
        item = event.get("item")
        if (
            event.get("type") == "item.completed"
            and isinstance(item, dict)
            and item.get("type") == "agent_message"
            and isinstance(item.get("text"), str)
        ):
            text = item["text"]
    if text is None:
        raise ApplicationError("Codex terminou sem agent_message")
    return text


def parse_session_result(stdout: str) -> SessionResult:
    """Resumo (sem segredos, limitado) da sessão; o Codex não informa negativas de permissão."""
    return SessionResult(redact(parse_result(stdout))[:SESSION_SUMMARY_CAP], ())


def usage_limit(stdout: str, log: str) -> tuple[str, int | None, LimitReason] | None:
    """`(mensagem, resets_at, motivo)` se a sessão parou no limite de uso da conta; senão None.

    O motivo vem da janela cheia (≥ 100%) de maior `resets_at`: `primary` → 5h, `secondary` →
    semanal; sem janela cheia, `UNKNOWN`."""
    message = next(
        (
            m
            for m in _failures(_events(stdout))
            if (m.startswith(LIMIT_PREFIXES) or any(k in m for k in LIMIT_MARKERS))
        ),
        None,
    )
    if message is None:
        return None
    limits = None
    for event in _events(log):
        payload = _token_count(event)
        if payload is not None and isinstance(payload.get("rate_limits"), dict):
            limits = payload["rate_limits"]
    reasons = {"primary": LimitReason.FIVE_HOUR, "secondary": LimitReason.SEVEN_DAY}
    resets = [
        (int(window["resets_at"]), reasons[name])
        for name in ("primary", "secondary")
        if limits is not None
        and isinstance(window := limits.get(name), dict)
        and _number(window.get("used_percent"))
        and window["used_percent"] >= 100
        and _number(window.get("resets_at"))
    ]
    if not resets:
        return message, None, LimitReason.UNKNOWN
    resets_at, reason = max(resets, key=lambda item: item[0])
    return message, resets_at, reason


_FILE_VERBS = {"add": "Wrote", "delete": "Deleted"}


def _command_text(command: str) -> str:
    """O comando sem o invólucro `/bin/bash -lc '<cmd>'`; sem ele (ou com aspas ruins), o inteiro."""
    try:
        parts = shlex.split(command)
    except ValueError:
        return command
    if len(parts) == 3 and parts[1] == "-lc" and parts[0].endswith(("bash", "sh")):
        return parts[2]
    return command


class LogFormatter:
    """Remonta as linhas do JSONL em chunks e as converte em linhas de log legíveis, além de
    anotar as skills usadas e os arquivos escritos. Linhas do rollout não geram log."""

    def __init__(self, repo_dir: str, skills_dir: str) -> None:
        self._trace = SessionTrace(repo_dir, skills_dir)
        self._pending = ""

    def skills(self) -> tuple[str, ...]:
        return self._trace.skills()

    def outputs(self) -> tuple[str, ...]:
        return self._trace.outputs()

    def feed(self, chunk: str) -> list[LogEntry]:
        *lines, self._pending = (self._pending + chunk).split("\n")
        entries: list[LogEntry] = []
        for line in lines:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict):
                entries.extend(self._handle(event))
        return entries

    def _handle(self, event: dict[str, Any]) -> list[LogEntry]:
        kind = event.get("type")
        if kind == "turn.failed":
            error = event.get("error")
            message = error.get("message") if isinstance(error, dict) else None
            return [LogEntry(LogLevel.ERROR, clip(message))] if isinstance(message, str) else []
        if kind == "error":
            message = event.get("message")
            return [LogEntry(LogLevel.ERROR, clip(message))] if isinstance(message, str) else []
        item = event.get("item")
        if kind not in ("item.started", "item.completed") or not isinstance(item, dict):
            return []
        completed = kind == "item.completed"
        item_type = item.get("type")
        if item_type == "agent_message" and completed and isinstance(item.get("text"), str):
            return [LogEntry(LogLevel.INFO, clip(item["text"]))]
        if item_type == "command_execution" and isinstance(item.get("command"), str):
            command = _command_text(item["command"])
            if not completed:
                self._trace.skills_in([item["command"]])
                return [LogEntry(LogLevel.RUN, clip(f"Bash {command}"))]
            code = item.get("exit_code")
            if isinstance(code, int) and not isinstance(code, bool) and code != 0:
                return [LogEntry(LogLevel.ERROR, clip(f"Exit {code}: {command}"))]
        if item_type == "file_change" and completed:
            return self._file_change(item.get("changes"))
        return []

    def _file_change(self, changes: Any) -> list[LogEntry]:
        entries: list[LogEntry] = []
        for change in changes if isinstance(changes, list) else []:
            path = change.get("path") if isinstance(change, dict) else None
            if not isinstance(path, str):
                continue
            kind = change.get("kind")
            shown = self._trace.path(path)
            if kind != "delete":
                self._trace.output(shown)
            verb = _FILE_VERBS.get(kind, "Edited") if isinstance(kind, str) else "Edited"
            entries.append(LogEntry(LogLevel.INFO, clip(f"{verb} {shown}")))
        return entries
