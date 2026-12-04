import gzip
import json
import shlex
import tempfile
import unittest
from pathlib import Path

from temporalio.exceptions import ApplicationError

from software_factory.orchestration.models import SessionResult
from software_factory.orchestration.token_usage import TokenCounts, WindowSample
from software_factory.providers import base
from software_factory.providers.base import LimitReason
from software_factory.orchestration.session_log import (
    LINE_TEXT_CAP,
    LogEntry,
    LogLevel,
    SessionLogWriter,
)
from software_factory.providers.codex_stream import (
    LogFormatter,
    TokenMeter,
    UsageWatcher,
    parse_result,
    parse_session_result,
    usage_limit,
)

SAMPLES = Path(__file__).parent / "codex_samples"
MODEL = "gpt-6.2-sol"


def sample(name: str) -> str:
    return (SAMPLES / name).read_text()


def token_count(percent: float, resets_at: int = 1796241185, secondary: float = 0.0) -> str:
    return json.dumps(
        {
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "info": None,
                "rate_limits": {
                    "primary": {"used_percent": percent, "resets_at": resets_at},
                    "secondary": {"used_percent": secondary, "resets_at": resets_at + 1},
                },
            },
        }
    )


def error_stdout(message: str) -> str:
    return (
        json.dumps({"type": "error", "message": message})
        + "\n"
        + json.dumps({"type": "turn.failed", "error": {"message": message}})
        + "\n"
    )


class CodexStreamTest(unittest.TestCase):
    def meter(self, *names: str) -> TokenMeter:
        meter = TokenMeter(MODEL)
        for name in names:
            meter.feed(sample(name))
        return meter

    def test_meter_ok_session_uses_turn_completed(self):
        meter = self.meter("session_ok.jsonl", "rollout_ok.jsonl")
        usage = meter.usage()
        self.assertEqual(usage.tokens, TokenCounts(41999 - 27904, 888, 0, 27904))
        self.assertTrue(usage.complete)
        self.assertEqual(usage.model, MODEL)
        self.assertEqual(meter.thread_id, "01a2373f-e9a9-74e0-a895-4e34a8d43716")

    def test_meter_killed_session_falls_back_to_rollout(self):
        usage = self.meter("session_killed.jsonl", "rollout_killed.jsonl").usage()
        self.assertEqual(usage.tokens, TokenCounts(105828 - 86656, 491, 0, 86656))
        self.assertFalse(usage.complete)

    def test_cost_estimate(self):
        usage = self.meter("session_ok.jsonl", "rollout_ok.jsonl").usage()
        self.assertAlmostEqual(usage.cost_usd, (14095 * 2 + 27904 * 0.10 + 888 * 10) / 1e6)

    def test_unknown_model_has_no_cost(self):
        meter = TokenMeter("outro")
        meter.feed(sample("session_ok.jsonl"))
        self.assertIsNone(meter.usage().cost_usd)

    def test_window_from_rollout(self):
        rates = [
            json.loads(line)["payload"]["rate_limits"]["primary"]["used_percent"] / 100
            for line in sample("rollout_ok.jsonl").splitlines()
            if '"token_count"' in line
        ]
        usage = self.meter("rollout_ok.jsonl").usage()
        self.assertEqual(usage.windows, (WindowSample(1796241185, rates[0], rates[-1]),))

    def test_meter_handles_split_chunks(self):
        text = sample("session_ok.jsonl") + sample("rollout_ok.jsonl")
        meter = TokenMeter(MODEL)
        for char in text:
            meter.feed(char)
        self.assertEqual(meter.usage(), self.meter("session_ok.jsonl", "rollout_ok.jsonl").usage())

    def test_parse_result_last_agent_message(self):
        self.assertTrue(parse_result(sample("session_ok.jsonl")).startswith("## Resumo do projeto"))

    def test_parse_result_turn_failed_raises(self):
        with self.assertRaisesRegex(ApplicationError, "Codex falhou: boom"):
            parse_result(error_stdout("boom"))

    def test_parse_result_without_turn_completed_raises(self):
        with self.assertRaisesRegex(ApplicationError, "sem turn.completed"):
            parse_result(sample("session_killed.jsonl"))

    def test_parse_session_result_has_no_denials(self):
        result = parse_session_result(sample("session_ok.jsonl"))
        self.assertIsInstance(result, SessionResult)
        self.assertEqual(result.denied, ())
        self.assertTrue(result.summary.startswith("## Resumo do projeto"))

    def test_usage_limit_chatgpt_message(self):
        message = "You’ve hit your usage limit. Try again later."
        found = usage_limit(error_stdout(message), token_count(100.0) + "\n")
        self.assertEqual(found, (message, 1796241185, LimitReason.FIVE_HOUR))

    def test_usage_limit_ascii_apostrophe_and_quota(self):
        self.assertEqual(usage_limit(error_stdout("You've hit your usage limit."), ""), ("You've hit your usage limit.", None, LimitReason.UNKNOWN))
        self.assertEqual(usage_limit(error_stdout("Quota exceeded. Check your plan."), ""), ("Quota exceeded. Check your plan.", None, LimitReason.UNKNOWN))

    def test_usage_limit_uses_latest_window_at_100(self):
        log = token_count(100.0) + "\n" + token_count(100.0, 1796241185, secondary=100.0) + "\n"
        self.assertEqual(usage_limit(error_stdout("Quota exceeded"), log)[1:], (1796241186, LimitReason.SEVEN_DAY))

    def test_usage_limit_reason_from_full_window(self):
        stdout = error_stdout("Quota exceeded")
        self.assertEqual(usage_limit(stdout, token_count(100.0) + "\n")[2], LimitReason.FIVE_HOUR)
        self.assertEqual(usage_limit(stdout, token_count(50.0, secondary=100.0) + "\n")[1:], (1796241186, LimitReason.SEVEN_DAY))
        self.assertEqual(usage_limit(stdout, "")[2], LimitReason.UNKNOWN)

    def test_retried_error_before_turn_completed_is_not_failure(self):
        stdout = (
            json.dumps({"type": "error", "message": "stream disconnected, retrying"})
            + "\n"
            + sample("session_ok.jsonl")
        )
        self.assertTrue(parse_result(stdout).startswith("## Resumo do projeto"))

    def test_retried_limit_error_before_turn_completed_is_not_limit(self):
        stdout = (
            json.dumps({"type": "error", "message": "Quota exceeded"})
            + "\n"
            + sample("session_ok.jsonl")
        )
        self.assertIsNone(usage_limit(stdout, ""))

    def test_error_without_turn_completed_still_fails(self):
        stdout = json.dumps({"type": "error", "message": "boom"}) + "\n"
        with self.assertRaisesRegex(ApplicationError, "Codex falhou: boom"):
            parse_result(stdout)

    def test_other_error_is_not_limit(self):
        self.assertIsNone(usage_limit(error_stdout("stream disconnected"), ""))

    def test_watcher_alerts_once_per_window(self):
        watcher = UsageWatcher("src")
        alerts = watcher.feed(token_count(80.0) + "\n" + token_count(85.0) + "\n")
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].provider, "codex")
        self.assertEqual(alerts[0].window, "five_hour")
        self.assertEqual(alerts[0].resets_at, 1796241185)
        self.assertAlmostEqual(alerts[0].utilization, 0.8)
        self.assertEqual(watcher.feed(token_count(90.0) + "\n"), [])

    def test_watcher_ignores_below_threshold(self):
        self.assertEqual(UsageWatcher("src").feed(token_count(79.0) + "\n"), [])

    def test_redact_openai_key(self):
        self.assertEqual(base.redact("sk-proj-" + "a" * 30), "[redigido]")
        self.assertEqual(base.redact("key sk-ant-" + "a" * 30), "key [redigido]")

    def test_redact_keeps_words_containing_sk(self):
        for text in ("risk-assessment-of-the-thing", "disk-usage-report-for-the-node", "task-" + "a" * 30):
            self.assertEqual(base.redact(text), text)


class TestCodexLogFormatter(unittest.TestCase):
    def setUp(self) -> None:
        self.fmt = LogFormatter("/home/user/repo", "/home/user/.codex-factory/skills")

    def feed(self, event: dict) -> list[LogEntry]:
        return self.fmt.feed(json.dumps(event) + "\n")

    def test_session_ok_sample(self) -> None:
        entries = self.fmt.feed(sample("session_ok.jsonl"))
        self.assertEqual(
            [e.level for e in entries],
            [LogLevel.INFO, LogLevel.RUN, LogLevel.RUN, LogLevel.INFO],
        )
        self.assertTrue(entries[0].text.startswith("Vou listar os arquivos"))
        self.assertEqual([e.text for e in entries[1:3]], ["Bash cat README.md", "Bash rg --files --hidden src"])
        self.assertTrue(entries[3].text.startswith("## Resumo do projeto"))

    def test_chunks_are_reassembled(self) -> None:
        text = sample("session_ok.jsonl")
        entries = [e for i in range(0, len(text), 7) for e in self.fmt.feed(text[i : i + 7])]
        self.assertEqual(len(entries), 4)

    def test_failed_command(self) -> None:
        item = {"type": "command_execution", "command": "/bin/bash -lc 'pytest -q'", "exit_code": 2}
        self.assertEqual(
            self.feed({"type": "item.completed", "item": item}),
            [LogEntry(LogLevel.ERROR, "Exit 2: pytest -q")],
        )

    def test_command_without_wrapper_or_bad_quoting(self) -> None:
        for command in ("ls -la", "/bin/bash -lc 'oops"):
            item = {"type": "command_execution", "command": command, "exit_code": None}
            self.assertEqual(
                self.feed({"type": "item.started", "item": item}),
                [LogEntry(LogLevel.RUN, f"Bash {command}")],
            )

    def test_file_change(self) -> None:
        changes = [
            {"path": "/home/user/repo/src/a.py", "kind": "update"},
            {"path": "/home/user/repo/b.md", "kind": "add"},
            {"path": "/home/user/repo/c.py", "kind": "delete"},
        ]
        entries = self.feed({"type": "item.completed", "item": {"type": "file_change", "changes": changes}})
        self.assertEqual([e.text for e in entries], ["Edited src/a.py", "Wrote b.md", "Deleted c.py"])
        self.assertEqual(self.fmt.outputs(), ("src/a.py", "b.md"))

    def test_malformed_file_change_is_ignored(self) -> None:
        item = {"type": "file_change", "changes": [None, {"kind": "add"}, "x"]}
        self.assertEqual(self.feed({"type": "item.completed", "item": item}), [])

    def test_turn_failed_and_error(self) -> None:
        self.assertEqual(
            self.feed({"type": "turn.failed", "error": {"message": "boom"}}),
            [LogEntry(LogLevel.ERROR, "boom")],
        )
        self.assertEqual(self.feed({"type": "error", "message": "bad"}), [LogEntry(LogLevel.ERROR, "bad")])

    def test_skill_from_command(self) -> None:
        item = {
            "type": "command_execution",
            "command": "cat /home/user/.codex-factory/skills/systematic-debugging/SKILL.md",
        }
        self.feed({"type": "item.started", "item": item})
        self.assertEqual(self.fmt.skills(), ("systematic-debugging",))

    def test_long_message_is_not_clipped_by_formatter(self) -> None:
        # O writer redige e depois corta; cortar antes deixaria um segredo partido no char 499.
        text = "x" * 490 + " https://user:supersecretpassword123@github.com/a.git"
        item = {"type": "agent_message", "text": text}
        self.assertEqual(
            self.feed({"type": "item.completed", "item": item}), [LogEntry(LogLevel.INFO, text)]
        )

    def test_secret_across_cap_is_redacted_in_written_log(self) -> None:
        # "Bash " + 461 + " git clone https://user:" = 490: a senha atravessa o char 499.
        command = "x" * 461 + " git clone https://user:supersecretpassword123@github.com/a.git"
        item = {"type": "command_execution", "command": f"/bin/bash -lc {shlex.quote(command)}"}
        with tempfile.TemporaryDirectory() as tmp:
            writer = SessionLogWriter(tmp, "k1", raw=False)
            for entry in self.feed({"type": "item.started", "item": item}):
                writer.write(entry)
            with gzip.open(writer.close()[0], "rt", encoding="utf-8") as f:
                text = json.loads(f.read())["text"]
        self.assertTrue(text.startswith("Bash xxx"))
        self.assertNotIn("supers", text)
        self.assertLessEqual(len(text), LINE_TEXT_CAP)

    def test_rollout_lines_ignored(self) -> None:
        self.assertEqual(self.fmt.feed(sample("rollout_ok.jsonl")), [])


if __name__ == "__main__":
    unittest.main()
