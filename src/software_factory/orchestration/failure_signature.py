"""Assinatura de uma execução vermelha dos testes (PER-49): testes que falharam + hash do erro.

Duas correções seguidas com a mesma assinatura indicam estagnação. Calculada na activity
`run_tests` (não no workflow), para a normalização poder mudar sem quebrar o replay.
"""

import hashlib
import re

from software_factory.orchestration.session_log import redact_log

# Texto usado no lugar da mensagem de timeout, que traz o erro variável do E2B.
TIMEOUT_SIGNATURE_TEXT = "timeout do comando de testes"

_PYTEST = re.compile(r"^(?:FAILED|ERROR) (\S+)(?: - .*)?$", re.MULTILINE)
_UNITTEST = re.compile(r"^(?:FAIL|ERROR): (\w+) \(([\w.]+)\)", re.MULTILINE)
_GO = re.compile(r"^\s*--- FAIL: (\S+)", re.MULTILINE)
_JEST = re.compile(r"^\s*[✕×] (.+?)(?: \(\d+(?:\.\d+)? ?m?s\))?$", re.MULTILINE)

_HEX = re.compile(r"0x[0-9a-fA-F]+")
_TMP = re.compile(r"/tmp/\S+")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_SPACES = re.compile(r"\s+")
_ERROR_LINE = re.compile(r"(?i)(error|exception|assert|fail|panic|expected|timeout|travou)")
_FALLBACK_LINES = 20
FAILURE_SUMMARY_CAP = 300


def failed_test_names(output: str) -> tuple[str, ...]:
    """Testes vermelhos citados na saída (pytest, unittest, go, jest/vitest), ordenados."""
    names = set(_PYTEST.findall(output))
    for test, where in _UNITTEST.findall(output):
        names.add(where if where.endswith(f".{test}") else f"{where}.{test}")
    names.update(_GO.findall(output))
    names.update(name.strip() for name in _JEST.findall(output))
    return tuple(sorted(names))


def _normalize(line: str) -> str:
    line = _HEX.sub("0x?", line)
    line = _TMP.sub("/tmp/?", line)
    line = _NUMBER.sub("N", line)
    return _SPACES.sub(" ", line).strip()


def _message(output: str) -> str:
    lines = [_normalize(line) for line in output.splitlines()]
    errors = list(dict.fromkeys(line for line in lines if line and _ERROR_LINE.search(line)))
    if not errors:
        errors = [line for line in lines if line][-_FALLBACK_LINES:]
    return "\n".join(errors)


def failure_signature(output: str) -> str:
    """`nomes,separados#hash12` da mensagem normalizada; nunca vazio."""
    digest = hashlib.sha256(_message(output).encode()).hexdigest()[:12]
    return ",".join(failed_test_names(output)) + "#" + digest


def failure_summary(output: str) -> str:
    """`<primeiro teste>: <primeira linha de erro>` (ou só um dos dois), redigido e com até
    `FAILURE_SUMMARY_CAP` caracteres. A linha de erro sai sem normalizar."""
    names = failed_test_names(output)
    error = next(
        (line.strip() for line in output.splitlines() if _ERROR_LINE.search(line)), ""
    )
    summary = ": ".join(part for part in (names[0] if names else "", error) if part)
    return redact_log(summary)[:FAILURE_SUMMARY_CAP]
