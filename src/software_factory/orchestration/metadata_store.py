"""Persistência em SQLite dos metadados de projetos e issues do Linear (PER-26).

Mora no mesmo banco do `TokenStore` (`TOKEN_USAGE_DB`) e não mexe no `PRAGMA user_version` dele.
Campos de repo só são escritos quando há `target`; sem ele ficam como estão (`COALESCE`)."""

import json
import sqlite3
from collections.abc import Iterable
from contextlib import closing

from software_factory.orchestration.metadata import IssueSnapshot, ProjectSnapshot, pull_number
from software_factory.orchestration.models import PR_MERGED, PullRecord, RepoTarget
from software_factory.storage import connect

_SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
    project_id TEXT PRIMARY KEY, name TEXT NOT NULL, prefix TEXT, description TEXT, url TEXT,
    repo TEXT, default_branch TEXT, test_command TEXT, trigger_labels TEXT,
    updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS issues(
    issue_id TEXT PRIMARY KEY, identifier TEXT NOT NULL, title TEXT NOT NULL, url TEXT,
    project_id TEXT, epic_id TEXT, epic_identifier TEXT, epic_title TEXT, type TEXT,
    priority INTEGER, priority_label TEXT, repo TEXT, branch TEXT, blocked_by TEXT,
    started_at TEXT, finished_at TEXT, pr_number INTEGER, pr_url TEXT, pr_state TEXT,
    pr_merge_sha TEXT, pr_merge_method TEXT, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS issues_project ON issues(project_id);
CREATE INDEX IF NOT EXISTS issues_epic ON issues(epic_id);
CREATE INDEX IF NOT EXISTS issues_identifier ON issues(identifier);
"""


def _decode(row, column: str) -> dict:
    data = dict(row)
    data[column] = json.loads(data[column]) if data[column] else []
    return data


class MetadataStore:
    """Chamadas síncronas (use `asyncio.to_thread` nas activities)."""

    def __init__(self, path: str) -> None:
        self._path = path
        with closing(connect(path)) as conn, conn:
            conn.executescript(_SCHEMA)

    def upsert_project(
        self,
        project: ProjectSnapshot,
        target: RepoTarget | None,
        trigger_labels: Iterable[str],
        now: str,
    ) -> None:
        """Grava o projeto; sem `target` o repo, a branch e o teste existentes ficam."""
        with closing(connect(self._path)) as conn, conn:
            conn.execute(
                "INSERT INTO projects(project_id, name, prefix, description, url, repo,"
                " default_branch, test_command, trigger_labels, updated_at)"
                " VALUES (?,?,?,?,?,?,NULLIF(?, ''),?,?,?)"
                " ON CONFLICT(project_id) DO UPDATE SET name = excluded.name,"
                " prefix = excluded.prefix, description = excluded.description,"
                " url = excluded.url, repo = COALESCE(excluded.repo, projects.repo),"
                " default_branch = COALESCE(excluded.default_branch, projects.default_branch),"
                " test_command = COALESCE(excluded.test_command, projects.test_command),"
                " trigger_labels = excluded.trigger_labels, updated_at = excluded.updated_at",
                (
                    project.project_id, project.name, project.prefix, project.description,
                    project.url,
                    target.repo if target else None,
                    target.default_branch if target else None,
                    target.test_command if target else None,
                    json.dumps(sorted(trigger_labels)), now,
                ),
            )

    def upsert_issue(
        self,
        snapshot: IssueSnapshot,
        target: RepoTarget | None,
        blocked_by: tuple[str, ...] | None,
        started: bool,
        now: str,
    ) -> None:
        """Grava a issue. `blocked_by=None` não mexe; tupla vazia limpa. `started_at` nunca é
        sobrescrito."""
        encoded = json.dumps(list(blocked_by)) if blocked_by else None
        with closing(connect(self._path)) as conn, conn:
            conn.execute(
                "INSERT INTO issues(issue_id, identifier, title, url, project_id, epic_id,"
                " epic_identifier, epic_title, type, priority, priority_label, repo, branch,"
                " blocked_by, started_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(issue_id) DO UPDATE SET identifier = excluded.identifier,"
                " title = excluded.title, url = excluded.url, project_id = excluded.project_id,"
                " epic_id = excluded.epic_id, epic_identifier = excluded.epic_identifier,"
                " epic_title = excluded.epic_title, type = excluded.type,"
                " priority = excluded.priority, priority_label = excluded.priority_label,"
                " repo = COALESCE(excluded.repo, issues.repo),"
                " branch = COALESCE(excluded.branch, issues.branch),"
                " blocked_by = CASE WHEN ? THEN excluded.blocked_by ELSE issues.blocked_by END,"
                " started_at = COALESCE(issues.started_at, excluded.started_at),"
                " updated_at = excluded.updated_at",
                (
                    snapshot.issue_id, snapshot.identifier, snapshot.title, snapshot.url,
                    snapshot.project.project_id if snapshot.project else None,
                    snapshot.epic_id, snapshot.epic_identifier, snapshot.epic_title,
                    snapshot.type, snapshot.priority, snapshot.priority_label,
                    target.repo if target else None,
                    f"factory/{snapshot.identifier}" if target else None,
                    encoded, now if started else None, now,
                    blocked_by is not None,
                ),
            )

    def record_pull(self, record: PullRecord, now: str) -> bool:
        """Grava a PR na issue; `False` se a issue não tem linha. `merged` é estado final."""
        merged = record.state == PR_MERGED
        with closing(connect(self._path)) as conn, conn:
            exists = conn.execute(
                "SELECT 1 FROM issues WHERE issue_id = ?", (record.issue_id,)
            ).fetchone()
            if not exists:
                return False
            conn.execute(
                "UPDATE issues SET pr_number = ?, pr_url = ?, pr_state = ?,"
                " pr_merge_sha = NULLIF(?, ''), pr_merge_method = NULLIF(?, ''),"
                " finished_at = CASE WHEN ? THEN ? ELSE finished_at END, updated_at = ?"
                " WHERE issue_id = ? AND pr_state IS NOT 'merged'",
                (
                    pull_number(record.url), record.url, record.state, record.merge_sha,
                    record.merge_method, merged, now, now, record.issue_id,
                ),
            )
        return True

    def get_issue(self, issue_id: str) -> dict | None:
        with closing(connect(self._path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM issues WHERE issue_id = ?", (issue_id,)).fetchone()
        return _decode(row, "blocked_by") if row else None

    def get_project(self, project_id: str) -> dict | None:
        with closing(connect(self._path)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM projects WHERE project_id = ?", (project_id,)
            ).fetchone()
        return _decode(row, "trigger_labels") if row else None

    def unknown_issue_ids(self) -> list[str]:
        """`issue_id`s de `sessions` e `events` que ainda não têm linha em `issues`."""
        with closing(connect(self._path)) as conn:
            present = {
                name
                for (name,) in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                    " AND name IN ('sessions', 'events')"
                )
            }
            if not present:
                return []
            union = " UNION ".join(f"SELECT issue_id FROM {table}" for table in sorted(present))
            rows = conn.execute(
                f"SELECT issue_id FROM ({union}) WHERE issue_id NOT IN"
                " (SELECT issue_id FROM issues) ORDER BY issue_id"
            ).fetchall()
        return [issue_id for (issue_id,) in rows]
