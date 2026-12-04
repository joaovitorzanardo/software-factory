"""Strings de comando das sessões de IA: o refactor para o AIProvider não pode mudá-las."""

import inspect
import unittest

from software_factory.orchestration import activities, review_activities
from software_factory.orchestration.activities import (
    ANALYZE_ACCESS,
    ANALYZE_PROMPT_PATH,
    CONFLICT_PROMPT_PATH,
    FIX_PROMPT_PATH,
    IMPLEMENT_PROMPT_PATH,
    PROMPT_PATH,
    CONFLICTS_ACCESS,
    FIX_ACCESS,
    IMPLEMENT_ACCESS,
    REPO_DIR,
    plan_access,
)
from software_factory.orchestration.review_activities import (
    CORRECTNESS_PROMPT_PATH,
    LENS_CORRECTNESS_ACCESS,
    LENS_SECURITY_ACCESS,
    REVIEW_FIX_ACCESS,
    REVIEW_FIX_PROMPT_PATH,
    SECURITY_PROMPT_PATH,
    TRIAGE_ACCESS,
    TRIAGE_PROMPT_PATH,
)
from software_factory.providers.base import SessionKind
from software_factory.providers.claude_code import ClaudeCodeProvider

PROVIDER = ClaudeCodeProvider({}, REPO_DIR)

PREFIX = "claude -p --output-format stream-json --verbose"
BYPASS = "--permission-mode bypassPermissions"
EXPECTED = {
    "plan": f'cat /home/user/prompt.md | {PREFIX} --allowedTools "Read,Grep,Glob,Skill,Edit(//home/user/repo/docs/superpowers/plans/ENG-12.md)"',
    "implement": f"cat /home/user/implement-prompt.md | {PREFIX} {BYPASS}",
    "analyze": f'cat /home/user/analyze-prompt.md | {PREFIX} --allowedTools "Read,Grep,Glob,Skill,Edit,Write,Bash"',
    "fix": f"cat /home/user/fix-prompt.md | {PREFIX} {BYPASS}",
    "conflicts": f"cat /home/user/conflict-prompt.md | {PREFIX} {BYPASS}",
    "lens_correctness": f'cat /home/user/review-correctness-prompt.md | {PREFIX} --allowedTools "Read,Grep,Glob,Skill,Bash,Write"',
    "lens_security": f'cat /home/user/review-security-prompt.md | {PREFIX} --allowedTools "Read,Grep,Glob,Skill,Bash,Write"',
    "triage": f'cat /home/user/review-triage-prompt.md | {PREFIX} --allowedTools "Read,Grep,Glob,Skill,Bash,Write"',
    "review_fix": f"cat /home/user/review-fix-prompt.md | {PREFIX} {BYPASS}",
}


KIND_OF = {
    "plan": "plan",
    "implement": "implement",
    "analyze": "analyze",
    "fix": "fix",
    "conflicts": "resolve_conflicts",
    "lens_correctness": "lens_correctness",
    "lens_security": "lens_security",
    "triage": "triage",
    "review_fix": "review_fix",
}


def actual_commands(provider: ClaudeCodeProvider = PROVIDER) -> dict[str, str]:
    return {
        "plan": provider.command(PROMPT_PATH, plan_access("ENG-12")),
        "implement": provider.command(IMPLEMENT_PROMPT_PATH, IMPLEMENT_ACCESS),
        "analyze": provider.command(ANALYZE_PROMPT_PATH, ANALYZE_ACCESS),
        "fix": provider.command(FIX_PROMPT_PATH, FIX_ACCESS),
        "conflicts": provider.command(CONFLICT_PROMPT_PATH, CONFLICTS_ACCESS),
        "lens_correctness": provider.command(CORRECTNESS_PROMPT_PATH, LENS_CORRECTNESS_ACCESS),
        "lens_security": provider.command(SECURITY_PROMPT_PATH, LENS_SECURITY_ACCESS),
        "triage": provider.command(TRIAGE_PROMPT_PATH, TRIAGE_ACCESS),
        "review_fix": provider.command(REVIEW_FIX_PROMPT_PATH, REVIEW_FIX_ACCESS),
    }


class TestSessionCommandsUnchanged(unittest.TestCase):
    def test_commands_are_byte_identical(self) -> None:
        actual = actual_commands()
        for name, expected in EXPECTED.items():
            with self.subTest(session=name):
                self.assertEqual(actual[name], expected)

    def test_each_session_kind_gets_its_model(self) -> None:
        models = {kind: f"m-{kind}" for kind in SessionKind}
        provider = ClaudeCodeProvider({}, REPO_DIR, models)
        for name, cmd in actual_commands(provider).items():
            with self.subTest(session=name):
                self.assertEqual(
                    cmd, EXPECTED[name].replace(PREFIX, f"{PREFIX} --model m-{KIND_OF[name]}")
                )


class TestNoClaudeCommandInActivities(unittest.TestCase):
    def test_activities_do_not_build_claude_commands(self) -> None:
        for module in (activities, review_activities):
            with self.subTest(module=module.__name__):
                self.assertNotIn("claude -p", inspect.getsource(module))


if __name__ == "__main__":
    unittest.main()
