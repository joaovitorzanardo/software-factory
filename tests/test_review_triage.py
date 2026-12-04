import json
import unittest

from temporalio.exceptions import ApplicationError

from software_factory.orchestration.models import ReviewFinding, ReviewRound
from software_factory.orchestration.review_triage import (
    FINDING_DETAIL_CAP,
    Decision,
    LensFinding,
    LensReport,
    build_report,
    default_summary,
    mechanical_decision,
    parse_lens_report,
)


def lens_json(*findings, summary="ok"):
    return json.dumps({"summary": summary, "findings": list(findings)})


RAW = {
    "severity": "important",
    "file": "app/a.py",
    "line": 7,
    "title": "T",
    "detail": "D",
    "evidence": "linha 7 faz X",
}


def lf(severity="important", line=9, lens="correctness"):
    return LensFinding(lens, severity, "app/a.py", line, "T", "D", "ev")


def previous(decision, lens="correctness", severity="important", line=3):
    return ReviewFinding(lens, severity, "app/a.py", line, "T", "D", decision, "r")


class ParseLensReportTest(unittest.TestCase):
    def test_parse_lens_report_valid(self):
        report = parse_lens_report(lens_json(RAW), "security")
        self.assertEqual(report.lens, "security")
        self.assertEqual(
            report.findings[0],
            LensFinding("security", "important", "app/a.py", 7, "T", "D", "linha 7 faz X"),
        )

    def assert_invalid(self, text):
        with self.assertRaises(ApplicationError) as ctx:
            parse_lens_report(text, "security")
        self.assertTrue(ctx.exception.non_retryable)
        self.assertIn("security.json inválido", str(ctx.exception))

    def test_parse_lens_report_rejects_missing_evidence(self):
        self.assert_invalid(lens_json({**RAW, "evidence": ""}))
        self.assert_invalid(lens_json({k: v for k, v in RAW.items() if k != "evidence"}))

    def test_parse_lens_report_rejects_bad_severity_line_and_types(self):
        for override in ({"severity": "blocker"}, {"line": True}, {"line": "7"}, {"title": 3}):
            with self.subTest(override=override):
                self.assert_invalid(lens_json({**RAW, **override}))

    def test_parse_lens_report_rejects_malformed_json_and_root(self):
        self.assert_invalid("{nope")
        self.assert_invalid("[]")
        self.assert_invalid(json.dumps({"summary": "x"}))

    def test_parse_lens_report_truncates_detail_and_evidence(self):
        report = parse_lens_report(
            lens_json({**RAW, "detail": "x" * 2000, "evidence": "y" * 2000}), "security"
        )
        self.assertEqual(len(report.findings[0].detail), FINDING_DETAIL_CAP)
        self.assertEqual(len(report.findings[0].evidence), FINDING_DETAIL_CAP)


class MechanicalDecisionTest(unittest.TestCase):
    def test_minor_is_note(self):
        self.assertEqual(mechanical_decision(lf("minor"), ()).decision, "note")

    def test_new_important_is_ambiguous(self):
        self.assertIsNone(mechanical_decision(lf(), ()))

    def test_previous_fix_with_other_line_stays_fix(self):
        history = (ReviewRound(1, "s", (previous("fix"),)),)
        decision = mechanical_decision(lf(line=9), history)
        self.assertEqual(decision.decision, "fix")
        self.assertIn("rodada 1", decision.reason)

    def test_previous_issue_stays_issue(self):
        history = (ReviewRound(1, "s", (previous("issue"),)),)
        self.assertEqual(mechanical_decision(lf(), history).decision, "issue")

    def test_previous_issue_now_critical_security_is_ambiguous(self):
        history = (ReviewRound(1, "s", (previous("issue", lens="security"),)),)
        self.assertIsNone(mechanical_decision(lf("critical", lens="security"), history))

    def test_previous_reject_and_ask_are_ambiguous(self):
        for decision in ("reject", "ask"):
            history = (ReviewRound(1, "s", (previous(decision),)),)
            self.assertIsNone(mechanical_decision(lf(), history))

    def test_latest_round_wins(self):
        history = (
            ReviewRound(1, "s", (previous("fix"),)),
            ReviewRound(2, "s", (previous("reject"),)),
        )
        self.assertIsNone(mechanical_decision(lf(), history))

    def test_minor_wins_over_history(self):
        history = (ReviewRound(1, "s", (previous("fix"),)),)
        self.assertEqual(mechanical_decision(lf("minor"), history).decision, "note")


class ReportTest(unittest.TestCase):
    def test_default_summary_joins_lens_summaries(self):
        text = default_summary(
            [LensReport("correctness", "tudo certo", ()), LensReport("security", "um risco", ())]
        )
        self.assertIn("correctness: tudo certo", text)
        self.assertIn("security: um risco", text)

    def test_build_report_maps_ids_in_order(self):
        a, b = lf(line=1), lf("minor", line=2)
        report = build_report(
            [a, b], {1: Decision("fix", "r1"), 2: Decision("note", "r2")}, "resumo"
        )
        self.assertEqual(report.summary, "resumo")
        self.assertEqual([f.decision for f in report.findings], ["fix", "note"])
        self.assertEqual([f.reason for f in report.findings], ["r1", "r2"])
        self.assertEqual([f.line for f in report.findings], [1, 2])
        self.assertEqual(report.findings[0].evidence, "ev")

    def test_build_report_requires_every_decision(self):
        with self.assertRaises(ValueError):
            build_report([lf(), lf()], {1: Decision("fix", "r")}, "s")


if __name__ == "__main__":
    unittest.main()
