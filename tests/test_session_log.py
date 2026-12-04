import gzip
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime

from software_factory.orchestration.session_log import (
    LogEntry,
    LogLevel,
    SessionLogWriter,
    TestOutputLog,
    compact_count,
    redact_log,
)

CLOCK = lambda: datetime(2026, 12, 4, 19, 40, 1, 123000, tzinfo=UTC)  # noqa: E731


class TestSessionLogWriter(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def _writer(self, **kw):
        return SessionLogWriter(self.dir, "k1", clock=CLOCK, **kw)

    def test_write_appends_jsonl_with_ts_level_text(self):
        w = self._writer()
        w.write(LogEntry(LogLevel.RUN, "Bash ls"))
        w.write(LogEntry(LogLevel.INFO, "done"))
        path = os.path.join(self.dir, "2026-12-04", "k1.jsonl")
        self.assertEqual(w.log_path, path)
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(
            json.loads(lines[0]),
            {"ts": "2026-12-04T19:40:01.123+00:00", "level": "RUN", "text": "Bash ls"},
        )
        w.close()

    def test_long_line_is_capped(self):
        w = self._writer()
        w.write(LogEntry(LogLevel.INFO, ("a" * 999 + "\r") * 2))
        with open(w.log_path, encoding="utf-8") as f:
            text = json.loads(f.readline())["text"]
        self.assertEqual(len(text), 500)
        self.assertTrue(text.endswith("…"))
        self.assertNotIn("\r", text)
        w.close()

    def test_redact_log_exact_secret_values(self):
        self.assertEqual(
            redact_log("tok=abcd1234efgh", ["abcd1234efgh", "curto"]), "tok=[redigido]"
        )
        self.assertEqual(redact_log("x curto y", ["curto"]), "x curto y")

    def test_redact_log_patterns(self):
        self.assertEqual(redact_log("ghp_" + "a" * 36), "[redigido]")
        out = redact_log("git clone https://x:senha@github.com/a.git")
        self.assertNotIn("senha", out)
        jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop"
        self.assertEqual(redact_log(jwt), "[redigido]")
        self.assertEqual(
            redact_log('{"refresh_token": "rt_123"}'), '{"refresh_token": "[redigido]"}'
        )

    def test_redact_log_escaped_json_keys(self):
        # No bruto o JSON sensível vem dentro de uma string JSON: aspas escapadas.
        self.assertEqual(
            redact_log('{\\"refresh_token\\": \\"rt_opaco_123\\", \\"x\\": 1}'),
            '{\\"refresh_token\\": \\"[redigido]\\", \\"x\\": 1}',
        )
        # Valor com aspas escapadas, na forma simples e na escapada: nada do valor sobra.
        self.assertEqual(
            redact_log('{"password": "ab\\"cd", "y": 2}'), '{"password": "[redigido]", "y": 2}'
        )
        out = redact_log('{\\"password\\": \\"ab\\\\\\"cd\\"}')
        self.assertNotIn("cd", out)
        self.assertNotIn("ab", out)

    def test_raw_redacts_auth_json_inside_codex_event(self):
        auth = json.dumps(
            {"tokens": {"refresh_token": "rt_opaco_123", "access_token": "at_opaco_456",
                        "id_token": "id_opaco_789"}, "OPENAI_API_KEY": None},
            indent=2,
        )  # fmt: skip
        item = {"type": "command_execution", "command": "cat /home/user/.codex-factory/auth.json",
                "aggregated_output": auth, "exit_code": 0}  # fmt: skip
        w = self._writer()
        w.write_raw(json.dumps({"type": "item.completed", "item": item}) + "\n")
        _, raw = w.close()
        with gzip.open(raw, "rt", encoding="utf-8") as f:
            text = f.read()
        for value in ("rt_opaco_123", "at_opaco_456", "id_opaco_789"):
            self.assertNotIn(value, text)
        self.assertEqual(json.loads(text)["item"]["command"], item["command"])

    def test_raw_redacts_secret_split_across_chunks(self):
        w = self._writer()
        w.write_raw('{"a":"ghp_' + "x" * 18)
        w.write_raw("y" * 18 + '"}\n')
        with open(w.raw_path, encoding="utf-8") as f:
            raw = f.read()
        self.assertIn("[redigido]", raw)
        self.assertNotIn("ghp_", raw)
        w.close()

    def test_raw_keeps_partial_last_line_on_close(self):
        w = self._writer()
        w.write_raw("linha1\nghp_" + "z" * 36)
        _, raw = w.close()
        with gzip.open(raw, "rt", encoding="utf-8") as f:
            self.assertEqual(f.read(), "linha1\n[redigido]\n")

    def test_close_gzips_and_returns_paths(self):
        w = self._writer()
        w.write(LogEntry(LogLevel.INFO, "oi"))
        w.write_raw("bruto\n")
        log, raw = w.close()
        base = os.path.join(self.dir, "2026-12-04")
        self.assertEqual(log, os.path.join(base, "k1.jsonl.gz"))
        self.assertEqual(raw, os.path.join(base, "k1.raw.jsonl.gz"))
        self.assertEqual(sorted(os.listdir(base)), ["k1.jsonl.gz", "k1.raw.jsonl.gz"])
        with gzip.open(log, "rt", encoding="utf-8") as f:
            self.assertEqual(json.loads(f.read())["text"], "oi")
        with gzip.open(raw, "rt", encoding="utf-8") as f:
            self.assertEqual(f.read(), "bruto\n")
        self.assertEqual(w.close(), (log, raw))

    def test_unwritable_dir_disables_without_raising(self):
        blocker = os.path.join(self.dir, "arquivo")
        with open(blocker, "w") as f:
            f.write("x")
        with self.assertLogs("software_factory.orchestration.session_log", "WARNING"):
            w = SessionLogWriter(blocker, "k1", clock=CLOCK)
        w.write(LogEntry(LogLevel.INFO, "x"))
        w.write_raw("x\n")
        self.assertEqual(w.close(), (None, None))

    def test_raw_false_has_no_raw_path(self):
        w = self._writer(raw=False)
        self.assertIsNone(w.raw_path)
        self.assertIsNotNone(w.log_path)
        w.close()

    def test_compact_count(self):
        self.assertEqual(compact_count(950), "950")
        self.assertEqual(compact_count(6100), "6.1K")
        self.assertEqual(compact_count(1_234_567), "1.2M")


class TestTestOutputLog(unittest.TestCase):
    __test__ = True

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.writer = SessionLogWriter(self._tmp.name, "k1", raw=False, clock=CLOCK)

    def _lines(self):
        path = self.writer.close()[0]
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return [(e["level"], e["text"]) for e in map(json.loads, f.read().splitlines())]

    def test_test_output_log_head_and_tail(self):
        out = TestOutputLog(self.writer, head=3, tail=2)
        out.feed("stdout", "".join(f"l{i}\n" for i in range(1, 11)))
        out.finish()
        self.assertEqual(
            self._lines(),
            [("INFO", "l1"), ("INFO", "l2"), ("INFO", "l3"),
             ("WARN", "… 5 lines omitted"), ("INFO", "l9"), ("INFO", "l10")],
        )  # fmt: skip

    def test_test_output_log_streams_buffered_separately(self):
        out = TestOutputLog(self.writer)
        out.feed("stdout", "a")
        out.feed("stderr", "x\n")
        out.feed("stdout", "b\n")
        out.finish()
        self.assertEqual(self._lines(), [("INFO", "x"), ("INFO", "ab")])

    def test_test_output_log_tail_redacts_secret_across_cap(self):
        # O segredo atravessa o char 499: redigir antes de cortar, senão sobra um pedaço.
        line = "x" * 470 + " git clone https://user:supersecretpassword123@github.com/a.git"
        writer = SessionLogWriter(
            self._tmp.name, "k2", raw=False, clock=CLOCK, secrets=["SEGREDO-EXATO-1234"]
        )
        out = TestOutputLog(writer, head=0, tail=5)
        out.feed("stdout", line + "\n" + "y" * 490 + " SEGREDO-EXATO-1234\n")
        out.finish()
        with gzip.open(writer.close()[0], "rt", encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("supers", text)
        self.assertNotIn("SEGREDO", text)

    def test_test_output_log_huge_cr_line_in_many_chunks_is_capped(self):
        # Barra de progresso: uma linha única enorme com \r e sem \n, em muitos chunks.
        out = TestOutputLog(self.writer, head=1, tail=1)
        for i in range(2000):
            out.feed("stdout", f"progress {i}%\r")
        self.assertLessEqual(len(out._buffers["stdout"]), 2 * 500)
        out.finish()
        out2 = TestOutputLog(self.writer, head=0, tail=1)
        for i in range(2000):
            out2.feed("stderr", f"progress {i}%\r")
        out2.finish()
        lines = self._lines()
        self.assertEqual(len(lines), 2)
        for _, text in lines:
            self.assertLessEqual(len(text), 500)
            self.assertNotIn("\r", text)
        self.assertTrue(lines[0][1].startswith("progress 0%"))
        self.assertTrue(lines[1][1].endswith("…"))

    def test_test_output_log_caps_tail_lines_and_strips_crlf(self):
        out = TestOutputLog(self.writer, head=1, tail=1)
        out.feed("stdout", "a\r\nb" + "x" * 900 + "\r\n")
        out.feed("stdout", "c" * 900 + "\n")
        self.assertEqual(len(out._tail[0]), 500)
        out.feed("stdout", "d\r")
        out.feed("stdout", "\n")
        out.finish()
        lines = self._lines()
        self.assertEqual(lines[0], ("INFO", "a"))
        self.assertEqual(lines[-1], ("INFO", "d"))


if __name__ == "__main__":
    unittest.main()
