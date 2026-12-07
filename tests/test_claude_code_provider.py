import copy
import gzip
import json
import tempfile
import unittest

from temporalio.exceptions import ApplicationError

from software_factory.providers.base import (
    PROVIDER_USAGE_LIMIT,
    SESSION_SUMMARY_CAP,
    Access,
    AuthKind,
    LimitReason,
    SessionKind,
    Tool,
    UsageLimitInfo,
    no_tools,
    parse_usage_limit,
    read_only,
    usage_limit_error,
    write,
)
from software_factory.providers.claude_code import SKILLS_DIR, ClaudeCodeProvider
from software_factory.providers.claude_stream import usage_limit
from tests.stream_samples import (
    ASSISTANT_EVENT,
    CREDIT_ASSISTANT_EVENT,
    CREDIT_RESULT_EVENT,
    INIT_EVENT,
    RATE_LIMIT_EVENT,
    RESULT_EVENT,
    USAGE_LIMIT_REJECTED_EVENT,
    USAGE_LIMIT_RESULT_EVENT,
    WEEKLY_LIMIT_REJECTED_EVENT,
    WEEKLY_LIMIT_RESULT_EVENT,
)
from software_factory.orchestration.session_log import (
    LINE_TEXT_CAP,
    LogEntry,
    LogLevel,
    SessionLogWriter,
)
from tests.test_activities import SETTINGS, FakeSandbox, stream

PROVIDER = ClaudeCodeProvider({"ANTHROPIC_API_KEY": "k"}, "/home/user/repo")


class TestAccess(unittest.TestCase):
    def test_write_rejects_extra_tools(self) -> None:
        with self.assertRaises(ValueError):
            Access(writes_code=True, kind=SessionKind.PLAN, extra_tools=(Tool.SHELL,))

    def test_write_rejects_editable_file(self) -> None:
        with self.assertRaises(ValueError):
            Access(writes_code=True, kind=SessionKind.PLAN, editable_file="/a")

    def test_read_only_rejects_disallowed(self) -> None:
        with self.assertRaises(ValueError):
            Access(writes_code=False, kind=SessionKind.PLAN, disallowed_tools=(Tool.SHELL,))

    def test_no_tools_rejects_extras(self) -> None:
        with self.assertRaises(ValueError):
            Access(writes_code=False, kind=SessionKind.TRIAGE, no_tools=True, extra_tools=(Tool.SHELL,))
        with self.assertRaises(ValueError):
            Access(writes_code=False, kind=SessionKind.TRIAGE, no_tools=True, editable_file="/a")
        with self.assertRaises(ValueError):
            Access(writes_code=False, kind=SessionKind.TRIAGE, no_tools=True, output_dir="/x")
        with self.assertRaises(ValueError):
            Access(writes_code=True, kind=SessionKind.TRIAGE, no_tools=True)
        self.assertTrue(no_tools(kind=SessionKind.TRIAGE).no_tools)


class TestAuthKind(unittest.TestCase):
    def test_auth_kind_from_credential(self) -> None:
        self.assertEqual(ClaudeCodeProvider({"ANTHROPIC_API_KEY": "k"}, "/r").auth_kind, AuthKind.API_KEY)
        self.assertEqual(
            ClaudeCodeProvider({"CLAUDE_CODE_OAUTH_TOKEN": "t"}, "/r").auth_kind, AuthKind.SUBSCRIPTION
        )
        self.assertIsNone(ClaudeCodeProvider({}, "/r").auth_kind)


class TestCommand(unittest.TestCase):
    def test_no_tools_disables_every_tool(self) -> None:
        cmd = ClaudeCodeProvider({}, "/r").command("/p.md", no_tools(kind=SessionKind.TRIAGE))
        self.assertIn(' --tools ""', cmd)
        self.assertNotIn("--allowedTools", cmd)
        self.assertNotIn("bypassPermissions", cmd)

    def test_read_only_base(self) -> None:
        self.assertEqual(
            PROVIDER.command("/p.md", read_only(kind=SessionKind.PLAN)),
            'cat /p.md | claude -p --output-format stream-json --verbose --allowedTools "Read,Grep,Glob,Skill"',
        )

    def test_read_only_extras_keep_order(self) -> None:
        self.assertTrue(
            PROVIDER.command("/p.md", read_only(Tool.SHELL, Tool.WRITE, kind=SessionKind.PLAN)).endswith('Skill,Bash,Write"')
        )

    def test_editable_file_is_absolute_rule(self) -> None:
        self.assertIn(
            'Skill,Edit(//home/user/repo/x.md)"',
            PROVIDER.command("/p.md", read_only(editable_file="/home/user/repo/x.md", kind=SessionKind.PLAN)),
        )

    def test_model_for_kind_is_quoted(self) -> None:
        provider = ClaudeCodeProvider({}, "/r", {SessionKind.TRIAGE: "claude-opus-5-5[1m]"})
        cmd = provider.command("/p.md", read_only(kind=SessionKind.TRIAGE))
        self.assertIn("--verbose --model 'claude-opus-5-5[1m]' --allowedTools", cmd)
        self.assertNotIn("--model", provider.command("/p.md", read_only(kind=SessionKind.PLAN)))
        self.assertIsNone(provider.model_for(SessionKind.PLAN))

    def test_write_is_bypass(self) -> None:
        self.assertEqual(
            PROVIDER.command("/p.md", write(kind=SessionKind.IMPLEMENT)),
            "cat /p.md | claude -p --output-format stream-json --verbose --permission-mode bypassPermissions",
        )

    def test_write_disallowed_tools(self) -> None:
        self.assertTrue(
            PROVIDER.command("/p.md", write(disallowed=(Tool.SHELL,), kind=SessionKind.IMPLEMENT)).endswith(
                ' --disallowedTools "Bash"'
            )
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
        plain = PROVIDER.command("/p.md", read_only(Tool.SHELL, Tool.WRITE, kind=SessionKind.PLAN))
        with_dir = PROVIDER.command(
            "/p.md", read_only(Tool.SHELL, Tool.WRITE, output_dir="/home/user/review", kind=SessionKind.PLAN)
        )
        self.assertEqual(plain, with_dir)

    def test_write_rejects_output_dir(self) -> None:
        with self.assertRaises(ValueError):
            Access(writes_code=True, kind=SessionKind.PLAN, output_dir="/home/user/out")

    async def test_finish_session_is_noop(self) -> None:
        FakeSandbox.reset()
        self.assertEqual(PROVIDER.name, "claude")
        self.assertEqual(PROVIDER.output_path("/home/user/repo/a.md"), "/home/user/repo/a.md")
        self.assertEqual(await PROVIDER.finish_session(FakeSandbox.instance, PROVIDER.token_meter(SessionKind.PLAN)), "")


def lines(*events: dict) -> str:
    return "\n".join(json.dumps(e) for e in events)


class UsageLimitTests(unittest.TestCase):
    def test_rejected_event_and_error_result_raise_provider_usage_limit(self) -> None:
        stdout = lines(INIT_EVENT, USAGE_LIMIT_REJECTED_EVENT, USAGE_LIMIT_RESULT_EVENT)
        with self.assertRaises(ApplicationError) as ctx:
            PROVIDER.check_usage_limit(stdout, "")
        self.assertEqual(ctx.exception.type, PROVIDER_USAGE_LIMIT)
        self.assertTrue(ctx.exception.non_retryable)
        self.assertEqual(ctx.exception.details[0]["provider"], "claude")
        self.assertEqual(ctx.exception.details[0]["resets_at"], 1795065000)

    def test_rejected_event_without_result_is_a_limit(self) -> None:
        found = usage_limit(lines(USAGE_LIMIT_REJECTED_EVENT))
        assert found is not None
        self.assertEqual(found, ("limite de uso da janela five_hour", 1795065000, LimitReason.FIVE_HOUR))

    def test_limit_text_in_result_without_event_is_a_limit(self) -> None:
        result = {**RESULT_EVENT, "is_error": True, "result": "Claude AI usage limit reached|1795065999"}
        self.assertEqual(
            usage_limit(lines(INIT_EVENT, result)),
            ("Claude AI usage limit reached|1795065999", 1795065999, LimitReason.UNKNOWN),
        )

    def test_limit_text_without_epoch_uses_rejected_event(self) -> None:
        result = {**RESULT_EVENT, "is_error": True, "result": "You've hit your limit"}
        found = usage_limit(lines(USAGE_LIMIT_REJECTED_EVENT, result))
        self.assertEqual(found, ("You've hit your limit", 1795065000, LimitReason.FIVE_HOUR))

    def test_rejected_event_followed_by_success_is_not_a_limit(self) -> None:
        self.assertIsNone(usage_limit(lines(USAGE_LIMIT_REJECTED_EVENT, RESULT_EVENT)))

    def test_rejected_event_the_cli_got_past_is_not_a_limit(self) -> None:
        # Evento rejeitado (fallback de modelo) e a sessão seguiu; terminou por outro erro.
        error_result = {**RESULT_EVENT, "subtype": "error_max_turns", "is_error": True, "result": ""}
        stdout = lines(USAGE_LIMIT_REJECTED_EVENT, ASSISTANT_EVENT, error_result)
        self.assertIsNone(usage_limit(stdout))

    def test_allowed_events_and_other_errors_are_not_a_limit(self) -> None:
        error_result = {**RESULT_EVENT, "subtype": "error_max_turns", "is_error": True, "result": ""}
        self.assertIsNone(usage_limit(lines(RATE_LIMIT_EVENT, error_result)))
        self.assertIsNone(usage_limit("não é json\n"))
        PROVIDER.check_usage_limit(lines(RATE_LIMIT_EVENT, RESULT_EVENT), "")

    def test_five_hour_rejection_carries_reason(self) -> None:
        with self.assertRaises(ApplicationError) as ctx:
            PROVIDER.check_usage_limit(lines(INIT_EVENT, USAGE_LIMIT_REJECTED_EVENT, USAGE_LIMIT_RESULT_EVENT), "")
        self.assertEqual(
            ctx.exception.details[0], {"provider": "claude", "resets_at": 1795065000, "reason": "five_hour"}
        )

    def test_weekly_rejection_is_seven_day(self) -> None:
        found = usage_limit(lines(INIT_EVENT, WEEKLY_LIMIT_REJECTED_EVENT, WEEKLY_LIMIT_RESULT_EVENT))
        assert found is not None
        self.assertEqual(found[1:], (1795568400, LimitReason.SEVEN_DAY))

    def test_both_windows_rejected_uses_latest_reset(self) -> None:
        event = copy.deepcopy(WEEKLY_LIMIT_REJECTED_EVENT)
        event["rate_limit_info"]["unifiedWindows"]["five_hour"]["status"] = "rejected"
        found = usage_limit(lines(event))
        assert found is not None
        self.assertEqual(found[1:], (1795568400, LimitReason.SEVEN_DAY))

    def test_weekly_text_without_event_is_seven_day(self) -> None:  # Review Focus 2
        result = {**USAGE_LIMIT_RESULT_EVENT, "result": "You've hit your weekly limit · resets 8pm"}
        found = usage_limit(lines(INIT_EVENT, result))
        assert found is not None
        self.assertEqual(found[1:], (None, LimitReason.SEVEN_DAY))

    def test_credit_exhausted_is_api_credit_without_reset(self) -> None:
        found = usage_limit(lines(INIT_EVENT, CREDIT_ASSISTANT_EVENT, CREDIT_RESULT_EVENT))
        assert found is not None
        self.assertEqual(found[1:], (None, LimitReason.API_CREDIT))
        self.assertIn("redit balance", found[0])

    def test_credit_billing_error_without_result_is_api_credit(self) -> None:
        found = usage_limit(lines(INIT_EVENT, CREDIT_ASSISTANT_EVENT))
        assert found is not None
        self.assertEqual(found, ("crédito da API zerado", None, LimitReason.API_CREDIT))

    def test_synthetic_assistant_does_not_clear_rejection(self) -> None:  # Review Focus 1
        stdout = lines(ASSISTANT_EVENT, USAGE_LIMIT_REJECTED_EVENT, CREDIT_ASSISTANT_EVENT)
        found = usage_limit(stdout)
        assert found is not None
        self.assertEqual(found[2], LimitReason.FIVE_HOUR)

    def test_parse_usage_limit_tolerates_old_and_malformed_details(self) -> None:
        old = ApplicationError("x", {"provider": "claude", "resets_at": 5}, type="ProviderUsageLimit")
        self.assertEqual(parse_usage_limit(old), UsageLimitInfo("claude", LimitReason.UNKNOWN, 5))
        bad = ApplicationError("x", {"provider": 1, "resets_at": True, "reason": "x"}, type="ProviderUsageLimit")
        self.assertEqual(parse_usage_limit(bad), UsageLimitInfo(None, LimitReason.UNKNOWN, None))
        self.assertEqual(parse_usage_limit(ApplicationError("x")), UsageLimitInfo(None, LimitReason.UNKNOWN, None))
        new = usage_limit_error("codex", 7, "x", reason=LimitReason.SEVEN_DAY)
        self.assertEqual(parse_usage_limit(new), UsageLimitInfo("codex", LimitReason.SEVEN_DAY, 7))


class TestUsageLimitError(unittest.TestCase):
    def test_error_shape(self) -> None:
        error = usage_limit_error("codex", 1796241185, "limite " + "x" * 5000, reason=LimitReason.FIVE_HOUR)
        self.assertEqual(error.type, PROVIDER_USAGE_LIMIT)
        self.assertTrue(error.non_retryable)
        self.assertEqual(
            error.details, ({"provider": "codex", "resets_at": 1796241185, "reason": "five_hour"},)
        )
        self.assertLessEqual(len(error.message), SESSION_SUMMARY_CAP)


class TestSecretValues(unittest.TestCase):
    def test_secret_values_are_the_auth_env_values(self) -> None:
        provider = ClaudeCodeProvider({"CLAUDE_CODE_OAUTH_TOKEN": "tok-123456"}, "/home/user/repo")
        self.assertEqual(provider.secret_values(), ("tok-123456",))


class TestMeters(unittest.TestCase):
    def test_token_meter_and_usage_monitor_are_fresh_per_session(self) -> None:
        self.assertIsNot(PROVIDER.token_meter(SessionKind.PLAN), PROVIDER.token_meter(SessionKind.PLAN))
        self.assertEqual(PROVIDER.usage_monitor("w/a").source, "w/a")


def _assistant(*blocks: dict) -> dict:
    return {"type": "assistant", "message": {"id": "m", "content": list(blocks)}}


def _tool(name: str, tool_id: str = "t", **input_: object) -> dict:
    return {"type": "tool_use", "id": tool_id, "name": name, "input": input_}


class TestClaudeLogFormatter(unittest.TestCase):
    def setUp(self) -> None:
        self.fmt = PROVIDER.log_formatter()

    def test_tool_uses_become_lines(self) -> None:
        event = _assistant(
            _tool("Read", file_path="/home/user/repo/src/a.py"),
            _tool("Bash", command="npx vitest run"),
            _tool("Write", file_path="/home/user/fix/plan.md"),
            _tool("Edit", file_path="/home/user/repo/src/a.py"),
        )
        self.assertEqual(
            self.fmt.feed(stream(event)),
            [
                LogEntry(LogLevel.INFO, "Read src/a.py"),
                LogEntry(LogLevel.RUN, "Bash npx vitest run"),
                LogEntry(LogLevel.INFO, "Wrote /home/user/fix/plan.md"),
                LogEntry(LogLevel.INFO, "Edited src/a.py"),
            ],
        )

    def test_text_block_and_result(self) -> None:
        self.assertEqual(
            self.fmt.feed(stream(_assistant({"type": "text", "text": "Vou ler"}), RESULT_EVENT)),
            [LogEntry(LogLevel.INFO, "Vou ler"), LogEntry(LogLevel.INFO, "Result: Há 3 arquivos.")],
        )
        failed = {"type": "result", "subtype": "error_max_turns"}
        self.assertEqual(
            self.fmt.feed(stream(failed)),
            [LogEntry(LogLevel.ERROR, "Claude Code failed: error_max_turns")],
        )

    def test_tool_error_result(self) -> None:
        result = {
            "type": "user",
            "message": {
                "content": [
                    {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": "exit 1\nmais"}
                ]
            },
        }
        self.fmt.feed(stream(_assistant(_tool("Bash", "t1", command="x"))))
        self.assertEqual(
            self.fmt.feed(stream(result)), [LogEntry(LogLevel.ERROR, "Bash failed: exit 1")]
        )

    def test_rejected_rate_limit(self) -> None:
        self.assertEqual(
            self.fmt.feed(stream(USAGE_LIMIT_REJECTED_EVENT)),
            [LogEntry(LogLevel.ERROR, "Usage limit reached")],
        )
        self.assertEqual(self.fmt.feed(stream(RATE_LIMIT_EVENT, INIT_EVENT)), [])

    def test_line_split_across_chunks(self) -> None:
        text = stream(_assistant({"type": "text", "text": "oi"}))
        self.assertEqual(self.fmt.feed(text[:20]), [])
        self.assertEqual(self.fmt.feed(text[20:]), [LogEntry(LogLevel.INFO, "oi")])

    def test_skills_and_outputs(self) -> None:
        self.fmt.feed(
            stream(
                _assistant(
                    _tool("Skill", skill="systematic-debugging"),
                    _tool("Read", file_path=f"{SKILLS_DIR}/writing-plans/SKILL.md"),
                    _tool("Write", file_path="/home/user/repo/a.md"),
                    _tool("Write", file_path="/home/user/repo/a.md"),
                    _tool("Read", file_path="/home/user/repo/b.md"),
                )
            )
        )
        self.assertEqual(self.fmt.skills(), ("systematic-debugging", "writing-plans"))
        self.assertEqual(self.fmt.outputs(), ("a.md",))

    def test_long_text_is_not_clipped_by_formatter(self) -> None:
        # O writer redige e depois corta; cortar antes deixaria um segredo partido no char 499.
        command = "x" * 480 + " git clone https://user:supersecretpassword123@github.com/a.git"
        (entry,) = self.fmt.feed(stream(_assistant(_tool("Bash", command=command))))
        self.assertEqual(entry, LogEntry(LogLevel.RUN, f"Bash {command}"))

    def test_secret_across_cap_is_redacted_in_written_log(self) -> None:
        # "Bash " + 461 + " git clone https://user:" = 490: a senha atravessa o char 499.
        command = "x" * 461 + " git clone https://user:supersecretpassword123@github.com/a.git"
        with tempfile.TemporaryDirectory() as tmp:
            writer = SessionLogWriter(tmp, "k1", raw=False)
            for entry in self.fmt.feed(stream(_assistant(_tool("Bash", command=command)))):
                writer.write(entry)
            with gzip.open(writer.close()[0], "rt", encoding="utf-8") as f:
                text = json.loads(f.read())["text"]
        self.assertNotIn("supers", text)
        self.assertLessEqual(len(text), LINE_TEXT_CAP)

    def test_non_string_tool_use_id_does_not_raise(self) -> None:
        for tool_use_id in (["x"], {"a": 1}, None, 7):
            result = {
                "type": "user",
                "message": {
                    "content": [
                        {"type": "tool_result", "tool_use_id": tool_use_id, "is_error": True,
                         "content": "boom"}
                    ]
                },
            }  # fmt: skip
            with self.subTest(tool_use_id=tool_use_id):
                self.assertEqual(
                    self.fmt.feed(stream(result)), [LogEntry(LogLevel.ERROR, "Tool failed: boom")]
                )

    def test_invalid_json_ignored(self) -> None:
        self.assertEqual(self.fmt.feed("nao json\n" + stream({"type": "assistant"})), [])


if __name__ == "__main__":
    unittest.main()
