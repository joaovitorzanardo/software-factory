import asyncio
from datetime import UTC, datetime

from temporalio import activity
from temporalio.exceptions import ApplicationError

from software_factory.github.client import GitHubClients
from software_factory.orchestration.activities import plan_branch, plan_path
from software_factory.orchestration.models import (
    BranchRequest,
    MergeRequest,
    MergeResult,
    PullInfo,
    SYNC_CONFLICT,
    SYNC_MERGED,
    SYNC_UP_TO_DATE,
    PullRequestRequest,
    RollbackResult,
    SyncResult,
)
from software_factory.orchestration.token_store import TokenStore
from software_factory.orchestration.token_usage import stage_for_workflow


def pull_request_body(request: PullRequestRequest) -> str:
    return (
        f"Implementa {request.identifier} ({request.url or '-'}).\n\n"
        f"Plano: `{plan_path(request.identifier)}`\n\n"
        "🤖 Gerado pela software factory com [Claude Code](https://claude.com/claude-code)\n"
    )


class GitHubActivities:
    """Um `GitHubClient` por chamada, para o repo do `target` da requisição."""

    def __init__(self, clients: GitHubClients, token_store: TokenStore | None = None) -> None:
        self.clients = clients
        self.token_store = token_store

    async def _record_merge(self, identifier: str) -> None:
        """Marca a issue do workflow como mergeada (KPIs da PER-45); nunca levanta."""
        if self.token_store is None:
            return
        try:
            stage = stage_for_workflow(activity.info().workflow_id)
            if stage is None:
                return
            recorded_at = datetime.now(UTC).isoformat()
            await asyncio.to_thread(self.token_store.record_merge, stage[1], identifier, recorded_at)
        except Exception:
            activity.logger.warning("falha ao gravar o merge da issue", exc_info=True)

    @activity.defn
    async def plan_exists(self, request: BranchRequest) -> bool:
        """True se o plano está commitado em factory/<ID>."""
        path = plan_path(request.identifier)
        client = await self.clients(request.target.repo)
        # Valida o acesso ao repo antes: um 404 por token sem permissão não é "sem plano".
        await client.default_branch()
        content = await client.get_file(path, plan_branch(request.identifier))
        return bool(content and content.strip())

    @activity.defn
    async def open_pull_request(self, request: PullRequestRequest) -> str:
        """URL da PR factory/<ID> → branch default; reaproveita uma PR aberta (retry)."""
        head = plan_branch(request.identifier)
        client = await self.clients(request.target.repo)
        existing = await client.find_open_pull(head)
        if existing:
            url = existing["html_url"]
            activity.logger.info("PR já aberta para %s: %s", head, url)
            return url
        url = await client.create_pull(
            title=f"{request.identifier}: {request.title}",
            head=head,
            base=await client.default_branch(),
            body=pull_request_body(request),
        )
        activity.logger.info("PR aberta: %s", url)
        return url

    @activity.defn
    async def pull_request_info(self, request: BranchRequest) -> PullInfo | None:
        """PR aberta de factory/<ID> com o merge-base contra a base, ou None."""
        client = await self.clients(request.target.repo)
        pull = await client.find_open_pull(plan_branch(request.identifier))
        if pull is None:
            return None
        head_sha = pull["head"]["sha"]
        base_ref = pull["base"]["ref"]
        return PullInfo(
            number=pull["number"],
            url=pull["html_url"],
            head_sha=head_sha,
            base_ref=base_ref,
            base_sha=await client.merge_base(base_ref, head_sha),
        )

    @activity.defn
    async def merged_pull(self, request: BranchRequest) -> str:
        """URL da PR de factory/<ID> já mergeada, ou "" se não há."""
        client = await self.clients(request.target.repo)
        pull = await client.find_merged_pull(plan_branch(request.identifier))
        return pull["html_url"] if pull else ""

    @activity.defn
    async def sync_branch(self, request: BranchRequest) -> SyncResult:
        """Merge da branch default em factory/<ID>, no servidor do GitHub (sem force push).

        Idempotente: depois de um merge feito, o retry recebe 204 (`up_to_date`)."""
        branch = plan_branch(request.identifier)
        client = await self.clients(request.target.repo)
        base = await client.default_branch()
        sha = await client.merge_branches(branch, base, f"merge: {base} em {branch}")
        if sha is None:
            activity.logger.info("conflito ao mergear %s em %s", base, branch)
            return SyncResult(SYNC_CONFLICT, base)
        if not sha:
            return SyncResult(SYNC_UP_TO_DATE, base)
        activity.logger.info("%s mergeada em %s: %s", base, branch, sha)
        return SyncResult(SYNC_MERGED, base, sha)

    @activity.defn
    async def merge_pull_request(self, request: MergeRequest) -> MergeResult:
        """Squash merge da PR no sha revisado; idempotente (PR já mergeada → sucesso)."""
        client = await self.clients(request.target.repo)
        pull = await client.get_pull(request.number)
        if pull.get("merged"):
            await self._record_merge(request.identifier)
            return MergeResult(True, sha=pull.get("merge_commit_sha") or "")
        if pull.get("state") == "closed":
            return MergeResult(False, reason="PR fechada sem merge")
        if pull["head"]["sha"] != request.head_sha:
            return MergeResult(False, head_changed=True)
        mergeable = pull.get("mergeable")
        if mergeable is None:
            # O GitHub ainda calcula a mergeabilidade: o retry resolve.
            raise ApplicationError("mergeable ainda não calculado pelo GitHub")
        if mergeable is False:
            return MergeResult(False, reason=f"não mergeável ({pull.get('mergeable_state')})")
        title = f"{request.identifier}: {request.title} (#{request.number})"
        merged, result = await client.merge_pull(request.number, request.head_sha, title)
        if merged:
            await self._record_merge(request.identifier)
            return MergeResult(True, sha=result)
        # 409 = head mudou entre o get_pull e o merge; 405 = recusa por outro motivo.
        current = await client.get_pull(request.number)
        if current["head"]["sha"] != request.head_sha:
            return MergeResult(False, head_changed=True)
        return MergeResult(False, reason=result)

    @activity.defn
    async def rollback_branch(self, request: BranchRequest) -> RollbackResult:
        """Fecha a PR aberta de factory/<ID> e apaga a branch; idempotente (retry → parcial)."""
        head = plan_branch(request.identifier)
        client = await self.clients(request.target.repo)
        closed_pull = merged_pull = ""
        open_pull = await client.find_open_pull(head)
        if open_pull:
            await client.close_pull(open_pull["number"])
            closed_pull = open_pull["html_url"]
        else:
            merged = await client.find_merged_pull(head)
            if merged:
                merged_pull = merged["html_url"]
        branch_deleted = await client.delete_branch(head)
        return RollbackResult(closed_pull, merged_pull, branch_deleted)
