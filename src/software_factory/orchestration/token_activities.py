import asyncio

from temporalio import activity

from software_factory.orchestration.models import StageSpend, StageSpendRequest, UsageReportRequest
from software_factory.orchestration.token_store import TokenStore
from software_factory.orchestration.token_usage import render_usage_comment


class TokenUsageActivities:
    def __init__(self, store: TokenStore) -> None:
        self.store = store

    @activity.defn
    async def token_usage_report(self, request: UsageReportRequest) -> str:
        """Corpo do comentário de tokens da issue, montado a partir do SQLite."""
        usage = await asyncio.to_thread(self.store.issue_usage, request.issue_id)
        return render_usage_comment(usage, request.final)

    @activity.defn
    async def stage_spend(self, request: StageSpendRequest) -> StageSpend:
        """Gasto da execução do workflow (orçamento da PER-49): custo conhecido e a maior fatia."""
        usage = await asyncio.to_thread(self.store.run_usage, request.workflow_id, request.run_id)
        if usage is None:
            return StageSpend()
        provider, share = max(usage.shares, key=lambda item: item[1], default=("", 0.0))
        return StageSpend(usage.cost_usd or 0.0, share, provider)
