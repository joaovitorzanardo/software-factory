import json
import unittest

from temporalio.exceptions import ApplicationError

from software_factory.orchestration.models import ReviewFinding, ReviewReport, ReviewRound
from software_factory.orchestration.review_triage import (
    FINDING_DETAIL_CAP,
    Decision,
    LensFinding,
    LensReport,
    build_report,
    default_summary,
    fix_allowed,
    mechanical_decision,
    parse_lens_report,
    parse_triage,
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


class LaterRoundTest(unittest.TestCase):
    def hist(self, decision):
        return (ReviewRound(1, "s", (previous(decision),)),)

    def test_later_round_new_important_is_issue(self):
        decision = mechanical_decision(lf(), (), later_round=True)
        self.assertEqual(decision.decision, "issue")
        self.assertIn("important novo", decision.reason)

    def test_later_round_previous_fix_stays_fix(self):
        decision = mechanical_decision(lf(), self.hist("fix"), later_round=True)
        self.assertEqual(decision.decision, "fix")

    def test_later_round_previous_reject_is_ambiguous_without_fix(self):
        history = self.hist("reject")
        self.assertIsNone(mechanical_decision(lf(), history, later_round=True))
        self.assertFalse(fix_allowed(lf(), history, True))

    def test_later_round_previous_ask_allows_fix(self):
        history = self.hist("ask")
        self.assertIsNone(mechanical_decision(lf(), history, later_round=True))
        self.assertTrue(fix_allowed(lf(), history, True))

    def test_later_round_critical_is_ambiguous_with_fix(self):
        critical = lf("critical")
        self.assertIsNone(mechanical_decision(critical, (), later_round=True))
        self.assertTrue(fix_allowed(critical, (), True))

    def test_first_round_important_allows_fix(self):
        self.assertIsNone(mechanical_decision(lf(), (), later_round=False))
        self.assertTrue(fix_allowed(lf(), (), False))

    def test_round_and_report_defaults(self):
        self.assertEqual(ReviewRound(1, "s").reviewed_sha, "")
        report = ReviewReport("s", ())
        self.assertEqual(report.delta_base, "")
        self.assertIs(report.security_skipped, False)


AMB = {
    2: LensFinding("security", "critical", "a.py", 1, "T", "D", "E"),
    3: LensFinding("correctness", "important", "b.py", 2, "T", "D", "E"),
}


def triage_json(*decisions, summary="S"):
    return json.dumps({"summary": summary, "decisions": list(decisions)})


def dec(id, decision="fix", reason="r"):
    return {"id": id, "decision": decision, "reason": reason}


class ParseTriageTest(unittest.TestCase):
    def assert_invalid(self, text):
        with self.assertRaises(ApplicationError) as ctx:
            parse_triage(text, AMB)
        self.assertTrue(ctx.exception.non_retryable)
        self.assertIn("resposta da triagem inválido", str(ctx.exception))

    def test_parse_triage_valid(self):
        self.assertEqual(
            parse_triage(triage_json(dec(2), dec(3, "issue")), AMB),
            ("S", {2: Decision("fix", "r"), 3: Decision("issue", "r")}),
        )

    def test_parse_triage_rejects_fix_in_no_fix(self):
        with self.assertRaises(ApplicationError) as ctx:
            parse_triage(triage_json(dec(3, "fix")), {3: AMB[3]}, no_fix=frozenset({3}))
        self.assertTrue(ctx.exception.non_retryable)
        self.assertIn("fix", str(ctx.exception))
        _, decisions = parse_triage(
            triage_json(dec(3, "issue")), {3: AMB[3]}, no_fix=frozenset({3})
        )
        self.assertEqual(decisions[3].decision, "issue")

    def test_parse_triage_strips_fences_and_prose(self):
        text = "Pronto.\n```json\n" + triage_json(dec(2), dec(3, "ask")) + "\n```"
        self.assertEqual(parse_triage(text, AMB)[1][3], Decision("ask", "r"))

    def test_parse_triage_without_json_fails(self):
        self.assert_invalid("sem json")
        self.assert_invalid("{ quebrado }")

    def test_parse_triage_rejects_bad_shape(self):
        self.assert_invalid("[1, 2]")
        self.assert_invalid(json.dumps({"decisions": []}))
        self.assert_invalid(triage_json(dec(2), {"id": "3", "decision": "fix", "reason": "r"}))
        self.assert_invalid(triage_json(dec(2), {"id": 3, "decision": "fix"}))

    def test_parse_triage_rejects_missing_duplicate_unknown_or_decided_ids(self):
        self.assert_invalid(triage_json(dec(2)))
        self.assert_invalid(triage_json(dec(2), dec(2), dec(3)))
        self.assert_invalid(triage_json(dec(1), dec(2), dec(3)))
        self.assert_invalid(triage_json(dec(2), dec(3), dec(9)))

    def test_parse_triage_rejects_note_and_critical_security_issue(self):
        self.assert_invalid(triage_json(dec(2), dec(3, "note")))
        self.assert_invalid(triage_json(dec(2, "issue"), dec(3)))
        self.assert_invalid(triage_json(dec(2), dec(3, "ignore")))
        parse_triage(triage_json(dec(2, "reject"), dec(3, "issue")), AMB)

    def test_parse_triage_truncates_reason(self):
        _, decisions = parse_triage(triage_json(dec(2, reason="y" * 2000), dec(3)), AMB)
        self.assertEqual(len(decisions[2].reason), FINDING_DETAIL_CAP)


if __name__ == "__main__":
    unittest.main()
