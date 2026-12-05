import asyncio

from temporalio import activity

from software_factory.orchestration.event_store import EventStore
from software_factory.orchestration.models import ExecutionEvent


class EventActivities:
    def __init__(self, store: EventStore) -> None:
        self.store = store

    @activity.defn
    async def record_event(self, event: ExecutionEvent) -> None:
        """Grava o evento da execução (PER-18); erro do SQLite propaga e o retry é do workflow."""
        await asyncio.to_thread(self.store.record, event)
