"""Escopo da rodada seguinte da review: achados em aberto e superfície de risco do delta."""

import re
from collections.abc import Sequence

from software_factory.orchestration.models import ReviewFinding, ReviewRound

# Arquivos que mudam o comportamento do agente, da CI ou dos testes: o código revisado pode
# controlar o revisor por eles, então a aprovação deles pede confirmação humana antes do merge.
# Terminado em "/" = diretório (em qualquer nível); senão, nome de arquivo em qualquer diretório.
SENSITIVE_PATTERNS = (
    "CLAUDE.md",
    "AGENTS.md",
    ".claude/",
    ".github/workflows/",
    "pytest.ini",
    "tox.ini",
    "setup.cfg",
    "pyproject.toml",
    "conftest.py",
    ".pre-commit-config.yaml",
    "Makefile",
    ".factory.toml",
)

# Arquivos que, além dos sensíveis, mudam dependências, segredos ou a imagem de execução.
RISK_FILES = (
    ".env",
    "Dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "compose.yml",
    "requirements.txt",
    "package.json",
    "package-lock.json",
    "uv.lock",
    "poetry.lock",
)

# Padrões (regex, sem diferenciar maiúsculas) de código que mexe com a superfície de segurança.
# Falso positivo só custa uma lente a mais.
RISK_PATTERNS = (
    r"subprocess",
    r"os\.system",
    r"os\.popen",
    r"shell\s*=\s*True",
    r"\beval\(",
    r"\bexec\(",
    r"pickle",
    r"yaml\.load",
    r"\b(select|insert|update|delete)\b.*\b(from|into|set|where)\b",
    r"\bexecute(many)?\(",
    r"sqlite3",
    r"httpx",
    r"requests\.",
    r"urllib",
    r"aiohttp",
    r"https?://",
    r"os\.environ",
    r"getenv",
    r"secret",
    r"passw",
    r"credential",
    r"api[_-]?key",
    r"\btoken\b",
    r"private[_-]?key",
    r"\bauth",
)
_RISK_REGEXES = tuple((p, re.compile(p, re.IGNORECASE)) for p in RISK_PATTERNS)


def is_sensitive(path: str) -> bool:
    for pattern in SENSITIVE_PATTERNS:
        if pattern.endswith("/"):
            if path.startswith(pattern) or f"/{pattern}" in path:
                return True
        elif path == pattern or path.endswith(f"/{pattern}"):
            return True
    return False


def _is_risk_file(path: str) -> bool:
    return is_sensitive(path) or path.rsplit("/", 1)[-1] in RISK_FILES


def patch_paths(patch: str) -> tuple[str, ...]:
    """Caminhos dos cabeçalhos `--- a/` e `+++ b/` do patch, sem repetição e na ordem."""
    paths: list[str] = []
    for line in patch.splitlines():
        for prefix in ("--- a/", "+++ b/"):
            if line.startswith(prefix):
                path = line[len(prefix) :]
                if path not in paths:
                    paths.append(path)
    return tuple(paths)


def risk_reason(patch: str) -> str:
    """Primeiro motivo de risco do patch (arquivo de risco ou padrão em linha +/-); "" sem risco."""
    for path in patch_paths(patch):
        if _is_risk_file(path):
            return f"arquivo de risco `{path}`"
    for line in patch.splitlines():
        if line[:1] not in ("+", "-") or line.startswith(("+++", "---")):
            continue
        for pattern, regex in _RISK_REGEXES:
            if regex.search(line[1:]):
                return f"`{pattern}` no delta"
    return ""


def open_findings(
    history: tuple[ReviewRound, ...], previous_sha: str
) -> tuple[ReviewFinding, ...]:
    """Achados `fix`/`ask` da rodada mais recente cujo `reviewed_sha` é `previous_sha`."""
    if not previous_sha:
        return ()
    for review_round in reversed(history):
        if review_round.reviewed_sha == previous_sha:
            return tuple(f for f in review_round.findings if f.decision in ("fix", "ask"))
    return ()


def security_needed(patch: str, open_: Sequence[ReviewFinding]) -> bool:
    """A lente de security roda se há achado dela em aberto ou o delta toca superfície de risco."""
    return any(f.lens == "security" for f in open_) or risk_reason(patch) != ""
