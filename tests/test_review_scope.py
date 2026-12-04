import unittest

from software_factory.orchestration.models import ReviewFinding, ReviewRound
from software_factory.orchestration.review_scope import (
    open_findings,
    patch_paths,
    risk_reason,
    security_needed,
)


def _patch(path: str, removed: str = "", added: str = "", new: bool = False) -> str:
    old = "/dev/null" if new else f"a/{path}"
    lines = [f"diff --git a/{path} b/{path}", f"--- {old}", f"+++ b/{path}", "@@ -1 +1 @@"]
    if removed:
        lines.append(f"-{removed}")
    if added:
        lines.append(f"+{added}")
    return "\n".join(lines) + "\n"


def _finding(lens: str, decision: str) -> ReviewFinding:
    return ReviewFinding(
        lens=lens,
        severity="important",
        file="app/a.py",
        line=1,
        title=f"{lens}-{decision}",
        detail="d",
        decision=decision,
        reason="r",
    )


# Saída real de `git log -p -U0 --cc --first-parent --no-renames` para um merge com conflito
# resolvido (cabeçalho combinado `diff --cc` e hunk `@@@` com prefixo de 2 colunas).
_COMBINED = """diff --cc app/a.py
index d3ebeea,793707a..9efc9ca
--- a/app/a.py
+++ b/app/a.py
@@@ -2,1 -2,1 +2,1 @@@ a =
- b = FEAT
 -b = MAIN
++RESOLVED subprocess.run(x)
"""


class PatchPathsTests(unittest.TestCase):
    def test_patch_paths_reads_headers(self):
        patch = _patch("app/a.py", "x = 1", "x = 2") + _patch("app/b.py", added="y = 1", new=True)
        self.assertEqual(patch_paths(patch), ("app/a.py", "app/b.py"))

    def test_patch_paths_reads_combined_header(self):
        self.assertEqual(patch_paths(_COMBINED), ("app/a.py",))

    def test_patch_paths_ignores_header_like_content_inside_hunk(self):
        patch = _patch("app/a.py", removed="-- a/fake.py", added="++ b/fake.py")
        self.assertEqual(patch_paths(patch), ("app/a.py",))


class RiskReasonTests(unittest.TestCase):
    def test_risk_reason_subprocess_in_added_line(self):
        patch = _patch("app/a.py", added="subprocess.run(cmd)")
        self.assertIn("subprocess", risk_reason(patch))

    def test_risk_reason_sql(self):
        patch = _patch("app/a.py", added='q = "SELECT id FROM users WHERE x = 1"')
        self.assertNotEqual(risk_reason(patch), "")

    def test_risk_reason_os_environ_in_removed_line(self):
        patch = _patch("app/a.py", removed="v = os.environ['X']", added="v = 1")
        self.assertNotEqual(risk_reason(patch), "")

    def test_risk_reason_risky_file(self):
        self.assertIn("Dockerfile", risk_reason(_patch("Dockerfile", added="RUN ls")))
        self.assertIn(
            "ci.yml", risk_reason(_patch(".github/workflows/ci.yml", added="name: ci"))
        )

    def test_risk_reason_plain_code_is_empty(self):
        patch = _patch("app/math.py", removed="return a - b", added="return a + b")
        self.assertEqual(risk_reason(patch), "")

    def test_risk_reason_ignores_header_lines(self):
        patch = _patch("app/subprocess_doc.md", removed="antigo", added="novo")
        self.assertEqual(risk_reason(patch), "")

    def test_risk_reason_removed_sql_comment_like_line(self):
        patch = _patch("app/q.sql", removed="-- DELETE FROM t WHERE id = 1")
        self.assertNotEqual(risk_reason(patch), "")

    def test_risk_reason_conflict_resolution_in_combined_hunk(self):
        self.assertIn("subprocess", risk_reason(_COMBINED))

    def test_risk_reason_binary_file(self):
        patch = (
            "diff --git a/app/img.png b/app/img.png\n"
            "index 1111111..2222222 100644\n"
            "Binary files a/app/img.png and b/app/img.png differ\n"
        )
        self.assertEqual(risk_reason(patch), "arquivo binário no delta")

    def test_risk_reason_pure_rename_with_no_renames(self):
        # `git mv Dockerfile.old Dockerfile` com `--no-renames`: arquivo novo + arquivo removido.
        patch = (
            "diff --git a/Dockerfile b/Dockerfile\nnew file mode 100644\n"
            "--- /dev/null\n+++ b/Dockerfile\n@@ -0,0 +1 @@\n+base\n"
            "diff --git a/Dockerfile.old b/Dockerfile.old\ndeleted file mode 100644\n"
            "--- a/Dockerfile.old\n+++ /dev/null\n@@ -1 +0,0 @@\n-base\n"
        )
        self.assertIn("Dockerfile", risk_reason(patch))

    def test_risk_reason_empty_patch(self):
        self.assertEqual(risk_reason(""), "")


class OpenFindingsTests(unittest.TestCase):
    def _history(self):
        return (
            ReviewRound(
                number=1,
                summary="s",
                findings=(
                    _finding("correctness", "fix"),
                    _finding("correctness", "note"),
                    _finding("security", "ask"),
                ),
                reviewed_sha="sha-1",
            ),
            ReviewRound(number=2, summary="s", findings=(_finding("correctness", "fix"),)),
        )

    def test_open_findings_from_matching_round(self):
        result = open_findings(self._history(), "sha-1")
        self.assertEqual([f.decision for f in result], ["fix", "ask"])

    def test_open_findings_without_matching_round_is_empty(self):
        self.assertEqual(open_findings(self._history(), "sha-9"), ())


class SecurityNeededTests(unittest.TestCase):
    def test_security_needed_with_open_security_finding_and_clean_patch(self):
        patch = _patch("app/math.py", added="return a + b")
        self.assertTrue(security_needed(patch, (_finding("security", "fix"),)))

    def test_security_not_needed_clean_patch_only_correctness_open(self):
        patch = _patch("app/math.py", added="return a + b")
        self.assertFalse(security_needed(patch, (_finding("correctness", "fix"),)))

    def test_security_needed_with_risky_patch(self):
        self.assertTrue(security_needed(_patch("app/a.py", added="import pickle"), ()))


if __name__ == "__main__":
    unittest.main()
