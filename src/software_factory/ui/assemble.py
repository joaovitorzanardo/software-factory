"""Montagem pura das respostas da API da UI (PER-29): junta as issues do SQLite com o estado
derivado do visibility, filtra, ordena, pagina e monta o JSON. Sem I/O."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from software_factory.orchestration.issue_view import (
    STAGE_ORDER,
    STATE_QUEUED,
    STATE_RUNNING,
    STATE_WAITING,
    STEP_NOT_STARTED,
    IssueView,
    derive_issue_view,
    retry_hint,
)
from software_factory.orchestration.review_workflow import MAX_REVIEW_ROUNDS
from software_factory.orchestration.sessions import MAX_FIX_ATTEMPTS
from software_factory.orchestration.token_usage import (
    STAGE_IMPLEMENT,
    STAGE_LABELS,
    STAGE_REVIEW,
    TokenCounts,
    WindowSample,
    session_share,
    stage_for_workflow,
)
from software_factory.ui import state_texts
from software_factory.ui.reads import IssueRow, UsageRow, parse_iso, tokens_json
from software_factory.ui.temporal_reads import IssueRun

PERIODS = ("today", "week", "14d", "range")
_ATTEMPT_LIMITS = {STAGE_IMPLEMENT: MAX_FIX_ATTEMPTS, STAGE_REVIEW: MAX_REVIEW_ROUNDS}
_ACTIVE_STATES = (STATE_RUNNING, STATE_WAITING)
# Estados da tabela "ativas" da Overview.
OVERVIEW_ACTIVE_STATES = (STATE_RUNNING, STATE_WAITING, STATE_QUEUED)
# Pergunta que expira em menos que isto ganha `expires_soon` (PER-74).
EXPIRES_SOON = timedelta(hours=24)


def iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value is not None else None


@dataclass
class IssueItem:
    issue_id: str
    issue: IssueRow
    view: IssueView | None
    usage: UsageRow | None
    runs: list[IssueRun]
    updated_at: datetime | None
    question: dict | None
    failure: dict | None
    last_test: dict | None
    running_provider: str | None = None  # provedor da sessão em andamento (PER-74)


def _latest(values: Iterable[datetime | None]) -> datetime | None:
    present = [value for value in values if value is not None]
    return max(present) if present else None


def build_items(
    issues: dict[str, IssueRow],
    usage: dict[str, UsageRow],
    runs: dict[str, list[IssueRun]],
    activity: dict[str, str],
    questions: list[dict],
    failures: dict[str, dict],
    tests: dict[str, dict],
    now: datetime,
    running: dict[str, str] | None = None,
) -> list[IssueItem]:
    """Uma entrada por issue que aparece em qualquer fonte; o estado sai dos runs."""
    question_by_issue: dict[str, dict] = {}
    for question in questions:  # mais antigas primeiro: fica a mais recente
        question_by_issue[question["issue_id"]] = question
    ids = dict.fromkeys(
        [*issues, *usage, *runs, *activity, *question_by_issue, *failures, *tests]
    )
    items: list[IssueItem] = []
    for issue_id in ids:
        issue_runs = runs.get(issue_id, [])
        row = usage.get(issue_id)
        issue = issues.get(issue_id) or IssueRow(issue_id, issue_id)
        question = question_by_issue.get(issue_id)
        times: list[datetime | None] = []
        for run in issue_runs:
            times += [run.execution.started_at, run.execution.closed_at]
        times += [
            parse_iso(row.last_at if row else None),
            parse_iso(activity.get(issue_id)),
            parse_iso(issue.updated_at),
            parse_iso(question["created_at"] if question else None),
        ]
        view = derive_issue_view([run.execution for run in issue_runs], now) if issue_runs else None
        items.append(
            IssueItem(
                issue_id=issue_id,
                issue=issue,
                view=view,
                usage=row,
                runs=issue_runs,
                updated_at=_latest(times),
                question=question,
                failure=failures.get(issue_id),
                last_test=tests.get(issue_id),
                running_provider=(running or {}).get(issue_id),
            )
        )
    return items


def _date(value: str | None, name: str) -> date:
    if not value:
        raise ValueError(f"period=range exige {name}")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{name} deve ser uma data YYYY-MM-DD") from None


def parse_period(
    period: str, from_: str | None, to: str | None, now: datetime
) -> tuple[datetime, datetime]:
    """Início e fim do período (UTC). `range` vai de `from` 00:00 a `to` 23:59:59.999."""
    if period == "today":
        return datetime.combine(now.astimezone(UTC).date(), time(), UTC), now
    if period == "week":
        return now - timedelta(days=7), now
    if period == "14d":
        return now - timedelta(days=14), now
    if period == "range":
        start = datetime.combine(_date(from_, "from"), time(), UTC)
        end = datetime.combine(_date(to, "to"), time(23, 59, 59, 999000), UTC)
        if end < start:
            raise ValueError("to anterior a from")
        return start, end
    raise ValueError(f"period deve ser um de {', '.join(PERIODS)}")


def select(
    items: Iterable[IssueItem],
    start: datetime,
    end: datetime,
    states: frozenset[str] | None,
    type_: str | None,
) -> list[IssueItem]:
    """Itens com a última atualização no período, no estado e no tipo pedidos; os atualizados
    mais recentemente primeiro."""
    chosen = [
        item
        for item in items
        if item.updated_at is not None
        and start <= item.updated_at <= end
        and (states is None or (item.view is not None and item.view.state in states))
        and (type_ is None or (item.issue.type or "").casefold() == type_.casefold())
    ]
    chosen.sort(key=lambda item: item.updated_at, reverse=True)
    return chosen


def type_options(items: Iterable[IssueItem]) -> list[str]:
    """Tipos distintos dos itens, sem diferenciar maiúsculas (fica a grafia que ordena primeiro),
    em ordem alfabética."""
    chosen: dict[str, str] = {}
    for value in sorted({i.issue.type for i in items if i.issue.type}, key=lambda t: (t.casefold(), t)):
        chosen.setdefault(value.casefold(), value)
    return list(chosen.values())


SORTS = ("updated", "cost")


def _item_cost(item: IssueItem) -> float | None:
    total = item.usage.usage.total if item.usage else None
    return total.cost_usd if total else None


def sort_items(items: list[IssueItem], sort: str) -> list[IssueItem]:
    """Ordena sem mutar a entrada: `updated` (atualizados mais recentemente primeiro) ou `cost`
    (custo total desc, custo desconhecido no fim, empate pelo mais recente)."""
    by_update = sorted(items, key=lambda item: item.updated_at, reverse=True)
    if sort == "updated":
        return by_update
    if sort != "cost":
        raise ValueError(f"sort desconhecido: {sort}")
    return sorted(by_update, key=lambda item: (_item_cost(item) is None, -(_item_cost(item) or 0.0)))


def paginate(items: list[IssueItem], page: int, page_size: int) -> list[IssueItem]:
    start = (page - 1) * page_size
    return items[start : start + page_size]


def _usage_tokens(row: UsageRow | None) -> dict:
    total = row.usage.total if row else None
    if total is None:
        return tokens_json(TokenCounts(), None)
    return tokens_json(total.tokens, total.cost_usd)


def _steps(view: IssueView | None) -> list[dict]:
    if view is None:
        return [
            {
                "stage": stage,
                "status": STEP_NOT_STARTED,
                "duration_s": None,
                "attempt": None,
                "attempt_limit": _ATTEMPT_LIMITS.get(stage),
                "started_at": None,
                "finished_at": None,
            }
            for stage in STAGE_ORDER
        ]
    return [
        {
            "stage": step.stage,
            "status": step.status,
            "duration_s": step.duration.total_seconds() if step.duration is not None else None,
            "attempt": step.attempt,
            "attempt_limit": step.attempt_limit,
            "started_at": iso(step.started_at),
            "finished_at": iso(step.finished_at),
        }
        for step in view.steps
    ]


def project_json(issue: IssueRow) -> dict | None:
    return {"id": issue.project_id, "name": issue.project_name} if issue.project_id else None


def _top_attempt(view: IssueView | None) -> tuple[int | None, int | None]:
    """`attempt`/`attempt_limit` da etapa atual; só quando ela tem limite e já há tentativa."""
    if view is None:
        return None, None
    limit = _ATTEMPT_LIMITS.get(view.stage)
    if limit is None or view.attempt is None or view.attempt < 1:
        return None, None
    return view.attempt, limit


def row_json(item: IssueItem, now: datetime) -> dict:
    """Linha da lista de Executions."""
    issue = item.issue
    attempt, attempt_limit = _top_attempt(item.view)
    return {
        "identifier": issue.identifier,
        "issue_id": item.issue_id,
        "title": issue.title,
        "url": issue.url,
        "project": project_json(issue),
        "type": issue.type,
        "state": item.view.state if item.view else None,
        "stage": item.view.stage if item.view else None,
        "attempt": attempt,
        "attempt_limit": attempt_limit,
        "steps": _steps(item.view),
        "tokens": _usage_tokens(item.usage),
        "updated_at": iso(item.updated_at),
    }


def _status_block(item: IssueItem) -> dict | None:
    view = item.view
    if view is None:
        return None
    issue = item.issue
    return {
        "hint": {"action": view.hint.action, "move_to": view.hint.move_to},
        "waiting_reason": view.waiting_reason or None,
        "outcome": view.outcome or None,
        "activity": (view.activity or None) if view.state in _ACTIVE_STATES else None,
        "temporal_status": view.temporal_status,
        "retry_hint": retry_hint(view),
        "activity_text": state_texts.activity_text(view, item.running_provider),
        "outcome_text": state_texts.outcome_text(
            view,
            default_branch=issue.default_branch,
            merge_method=issue.pr_merge_method,
            pr_number=issue.pr_number,
            blocked_by=issue.blocked_by,
        ),
        "resume_hint": state_texts.resume_hint(view),
        "blocked_by": list(issue.blocked_by) if view.state == STATE_QUEUED else [],
    }


def stages_json(row: UsageRow | None) -> dict:
    """Tokens e rodada por etapa (plan, implement, review); sem uso, zeros e `None`."""
    result = {}
    for stage in STAGE_LABELS:
        usage = row.usage.stages.get(stage) if row else None
        result[stage] = {
            "tokens": tokens_json(usage.tokens, usage.cost_usd) if usage else tokens_json(TokenCounts(), None),
            "round": row.rounds.get(stage) if row else None,
        }
    return result


def _links(item: IssueItem, temporal_ui_url: str, namespace: str) -> dict:
    issue = item.issue
    compare = None
    if issue.repo and issue.default_branch and issue.branch:
        compare = f"https://github.com/{issue.repo}/compare/{issue.default_branch}...{issue.branch}"
    branch = None
    if issue.repo and issue.branch:
        branch = f"https://github.com/{issue.repo}/tree/{issue.branch}"
    temporal = None
    if item.runs:
        latest = max(item.runs, key=lambda run: run.execution.started_at)
        temporal = f"{temporal_ui_url.rstrip('/')}/namespaces/{namespace}/workflows/{latest.workflow_id}"
    return {"linear": issue.url, "pr": issue.pr_url, "branch": branch, "compare": compare, "temporal": temporal}


def _answerable(question: dict, runs: list[IssueRun]) -> bool:
    """O run que fez a pergunta ainda roda (mesma regra de `actions_api._waiting_question`)."""
    asked = (question.get("workflow_id"), question.get("run_id"))
    return any(
        (run.workflow_id, run.run_id) == asked and run.execution.status == "running"
        for run in runs
    )


def _expires_soon(expires_at: str | None, now: datetime) -> bool:
    expires = parse_iso(expires_at)
    return expires is not None and expires - now < EXPIRES_SOON


def question_json(
    question: dict, issue: IssueRow, runs: list[IssueRun], now: datetime
) -> dict:
    """Pergunta aberta como a UI mostra, igual no detalhe e no "precisa de você" (PER-74)."""
    found = stage_for_workflow(question.get("workflow_id") or "")
    reason = question.get("reason")
    files = question.get("files") or []
    sha = question.get("sha") or None
    return {
        "text": question.get("text"),
        "reason": reason,
        "reason_text": state_texts.reason_text(
            reason,
            stage=found[0] if found else None,
            files=files,
            default_branch=issue.default_branch,
        ),
        "created_at": question.get("created_at"),
        "expires_at": question.get("expires_at"),
        "expires_soon": _expires_soon(question.get("expires_at"), now),
        "comment_id": question.get("comment_id"),
        "merge_approval": reason == "sensitive_merge",
        "files": files,
        "sha": sha,
        "sha_short": sha[:7] if sha else None,
        "answerable": _answerable(question, runs),
    }


def expanded_json(
    item: IssueItem, temporal_ui_url: str, namespace: str, now: datetime
) -> dict:
    """Campos da linha expandida (vão junto da linha, sem uma segunda chamada)."""
    issue = item.issue
    question = item.question
    failure = item.failure
    test = item.last_test
    return {
        "stages": stages_json(item.usage),
        "status_block": _status_block(item),
        "question": question_json(question, issue, item.runs, now) if question else None,
        "failure": {"text": failure.get("text"), "created_at": failure.get("created_at")}
        if failure else None,
        "branch": issue.branch,
        "last_test": {
            key: test.get(key) for key in ("status", "failing_count", "failure_summary", "finished_at")
        } if test else None,
        "pr": {"number": issue.pr_number, "url": issue.pr_url, "state": issue.pr_state}
        if issue.pr_url or issue.pr_number else None,
        "links": _links(item, temporal_ui_url, namespace),
    }  # fmt: skip


def active_between(runs: dict[str, list[IssueRun]], start: datetime, end: datetime) -> int:
    """Issues com algum run aberto em algum momento de `[start, end)`."""
    return sum(
        1
        for issue_runs in runs.values()
        if any(
            run.execution.started_at < end
            and (run.execution.closed_at is None or run.execution.closed_at >= start)
            for run in issue_runs
        )
    )


def needs_you_json(
    questions: list[dict],
    issues: dict[str, IssueRow],
    runs: dict[str, list[IssueRun]],
    now: datetime,
) -> list[dict]:
    """Perguntas abertas para o bloco "precisa de você", mais antigas primeiro."""
    result = []
    for question in questions:
        issue = issues.get(question["issue_id"]) or IssueRow(question["issue_id"], question["issue_id"])
        found = stage_for_workflow(question.get("workflow_id") or "")
        result.append(
            {
                "identifier": issue.identifier,
                "issue_id": issue.issue_id,
                "title": issue.title,
                "stage": found[0] if found else None,
                "waiting_since": question.get("created_at"),
                **question_json(question, issue, runs.get(question["issue_id"], []), now),
            }
        )
    return result


def _seconds(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return (end - start).total_seconds()


def window_json(provider: str | None, samples: list[WindowSample]) -> dict | None:
    """Fatia da janela de 5h da sessão: soma das janelas e o maior `resets_at`; None sem amostra."""
    if not samples:
        return None
    resets_at = datetime.fromtimestamp(max(sample.resets_at for sample in samples), UTC)
    return {"provider": provider, "share": session_share(samples), "resets_at": iso(resets_at)}


def _node_end(node: dict, now: datetime) -> datetime | None:
    end = parse_iso(node.get("finished_at"))
    if end is None and node.get("status") == "running":
        return now
    return end


def _node_json(node: dict, now: datetime) -> dict:
    start = parse_iso(node.get("started_at"))
    data = {
        "key": node["key"],
        "kind": node.get("kind"),
        "activity": node.get("activity"),
        "round": node.get("round"),
        "provider": node.get("provider"),
        "model": node.get("model"),
        "started_at": node.get("started_at"),
        "duration_s": _seconds(start, _node_end(node, now)),
        "status": node.get("status"),
        "error": node.get("error"),
        "has_log": node.get("has_log", False),
    }
    if node.get("kind") == "run_tests":
        data.update(
            command=node.get("command"),
            exit_code=node.get("exit_code"),
            failing_count=node.get("failing_count"),
            failure_summary=node.get("failure_summary"),
        )
    else:
        tokens = node.get("tokens")
        window = window_json(node.get("window_provider"), node.get("windows") or [])
        data.update(
            tokens=tokens_json(tokens, node.get("cost_usd")) if tokens is not None else None,
            auth_kind=node.get("auth_kind"),
            failover_from=node.get("failover_from"),
            window=window,
            window_text=state_texts.window_text(window["provider"], window["share"]) if window else None,
        )
    return data


def _node_stage(node: dict) -> str | None:
    if node.get("stage"):
        return node["stage"]
    found = stage_for_workflow(node.get("workflow_id") or "")
    return found[0] if found else None


def _tokens_total(nodes: Iterable[dict]) -> dict | None:
    """Soma dos tokens dos nós de IA com tokens; custo = soma dos conhecidos. None sem nenhum."""
    counted = [node for node in nodes if node.get("kind") != "run_tests" and node.get("tokens") is not None]
    if not counted:
        return None
    tokens = TokenCounts()
    for node in counted:
        tokens = tokens + node["tokens"]
    costs = [node["cost_usd"] for node in counted if node.get("cost_usd") is not None]
    return tokens_json(tokens, sum(costs) if costs else None)


def _attempt_rounds(nodes: list[dict]) -> list[int]:
    """Round de cada nó (já em ordem de início): nó de IA sem round = 0; teste sem round herda o
    do nó de IA mais recente do mesmo `(workflow_id, run_id)` iniciado antes dele, senão 0."""
    last_ai: dict[tuple, int] = {}
    rounds = []
    for node in nodes:
        run_key = (node.get("workflow_id"), node.get("run_id"))
        if node.get("kind") == "run_tests":
            found = node.get("round")
            rounds.append(found if found is not None else last_ai.get(run_key, 0))
        else:
            found = node.get("round") or 0
            last_ai[run_key] = found
            rounds.append(found)
    return rounds


def _attempt_status(nodes: list[dict]) -> str | None:
    if any(node.get("status") == "running" for node in nodes):
        return "running"
    tests = [node for node in nodes if node.get("kind") == "run_tests"]
    return (tests or nodes)[-1].get("status")


def _segments_seconds(nodes: list[dict], now: datetime) -> float | None:
    """Soma, por run (`workflow_id`, `run_id`), de primeiro início a maior fim dos nós do run.
    Um retry abre outro run com os rounds recomeçando; o intervalo ocioso entre eles não conta."""
    segments: dict[tuple, list[dict]] = {}
    for node in nodes:
        segments.setdefault((node.get("workflow_id"), node.get("run_id")), []).append(node)
    total: float | None = None
    for group in segments.values():
        starts = [s for s in (parse_iso(node.get("started_at")) for node in group) if s is not None]
        ends = [e for e in (_node_end(node, now) for node in group) if e is not None]
        if not starts or not ends:
            continue
        seconds = _seconds(min(starts), max(ends))
        if seconds is not None:
            total = (total or 0.0) + seconds
    return total


def _attempt_json(number: int, nodes: list[dict], now: datetime) -> dict:
    starts = [s for s in (parse_iso(node.get("started_at")) for node in nodes) if s is not None]
    first = min(starts) if starts else None
    return {
        "round": number,
        "status": _attempt_status(nodes),
        "started_at": iso(first),
        "duration_s": _segments_seconds(nodes, now),
        "tokens": _tokens_total(nodes),
        "sessions": [_node_json(node, now) for node in nodes],
    }


def run_tree(
    runs: list[IssueRun], sessions: list[dict], tests: list[dict], now: datetime
) -> list[dict]:
    """Etapa → tentativa de correção (o `round` dos nós; `None` = 0, a tentativa inicial) →
    sessões de IA e de teste, em ordem de início. Teste sem `round` herda o do nó de IA
    anterior do mesmo run (`_attempt_rounds`).

    Totais da etapa: tokens dos nós de IA; duração = soma dos runs do workflow no visibility
    (fim = `closed_at` ou `now`), ou, sem run, soma das tentativas. Etapa com run e sem nó
    aparece com `attempts: []`."""
    far = datetime.max.replace(tzinfo=UTC)
    run_seconds: dict[str, list[float]] = {}
    for run in runs:
        execution = run.execution
        end = execution.closed_at if execution.closed_at is not None else now
        seconds = _seconds(execution.started_at, end)
        run_seconds.setdefault(execution.stage, [])
        if seconds is not None:
            run_seconds[execution.stage].append(seconds)
    ordered = sorted([*sessions, *tests], key=lambda node: parse_iso(node.get("started_at")) or far)
    grouped: dict[str, dict[int, list[dict]]] = {}
    for node, number in zip(ordered, _attempt_rounds(ordered), strict=True):
        grouped.setdefault(_node_stage(node), {}).setdefault(number, []).append(node)
    result = []
    for stage in STAGE_ORDER:
        if stage not in grouped and stage not in run_seconds:
            continue
        by_round = grouped.get(stage, {})
        attempts = [_attempt_json(number, by_round[number], now) for number in sorted(by_round)]
        if run_seconds.get(stage):
            duration = sum(run_seconds[stage])
        else:
            known = [a["duration_s"] for a in attempts if a["duration_s"] is not None]
            duration = sum(known) if known else None
        result.append(
            {
                "stage": stage,
                "duration_s": duration,
                "tokens": _tokens_total(node for nodes in by_round.values() for node in nodes),
                "attempt_limit": _ATTEMPT_LIMITS.get(stage),
                "attempts": attempts,
            }
        )
    return result


def _is_running(item: IssueItem) -> bool:
    return any(run.execution.status == "running" for run in item.runs) or (
        item.view is not None and item.view.state in _ACTIVE_STATES
    )


def detail_cards(item: IssueItem, sessions: list[dict], now: datetime) -> dict:
    """Cards do detalhe da execução: tempo total, tokens, custo, fatia da janela e correções."""
    starts = [run.execution.started_at for run in item.runs]
    ends = [run.execution.closed_at for run in item.runs]
    starts += [parse_iso(node.get("started_at")) for node in sessions]
    ends += [parse_iso(node.get("finished_at")) for node in sessions]
    present = [start for start in starts if start is not None]
    first = min(present) if present else None
    last = now if _is_running(item) else _latest(ends)
    total = item.usage.usage.total if item.usage else None
    tokens = total.tokens if total else TokenCounts()
    denominator = tokens.input_tokens + tokens.cache_creation_tokens + tokens.cache_read_tokens
    return {
        "total_time_s": _seconds(first, last),
        "tokens": {
            **tokens_json(tokens, total.cost_usd if total else None),
            "cache_read_pct": tokens.cache_read_tokens / denominator if denominator else None,
        },
        "cost": {
            "cost_usd": total.cost_usd if total else None,
            "sessions_by_provider": dict(item.usage.sessions_by_provider) if item.usage else {},
        },
        "window_share": [{"provider": p, "share": share} for p, share in total.shares]
        if total and total.shares
        else None,
        "fix_attempts": item.usage.fix_attempts if item.usage else 0,
    }

