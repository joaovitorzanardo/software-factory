import unittest

from software_factory.providers.base import SessionKind
from software_factory.providers.session_models import parse_model_map, unpriced_codex_models


class TestParseModelMap(unittest.TestCase):
    def test_empty_or_missing_is_empty_map(self) -> None:
        for raw in (None, "", "  ", ","):
            with self.subTest(raw=raw):
                self.assertEqual(parse_model_map("CLAUDE_MODELS", raw), {})

    def test_parses_pairs(self) -> None:
        self.assertEqual(
            parse_model_map(
                "CLAUDE_MODELS", " triage = claude-sonnet-5-5 , plan=claude-opus-5-5[1m],"
            ),
            {SessionKind.TRIAGE: "claude-sonnet-5-5", SessionKind.PLAN: "claude-opus-5-5[1m]"},
        )

    def test_rejects_malformed(self) -> None:
        for raw in (
            "review=x",
            "triage",
            "triage=",
            "triage=a;rm -rf /",
            "triage=a b",
            "triage=a,triage=b",
            "=x",
        ):
            with self.subTest(raw=raw), self.assertRaisesRegex(RuntimeError, "CLAUDE_MODELS"):
                parse_model_map("CLAUDE_MODELS", raw)

    def test_error_lists_valid_kinds(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "lens_security"):
            parse_model_map("CODEX_MODELS", "bogus=x")

    def test_unpriced_codex_models(self) -> None:
        self.assertEqual(
            unpriced_codex_models("gpt-6.2-sol", {SessionKind.TRIAGE: "gpt-mini"}), ["gpt-mini"]
        )
        self.assertEqual(unpriced_codex_models("gpt-6.2-sol", {}), [])
        self.assertEqual(
            unpriced_codex_models(
                "x", {SessionKind.TRIAGE: "y", SessionKind.PLAN: "x", SessionKind.FIX: "y"}
            ),
            ["x", "y"],
        )


if __name__ == "__main__":
    unittest.main()
