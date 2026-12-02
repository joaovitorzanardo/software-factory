import unittest

from software_factory.providers.base import (
    PROVIDER_USAGE_LIMIT,
    SESSION_SUMMARY_CAP,
    Access,
    Tool,
    read_only,
    usage_limit_error,
    write,
)
from software_factory.providers.claude_code import SKILLS_DIR, ClaudeCodeProvider
from tests.test_activities import SETTINGS, FakeSandbox

PROVIDER = ClaudeCodeProvider({"ANTHROPIC_API_KEY": "k"}, "/home/user/repo")


class TestAccess(unittest.TestCase):
    def test_write_rejects_extra_tools(self) -> None:
        with self.assertRaises(ValueError):
            Access(writes_code=True, extra_tools=(Tool.SHELL,))

    def test_write_rejects_editable_file(self) -> None:
        with self.assertRaises(ValueError):
            Access(writes_code=True, editable_file="/a")

    def test_read_only_rejects_disallowed(self) -> None:
        with self.assertRaises(ValueError):
            Access(writes_code=False, disallowed_tools=(Tool.SHELL,))


class TestCommand(unittest.TestCase):
    def test_read_only_base(self) -> None:
        self.assertEqual(
            PROVIDER.command("/p.md", read_only()),
            'cat /p.md | claude -p --output-format stream-json --verbose --allowedTools "Read,Grep,Glob,Skill"',
        )

    def test_read_only_extras_keep_order(self) -> None:
        self.assertTrue(
            PROVIDER.command("/p.md", read_only(Tool.SHELL, Tool.WRITE)).endswith('Skill,Bash,Write"')
        )

    def test_editable_file_is_absolute_rule(self) -> None:
        self.assertIn(
            'Skill,Edit(//home/user/repo/x.md)"',
            PROVIDER.command("/p.md", read_only(editable_file="/home/user/repo/x.md")),
        )

    def test_write_is_bypass(self) -> None:
        self.assertEqual(
            PROVIDER.command("/p.md", write()),
            "cat /p.md | claude -p --output-format stream-json --verbose --permission-mode bypassPermissions",
        )

    def test_write_disallowed_tools(self) -> None:
        self.assertTrue(
            PROVIDER.command("/p.md", write(disallowed=(Tool.SHELL,))).endswith(
                ' --disallowedTools "Bash"'
            )
        )


class TestSandboxEnv(unittest.TestCase):
    def test_from_settings_uses_claude_auth(self) -> None:
        self.assertEqual(
            ClaudeCodeProvider.from_settings(SETTINGS, "/r").sandbox_env(),
            {"ANTHROPIC_API_KEY": "anthropic-key"},
        )


class TestStopSession(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        FakeSandbox.reset()

    async def test_kills_claude_without_matching_itself(self) -> None:
        await PROVIDER.stop_session(FakeSandbox.instance)
        [run] = FakeSandbox.instance.commands.runs
        self.assertIn("pkill", run["cmd"])
        self.assertIn("[c]laude -p", run["cmd"])
        self.assertTrue(run["cmd"].endswith("|| true"))

    async def test_no_session_running_does_not_raise(self) -> None:
        # Sem processo, o pkill sai com 1; o `|| true` faz o comando sair com 0.
        FakeSandbox.instance.commands.stdout = ""
        await PROVIDER.stop_session(FakeSandbox.instance)


class TestPrepareSandbox(unittest.IsolatedAsyncioTestCase):
    async def test_copies_vendored_skills(self) -> None:
        FakeSandbox.reset()
        await PROVIDER.prepare_sandbox(FakeSandbox.instance)
        written = FakeSandbox.instance.files.written
        self.assertIn(f"{SKILLS_DIR}/writing-plans/SKILL.md", written)
        self.assertIn(f"{SKILLS_DIR}/systematic-debugging/SKILL.md", written)
        self.assertFalse(any("__pycache__" in path for path in written))


class TestSessionHooks(unittest.IsolatedAsyncioTestCase):
    def test_output_dir_does_not_change_command(self) -> None:
        plain = PROVIDER.command("/p.md", read_only(Tool.SHELL, Tool.WRITE))
        with_dir = PROVIDER.command(
            "/p.md", read_only(Tool.SHELL, Tool.WRITE, output_dir="/home/user/review")
        )
        self.assertEqual(plain, with_dir)

    def test_write_rejects_output_dir(self) -> None:
        with self.assertRaises(ValueError):
            Access(writes_code=True, output_dir="/home/user/out")

    async def test_finish_session_and_limit_are_noops(self) -> None:
        FakeSandbox.reset()
        self.assertEqual(PROVIDER.name, "claude")
        self.assertEqual(PROVIDER.output_path("/home/user/repo/a.md"), "/home/user/repo/a.md")
        self.assertEqual(await PROVIDER.finish_session(FakeSandbox.instance, PROVIDER.token_meter()), "")
        PROVIDER.check_usage_limit("qualquer", "log")


class TestUsageLimitError(unittest.TestCase):
    def test_error_shape(self) -> None:
        error = usage_limit_error("codex", 1796241185, "limite " + "x" * 5000)
        self.assertEqual(error.type, PROVIDER_USAGE_LIMIT)
        self.assertTrue(error.non_retryable)
        self.assertEqual(error.details, ({"provider": "codex", "resets_at": 1796241185},))
        self.assertLessEqual(len(error.message), SESSION_SUMMARY_CAP)


class TestMeters(unittest.TestCase):
    def test_token_meter_and_usage_monitor_are_fresh_per_session(self) -> None:
        self.assertIsNot(PROVIDER.token_meter(), PROVIDER.token_meter())
        self.assertEqual(PROVIDER.usage_monitor("w/a").source, "w/a")


if __name__ == "__main__":
    unittest.main()
