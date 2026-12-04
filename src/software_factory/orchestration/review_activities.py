"""Sessão de review no sandbox: lentes correctness/security em paralelo, triagem (em código,
com sessão sem ferramentas só para achados ambíguos) e correção."""

import asyncio
import dataclasses
import re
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
    mechanical_decision,
    parse_lens_report,
    parse_triage,
)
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
        achados não ambíguos e só chama a triagem sem ferramentas se sobrar algum."""
        if not SHA_RE.fullmatch(request.base_sha):
            raise ApplicationError(f"base_sha inválido: {request.base_sha!r}", non_retryable=True)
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
        await sandbox.files.write(
            CORRECTNESS_PROMPT_PATH,
            build_correctness_prompt(request, provider.skills_dir),
        )
        await sandbox.files.write(SECURITY_PROMPT_PATH, build_security_prompt(request))

        lenses = [
            asyncio.create_task(
                self.sandbox._run_session(
                    session, sandbox, path, access, REVIEW_LENS_TIMEOUT_S
                )
            )
            for path, access in (
                (CORRECTNESS_PROMPT_PATH, LENS_CORRECTNESS_ACCESS),
                (SECURITY_PROMPT_PATH, LENS_SECURITY_ACCESS),
            )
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
            parse_lens_report(await self._read_report(sandbox, path), lens)
            for lens, path in (("correctness", CORRECTNESS_PATH), ("security", SECURITY_PATH))
        ]
        # Ids 1..N na ordem achatada (correctness, security): iguais no prompt e no relatório.
        findings = [f for r in reports for f in r.findings]
        decided = {
            i: d
            for i, f in enumerate(findings, start=1)
            if (d := mechanical_decision(f, request.history)) is not None
        }
        ambiguous = {i: f for i, f in enumerate(findings, start=1) if i not in decided}
        summary = default_summary(reports)
        if ambiguous:
            await sandbox.files.write(
                TRIAGE_PROMPT_PATH, build_triage_prompt(request, reports, decided)
            )
            result = await self.sandbox._run_session(
                session, sandbox, TRIAGE_PROMPT_PATH, TRIAGE_ACCESS, REVIEW_TRIAGE_TIMEOUT_S
            )
            summary, chosen = parse_triage(provider.parse_result(result.stdout), ambiguous)
            decided |= chosen
        return dataclasses.replace(build_report(findings, decided, summary), sensitive_files=sensitive)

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
            session, sandbox, REVIEW_FIX_PROMPT_PATH, REVIEW_FIX_ACCESS, IMPLEMENT_COMMAND_TIMEOUT_S
        )
        return provider.parse_session_result(result.stdout)
