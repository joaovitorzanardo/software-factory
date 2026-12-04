"""Mapa `SessionKind → modelo` de cada provedor, lido do ambiente do worker (PER-51)."""

import re
from collections.abc import Mapping

from software_factory.providers.base import SessionKind
from software_factory.providers.codex_stream import PRICES_USD_PER_MTOK

ModelMap = Mapping[SessionKind, str]

# O nome do modelo entra num comando shell: além do `shlex.quote`, só aceita estes caracteres.
MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/\[\]-]*")


def parse_model_map(env_name: str, raw: str | None) -> dict[SessionKind, str]:
    """Lê `tipo=modelo,tipo=modelo`. Vazio (ou só vírgulas) é mapa vazio: vale o padrão do
    provedor. Tipo desconhecido ou repetido, par sem `=` e modelo inválido levantam
    `RuntimeError` com o nome da variável."""
    result: dict[SessionKind, str] = {}
    valid = ", ".join(SessionKind)
    for pair in (raw or "").split(","):
        if not pair.strip():
            continue
        kind_raw, sep, model = (part.strip() for part in pair.partition("="))
        if not sep:
            raise RuntimeError(f"{env_name} inválida: par {pair.strip()!r} sem '=' (use tipo=modelo)")
        try:
            kind = SessionKind(kind_raw)
        except ValueError:
            raise RuntimeError(
                f"{env_name} inválida: tipo {kind_raw!r} desconhecido (tipos: {valid})"
            ) from None
        if kind in result:
            raise RuntimeError(f"{env_name} inválida: tipo {kind_raw!r} repetido")
        if not MODEL_RE.fullmatch(model):
            raise RuntimeError(f"{env_name} inválida: modelo {model!r} do tipo {kind_raw!r}")
        result[kind] = model
    return result


def unpriced_codex_models(default: str, models: ModelMap) -> list[str]:
    """Modelos do Codex (padrão e mapa) sem preço em `PRICES_USD_PER_MTOK`: o custo deles fica
    vazio."""
    return sorted({default, *models.values()} - PRICES_USD_PER_MTOK.keys())


def format_models(default: str | None, models: ModelMap) -> str:
    """`padrão <modelo>, tipo=modelo, ...`, só com o que está configurado (sem segredo)."""
    parts = [f"padrão {default}"] if default else []
    parts.extend(f"{kind}={model}" for kind, model in models.items())
    return ", ".join(parts)
