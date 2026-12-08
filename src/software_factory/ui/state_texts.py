"""Textos prontos do bloco de estado e do motivo da pergunta (PER-74).

Funções puras sobre a ``IssueView`` e os campos já lidos do banco: motivo da pergunta
(``reason_text``), frase de Running com o provedor (``activity_text``), frase principal de
Merged/Stopped/Queued (``outcome_text``) e segunda linha de Stopped/Queued (``resume_hint``).
Textos em inglês, como o resto da UI. Não importa ``ui/assemble.py`` (evita ciclo).
"""

from collections.abc import Sequence

from software_factory.orchestration.issue_view import (
    HINT_RESTART,
    HINT_RESUME,
    STATE_MERGED,
    STATE_QUEUED,
    STATE_RUNNING,
    STATE_STOPPED,
    STATUS_CANCELED,
    IssueView,
)
from software_factory.orchestration.models import (
    OUTCOME_CANCELED,
    OUTCOME_DELIVERED,
    OUTCOME_PAUSED,
    QuestionReason,
)
from software_factory.orchestration.review_workflow import MAX_REVIEW_ROUNDS
from software_factory.orchestration.token_usage import STAGE_REVIEW

STAGE_NAMES = {"plan": "Planning", "implement": "Implementation", "review": "Review"}
PROVIDER_NAMES = {"claude": "Claude", "codex": "Codex"}
NO_PROVIDER = "The factory"

_REASON_TEXTS: dict[str, str] = {
    QuestionReason.DECISION: "The analysis needs a decision",
    QuestionReason.MERGE_BLOCKED: "PR can't be merged: blocked on GitHub",
    QuestionReason.BLOCKED: "The fix is stuck and needs your direction",
    QuestionReason.BUDGET: "Token budget reached for this stage",
    QuestionReason.INTERRUPTED: "Sessions keep getting interrupted",
    QuestionReason.SPLIT: "The issue is too big: confirm the split",
}

# Fase de cada activity com sessão de IA: "<Provedor> is <fase> (<activity>)."
_PHASES: dict[str, str] = {
    "generate_plan": "writing the plan",
    "implement_plan": "implementing the plan",
    "implement_fix": "fixing the failing tests",
    "analyze_failure": "analyzing the test failure",
    "review_pull": "reviewing the pull request",
    "implement_review_fix": "addressing the review findings",
    "resolve_conflicts": "resolving merge conflicts",
}
# Activities sem provedor como sujeito.
_IMPERSONAL: dict[str, str] = {
    "run_tests": "Running the tests",
    "interruption_wait": "Waiting for the provider to be available again",
}
_MERGE_VERBS = {"squash": "Squash merged", "rebase": "Rebase merged"}


def reason_text(
    reason: str | None,
    *,
    stage: str | None,
    files: Sequence[str],
    default_branch: str | None,
) -> str | None:
    """Motivo da pergunta em uma linha; None para motivo ausente ou desconhecido."""
    if reason == QuestionReason.FIX_LIMIT:
        if stage == STAGE_REVIEW:
            return f"{MAX_REVIEW_ROUNDS} review rounds without approval"
        # Sem número: o mesmo motivo cobre a estagnação (menos tentativas que o teto).
        return "Fix attempts without green tests"
    if reason == QuestionReason.SENSITIVE_MERGE:
        if files:
            return "Approve merge: changes " + ", ".join(files)
        return "Approve merge: changes sensitive files"
    if reason == QuestionReason.MERGE_CONFLICT:
        return f"PR can't be merged: conflicts with {default_branch or 'the base branch'}"
    if reason is None:
        return None
    return _REASON_TEXTS.get(reason)


def activity_text(view: IssueView | None, provider: str | None) -> str | None:
    """Frase de Running com o provedor da sessão em andamento; None fora de Running."""
    if view is None or view.state != STATE_RUNNING or not view.activity:
        return None
    activity = view.activity
    if activity in _IMPERSONAL:
        return f"{_IMPERSONAL[activity]} ({activity})."
    subject = PROVIDER_NAMES.get(provider or "", NO_PROVIDER)
    phase = _PHASES.get(activity, "working")
    return f"{subject} is {phase} ({activity})."


def _join(names: Sequence[str]) -> str:
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]


def _merged_text(
    view: IssueView, default_branch: str | None, merge_method: str | None, pr_number: int | None
) -> str:
    if view.outcome == OUTCOME_DELIVERED:
        return "Already delivered; nothing left to merge."
    text = _MERGE_VERBS.get(merge_method or "", "Merged")
    if default_branch:
        text += f" into {default_branch}"
    if pr_number is not None:
        text += f" · PR #{pr_number}"
    return text + "."


def outcome_text(
    view: IssueView | None,
    *,
    default_branch: str | None,
    merge_method: str | None,
    pr_number: int | None,
    blocked_by: Sequence[str],
) -> str | None:
    """Frase principal do bloco de Merged, Stopped e Queued; None nos outros estados."""
    if view is None:
        return None
    if view.state == STATE_MERGED:
        return _merged_text(view, default_branch, merge_method, pr_number)
    if view.state == STATE_STOPPED:
        if view.outcome == OUTCOME_PAUSED:
            return "The issue was paused in Linear."
        if view.outcome == OUTCOME_CANCELED or view.temporal_status == STATUS_CANCELED:
            return "The issue was canceled; the branch and PR were undone."
        return "The run was stopped."
    if view.state == STATE_QUEUED:
        if not blocked_by:
            return "Waiting for its blocking issues to be done."
        return f"Waiting for {_join(list(blocked_by))} to be done."
    return None


def resume_hint(view: IssueView | None) -> str | None:
    """Segunda linha de Stopped (como retomar) e de Queued (quando começa); None nos outros."""
    if view is None:
        return None
    if view.state == STATE_STOPPED:
        if view.hint.action == HINT_RESUME:
            return f"Move it back to {view.hint.move_to} to resume from the last checkpoint."
        if view.hint.action == HINT_RESTART:
            return f"Move it back to {view.hint.move_to} to start over."
        return None
    if view.state == STATE_QUEUED:
        stage = STAGE_NAMES.get(view.stage)
        return f"{stage or 'Work'} starts automatically when it is."
    return None


def window_text(provider: str | None, share: float | None) -> str | None:
    """Fatia da janela de 5h usada pela sessão (PER-74); None sem amostra. O horário do reset
    fica com o front (``resets_at``)."""
    if share is None:
        return None
    pct = f"{share * 100:.1f}"
    if share > 0 and pct == "0.0":
        pct = "<0.1"
    name = PROVIDER_NAMES.get(provider or "claude", (provider or "").capitalize())
    return f"Used {pct}% of {name}'s 5-hour window"
