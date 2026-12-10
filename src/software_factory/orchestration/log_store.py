"""Persistência em SQLite do log de cada sessão de IA e de cada execução de testes (PER-25).

Mora no mesmo banco do `TokenStore` (`TOKEN_USAGE_DB`); a linha nasce no início, com status
`running`, e é atualizada no fim. Não mexe no `PRAGMA user_version` do `TokenStore`."""

import json
from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum

from software_factory.storage import connect

_SCHEMA = """
CREATE TABLE IF NOT EXISTS session_logs(
    session_key TEXT PRIMARY KEY, issue_id TEXT, stage TEXT, workflow_id TEXT, run_id TEXT,
    activity TEXT, attempt INTEGER, session_kind TEXT, round INTEGER, provider TEXT, model TEXT,
    started_at TEXT, finished_at TEXT, status TEXT NOT NULL, log_path TEXT, raw_path TEXT,
    skills TEXT, outputs TEXT, error TEXT);
CREATE INDEX IF NOT EXISTS session_logs_issue ON session_logs(issue_id);
CREATE TABLE IF NOT EXISTS test_runs(
    key TEXT PRIMARY KEY, issue_id TEXT, stage TEXT, workflow_id TEXT, run_id TEXT,
    activity TEXT, attempt INTEGER, command TEXT, started_at TEXT, finished_at TEXT,
    duration_s REAL, exit_code INTEGER, status TEXT NOT NULL, failing_count INTEGER,
    failure_summary TEXT, log_path TEXT, round INTEGER);
CREATE INDEX IF NOT EXISTS test_runs_issue ON test_runs(issue_id);
"""


class SessionStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMEOUT = "timeout"
    INTERRUPTED = "interrupted"


class TestRunStatus(StrEnum):
    __test__ = False  # não é uma classe de teste para o unittest/pytest

    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    TIMEOUT = "timeout"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True)
class SessionLogStart:
    key: str
    issue_id: str | None
    stage: str | None
    workflow_id: str
    run_id: str
    activity: str
    attempt: int
    kind: str
    round: int | None
    provider: str
    model: str | None
    started_at: str
    log_path: str | None
    raw_path: str | None


@dataclass(frozen=True)
class SessionLogEnd:
    key: str
    finished_at: str
    status: SessionStatus
    log_path: str | None
    raw_path: str | None
    skills: tuple[str, ...]
    outputs: tuple[str, ...]
    model: str | None
    error: str | None


@dataclass(frozen=True)
class TestRunStart:
    __test__ = False

    key: str
    issue_id: str | None
    stage: str | None
    workflow_id: str
    run_id: str
    activity: str
    attempt: int
    command: str
    started_at: str
    log_path: str | None
    round: int | None = None


@dataclass(frozen=True)
class TestRunEnd:
    __test__ = False

    key: str
    finished_at: str
    duration_s: float
    status: TestRunStatus
    exit_code: int | None
    failing_count: int | None
    failure_summary: str | None
    log_path: str | None


class LogStore:
    """Chamadas síncronas (use `asyncio.to_thread` nas activities)."""

    def __init__(self, path: str) -> None:
        self._path = path
        with closing(connect(path)) as conn, conn:
            conn.executescript(_SCHEMA)
            # Banco criado antes da PER-74: `test_runs` sem a rodada da correção.
            if "round" not in {r[1] for r in conn.execute("PRAGMA table_info(test_runs)")}:
                conn.execute("ALTER TABLE test_runs ADD COLUMN round INTEGER")

    def start_session(self, start: SessionLogStart) -> None:
        """Cria a linha `running`; a mesma key de novo é ignorada."""
        with closing(connect(self._path)) as conn, conn:
            conn.execute(
                "INSERT OR IGNORE INTO session_logs(session_key, issue_id, stage, workflow_id,"
                " run_id, activity, attempt, session_kind, round, provider, model, started_at,"
                " status, log_path, raw_path) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    start.key, start.issue_id, start.stage, start.workflow_id, start.run_id,
                    start.activity, start.attempt, start.kind, start.round, start.provider,
                    start.model, start.started_at, SessionStatus.RUNNING.value,
                    start.log_path, start.raw_path,
                ),
            )

    def finish_session(self, end: SessionLogEnd) -> None:
        with closing(connect(self._path)) as conn, conn:
            conn.execute(
                "UPDATE session_logs SET finished_at = ?, status = ?, log_path = ?,"
                " raw_path = ?, skills = ?, outputs = ?, model = COALESCE(?, model), error = ?"
                " WHERE session_key = ?",
                (
                    end.finished_at, end.status.value, end.log_path, end.raw_path,
                    json.dumps(list(end.skills)), json.dumps(list(end.outputs)),
                    end.model, end.error, end.key,
                ),
            )

    def start_test_run(self, start: TestRunStart) -> None:
        with closing(connect(self._path)) as conn, conn:
            conn.execute(
                "INSERT OR IGNORE INTO test_runs(key, issue_id, stage, workflow_id, run_id,"
                " activity, attempt, command, started_at, status, log_path, round)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    start.key, start.issue_id, start.stage, start.workflow_id, start.run_id,
                    start.activity, start.attempt, start.command, start.started_at,
                    TestRunStatus.RUNNING.value, start.log_path, start.round,
                ),
            )

    def finish_test_run(self, end: TestRunEnd) -> None:
        with closing(connect(self._path)) as conn, conn:
            conn.execute(
                "UPDATE test_runs SET finished_at = ?, duration_s = ?, status = ?,"
                " exit_code = ?, failing_count = ?, failure_summary = ?, log_path = ?"
                " WHERE key = ?",
                (
                    end.finished_at, end.duration_s, end.status.value, end.exit_code,
                    end.failing_count, end.failure_summary, end.log_path, end.key,
                ),
            )
