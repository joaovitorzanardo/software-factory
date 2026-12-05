"""Backfill dos metadados das issues que já têm sessões ou eventos mas não têm linha em `issues`
(PER-26). Busca cada uma no Linear e grava projeto e issue sem `target` (repo e branch ficam
vazios) e sem `started_at`. Rode uma vez depois do deploy."""

import argparse
import asyncio
import logging
import os
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from dotenv import load_dotenv

from software_factory.config import DEFAULT_TRIGGER_LABELS
from software_factory.linear.client import LinearClient
from software_factory.orchestration.metadata import fetch_issue_snapshot
from software_factory.orchestration.metadata_store import MetadataStore

logger = logging.getLogger(__name__)


@dataclass
class BackfillReport:
    recorded: int = 0
    missing: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


async def backfill(
    store: MetadataStore, linear: LinearClient, trigger_labels: Iterable[str]
) -> BackfillReport:
    """Grava, em sequência, as issues ainda desconhecidas; uma falha não interrompe as demais."""
    labels = tuple(trigger_labels)
    report = BackfillReport()
    for issue_id in await asyncio.to_thread(store.unknown_issue_ids):
        try:
            snapshot = await fetch_issue_snapshot(linear, issue_id, labels)
            if snapshot is None:
                report.missing.append(issue_id)
                continue
            now = datetime.now(UTC).isoformat()
            if snapshot.project:
                await asyncio.to_thread(store.upsert_project, snapshot.project, None, labels, now)
            await asyncio.to_thread(store.upsert_issue, snapshot, None, None, False, now)
        except Exception:
            logger.exception("backfill falhou para a issue %s", issue_id)
            report.failed.append(issue_id)
            continue
        report.recorded += 1
    return report


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    argparse.ArgumentParser(
        description="Preenche projects e issues com as issues já presentes em sessions e events."
    ).parse_args(argv)
    api_key = os.environ.get("LINEAR_API_KEY")
    if not api_key:
        print("LINEAR_API_KEY é obrigatória", file=sys.stderr)
        return 1
    store = MetadataStore(os.environ.get("TOKEN_USAGE_DB", "token_usage.db"))
    report = asyncio.run(backfill(store, LinearClient(api_key), DEFAULT_TRIGGER_LABELS))
    print(
        f"gravadas: {report.recorded}, não encontradas: {len(report.missing)},"
        f" falhas: {len(report.failed)}"
    )
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
