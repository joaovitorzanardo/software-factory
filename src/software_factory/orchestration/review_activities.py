"""Sessão de review no sandbox: lentes correctness/security em paralelo, triagem (em código,
com sessão sem ferramentas só para achados ambíguos) e correção. Da segunda rodada em diante a
review pode ficar restrita ao delta da branch e pular a lente de security sem superfície de risco."""

import asyncio
import dataclasses
import re
from collections import Counter
from datetime import UTC, datetime
from typing import Any
from e2b import FileNotFoundException
from temporalio import activity
from temporalio.exceptions import ApplicationError

from software_factory.orchestration.activities import (
    GIT_COMMAND_TIMEOUT_S,
    IMPLEMENT_COMMAND_TIMEOUT_S,
    REPO_DIR,
    SandboxActivities,
    prepare_with_heartbeat,
)
from software_factory.orchestration.models import (
    ReviewFixRequest,
    ReviewReport,
    ReviewRequest,
    SessionResult,
)
from software_factory.orchestration.review_prompts import (
    CORRECTNESS_PATH,
    REVIEW_DIR,
    SECURITY_PATH,
    build_correctness_prompt,
    build_review_fix_prompt,
    build_security_prompt,
    build_triage_prompt,
    sensitive_files,
)
from software_factory.orchestration.review_triage import (
    build_report,
    default_summary,
    fix_allowed,
    mechanical_decision,
    parse_lens_report,
    parse_triage,
)
from software_factory.orchestration.review_scope import open_findings, security_needed
from software_factory.orchestration.token_store import ReviewRoundRecord
from software_factory.orchestration.token_usage import stage_for_workflow
from software_factory.providers.base import SessionKind, Tool, no_tools, read_only, write

CORRECTNESS_PROMPT_PATH = "/home/user/review-correctness-prompt.md"
SECURITY_PROMPT_PATH = "/home/user/review-security-prompt.md"
TRIAGE_PROMPT_PATH = "/home/user/review-triage-prompt.md"
REVIEW_FIX_PROMPT_PATH = "/home/user/review-fix-prompt.md"
# Cabe no sandbox de 55 min: clone + fetch + lentes em paralelo + triagem.
REVIEW_LENS_TIMEOUT_S = 12 * 60
REVIEW_TRIAGE_TIMEOUT_S = 5 * 60
# Lentes: só leitura, com Bash (git diff, confirmação no código) e Write (JSON em REVIEW_DIR).
LENS_CORRECTNESS_ACCESS = read_only(
    Tool.SHELL, Tool.WRITE, output_dir=REVIEW_DIR, kind=SessionKind.LENS_CORRECTNESS
)
LENS_SECURITY_ACCESS = read_only(
    Tool.SHELL, Tool.WRITE, output_dir=REVIEW_DIR, kind=SessionKind.LENS_SECURITY
)
# Triagem: sem ferramentas; decide só os achados ambíguos, a partir do prompt.
TRIAGE_ACCESS = no_tools(kind=SessionKind.TRIAGE)
# Correção da review: escreve código (bypass no Claude, como IMPLEMENT_ACCESS).
REVIEW_FIX_ACCESS = write(kind=SessionKind.REVIEW_FIX)
# O SHA vai para comando shell e prompts: só hex.
SHA_RE = re.compile(r"[0-9a-f]{7,40}")


class ReviewActivities:
    def __init__(self, sandbox: SandboxActivities) -> None:
        self.sandbox = sandbox

    @activity.defn
    async def review_pull(self, request: ReviewRequest) -> ReviewReport:
        """Roda as duas lentes em paralelo (relatórios JSON com evidência), decide em código os
        achados não ambíguos e só chama a triagem sem ferramentas se sobrar algum.

        Com `previous_sha` (rodada seguinte): revisa só o delta da branch (`--cc --first-parent
        --no-renames`: da default só a resolução de conflito), ou a review completa se o sha não
        for ancestral de HEAD; a lente de security só roda se o delta tocar superfície de risco ou houver achado de security em
        aberto; a régua endurece (important novo vira issue, rejeitado não vira fix)."""
        if not SHA_RE.fullmatch(request.base_sha):
            raise ApplicationError(f"base_sha inválido: {request.base_sha!r}", non_retryable=True)
        if request.previous_sha and not SHA_RE.fullmatch(request.previous_sha):
            raise ApplicationError(
                f"previous_sha inválido: {request.previous_sha!r}", non_retryable=True
            )
        # Mesmo número que o workflow dá à rodada (`len(rounds) + 1`), mesmo com rodadas falhas.
        number = len(request.history) + 1
        # Um provedor só para as lentes e a triagem da rodada.
        session = await self.sandbox._session_provider()
        provider = session.provider
        sandbox = await self.sandbox._connect(request.sandbox_id)
        await prepare_with_heartbeat(provider, sandbox)
        # Retry e rodadas novas não herdam relatórios velhos.
        await sandbox.commands.run(
            f"rm -rf {REVIEW_DIR} && mkdir -p {REVIEW_DIR}", timeout=GIT_COMMAND_TIMEOUT_S
        )
        # Clone raso: o merge-base precisa estar local para o `git diff <base>..HEAD`.
        repo = request.target.repo
        await sandbox.commands.run(
            f"git fetch --depth 1 {self.sandbox._authed_url(repo)} {request.base_sha}",
            cwd=REPO_DIR,
            envs=await self.sandbox._token_env(repo),
            timeout=GIT_COMMAND_TIMEOUT_S,
        )
        # Portão do orquestrador, antes de qualquer Claude: o código revisado não o controla.
        # --no-renames: mover um arquivo sensível lista os dois lados (remoção e criação).
        diff = await sandbox.commands.run(
            f"git diff --name-only --no-renames {request.base_sha} HEAD",
            cwd=REPO_DIR,
            timeout=GIT_COMMAND_TIMEOUT_S,
        )
        sensitive = sensitive_files([p for p in diff.stdout.splitlines() if p.strip()])
        prev = request.previous_sha
        later = bool(prev)
        delta = False
        run_security = True
        if later:
            # `&& echo yes || echo no`: sha fora do clone raso ou force-push não levanta erro.
            ancestor = await sandbox.commands.run(
                f"git merge-base --is-ancestor {prev} HEAD && echo yes || echo no",
                cwd=REPO_DIR,
                timeout=GIT_COMMAND_TIMEOUT_S,
            )
            delta = ancestor.stdout.strip() == "yes"
        if delta:
            # Só os commits da branch: o código da default trazido por merge fica fora e só a
            # resolução de conflito entra (`--cc`); `--no-renames` expõe o rename de arquivo de risco.
            log = await sandbox.commands.run(
                f"git log -p -U0 --cc --first-parent --no-renames --format= {prev}..HEAD",
                cwd=REPO_DIR,
                timeout=GIT_COMMAND_TIMEOUT_S,
            )
            run_security = security_needed(log.stdout, open_findings(request.history, prev))
        await sandbox.files.write(
            CORRECTNESS_PROMPT_PATH,
            build_correctness_prompt(request, provider.skills_dir, delta=delta),
        )
        lens_specs = [("correctness", CORRECTNESS_PROMPT_PATH, LENS_CORRECTNESS_ACCESS, CORRECTNESS_PATH)]
        if run_security:
            await sandbox.files.write(
                SECURITY_PROMPT_PATH, build_security_prompt(request, delta=delta)
            )
            lens_specs.append(("security", SECURITY_PROMPT_PATH, LENS_SECURITY_ACCESS, SECURITY_PATH))

        lenses = [
            asyncio.create_task(
                self.sandbox._run_session(
                    session, sandbox, path, access, REVIEW_LENS_TIMEOUT_S, number
                )
            )
            for _, path, access, _ in lens_specs
        ]
        try:
            results = await asyncio.gather(*lenses)
        finally:
            # Uma lente que falha não deixa a outra rodando solta.
            for task in lenses:
                task.cancel()
        for result in results:
            provider.parse_result(result.stdout)
        reports = [
            parse_lens_report(await self._read_report(sandbox, report_path), lens)
            for lens, _, _, report_path in lens_specs
        ]
        # Ids 1..N na ordem achatada (correctness, security): iguais no prompt e no relatório.
        findings = [f for r in reports for f in r.findings]
        decided = {
            i: d
            for i, f in enumerate(findings, start=1)
            if (d := mechanical_decision(f, request.history, later)) is not None
        }
        ambiguous = {i: f for i, f in enumerate(findings, start=1) if i not in decided}
        no_fix = frozenset(
            i for i, f in ambiguous.items() if not fix_allowed(f, request.history, later)
        )
        summary = default_summary(reports)
        if ambiguous:
            await sandbox.files.write(
                TRIAGE_PROMPT_PATH, build_triage_prompt(request, reports, decided, no_fix)
            )
            result = await self.sandbox._run_session(
                session, sandbox, TRIAGE_PROMPT_PATH, TRIAGE_ACCESS, REVIEW_TRIAGE_TIMEOUT_S,
                number,
            )
            summary, chosen = parse_triage(provider.parse_result(result.stdout), ambiguous, no_fix)
            decided |= chosen
        report = dataclasses.replace(
            build_report(findings, decided, summary),
            sensitive_files=sensitive,
            delta_base=prev if delta else "",
            security_skipped=not run_security,
        )
        await self._record_review_round(number, report)
        return report

    async def _record_review_round(self, round: int, report: ReviewReport) -> None:
        """Grava as decisões da rodada concluída (KPIs da PER-45); nunca levanta."""
        store = self.sandbox.token_store
        if store is None:
            return
        try:
            info = activity.info()
            stage = stage_for_workflow(info.workflow_id)
            if stage is None:
                return
            counts = Counter(f.decision for f in report.findings)
            record = ReviewRoundRecord(
                issue_id=stage[1],
                workflow_id=info.workflow_id,
                run_id=info.workflow_run_id,
                round=round,
                recorded_at=datetime.now(UTC).isoformat(),
                fix=counts["fix"],
                ask=counts["ask"],
                issue=counts["issue"],
                note=counts["note"],
                reject=counts["reject"],
            )
            await asyncio.to_thread(store.record_review_round, record)
        except Exception:
            activity.logger.warning("falha ao gravar a rodada da review", exc_info=True)

    @staticmethod
    async def _read_report(sandbox: Any, path: str) -> str:
        try:
            return await sandbox.files.read(path)
        except FileNotFoundException:
            raise ApplicationError(f"o agente não salvou o relatório em {path}") from None

    @activity.defn
    async def implement_review_fix(self, request: ReviewFixRequest) -> SessionResult:
        """Corrige os achados `fix` da rodada; devolve o resumo final (as fix_notes) e as
        negativas de permissão."""
        session = await self.sandbox._session_provider()
        provider = session.provider
        sandbox = await self.sandbox._connect(request.sandbox_id)
        await prepare_with_heartbeat(provider, sandbox)
        await sandbox.files.write(
            REVIEW_FIX_PROMPT_PATH,
            build_review_fix_prompt(request, request.target.test_command),
        )
        result = await self.sandbox._run_session(
            session, sandbox, REVIEW_FIX_PROMPT_PATH, REVIEW_FIX_ACCESS, IMPLEMENT_COMMAND_TIMEOUT_S,
            request.round,
        )
        return provider.parse_session_result(result.stdout)
