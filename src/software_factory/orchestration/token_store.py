"""Persistência em SQLite do uso de tokens por sessão de IA (qualquer provedor), agregado por issue e
etapa, com o tipo e a rodada de cada sessão, as decisões de cada rodada de review e os merges."""

import dataclasses
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime

from software_factory.orchestration.token_usage import (
    STAGE_LABELS,
    IssueUsage,
    SessionUsage,
    StageUsage,
    TokenCounts,
    WindowSample,
    order_providers,
    session_share,
)
from software_factory.storage import connect

SCHEMA_VERSION = 5

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
    key TEXT PRIMARY KEY, issue_id TEXT NOT NULL, stage TEXT NOT NULL,
    workflow_id TEXT, run_id TEXT, activity TEXT, attempt INTEGER, recorded_at TEXT,
    model TEXT, complete INTEGER, input_tokens INTEGER, output_tokens INTEGER,
    cache_creation_tokens INTEGER, cache_read_tokens INTEGER, cost_usd REAL,
    provider TEXT NOT NULL DEFAULT 'claude', failover_from TEXT,
    session_kind TEXT, round INTEGER, auth_kind TEXT);
CREATE TABLE IF NOT EXISTS session_windows(
    session_key TEXT, resets_at INTEGER, util_first REAL, util_last REAL,
    provider TEXT NOT NULL DEFAULT 'claude',
    PRIMARY KEY (session_key, resets_at));
CREATE INDEX IF NOT EXISTS sessions_issue ON sessions(issue_id);
CREATE TABLE IF NOT EXISTS review_rounds(
    issue_id TEXT NOT NULL, workflow_id TEXT, run_id TEXT, round INTEGER, recorded_at TEXT,
    fix INTEGER, ask INTEGER, issue INTEGER, note INTEGER, reject INTEGER,
    PRIMARY KEY (workflow_id, run_id, round));
CREATE INDEX IF NOT EXISTS review_rounds_issue ON review_rounds(issue_id);
CREATE TABLE IF NOT EXISTS issue_merges(
    issue_id TEXT PRIMARY KEY, identifier TEXT, recorded_at TEXT);
"""


@dataclass(frozen=True)
class SessionRecord:
    key: str
    issue_id: str
    stage: str
    workflow_id: str
    run_id: str
    activity: str
    attempt: int
    recorded_at: str
    usage: SessionUsage
    provider: str
    failover_from: str | None = None  # primário pulado por limite (PER-41)
    kind: str | None = None  # SessionKind da sessão (PER-45); None = desconhecido
    round: int | None = None  # rodada/tentativa da sessão (PER-45); None = sem rodada
    auth_kind: str | None = None  # AuthKind da credencial da sessão (PER-72); None = desconhecido


@dataclass(frozen=True)
class ReviewRoundRecord:
    """Decisões dos achados de uma review concluída (PER-45)."""

    issue_id: str
    workflow_id: str
    run_id: str
    round: int
    recorded_at: str
    fix: int
    ask: int
    issue: int
    note: int
    reject: int


@dataclass
class SessionRow:
    """Uma sessão já lida do banco; `aggregate_sessions` soma uma lista delas (também usado pela UI)."""

    tokens: TokenCounts
    cost_usd: float | None
    complete: bool
    windows: list[WindowSample]
    provider: str


def aggregate_sessions(rows: list[SessionRow]) -> StageUsage:
    tokens = sum((row.tokens for row in rows), TokenCounts())
    costs = [row.cost_usd for row in rows if row.cost_usd is not None]
    by_provider: dict[str, list[WindowSample]] = {}
    for row in rows:
        by_provider.setdefault(row.provider, []).extend(row.windows)
    shares = []
    for provider in order_providers(by_provider):
        share = session_share(by_provider[provider])
        if share is not None:
            shares.append((provider, share))
    return StageUsage(
        tokens=tokens,
        cost_usd=sum(costs) if costs else None,
        providers=order_providers(row.provider for row in rows),
        shares=tuple(shares),
        sessions=len(rows),
        partial=any(not row.complete for row in rows),
    )


class TokenStore:
    """Uma linha por sessão; chamadas síncronas (use `asyncio.to_thread` nas activities)."""

    def __init__(self, path: str) -> None:
        self._path = path
        with closing(connect(path)) as conn, conn:
            conn.executescript(_SCHEMA)
            for table in ("sessions", "session_windows"):
                columns = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
                if "provider" not in columns:
                    conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN provider TEXT NOT NULL DEFAULT 'claude'"
                    )
            columns = [row[1] for row in conn.execute("PRAGMA table_info(sessions)")]
            if "failover_from" not in columns:
                conn.execute("ALTER TABLE sessions ADD COLUMN failover_from TEXT")
            for column, kind in (("session_kind", "TEXT"), ("round", "INTEGER"), ("auth_kind", "TEXT")):
                if column not in columns:
                    conn.execute(f"ALTER TABLE sessions ADD COLUMN {column} {kind}")
            # Gancho para migrações futuras; PRAGMA não aceita parâmetros.
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def record(self, record: SessionRecord) -> None:
        """Grava a sessão; a mesma chave de novo é ignorada (retry da activity)."""
        usage = record.usage
        with closing(connect(self._path)) as conn, conn:
            inserted = conn.execute(
                "INSERT OR IGNORE INTO sessions(key, issue_id, stage, workflow_id, run_id, activity,"
                " attempt, recorded_at, model, complete, input_tokens, output_tokens,"
                " cache_creation_tokens, cache_read_tokens, cost_usd, provider, failover_from,"
                " session_kind, round, auth_kind) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    record.key, record.issue_id, record.stage, record.workflow_id,
                    record.run_id, record.activity, record.attempt, record.recorded_at,
                    usage.model, int(usage.complete), usage.tokens.input_tokens,
                    usage.tokens.output_tokens, usage.tokens.cache_creation_tokens,
                    usage.tokens.cache_read_tokens, usage.cost_usd, record.provider,
                    record.failover_from, record.kind, record.round, record.auth_kind,
                ),
            ).rowcount  # fmt: skip
            if inserted:
                conn.executemany(
                    "INSERT OR IGNORE INTO session_windows(session_key, resets_at, util_first,"
                    " util_last, provider) VALUES (?,?,?,?,?)",
                    [
                        (record.key, w.resets_at, w.first, w.last, record.provider)
                        for w in usage.windows
                    ],
                )

    def record_review_round(self, record: ReviewRoundRecord) -> None:
        """Grava a rodada; a mesma (workflow, run, rodada) de novo substitui (review repetida)."""
        with closing(connect(self._path)) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO review_rounds(issue_id, workflow_id, run_id, round,"
                " recorded_at, fix, ask, issue, note, reject) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    record.issue_id, record.workflow_id, record.run_id, record.round,
                    record.recorded_at, record.fix, record.ask, record.issue, record.note,
                    record.reject,
                ),
            )  # fmt: skip

    def record_merge(self, issue_id: str, identifier: str, recorded_at: str) -> None:
        """Marca a issue como mergeada pela factory; o primeiro registro fica."""
        with closing(connect(self._path)) as conn, conn:
            conn.execute(
                "INSERT OR IGNORE INTO issue_merges(issue_id, identifier, recorded_at)"
                " VALUES (?,?,?)",
                (issue_id, identifier, recorded_at),
            )

    def _rows(self, where: str, params: tuple) -> dict[str, list[SessionRow]]:
        """Sessões (com as janelas) que casam `where` (sobre `sessions s`), agrupadas por etapa."""
        with closing(connect(self._path)) as conn:
            sessions = conn.execute(
                "SELECT key, stage, complete, input_tokens, output_tokens,"
                " cache_creation_tokens, cache_read_tokens, cost_usd, provider"
                f" FROM sessions s WHERE {where}",
                params,
            ).fetchall()
            windows = conn.execute(
                "SELECT w.session_key, w.resets_at, w.util_first, w.util_last"
                " FROM session_windows w JOIN sessions s ON s.key = w.session_key"
                f" WHERE {where}",
                params,
            ).fetchall()
        by_key: dict[str, list[WindowSample]] = {}
        for key, resets_at, first, last in windows:
            by_key.setdefault(key, []).append(WindowSample(resets_at, first, last))
        by_stage: dict[str, list[SessionRow]] = {}
        for key, stage, complete, inp, out, cache_creation, cache_read, cost, provider in sessions:
            row = SessionRow(
                TokenCounts(inp, out, cache_creation, cache_read),
                cost,
                bool(complete),
                by_key.get(key, []),
                provider,
            )
            by_stage.setdefault(stage, []).append(row)
        return by_stage

    def issue_usage(self, issue_id: str) -> IssueUsage:
        by_stage = self._rows("s.issue_id = ?", (issue_id,))
        stages = {
            stage: aggregate_sessions(by_stage[stage]) for stage in STAGE_LABELS if stage in by_stage
        }
        everything = [row for rows in by_stage.values() for row in rows]
        return IssueUsage(stages, aggregate_sessions(everything) if everything else None)

    def run_usage(self, workflow_id: str, run_id: str) -> StageUsage | None:
        """Uso de uma execução de workflow (orçamento da PER-49); None sem sessões. A fatia da
        janela é a soma das fatias de cada sessão, não a amplitude da janela na execução."""
        by_stage = self._rows("s.workflow_id = ? AND s.run_id = ?", (workflow_id, run_id))
        everything = [row for rows in by_stage.values() for row in rows]
        if not everything:
            return None
        # Fatia por sessão, somada: a amplitude da janela entre sessões incluiria o consumo de
        # outros workflows e do usuário no intervalo, e o orçamento perguntaria sem motivo.
        by_provider: dict[str, float] = {}
        for row in everything:
            share = session_share(row.windows)
            if share is not None:
                by_provider[row.provider] = by_provider.get(row.provider, 0.0) + share
        shares = tuple((p, by_provider[p]) for p in order_providers(by_provider))
        return dataclasses.replace(aggregate_sessions(everything), shares=shares)

    def latest_window(self, provider: str, now: datetime) -> WindowSample | None:
        """Última amostra da janela de 5h do provedor (maior `resets_at`, depois maior utilização);
        None sem amostra ou se a janela já virou (`now` >= `resets_at`)."""
        with closing(connect(self._path)) as conn:
            row = conn.execute(
                "SELECT resets_at, util_first, util_last FROM session_windows WHERE provider = ?"
                " ORDER BY resets_at DESC, util_last DESC LIMIT 1",
                (provider,),
            ).fetchone()
        if row is None or now.timestamp() >= row[0]:
            return None
        return WindowSample(row[0], row[1], row[2])
