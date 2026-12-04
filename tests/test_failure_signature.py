import unittest

from software_factory.orchestration.failure_signature import (
    failed_test_names,
    failure_signature,
    failure_summary,
)


class FailedTestNamesTest(unittest.TestCase):
    def test_pytest_names(self) -> None:
        output = "FAILED tests/test_a.py::test_x - AssertionError: 1 != 2\nERROR tests/test_b.py::test_y"
        self.assertEqual(
            failed_test_names(output), ("tests/test_a.py::test_x", "tests/test_b.py::test_y")
        )

    def test_unittest_names(self) -> None:
        expected = ("tests.test_a.TestA.test_x", "tests.test_a.TestA.test_y")
        new_style = "FAIL: test_x (tests.test_a.TestA.test_x)\nERROR: test_y (tests.test_a.TestA.test_y)"
        old_style = "FAIL: test_x (tests.test_a.TestA)\nERROR: test_y (tests.test_a.TestA)"
        self.assertEqual(failed_test_names(new_style), expected)
        self.assertEqual(failed_test_names(old_style), expected)

    def test_go_and_jest_names(self) -> None:
        self.assertEqual(failed_test_names("--- FAIL: TestLogin (0.01s)"), ("TestLogin",))
        self.assertEqual(failed_test_names("  ✕ renders header (12 ms)"), ("renders header",))

    def test_names_sorted_without_repetition(self) -> None:
        output = "FAILED b.py::t\nFAILED a.py::t\nFAILED b.py::t"
        self.assertEqual(failed_test_names(output), ("a.py::t", "b.py::t"))


class FailureSignatureTest(unittest.TestCase):
    def _output(self, line: int, duration: str, address: str, tmp: str) -> str:
        return (
            f"tests/test_a.py:{line}: in test_x\n"
            f"E   AssertionError: objeto <Foo at {address}> em {tmp}/x\n"
            f"FAILED tests/test_a.py::test_x - AssertionError\n"
            f"1 failed in {duration}\n"
        )

    def test_signature_ignores_numbers_and_addresses(self) -> None:
        first = self._output(42, "0.31s", "0x7f3a2c", "/tmp/pytest-of-u/pytest-3")
        second = self._output(57, "1.02s", "0x55aa10", "/tmp/pytest-of-u/pytest-9")
        self.assertEqual(failure_signature(first), failure_signature(second))

    def test_signature_changes_with_message(self) -> None:
        first = "E   AssertionError: esperado 'a'\nFAILED t.py::test_x"
        second = "E   KeyError: 'token'\nFAILED t.py::test_x"
        self.assertNotEqual(failure_signature(first), failure_signature(second))

    def test_signature_changes_with_tests(self) -> None:
        first = "E   KeyError: 'token'\nFAILED t.py::test_x"
        second = "E   KeyError: 'token'\nFAILED t.py::test_y"
        self.assertNotEqual(failure_signature(first), failure_signature(second))

    def test_signature_format(self) -> None:
        signature = failure_signature("E   KeyError: 'token'\nFAILED t.py::test_x")
        names, digest = signature.split("#")
        self.assertEqual(names, "t.py::test_x")
        self.assertEqual(len(digest), 12)

    def test_signature_without_names_is_not_empty(self) -> None:
        signature = failure_signature("make: *** [all] deu ruim")
        self.assertTrue(signature.startswith("#"))
        self.assertEqual(len(signature), 13)


if __name__ == "__main__":
    unittest.main()


class FailureSummaryTest(unittest.TestCase):
    def test_failure_summary_test_and_error_line(self) -> None:
        output = (
            "E   AssertionError: 1 != 2\n"
            "FAILED tests/test_a.py::test_x - AssertionError: 1 != 2\n"
        )
        self.assertEqual(
            failure_summary(output), "tests/test_a.py::test_x: E   AssertionError: 1 != 2"
        )

    def test_failure_summary_without_names(self) -> None:
        self.assertEqual(
            failure_summary("  Error: Test timed out in 30000ms \n"),
            "Error: Test timed out in 30000ms",
        )

    def test_failure_summary_capped_and_redacted(self) -> None:
        token = "ghp_" + "a" * 36
        summary = failure_summary(f"Error: {token} " + "x" * 500)
        self.assertNotIn(token, summary)
        self.assertIn("[redigido]", summary)
        self.assertLessEqual(len(summary), 300)
