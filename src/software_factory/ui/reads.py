"""Consultas só leitura ao `TOKEN_USAGE_DB` para a UI (PER-29).

Tudo passa por `storage.connect_readonly`: nenhum `GET` cria arquivo, tabela ou coluna. Banco
ausente, tabela ausente ou coluna ausente (banco antigo) viram "sem dados", nunca exceção.
"""

import json
import re
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime

from software_factory.orchestration.token_store import SessionRow, aggregate_sessions
from software_factory.orchestration.token_usage import (
    STAGE_LABELS,
    IssueUsage,
    TokenCounts,
    WindowSample,
)
from software_factory.storage import DatabaseMissing, connect_readonly

FIX_ACTIVITIES = ("implement_fix", "implement_review_fix")
# Tabelas onde um issue_id aparece mesmo sem linha em `issues` (issue sem backfill).
_ISSUE_SOURCES = ("sessions", "events", "session_logs", "test_runs")


@contextmanager
def readonly(path: str) -> Iterator[sqlite3.Connection | None]:
    """Conexão só leitura com `sqlite3.Row`; `None` quando o banco não existe."""
    try:
        conn = connect_readonly(path)
    except DatabaseMissing:
        yield None
        return
    with closing(conn):
        conn.row_factory = sqlite3.Row
        yield conn


def tables(conn: sqlite3.Connection | None) -> set[str]:
    if conn is None:
        return set()
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def columns(conn: sqlite3.Connection | None, table: str) -> set[str]:
    if conn is None:
        return set()
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def tokens_json(tokens: TokenCounts, cost_usd: float | None) -> dict:
    """Tokens nas quatro partes, com o total e o custo (`None` quando nenhuma sessão tem custo)."""
    return {
        "input": tokens.input_tokens,
        "output": tokens.output_tokens,
        "cache_write": tokens.cache_creation_tokens,
        "cache_read": tokens.cache_read_tokens,
        "in": tokens.input_tokens + tokens.cache_creation_tokens + tokens.cache_read_tokens,
        "total": tokens.total,
        "cost_usd": cost_usd,
    }


def latest_window(
    conn: sqlite3.Connection | None, provider: str, now: datetime
) -> WindowSample | None:
    """Mesma regra do `TokenStore.latest_window`: maior `resets_at`, depois maior utilização; `None`
    sem amostra ou com a janela já virada."""
    if "session_windows" not in tables(conn):
        return None
    has_provider = "provider" in columns(conn, "session_windows")
    where = "WHERE provider = ?" if has_provider else ""
    params = (provider,) if has_provider else ()
    if not has_provider and provider != "claude":
        return None
    row = conn.execute(
        f"SELECT resets_at, util_first, util_last FROM session_windows {where}"
        " ORDER BY resets_at DESC, util_last DESC LIMIT 1",
        params,
    ).fetchone()
    if row is None or now.timestamp() >= row[0]:
        return None
    return WindowSample(row[0], row[1], row[2])


def session_windows(
    conn: sqlite3.Connection | None, keys: Iterable[str]
) -> dict[str, tuple[str, list[WindowSample]]]:
    """Amostras da janela de 5h por sessão: `chave -> (provedor, amostras)`, numa só consulta.
    Sem tabela ou sem amostra a chave não aparece; sem a coluna `provider`, vale `"claude"`."""
    keys = list(dict.fromkeys(keys))
    if not keys or "session_windows" not in tables(conn):
        return {}
    provider = _optional(columns(conn, "session_windows"), "provider", repr("claude"))
    marks = ",".join("?" * len(keys))
    result: dict[str, tuple[str, list[WindowSample]]] = {}
    for key, resets_at, first, last, name in conn.execute(
        f"SELECT session_key, resets_at, util_first, util_last, {provider}"
        f" FROM session_windows WHERE session_key IN ({marks}) ORDER BY resets_at",
        keys,
    ):
        result.setdefault(key, (name, []))[1].append(WindowSample(resets_at, first, last))
    return result


def workspace_counts(conn: sqlite3.Connection | None) -> tuple[int, int]:
    """`(projetos, sessões)`; tabela ausente conta 0."""
    present = tables(conn)
    projects = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] if "projects" in present else 0
    sessions = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] if "sessions" in present else 0
    return projects, sessions


def parse_iso(value: str | None) -> datetime | None:
    """ISO 8601 com fuso (sem fuso = UTC); `None` para vazio ou inválido."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _latest(values: Iterable[str | None]) -> str | None:
    """O valor ISO mais recente (comparado como data, não como texto)."""
    best: tuple[datetime, str] | None = None
    for value in values:
        parsed = parse_iso(value)
        if parsed is not None and (best is None or parsed > best[0]):
            best = (parsed, value)
    return best[1] if best else None


def _between(value: str | None, start: datetime | None, end: datetime | None) -> bool:
    parsed = parse_iso(value)
    return parsed is not None and start is not None and end is not None and start <= parsed < end


def _id_filter(issue_ids: Iterable[str] | None, column: str = "issue_id") -> tuple[str, tuple]:
    if issue_ids is None:
        return "", ()
    ids = tuple(dict.fromkeys(issue_ids))
    if not ids:
        return " AND 0", ()
    return f" AND {column} IN ({', '.join('?' * len(ids))})", ids


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@dataclass(frozen=True)
class IssueRow:
    issue_id: str
    identifier: str
    title: str | None = None
    url: str | None = None
    project_id: str | None = None
    project_name: str | None = None
    type: str | None = None
    epic_identifier: str | None = None
    epic_title: str | None = None
    repo: str | None = None
    default_branch: str | None = None
    branch: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    pr_number: int | None = None
    pr_url: str | None = None
    pr_state: str | None = None
    updated_at: str | None = None
    blocked_by: tuple[str, ...] = ()  # identifiers que bloqueiam a issue (PER-74)
    pr_merge_method: str | None = None  # squash/merge/rebase do merge feito (PER-74)


_ISSUE_COLUMNS = (
    "issue_id", "identifier", "title", "url", "project_id", "type", "epic_identifier",
    "epic_title", "repo", "branch", "started_at", "finished_at", "pr_number", "pr_url",
    "pr_state", "updated_at", "blocked_by", "pr_merge_method",
)  # fmt: skip


def _issue_select(conn: sqlite3.Connection) -> str:
    present = columns(conn, "issues")
    fields = [f"i.{c}" if c in present else f"NULL AS {c}" for c in _ISSUE_COLUMNS]
    if "projects" in tables(conn):
        fields += ["p.name AS project_name", "p.default_branch AS default_branch"]
        join = " LEFT JOIN projects p ON p.project_id = i.project_id"
    else:
        fields += ["NULL AS project_name", "NULL AS default_branch"]
        join = ""
    return f"SELECT {', '.join(fields)} FROM issues i{join} WHERE 1"


def _issue_row(row: sqlite3.Row) -> IssueRow:
    fields = {key: row[key] for key in row.keys()}
    fields["blocked_by"] = tuple(str(item) for item in _json_list(fields.get("blocked_by")))
    return IssueRow(**fields)


def running_providers(conn: sqlite3.Connection | None) -> dict[str, str]:
    """`issue_id → provider` da sessão em andamento mais recente de cada issue (PER-74)."""
    if conn is None or "session_logs" not in tables(conn):
        return {}
    if not {"issue_id", "provider", "status", "started_at"} <= columns(conn, "session_logs"):
        return {}
    rows = conn.execute(
        "SELECT issue_id, provider FROM session_logs"
        " WHERE status = 'running' AND provider IS NOT NULL AND issue_id IS NOT NULL"
        " ORDER BY started_at, rowid"
    )
    # O último de cada issue (o mais recente) sobrescreve os anteriores.
    return {row[0]: row[1] for row in rows}


def _orphan_ids(conn: sqlite3.Connection) -> set[str]:
    """`issue_id`s das tabelas de execução (sem olhar se têm linha em `issues`)."""
    present = tables(conn)
    found: set[str] = set()
    for table in _ISSUE_SOURCES:
        if table in present and "issue_id" in columns(conn, table):
            found |= {
                r[0] for r in conn.execute(f"SELECT DISTINCT issue_id FROM {table}") if r[0]
            }
    return found


def load_issues(
    conn: sqlite3.Connection | None, issue_ids: Iterable[str] | None = None
) -> dict[str, IssueRow]:
    """Issues por `issue_id`: as de `issues` e, sem linha lá, as que só aparecem na execução
    (`identifier = issue_id`, título `None`)."""
    if conn is None:
        return {}
    wanted = None if issue_ids is None else set(issue_ids)
    result: dict[str, IssueRow] = {}
    if "issues" in tables(conn):
        clause, params = _id_filter(wanted, "i.issue_id")
        for row in conn.execute(_issue_select(conn) + clause, params):
            result[row["issue_id"]] = _issue_row(row)
    for issue_id in _orphan_ids(conn):
        if issue_id not in result and (wanted is None or issue_id in wanted):
            result[issue_id] = IssueRow(issue_id, issue_id)
    return result


def find_issue(conn: sqlite3.Connection | None, ref: str) -> IssueRow | None:
    """Pelo `identifier` (sem diferenciar maiúsculas), senão pelo `issue_id`, senão por um id que
    só aparece nas tabelas de execução."""
    if conn is None:
        return None
    if "issues" in tables(conn):
        select = _issue_select(conn)
        row = conn.execute(select + " AND i.identifier = ? COLLATE NOCASE", (ref,)).fetchone()
        row = row or conn.execute(select + " AND i.issue_id = ?", (ref,)).fetchone()
        if row is not None:
            return _issue_row(row)
    return IssueRow(ref, ref) if ref in _orphan_ids(conn) else None


def search_issues(conn: sqlite3.Connection | None, q: str, limit: int = 10) -> list[IssueRow]:
    """`identifier` por prefixo ou `title` por trecho, sem diferenciar maiúsculas; os atualizados
    mais recentemente primeiro."""
    if conn is None or "issues" not in tables(conn):
        return []
    term = _escape_like(q)
    rows = conn.execute(
        _issue_select(conn)
        + " AND (i.identifier LIKE ? ESCAPE '\\' OR i.title LIKE ? ESCAPE '\\')"
        " ORDER BY i.updated_at DESC LIMIT ?",
        (f"{term}%", f"%{term}%", limit),
    ).fetchall()
    return [_issue_row(row) for row in rows]


@dataclass(frozen=True)
class UsageRow:
    usage: IssueUsage
    sessions_by_provider: dict[str, int]
    fix_attempts: int
    rounds: dict[str, int]  # maior `round` por etapa (só etapas com rodada)
    last_at: str | None  # maior `recorded_at`


def _optional(present: set[str], column: str, default: str = "NULL") -> str:
    return column if column in present else f"{default} AS {column}"


def load_usage(
    conn: sqlite3.Connection | None, issue_ids: Iterable[str] | None = None
) -> dict[str, UsageRow]:
    """Uso por issue: tokens e custo por etapa e no total (com as fatias da janela de 5h)."""
    if conn is None or "sessions" not in tables(conn):
        return {}
    present = columns(conn, "sessions")
    clause, params = _id_filter(issue_ids)
    sessions = conn.execute(
        "SELECT key, issue_id, stage, activity, recorded_at, complete, input_tokens,"
        " output_tokens, cache_creation_tokens, cache_read_tokens, cost_usd,"
        f" {_optional(present, 'provider', repr('claude'))}, {_optional(present, 'round')}"
        f" FROM sessions WHERE 1{clause}",
        params,
    ).fetchall()
    windows: dict[str, list[WindowSample]] = {}
    if "session_windows" in tables(conn):
        for key, resets_at, first, last in conn.execute(
            "SELECT session_key, resets_at, util_first, util_last FROM session_windows"
        ):
            windows.setdefault(key, []).append(WindowSample(resets_at, first, last))
    grouped: dict[str, list[sqlite3.Row]] = {}
    for row in sessions:
        grouped.setdefault(row["issue_id"], []).append(row)
    result: dict[str, UsageRow] = {}
    for issue_id, rows in grouped.items():
        by_stage: dict[str, list[SessionRow]] = {}
        providers: dict[str, int] = {}
        rounds: dict[str, int] = {}
        for row in rows:
            tokens = TokenCounts(
                row["input_tokens"] or 0,
                row["output_tokens"] or 0,
                row["cache_creation_tokens"] or 0,
                row["cache_read_tokens"] or 0,
            )
            by_stage.setdefault(row["stage"], []).append(
                SessionRow(
                    tokens, row["cost_usd"], bool(row["complete"]),
                    windows.get(row["key"], []), row["provider"],
                )
            )  # fmt: skip
            providers[row["provider"]] = providers.get(row["provider"], 0) + 1
            if row["round"] is not None:
                rounds[row["stage"]] = max(rounds.get(row["stage"], 0), row["round"])
        everything = [item for items in by_stage.values() for item in items]
        stages = {s: aggregate_sessions(by_stage[s]) for s in STAGE_LABELS if s in by_stage}
        result[issue_id] = UsageRow(
            usage=IssueUsage(stages, aggregate_sessions(everything)),
            sessions_by_provider=providers,
            fix_attempts=sum(1 for row in rows if row["activity"] in FIX_ACTIVITIES),
            rounds=rounds,
            last_at=_latest(row["recorded_at"] for row in rows),
        )
    return result


def _event(row: sqlite3.Row) -> dict:
    data = dict(row)
    data["files"] = json.loads(data["files"]) if data.get("files") else []
    return data


def open_questions(conn: sqlite3.Connection | None) -> list[dict]:
    """Perguntas sem fechamento, as mais antigas primeiro."""
    if "events" not in tables(conn):
        return []
    rows = conn.execute(
        "SELECT * FROM events WHERE kind = 'question' AND closed_at IS NULL"
        " ORDER BY created_at, rowid"
    ).fetchall()
    return [_event(row) for row in rows]


def open_question_count(conn: sqlite3.Connection | None) -> int:
    """Quantas perguntas estão sem fechamento (o mesmo conjunto de `open_questions`)."""
    if "events" not in tables(conn):
        return 0
    return conn.execute(
        "SELECT COUNT(*) FROM events WHERE kind = 'question' AND closed_at IS NULL"
    ).fetchone()[0]


_LINEAR_WORKSPACE = re.compile(r"^(https://linear\.app/[^/]+)/")


def linear_workspace_url(conn: sqlite3.Connection | None) -> str | None:
    """Prefixo `https://linear.app/<workspace>` da url de issue mais recente; sem issue que
    case, da url de projeto; sem nada, `None`."""
    present = tables(conn)
    for table in ("issues", "projects"):
        if table not in present or not {"url", "updated_at"} <= columns(conn, table):
            continue
        for (url,) in conn.execute(
            f"SELECT url FROM {table} WHERE url IS NOT NULL ORDER BY updated_at DESC, rowid DESC"
        ):
            match = _LINEAR_WORKSPACE.match(url)
            if match:
                return match.group(1)
    return None


def last_event(conn: sqlite3.Connection | None, kind: str) -> dict[str, dict]:
    """O evento mais recente do tipo, por `issue_id`."""
    if "events" not in tables(conn):
        return {}
    result: dict[str, dict] = {}
    for row in conn.execute("SELECT * FROM events WHERE kind = ? ORDER BY created_at, rowid", (kind,)):
        result[row["issue_id"]] = _event(row)
    return result


def last_tests(conn: sqlite3.Connection | None) -> dict[str, dict]:
    """A execução de testes mais recente (por `started_at`), por `issue_id`."""
    if "test_runs" not in tables(conn):
        return {}
    result: dict[str, dict] = {}
    for row in conn.execute("SELECT * FROM test_runs WHERE issue_id IS NOT NULL ORDER BY started_at, rowid"):
        result[row["issue_id"]] = dict(row)
    return result


def activity_times(conn: sqlite3.Connection | None) -> dict[str, str]:
    """O maior início/fim de sessão com log e de execução de testes, por issue."""
    times: dict[str, list[str | None]] = {}
    for table in ("session_logs", "test_runs"):
        if table not in tables(conn):
            continue
        for issue_id, started, finished in conn.execute(
            f"SELECT issue_id, started_at, finished_at FROM {table} WHERE issue_id IS NOT NULL"
        ):
            times.setdefault(issue_id, []).extend((started, finished))
    result = {issue_id: _latest(values) for issue_id, values in times.items()}
    return {issue_id: value for issue_id, value in result.items() if value is not None}


def merges_between(conn: sqlite3.Connection | None, start: str, end: str) -> int:
    """Merges em `[start, end)`: `issue_merges.recorded_at`; sem linha lá, `issues.finished_at` da
    issue com `pr_state = 'merged'`."""
    present = tables(conn)
    low, high = parse_iso(start), parse_iso(end)
    when: dict[str, str | None] = {}
    if "issues" in present and {"finished_at", "pr_state"} <= columns(conn, "issues"):
        for issue_id, finished in conn.execute(
            "SELECT issue_id, finished_at FROM issues WHERE pr_state = 'merged'"
        ):
            when[issue_id] = finished
    if "issue_merges" in present:
        for issue_id, recorded in conn.execute("SELECT issue_id, recorded_at FROM issue_merges"):
            when[issue_id] = recorded
    return sum(1 for value in when.values() if _between(value, low, high))


def cost_between(
    conn: sqlite3.Connection | None, start: str, end: str
) -> tuple[TokenCounts, float | None]:
    """Tokens e custo das sessões com `recorded_at` em `[start, end)`; custo `None` sem custo
    conhecido."""
    if "sessions" not in tables(conn):
        return TokenCounts(), None
    low, high = parse_iso(start), parse_iso(end)
    tokens = TokenCounts()
    costs: list[float] = []
    for recorded, inp, out, creation, read, cost in conn.execute(
        "SELECT recorded_at, input_tokens, output_tokens, cache_creation_tokens,"
        " cache_read_tokens, cost_usd FROM sessions"
    ):
        if not _between(recorded, low, high):
            continue
        tokens = tokens + TokenCounts(inp or 0, out or 0, creation or 0, read or 0)
        if cost is not None:
            costs.append(cost)
    return tokens, (sum(costs) if costs else None)


def _sort_by_start(nodes: Iterable[dict]) -> list[dict]:
    far = datetime.max.replace(tzinfo=UTC)
    return sorted(nodes, key=lambda node: parse_iso(node.get("started_at")) or far)


def session_nodes(conn: sqlite3.Connection | None, issue_id: str) -> list[dict]:
    """Sessões de IA da issue: a união por `key` de `sessions` (tokens/custo) e `session_logs`
    (log e status), em ordem de início. Sessão sem `session_logs` (antes da PER-25) vem sem log."""
    present = tables(conn)
    nodes: dict[str, dict] = {}
    if "sessions" in present:
        cols = columns(conn, "sessions")
        for row in conn.execute(
            "SELECT key, stage, workflow_id, run_id, activity, model, recorded_at, complete,"
            " input_tokens, output_tokens, cache_creation_tokens, cache_read_tokens, cost_usd,"
            f" {_optional(cols, 'provider', repr('claude'))}, {_optional(cols, 'session_kind')},"
            f" {_optional(cols, 'round')}, {_optional(cols, 'auth_kind')},"
            f" {_optional(cols, 'failover_from')} FROM sessions WHERE issue_id = ?",
            (issue_id,),
        ):
            nodes[row["key"]] = {
                "key": row["key"],
                "stage": row["stage"],
                "workflow_id": row["workflow_id"],
                "run_id": row["run_id"],
                "activity": row["activity"],
                "kind": row["session_kind"],
                "round": row["round"],
                "provider": row["provider"],
                "auth_kind": row["auth_kind"],
                "failover_from": row["failover_from"],
                "model": row["model"],
                "started_at": row["recorded_at"],
                "finished_at": None,
                "status": "completed" if row["complete"] else None,
                "error": None,
                "tokens": TokenCounts(
                    row["input_tokens"] or 0,
                    row["output_tokens"] or 0,
                    row["cache_creation_tokens"] or 0,
                    row["cache_read_tokens"] or 0,
                ),
                "cost_usd": row["cost_usd"],
                "has_log": False,
            }
    if "session_logs" in present:
        for row in conn.execute(
            "SELECT session_key, stage, workflow_id, run_id, activity, session_kind, round,"
            " provider, model, started_at, finished_at, status, error, log_path"
            " FROM session_logs WHERE issue_id = ?",
            (issue_id,),
        ):
            node = nodes.setdefault(
                row["session_key"], {"auth_kind": None, "failover_from": None, "tokens": None, "cost_usd": None}
            )
            node.update(
                key=row["session_key"],
                stage=row["stage"] or node.get("stage"),
                workflow_id=row["workflow_id"] or node.get("workflow_id"),
                run_id=row["run_id"] or node.get("run_id"),
                activity=row["activity"] or node.get("activity"),
                kind=row["session_kind"] or node.get("kind"),
                round=row["round"] if row["round"] is not None else node.get("round"),
                provider=row["provider"] or node.get("provider"),
                model=row["model"] or node.get("model"),
                started_at=row["started_at"] or node.get("started_at"),
                finished_at=row["finished_at"],
                status=row["status"],
                error=row["error"],
                has_log=row["log_path"] is not None,
            )
    found = session_windows(conn, nodes)
    for key, node in nodes.items():
        node["window_provider"], node["windows"] = found.get(key, (None, []))
    return _sort_by_start(nodes.values())


def test_nodes(conn: sqlite3.Connection | None, issue_id: str) -> list[dict]:
    """Execuções de testes da issue (`kind = "run_tests"`), em ordem de início."""
    if "test_runs" not in tables(conn):
        return []
    nodes = []
    cols = columns(conn, "test_runs")
    for row in conn.execute(
        "SELECT key, stage, workflow_id, run_id, activity, started_at, finished_at, status,"
        f" exit_code, failing_count, failure_summary, log_path, {_optional(cols, 'command')},"
        f" {_optional(cols, 'round')} FROM test_runs WHERE issue_id = ?",
        (issue_id,),
    ):
        data = dict(row)
        data["has_log"] = data.pop("log_path") is not None
        data["kind"] = "run_tests"
        data["error"] = None
        nodes.append(data)
    return _sort_by_start(nodes)


test_nodes.__test__ = False  # não é teste para o unittest/pytest


def _json_list(value: str | None) -> list:
    if not value:
        return []
    try:
        decoded = json.loads(value)
    except ValueError:
        return []
    return decoded if isinstance(decoded, list) else []


_HEADER_EMPTY = {
    "command": None, "exit_code": None, "failing_count": None, "failure_summary": None,
    "skills": [], "outputs": [], "error": None, "tokens": None, "cost_usd": None,
    "round": None, "provider": None, "model": None, "finished_at": None, "log_path": None,
    "auth_kind": None, "failover_from": None, "windows": [], "window_provider": None,
}  # fmt: skip


def _session_usage(conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    if "sessions" not in tables(conn):
        return None
    cols = columns(conn, "sessions")
    return conn.execute(
        "SELECT key, issue_id, stage, workflow_id, run_id, activity, model, recorded_at, complete,"
        " input_tokens, output_tokens, cache_creation_tokens, cache_read_tokens, cost_usd,"
        f" {_optional(cols, 'provider', repr('claude'))}, {_optional(cols, 'session_kind')},"
        f" {_optional(cols, 'round')}, {_optional(cols, 'auth_kind')},"
        f" {_optional(cols, 'failover_from')} FROM sessions WHERE key = ?",
        (key,),
    ).fetchone()


def _row_tokens(row: sqlite3.Row) -> TokenCounts:
    return TokenCounts(
        row["input_tokens"] or 0,
        row["output_tokens"] or 0,
        row["cache_creation_tokens"] or 0,
        row["cache_read_tokens"] or 0,
    )


def session_header(conn: sqlite3.Connection | None, key: str) -> dict | None:
    """Cabeçalho de uma sessão de IA (`session_logs` + tokens de `sessions`), de uma execução de
    testes (`test_runs`) ou, antes da PER-25, de uma sessão só em `sessions`. O `raw_path` nunca é
    lido."""
    present = tables(conn)
    usage = _session_usage(conn, key) if conn is not None else None
    window_provider, windows = session_windows(conn, [key]).get(key, (None, []))
    if "session_logs" in present:
        row = conn.execute(
            "SELECT session_key, issue_id, stage, workflow_id, run_id, activity, session_kind,"
            " round, provider, model, started_at, finished_at, status, log_path, skills, outputs,"
            " error FROM session_logs WHERE session_key = ?",
            (key,),
        ).fetchone()
        if row is not None:
            return {
                **_HEADER_EMPTY,
                "key": key,
                "issue_id": row["issue_id"],
                "stage": row["stage"],
                "workflow_id": row["workflow_id"],
                "run_id": row["run_id"],
                "activity": row["activity"],
                "kind": row["session_kind"],
                "round": row["round"],
                "provider": row["provider"],
                "model": row["model"] or (usage["model"] if usage else None),
                "status": row["status"],
                "started_at": row["started_at"],
                "finished_at": row["finished_at"],
                "tokens": _row_tokens(usage) if usage else None,
                "cost_usd": usage["cost_usd"] if usage else None,
                "auth_kind": usage["auth_kind"] if usage else None,
                "failover_from": usage["failover_from"] if usage else None,
                "windows": windows,
                "window_provider": window_provider,
                "skills": _json_list(row["skills"]),
                "outputs": _json_list(row["outputs"]),
                "error": row["error"],
                "log_path": row["log_path"],
            }
    if "test_runs" in present:
        row = conn.execute(
            "SELECT key, issue_id, stage, workflow_id, run_id, activity, started_at,"
            " finished_at, status, exit_code, failing_count, failure_summary, log_path,"
            f" {_optional(columns(conn, 'test_runs'), 'command')},"
            f" {_optional(columns(conn, 'test_runs'), 'round')}"
            " FROM test_runs WHERE key = ?",
            (key,),
        ).fetchone()
        if row is not None:
            return {
                **_HEADER_EMPTY,
                **dict(row),
                "kind": "run_tests",
            }
    if usage is not None:
        return {
            **_HEADER_EMPTY,
            "key": key,
            "issue_id": usage["issue_id"],
            "stage": usage["stage"],
            "workflow_id": usage["workflow_id"],
            "run_id": usage["run_id"],
            "activity": usage["activity"],
            "kind": usage["session_kind"],
            "round": usage["round"],
            "provider": usage["provider"],
            "model": usage["model"],
            "status": "completed" if usage["complete"] else None,
            "started_at": usage["recorded_at"],
            "tokens": _row_tokens(usage),
            "cost_usd": usage["cost_usd"],
            "auth_kind": usage["auth_kind"],
            "failover_from": usage["failover_from"],
            "windows": windows,
            "window_provider": window_provider,
        }
    return None
