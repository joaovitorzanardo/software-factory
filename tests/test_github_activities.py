import dataclasses
import os
import sqlite3
import tempfile
import unittest
from typing import Any

from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from software_factory.github.client import GitHubClient, github_clients
from software_factory.orchestration.github_activities import GitHubActivities
from software_factory.orchestration.models import (
    BranchRequest,
    MergeRequest,
    MergeResult,
    PullInfo,
    PullRequestRequest,
    RepoTarget,
    RollbackResult,
    SyncResult,
)
from software_factory.orchestration.token_store import TokenStore

PLAN = "docs/superpowers/plans/ENG-12.md"
LINEAR_URL = "https://linear.app/acme/issue/ENG-12"
TARGET = RepoTarget("acme/app", "pytest")
BRANCH = BranchRequest("ENG-12", TARGET)


class FakeGitHubClient:
    def __init__(
        self,
        file: str | None = "# Plano",
        open_pull: dict[str, Any] | None = None,
        branch_error: Exception | None = None,
        pull: dict[str, Any] | None = None,
        merge_result: tuple[bool, str] = (True, "abc"),
        merged_pull: dict[str, Any] | None = None,
        branch_exists: bool = True,
        merge_branches_result: str | None = "",
    ) -> None:
        self.merge_branches_result = merge_branches_result
        self.merged_pull = merged_pull
        self.branch_exists = branch_exists
        self.pull = pull or {}
        self.pull_after_merge_attempt: dict[str, Any] | None = None
        self.merge_result = merge_result
        self.file = file
        self.open_pull = open_pull
        self.branch_error = branch_error
        self.calls: list[tuple[str, Any]] = []

    async def default_branch(self) -> str:
        self.calls.append(("default_branch", None))
        if self.branch_error:
            raise self.branch_error
        return "main"

    async def get_file(self, path: str, ref: str) -> str | None:
        self.calls.append(("get_file", (path, ref)))
        return self.file

    async def find_open_pull(self, head: str) -> dict[str, Any] | None:
        self.calls.append(("find_open_pull", head))
        return self.open_pull

    async def close_pull(self, number: int) -> None:
        self.calls.append(("close_pull", number))

    async def find_merged_pull(self, head: str) -> dict[str, Any] | None:
        self.calls.append(("find_merged_pull", head))
        return self.merged_pull

    async def delete_branch(self, branch: str) -> bool:
        self.calls.append(("delete_branch", branch))
        return self.branch_exists

    async def get_pull(self, number: int) -> dict[str, Any]:
        self.calls.append(("get_pull", number))
        if self.pull_after_merge_attempt and "merge_pull" in self.names():
            return self.pull_after_merge_attempt
        return self.pull

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    async def merge_branches(self, base: str, head: str, message: str) -> str | None:
        self.calls.append(("merge_branches", (base, head, message)))
        return self.merge_branches_result

    async def merge_base(self, base: str, head: str) -> str:
        self.calls.append(("merge_base", (base, head)))
        return "base999"

    async def merge_pull(self, number: int, sha: str, title: str) -> tuple[bool, str]:
        self.calls.append(("merge_pull", {"number": number, "sha": sha, "title": title}))
        return self.merge_result

    async def create_pull(self, title: str, head: str, base: str, body: str) -> str:
        self.calls.append(("create_pull", {"title": title, "head": head, "base": base, "body": body}))
        return "https://github.com/acme/app/pull/8"


def github(
    client: FakeGitHubClient,
    repos: list[str] | None = None,
    token_store: TokenStore | None = None,
) -> GitHubActivities:
    """GitHubActivities cujo `clients` devolve sempre `client` e registra o repo pedido."""

    async def clients(repo: str) -> Any:
        if repos is not None:
            repos.append(repo)
        return client

    return GitHubActivities(clients, token_store=token_store)


class TestGitHubActivities(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.env = ActivityEnvironment()

    def names(self, client: FakeGitHubClient) -> list[str]:
        return [name for name, _ in client.calls]

    async def test_plan_exists(self) -> None:
        client = FakeGitHubClient()
        self.assertTrue(await self.env.run(github(client).plan_exists, BRANCH))
        self.assertEqual(client.calls[0], ("default_branch", None))
        self.assertEqual(client.calls[1], ("get_file", (PLAN, "factory/ENG-12")))

    async def test_sync_branch(self) -> None:
        cases = [
            ("m1", SyncResult("merged", "main", "m1")),
            ("", SyncResult("up_to_date", "main")),
            (None, SyncResult("conflict", "main")),
        ]
        for merged, expected in cases:
            with self.subTest(merged=merged):
                client = FakeGitHubClient(merge_branches_result=merged)
                self.assertEqual(await self.env.run(github(client).sync_branch, BRANCH), expected)
                self.assertEqual(
                    client.calls[-1],
                    ("merge_branches", ("factory/ENG-12", "main", "merge: main em factory/ENG-12")),
                )

    async def test_merged_pull(self) -> None:
        url = "https://github.com/acme/app/pull/3"
        client = FakeGitHubClient(merged_pull={"html_url": url})
        self.assertEqual(await self.env.run(github(client).merged_pull, BRANCH), url)
        self.assertEqual(client.calls, [("find_merged_pull", "factory/ENG-12")])
        self.assertEqual(await self.env.run(github(FakeGitHubClient()).merged_pull, BRANCH), "")

    async def test_plan_missing(self) -> None:
        for content in (None, "  \n"):
            with self.subTest(content=content):
                client = FakeGitHubClient(file=content)
                self.assertFalse(await self.env.run(github(client).plan_exists, BRANCH))

    async def test_plan_exists_propagates_repo_access_error(self) -> None:
        error = ApplicationError("GitHub recusou a requisição: HTTP 404", non_retryable=True)
        client = FakeGitHubClient(branch_error=error)
        with self.assertRaises(ApplicationError) as ctx:
            await self.env.run(github(client).plan_exists, BRANCH)
        self.assertTrue(ctx.exception.non_retryable)
        self.assertNotIn("get_file", self.names(client))

    async def test_plan_exists_rejects_bad_identifier(self) -> None:
        client = FakeGitHubClient()
        with self.assertRaises(ApplicationError) as ctx:
            await self.env.run(github(client).plan_exists, BranchRequest("ENG-12; rm", TARGET))
        self.assertTrue(ctx.exception.non_retryable)
        self.assertEqual(client.calls, [])

    async def test_open_pull_request_creates(self) -> None:
        client = FakeGitHubClient()
        url = await self.env.run(
            github(client).open_pull_request,
            PullRequestRequest("ENG-12", "Adicionar login", LINEAR_URL, TARGET),
        )
        self.assertEqual(url, "https://github.com/acme/app/pull/8")
        create = dict(client.calls)["create_pull"]
        self.assertEqual(create["title"], "ENG-12: Adicionar login")
        self.assertEqual(create["head"], "factory/ENG-12")
        self.assertEqual(create["base"], "main")
        self.assertIn(LINEAR_URL, create["body"])
        self.assertIn(PLAN, create["body"])

    async def test_open_pull_request_reuses_existing(self) -> None:
        client = FakeGitHubClient(open_pull={"html_url": "https://github.com/acme/app/pull/7"})
        url = await self.env.run(
            github(client).open_pull_request,
            PullRequestRequest("ENG-12", "Adicionar login", None, TARGET),
        )
        self.assertEqual(url, "https://github.com/acme/app/pull/7")
        self.assertNotIn("create_pull", self.names(client))
        self.assertEqual(client.calls[0], ("find_open_pull", "factory/ENG-12"))

    async def test_pull_request_info(self) -> None:
        pull = {
            "number": 7,
            "html_url": "https://github.com/acme/app/pull/7",
            "head": {"sha": "head123"},
            "base": {"ref": "main"},
        }
        client = FakeGitHubClient(open_pull=pull)
        info = await self.env.run(github(client).pull_request_info, BRANCH)
        self.assertEqual(
            info, PullInfo(7, "https://github.com/acme/app/pull/7", "head123", "main", "base999")
        )
        self.assertEqual(client.calls[0], ("find_open_pull", "factory/ENG-12"))
        self.assertIn(("merge_base", ("main", "head123")), client.calls)

    async def test_pull_request_info_none_without_open_pull(self) -> None:
        client = FakeGitHubClient()
        self.assertIsNone(await self.env.run(github(client).pull_request_info, BRANCH))
        self.assertNotIn("merge_base", self.names(client))

    def merge_pull_data(self, **overrides: Any) -> dict[str, Any]:
        pull = {
            "number": 7,
            "state": "open",
            "merged": False,
            "mergeable": True,
            "mergeable_state": "clean",
            "head": {"sha": "head123"},
        }
        return {**pull, **overrides}

    def merge_request(self) -> MergeRequest:
        return MergeRequest("ENG-12", "Adicionar login", 7, "head123", TARGET)

    async def merge(self, client: FakeGitHubClient) -> MergeResult:
        return await self.env.run(github(client).merge_pull_request, self.merge_request())

    async def test_merge_already_merged_is_noop(self) -> None:
        client = FakeGitHubClient(pull=self.merge_pull_data(merged=True, state="closed"))
        self.assertEqual(await self.merge(client), MergeResult(True))
        self.assertNotIn("merge_pull", self.names(client))

    async def test_merge_returns_sha(self) -> None:
        client = FakeGitHubClient(pull=self.merge_pull_data())
        self.assertEqual(await self.merge(client), MergeResult(True, sha="abc"))

    async def test_already_merged_returns_merge_commit_sha(self) -> None:
        client = FakeGitHubClient(
            pull=self.merge_pull_data(merged=True, state="closed", merge_commit_sha="def")
        )
        self.assertEqual((await self.merge(client)).sha, "def")

    async def test_merge_closed_without_merge(self) -> None:
        client = FakeGitHubClient(pull=self.merge_pull_data(state="closed"))
        self.assertEqual(await self.merge(client), MergeResult(False, reason="PR fechada sem merge"))
        self.assertNotIn("merge_pull", self.names(client))

    async def test_merge_head_changed(self) -> None:
        client = FakeGitHubClient(pull=self.merge_pull_data(head={"sha": "other"}))
        self.assertEqual(await self.merge(client), MergeResult(False, head_changed=True))
        self.assertNotIn("merge_pull", self.names(client))

    async def test_merge_mergeable_unknown_is_retryable(self) -> None:
        client = FakeGitHubClient(pull=self.merge_pull_data(mergeable=None))
        with self.assertRaises(ApplicationError) as ctx:
            await self.merge(client)
        self.assertFalse(ctx.exception.non_retryable)
        self.assertNotIn("merge_pull", self.names(client))

    async def test_merge_conflict_returns_reason(self) -> None:
        client = FakeGitHubClient(
            pull=self.merge_pull_data(mergeable=False, mergeable_state="dirty")
        )
        self.assertEqual(
            await self.merge(client), MergeResult(False, reason="não mergeável (dirty)")
        )
        self.assertNotIn("merge_pull", self.names(client))

    async def test_merge_squash_with_reviewed_sha(self) -> None:
        client = FakeGitHubClient(pull=self.merge_pull_data())
        self.assertEqual(await self.merge(client), MergeResult(True, sha="abc"))
        self.assertEqual(
            dict(client.calls)["merge_pull"],
            {"number": 7, "sha": "head123", "title": "ENG-12: Adicionar login (#7)"},
        )

    async def test_merge_rejected_by_github_is_not_head_changed(self) -> None:
        client = FakeGitHubClient(
            pull=self.merge_pull_data(), merge_result=(False, "Pull Request is not mergeable")
        )
        result = await self.merge(client)
        self.assertEqual(result, MergeResult(False, reason="Pull Request is not mergeable"))

    async def test_merge_head_moved_during_merge_is_head_changed(self) -> None:
        client = FakeGitHubClient(
            pull=self.merge_pull_data(),
            merge_result=(False, "Head branch was modified. Review and try the merge again."),
        )
        client.pull_after_merge_attempt = self.merge_pull_data(head={"sha": "newer"})
        self.assertEqual(await self.merge(client), MergeResult(False, head_changed=True))

    async def merge_with_store(self, client: FakeGitHubClient) -> tuple[MergeResult, TokenStore]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = TokenStore(os.path.join(tmp.name, "tokens.db"))
        env = ActivityEnvironment()
        env.info = dataclasses.replace(env.info, workflow_id="review-issue-abc")
        activities = github(client, token_store=store)
        return await env.run(activities.merge_pull_request, self.merge_request()), store

    def merges(self, store: TokenStore) -> list[tuple[str, str]]:
        conn = sqlite3.connect(store._path)
        self.addCleanup(conn.close)
        return conn.execute("SELECT issue_id, identifier FROM issue_merges").fetchall()

    async def test_merge_records_issue_merge(self) -> None:
        client = FakeGitHubClient(pull=self.merge_pull_data())
        result, store = await self.merge_with_store(client)
        self.assertEqual(result, MergeResult(True, sha="abc"))
        self.assertEqual(self.merges(store), [("abc", "ENG-12")])

    async def test_already_merged_records_issue_merge(self) -> None:
        client = FakeGitHubClient(pull=self.merge_pull_data(merged=True, state="closed"))
        result, store = await self.merge_with_store(client)
        self.assertEqual(result, MergeResult(True))
        self.assertEqual(self.merges(store), [("abc", "ENG-12")])

    async def test_merge_refused_does_not_record(self) -> None:
        for pull in (
            self.merge_pull_data(head={"sha": "other"}),
            self.merge_pull_data(state="closed"),
        ):
            with self.subTest(pull=pull):
                result, store = await self.merge_with_store(FakeGitHubClient(pull=pull))
                self.assertFalse(result.merged)
                self.assertEqual(self.merges(store), [])

    async def test_merge_ignores_store_failure(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = TokenStore(os.path.join(tmp.name, "tokens.db"))
        calls: list[str] = []

        def broken(issue_id: str, identifier: str, recorded_at: str) -> None:
            calls.append(issue_id)
            raise sqlite3.OperationalError("database is locked")

        store.record_merge = broken  # type: ignore[method-assign]
        env = ActivityEnvironment()
        env.info = dataclasses.replace(env.info, workflow_id="review-issue-abc")
        client = FakeGitHubClient(pull=self.merge_pull_data())
        activities = github(client, token_store=store)
        result = await env.run(activities.merge_pull_request, self.merge_request())
        self.assertEqual(result, MergeResult(True, sha="abc"))
        self.assertEqual(calls, ["abc"])

    async def test_client_per_target_repo(self) -> None:
        repos: list[str] = []
        client = FakeGitHubClient()
        await self.env.run(
            github(client, repos).plan_exists,
            BranchRequest("ENG-12", RepoTarget("acme/api", "x")),
        )
        self.assertEqual(repos, ["acme/api"])

    async def test_every_activity_asks_client_for_target_repo(self) -> None:
        repos: list[str] = []
        target = RepoTarget("acme/api", "x")
        client = FakeGitHubClient(
            open_pull={
                "number": 7,
                "html_url": "https://github.com/acme/api/pull/7",
                "head": {"sha": "head123"},
                "base": {"ref": "main"},
            },
            pull={"merged": True},
        )
        activities = github(client, repos)
        await self.env.run(
            activities.open_pull_request, PullRequestRequest("ENG-12", "T", None, target)
        )
        await self.env.run(activities.pull_request_info, BranchRequest("ENG-12", target))
        await self.env.run(
            activities.merge_pull_request, MergeRequest("ENG-12", "T", 7, "head123", target)
        )
        self.assertEqual(repos, ["acme/api"] * 3)


class TestRollbackBranch(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.env = ActivityEnvironment()

    async def test_rollback_closes_open_pull_and_deletes_branch(self) -> None:
        url = "https://github.com/acme/app/pull/7"
        client = FakeGitHubClient(open_pull={"number": 7, "html_url": url})
        result = await self.env.run(github(client).rollback_branch, BRANCH)
        self.assertEqual(result, RollbackResult(closed_pull=url, branch_deleted=True))
        self.assertEqual(
            client.calls,
            [
                ("find_open_pull", "factory/ENG-12"),
                ("close_pull", 7),
                ("delete_branch", "factory/ENG-12"),
            ],
        )

    async def test_rollback_reports_merged_pull(self) -> None:
        url = "https://github.com/acme/app/pull/5"
        client = FakeGitHubClient(merged_pull={"number": 5, "html_url": url})
        result = await self.env.run(github(client).rollback_branch, BRANCH)
        self.assertEqual(result, RollbackResult(merged_pull=url, branch_deleted=True))
        self.assertNotIn("close_pull", [name for name, _ in client.calls])

    async def test_rollback_nothing_to_undo(self) -> None:
        client = FakeGitHubClient(branch_exists=False)
        result = await self.env.run(github(client).rollback_branch, BRANCH)
        self.assertEqual(result, RollbackResult())
        self.assertFalse(result.changed)


class TestGitHubClients(unittest.IsolatedAsyncioTestCase):
    async def test_builds_client_for_repo_with_its_token(self) -> None:
        asked: list[str] = []

        async def tokens(repo: str) -> str:
            asked.append(repo)
            return f"tok-{repo}"

        client = await github_clients(tokens)("acme/api")
        self.assertIsInstance(client, GitHubClient)
        self.assertEqual(client.repo, "acme/api")
        self.assertEqual(client.token, "tok-acme/api")
        self.assertEqual(asked, ["acme/api"])


if __name__ == "__main__":
    unittest.main()
