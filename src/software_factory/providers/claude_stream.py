"""Leitura do stream-json do Claude Code: tokens, custo, modelo, janela de 5h e limite de uso."""

import json
import math
import re
from typing import Any

from software_factory.orchestration.models import UsageAlert
from software_factory.orchestration.token_usage import SessionUsage, TokenCounts, WindowSample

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


# Texto do `result` quando a conta bate o limite (formato antigo: `Claude AI usage limit reached|<epoch>`).
_LIMIT_TEXT_RE = re.compile(r"usage limit reached|limit reached|hit your (?:usage )?limit", re.I)
_LIMIT_EPOCH_RE = re.compile(r"\|(\d{9,})")


def _rejected_reset(info: dict[str, Any]) -> int | None:
    """`resetsAt` da janela rejeitada de um `rate_limit_info` (com `unifiedWindows`, a janela com
    `status == "rejected"`); None se faltar ou for inválido."""
    windows = info.get("unifiedWindows")
    if isinstance(windows, dict):
        for window in windows.values():
            if isinstance(window, dict) and window.get("status") == "rejected":
                value = window.get("resetsAt")
                if _number(value):
                    return int(value)
    value = info.get("resetsAt")
    return int(value) if _number(value) else None


def usage_limit(stdout: str) -> tuple[str, int | None] | None:
    """`(mensagem, resets_at)` se a sessão parou no limite de uso da conta; senão None.

    É limite quando a sessão não terminou com `result` de sucesso e houve `rate_limit_event`
    rejeitado depois da última resposta da API (`assistant`) ou o texto do último `result` fala
    de limite. Um evento rejeitado seguido de resposta da API ou de `result` de sucesso não é
    limite (o CLI seguiu)."""
    rejected: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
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
            # A API respondeu depois do evento rejeitado: o CLI seguiu (fallback, outra janela).
            rejected = None
        elif event.get("type") == "rate_limit_event":
            info = event.get("rate_limit_info")
            if isinstance(info, dict) and info.get("status") == "rejected":
                rejected = info
    text = result.get("result") if result is not None else None
    text = text if isinstance(text, str) else ""
    if result is not None and result.get("subtype") == "success" and not result.get("is_error"):
        return None
    if rejected is None and not _LIMIT_TEXT_RE.search(text):
        return None
    epoch = _LIMIT_EPOCH_RE.search(text)
    if epoch:
        resets_at: int | None = int(epoch.group(1))
    else:
        resets_at = _rejected_reset(rejected) if rejected is not None else None
    window = rejected.get("rateLimitType") if rejected is not None else None
    return text or f"limite de uso da janela {window}", resets_at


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
