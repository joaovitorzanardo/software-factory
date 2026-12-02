"""Strings de comando das sessões de IA: o refactor para o AIProvider não pode mudá-las."""

import unittest

from software_factory.orchestration.activities import (
    analyze_command,
    fix_command,
    implement_command,
    plan_command,
    resolve_conflicts_command,
)
from software_factory.orchestration.review_activities import (
    CORRECTNESS_PROMPT_PATH,
    SECURITY_PROMPT_PATH,
    review_fix_command,
    review_lens_command,
    review_triage_command,
)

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
        "plan": plan_command("ENG-12"),
        "implement": implement_command(),
        "analyze": analyze_command(),
        "fix": fix_command(),
        "conflicts": resolve_conflicts_command(),
        "lens_correctness": review_lens_command(CORRECTNESS_PROMPT_PATH),
        "lens_security": review_lens_command(SECURITY_PROMPT_PATH),
        "triage": review_triage_command(),
        "review_fix": review_fix_command(),
    }


class TestSessionCommandsUnchanged(unittest.TestCase):
    def test_commands_are_byte_identical(self) -> None:
        actual = actual_commands()
        for name, expected in EXPECTED.items():
            with self.subTest(session=name):
                self.assertEqual(actual[name], expected)


if __name__ == "__main__":
    unittest.main()
