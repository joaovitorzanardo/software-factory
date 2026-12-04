"""Leitura do stream-json do Claude Code: tokens, custo, modelo, janela de 5h e limite de uso."""

import json
import math
import re
from typing import Any

from software_factory.orchestration.models import UsageAlert
from software_factory.orchestration.session_log import OUTPUTS_CAP, LogEntry, LogLevel, clip
from software_factory.orchestration.token_usage import SessionUsage, TokenCounts, WindowSample
from software_factory.providers.base import LimitReason

# "Sessão" da assinatura: a janela de 5 horas. As janelas de 7 dias não avisam.
SESSION_WINDOW = "five_hour"
SESSION_ALERT_THRESHOLD = 0.8


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def five_hour_window(event: dict[str, Any]) -> tuple[float, int] | None:
    """`(utilization, resets_at)` da janela de sessão num `rate_limit_event`; None se faltar ou for inválido."""
    if event.get("type") != "rate_limit_event":
        return None
    info = event.get("rate_limit_info")
    if not isinstance(info, dict):
        return None
    windows = info.get("unifiedWindows")
    if isinstance(windows, dict):
        window = windows.get(SESSION_WINDOW)
    elif info.get("rateLimitType") == SESSION_WINDOW:
        # CLI mais velho, sem unifiedWindows: o topo descreve a janela que limita agora.
        window = info
    else:
        window = None
    if not isinstance(window, dict):
        return None
    utilization, resets_at = window.get("utilization"), window.get("resetsAt")
    if not _number(utilization) or not _number(resets_at):
        return None
    return utilization, int(resets_at)


# Texto do `result` quando a conta bate o limite (formato antigo: `Claude AI usage limit reached|<epoch>`;
# o limite semanal escreve "You've hit your weekly limit").
_LIMIT_TEXT_RE = re.compile(r"usage limit reached|limit reached|hit your (?:\w+ )?limit", re.I)
_LIMIT_EPOCH_RE = re.compile(r"\|(\d{9,})")
_WEEKLY_TEXT_RE = re.compile(r"weekly", re.I)
# Crédito de API zerado (API key sem saldo): erro de cobrança, sem horário de reset.
_CREDIT_TEXT_RE = re.compile(r"credit balance is too low|insufficient credit|billing_error", re.I)
_BILLING_ERROR = "billing_error"


def _window_reason(name: Any) -> LimitReason:
    if name == SESSION_WINDOW:
        return LimitReason.FIVE_HOUR
    if isinstance(name, str) and name.startswith("seven_day"):
        return LimitReason.SEVEN_DAY
    return LimitReason.UNKNOWN


def _rejected_window(info: dict[str, Any]) -> tuple[int | None, LimitReason]:
    """`(resets_at, motivo)` da janela rejeitada de um `rate_limit_info`. Com `unifiedWindows`,
    entre as janelas com `status == "rejected"` vale a de maior `resetsAt`; sem elas, o topo
    (`resetsAt`, `rateLimitType`)."""
    windows = info.get("unifiedWindows")
    if isinstance(windows, dict):
        rejected = [
            (int(window["resetsAt"]), _window_reason(name))
            for name, window in windows.items()
            if isinstance(window, dict)
            and window.get("status") == "rejected"
            and _number(window.get("resetsAt"))
        ]
        if rejected:
            return max(rejected, key=lambda item: item[0])
    value = info.get("resetsAt")
    return (int(value) if _number(value) else None), _window_reason(info.get("rateLimitType"))


def _synthetic(event: dict[str, Any]) -> bool:
    """Um `assistant` que o próprio CLI escreveu para um erro de API (não é resposta da API)."""
    message = event.get("message")
    model = message.get("model") if isinstance(message, dict) else None
    return bool(event.get("isApiErrorMessage")) or model == "<synthetic>"


def usage_limit(stdout: str) -> tuple[str, int | None, LimitReason] | None:
    """`(mensagem, resets_at, motivo)` se a sessão parou no limite de uso da conta; senão None.

    Um `rate_limit_event` rejeitado ainda valendo dá a janela e o reset. Sem ele, crédito de API
    zerado (texto do `result` ou `assistant` com `error == "billing_error"`) é `API_CREDIT`, sem
    reset. É limite quando a sessão não terminou com `result` de
    sucesso e houve `rate_limit_event` rejeitado depois da última resposta real da API
    (`assistant` não sintético) ou o texto do último `result` fala de limite. Um evento
    rejeitado seguido de resposta da API ou de `result` de sucesso não é limite (o CLI seguiu)."""
    rejected: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    billing = False
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "result":
            result = event
        elif event.get("type") == "assistant":
            if event.get("error") == _BILLING_ERROR:
                billing = True
            if not _synthetic(event):
                # A API respondeu depois do evento rejeitado: o CLI seguiu (fallback, outra janela).
                rejected = None
                billing = False
        elif event.get("type") == "rate_limit_event":
            info = event.get("rate_limit_info")
            if isinstance(info, dict) and info.get("status") == "rejected":
                rejected = info
    text = result.get("result") if result is not None else None
    text = text if isinstance(text, str) else ""
    if result is not None and result.get("subtype") == "success" and not result.get("is_error"):
        return None
    if rejected is None and (billing or _CREDIT_TEXT_RE.search(text)):
        return text or "crédito da API zerado", None, LimitReason.API_CREDIT
    if rejected is None and not _LIMIT_TEXT_RE.search(text):
        return None
    if rejected is not None:
        resets_at, reason = _rejected_window(rejected)
    else:
        resets_at = None
        reason = LimitReason.SEVEN_DAY if _WEEKLY_TEXT_RE.search(text) else LimitReason.UNKNOWN
    epoch = _LIMIT_EPOCH_RE.search(text)
    if epoch:
        resets_at = int(epoch.group(1))
    window = rejected.get("rateLimitType") if rejected is not None else None
    return text or f"limite de uso da janela {window}", resets_at, reason


def session_usage(event: dict[str, Any]) -> UsageAlert | None:
    """O alerta se o evento mostra a janela de sessão em ou acima do limiar; senão None."""
    window = five_hour_window(event)
    if window is None or window[0] < SESSION_ALERT_THRESHOLD:
        return None
    return UsageAlert(window=SESSION_WINDOW, utilization=window[0], resets_at=window[1])


class UsageWatcher:
    """Remonta as linhas do stdout em chunks e emite no máximo um alerta por janela."""

    def __init__(self, source: str) -> None:
        self.source = source
        self._pending = ""
        self._seen: set[int] = set()

    def feed(self, chunk: str) -> list[UsageAlert]:
        *lines, self._pending = (self._pending + chunk).split("\n")
        alerts: list[UsageAlert] = []
        for line in lines:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            alert = session_usage(event) if isinstance(event, dict) else None
            if alert is None or alert.resets_at in self._seen:
                continue
            self._seen.add(alert.resets_at)
            alerts.append(UsageAlert(alert.window, alert.utilization, alert.resets_at, self.source))
        return alerts


def _counts(usage: Any) -> TokenCounts | None:
    if not isinstance(usage, dict):
        return None

    def field(name: str) -> int:
        value = usage.get(name)
        return int(value) if _number(value) else 0

    return TokenCounts(
        field("input_tokens"),
        field("output_tokens"),
        field("cache_creation_input_tokens"),
        field("cache_read_input_tokens"),
    )


class TokenMeter:
    """Remonta as linhas do stdout em chunks e acumula tokens, custo e utilização da janela."""

    def __init__(self) -> None:
        self._pending = ""
        self._assistant: dict[str, TokenCounts] = {}  # último uso visto por message.id
        self._result: TokenCounts | None = None
        self._cost: float | None = None
        self._model: str | None = None
        self._windows: dict[int, WindowSample] = {}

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
        if kind == "system" and event.get("subtype") == "init":
            model = event.get("model")
            self._model = model if isinstance(model, str) else self._model
        elif kind == "assistant":
            message = event.get("message")
            counts = _counts(message.get("usage")) if isinstance(message, dict) else None
            message_id = message.get("id") if isinstance(message, dict) else None
            if counts is not None and isinstance(message_id, str):
                self._assistant[message_id] = counts
        elif kind == "result":
            self._result = _counts(event.get("usage")) or self._result
            cost = event.get("total_cost_usd")
            self._cost = float(cost) if _number(cost) else self._cost
        elif kind == "rate_limit_event":
            window = five_hour_window(event)
            if window is not None:
                utilization, resets_at = window
                seen = self._windows.get(resets_at)
                first = seen.first if seen else utilization
                self._windows[resets_at] = WindowSample(resets_at, first, utilization)

    def usage(self) -> SessionUsage | None:
        # A última linha (o `result`) pode chegar sem "\n": se já é um JSON completo, processa
        # uma vez e limpa o buffer; se ainda está incompleta, segue no buffer.
        if self._pending and self._parse(self._pending):
            self._pending = ""
        if self._result is None and not self._assistant and not self._windows:
            return None
        if self._result is not None:
            tokens, complete = self._result, True
        else:
            tokens, complete = sum(self._assistant.values(), TokenCounts()), False
        return SessionUsage(
            tokens=tokens,
            cost_usd=self._cost,
            model=self._model,
            complete=complete,
            windows=tuple(self._windows.values()),
        )


_EDIT_TOOLS = {"Edit": "Edited", "MultiEdit": "Edited", "NotebookEdit": "Edited", "Write": "Wrote"}


def _input_path(tool_input: dict[str, Any]) -> str | None:
    for key in ("file_path", "notebook_path", "path"):
        value = tool_input.get(key)
        if isinstance(value, str):
            return value
    return None


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


class LogFormatter:
    """Remonta as linhas do stdout em chunks e as converte em linhas de log legíveis, além de
    anotar as skills usadas e os arquivos escritos."""

    def __init__(self, repo_dir: str, skills_dir: str) -> None:
        self._repo_prefix = repo_dir.rstrip("/") + "/"
        self._skills_re = re.compile(re.escape(skills_dir.rstrip("/")) + r"/([\w.-]+)/")
        self._pending = ""
        self._tools: dict[str, str] = {}
        self._skills: dict[str, None] = {}
        self._outputs: dict[str, None] = {}

    def skills(self) -> tuple[str, ...]:
        return tuple(self._skills)

    def outputs(self) -> tuple[str, ...]:
        return tuple(self._outputs)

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

    def _path(self, path: str) -> str:
        return path.removeprefix(self._repo_prefix)

    def _handle(self, event: dict[str, Any]) -> list[LogEntry]:
        kind = event.get("type")
        if kind == "assistant":
            return self._assistant(event.get("message"))
        if kind == "user":
            return self._user(event.get("message"))
        if kind == "result":
            if event.get("subtype") == "success" and not event.get("is_error"):
                text = event.get("result")
                return [LogEntry(LogLevel.INFO, clip(f"Result: {text}"))] if isinstance(text, str) else []
            return [LogEntry(LogLevel.ERROR, clip(f"Claude Code failed: {event.get('subtype')}"))]
        if kind == "rate_limit_event":
            info = event.get("rate_limit_info")
            if isinstance(info, dict) and info.get("status") == "rejected":
                return [LogEntry(LogLevel.ERROR, "Usage limit reached")]
        return []

    def _assistant(self, message: Any) -> list[LogEntry]:
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            return []
        entries: list[LogEntry] = []
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                entries.append(LogEntry(LogLevel.INFO, clip(block["text"])))
            elif block.get("type") == "tool_use" and isinstance(block.get("name"), str):
                entries.append(self._tool_use(block))
        return entries

    def _tool_use(self, block: dict[str, Any]) -> LogEntry:
        name = block["name"]
        raw = block.get("input")
        tool_input = raw if isinstance(raw, dict) else {}
        if isinstance(block.get("id"), str):
            self._tools[block["id"]] = name
        for text in _strings(tool_input):
            for skill in self._skills_re.findall(text):
                self._skills.setdefault(skill)
        path = _input_path(tool_input)
        shown = self._path(path) if path is not None else None
        if name == "Skill":
            skill = tool_input.get("skill") or tool_input.get("command")
            if isinstance(skill, str):
                self._skills.setdefault(skill)
                return LogEntry(LogLevel.INFO, clip(f"Skill {skill}"))
        if name in _EDIT_TOOLS and shown is not None:
            if len(self._outputs) < OUTPUTS_CAP:
                self._outputs.setdefault(shown)
            return LogEntry(LogLevel.INFO, clip(f"{_EDIT_TOOLS[name]} {shown}"))
        if name == "Read" and shown is not None:
            return LogEntry(LogLevel.INFO, clip(f"Read {shown}"))
        if name == "Bash" and isinstance(tool_input.get("command"), str):
            return LogEntry(LogLevel.RUN, clip(f"Bash {tool_input['command']}"))
        if name in ("Grep", "Glob") and isinstance(tool_input.get("pattern"), str):
            return LogEntry(LogLevel.INFO, clip(f"{name} {tool_input['pattern']}"))
        return LogEntry(LogLevel.INFO, clip(name))

    def _user(self, message: Any) -> list[LogEntry]:
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            return []
        entries: list[LogEntry] = []
        for block in content:
            if not (
                isinstance(block, dict)
                and block.get("type") == "tool_result"
                and block.get("is_error")
            ):
                continue
            tool = self._tools.get(block.get("tool_use_id"), "Tool")
            text = "\n".join(_strings(block.get("content"))).strip()
            first = text.splitlines()[0] if text else ""
            entries.append(LogEntry(LogLevel.ERROR, clip(f"{tool} failed: {first}")))
        return entries
