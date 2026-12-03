"""Estado de provedores para as FakeActivities dos testes de workflow (PER-41).

A sessão fake "roda" no primeiro provedor elegível (`choose_provider` sobre `limited` e `config`)
e o anota em `providers_used`. Um limite grava o provedor em `limited`; uma sessão que termina
sem limite o limpa. O default (só claude, sem failover) reproduz o comportamento da PER-20.
"""

from datetime import datetime, timedelta

from temporalio import activity
from temporalio.exceptions import ApplicationError

from software_factory.orchestration.models import ProviderAvailability, ProviderAvailabilityRequest
from software_factory.providers.base import LimitReason, usage_limit_error
from software_factory.providers.config_store import ProviderConfig
from software_factory.providers.limit_store import ProviderLimit
from software_factory.providers.selection import ProviderChoice, choose_provider


class ProviderState:
    def init_providers(
        self,
        config: tuple[str, str | None, bool] = ("claude", None, False),
        limited: dict[str, timedelta | None] | None = None,
    ) -> None:
        self.config = ProviderConfig(*config)
        # provedor -> (resets_at em epoch s ou None, detectado em); `limited` inicial é relativo
        # ao primeiro horário visto (o relógio do ambiente de teste).
        self.limited: dict[str, tuple[int | None, datetime | None]] = {}
        self._initial_limits = dict(limited or {})
        self.providers_used: list[str] = []
        self.availability_requests: list[ProviderAvailabilityRequest] = []
        # False: o limite não é gravado (banco falhou), como `_record_limit` que só loga.
        self.record_limits = True

    def _now(self) -> datetime:
        now = activity.info().scheduled_time
        if self._initial_limits:
            for provider, resets_in in self._initial_limits.items():
                reset = int((now + resets_in).timestamp()) if resets_in is not None else None
                self.limited[provider] = (reset, now)
            self._initial_limits = {}
        return now

    def _choice(self, now: datetime, failed: ProviderLimit | None = None) -> ProviderChoice:
        limits = {
            p: ProviderLimit(p, LimitReason.FIVE_HOUR if r else LimitReason.API_CREDIT, r, d or now)
            for p, (r, d) in self.limited.items()
        }
        if failed is not None:
            limits[failed.provider] = failed
        return choose_provider(self.config, limits, now, usable=lambda _: True)

    def _no_provider_error(self, choice: ProviderChoice) -> ApplicationError:
        first = choice.blocked[0]
        reset = self.limited[first][0]
        reason = LimitReason.FIVE_HOUR if reset is not None else LimitReason.API_CREDIT
        return usage_limit_error(first, reset, "nenhum provedor elegível", reason=reason)

    def check_eligible(self) -> None:
        """No `create_sandbox`: sem elegível, o mesmo erro de limite da activity real."""
        choice = self._choice(self._now())
        if choice.provider is None:
            raise self._no_provider_error(choice)

    def start_session(self) -> str:
        """O provedor da sessão (anotado em `providers_used`)."""
        now = self._now()
        choice = self._choice(now)
        if choice.provider is None:
            raise self._no_provider_error(choice)
        self.providers_used.append(choice.provider)
        return choice.provider

    def hit_limit(self, provider: str, resets_in: timedelta | None) -> ApplicationError:
        now = self._now()
        reset = int((now + resets_in).timestamp()) if resets_in is not None else None
        if self.record_limits:
            self.limited[provider] = (reset, now)
        reason = LimitReason.FIVE_HOUR if reset is not None else LimitReason.API_CREDIT
        return usage_limit_error(provider, reset, "limite", reason=reason)

    def session_ok(self, provider: str) -> None:
        self.limited.pop(provider, None)

    @activity.defn(name="provider_availability")
    async def provider_availability(
        self, request: ProviderAvailabilityRequest
    ) -> ProviderAvailability:
        self.availability_requests.append(request)
        now = self._now()
        failed = None
        if request.failed_provider is not None:
            failed = ProviderLimit(
                request.failed_provider,
                LimitReason(request.failed_reason),
                request.failed_resets_at,
                now,
            )
        choice = self._choice(now, failed)
        return ProviderAvailability(
            choice.provider, choice.failover_from, choice.resets_at, choice.credit_retry, choice.blocked
        )
