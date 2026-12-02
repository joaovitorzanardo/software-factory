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
    REPO_DIR,
    WRITE_ACCESS,
    SandboxActivities,
    plan_access,
)
from software_factory.orchestration.review_activities import (
    CORRECTNESS_PROMPT_PATH,
    REVIEW_ACCESS,
    REVIEW_FIX_PROMPT_PATH,
    SECURITY_PROMPT_PATH,
    TRIAGE_PROMPT_PATH,
)
from software_factory.providers.claude_code import ClaudeCodeProvider
from tests.test_activities import SETTINGS, tokens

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


def actual_commands() -> dict[str, str]:
    return {
        "plan": PROVIDER.command(PROMPT_PATH, plan_access("ENG-12")),
        "implement": PROVIDER.command(IMPLEMENT_PROMPT_PATH, WRITE_ACCESS),
        "analyze": PROVIDER.command(ANALYZE_PROMPT_PATH, ANALYZE_ACCESS),
        "fix": PROVIDER.command(FIX_PROMPT_PATH, WRITE_ACCESS),
        "conflicts": PROVIDER.command(CONFLICT_PROMPT_PATH, WRITE_ACCESS),
        "lens_correctness": PROVIDER.command(CORRECTNESS_PROMPT_PATH, REVIEW_ACCESS),
        "lens_security": PROVIDER.command(SECURITY_PROMPT_PATH, REVIEW_ACCESS),
        "triage": PROVIDER.command(TRIAGE_PROMPT_PATH, REVIEW_ACCESS),
        "review_fix": PROVIDER.command(REVIEW_FIX_PROMPT_PATH, WRITE_ACCESS),
    }


class TestSessionCommandsUnchanged(unittest.TestCase):
    def test_commands_are_byte_identical(self) -> None:
        actual = actual_commands()
        for name, expected in EXPECTED.items():
            with self.subTest(session=name):
                self.assertEqual(actual[name], expected)


class TestNoClaudeCommandInActivities(unittest.TestCase):
    def test_activities_do_not_build_claude_commands(self) -> None:
        for module in (activities, review_activities):
            with self.subTest(module=module.__name__):
                self.assertNotIn("claude -p", inspect.getsource(module))


class TestDefaultProvider(unittest.TestCase):
    def test_sandbox_activities_default_to_claude(self) -> None:
        self.assertIsInstance(SandboxActivities(SETTINGS, tokens).provider, ClaudeCodeProvider)


if __name__ == "__main__":
    unittest.main()
