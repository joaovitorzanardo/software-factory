"""Leitura do log de uma sessão enquanto o worker ainda escreve nele (PER-28).

O `SessionLogWriter` escreve o `.jsonl` em append, com flush por linha, e no fim troca o arquivo por
`<arquivo>.gz` (mesmos bytes, comprimidos). `read_log` lê a partir de um offset em bytes e devolve só
as linhas completas; o mesmo offset continua valendo no `.gz`. A PER-29 pagina chamando de novo com o
`next_offset`. Serve também ao `.raw.jsonl`.
"""

import gzip
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

_SKIP_CHUNK = 1 << 16


@dataclass(frozen=True)
class LogChunk:
    lines: list[dict[str, Any]]
    next_offset: int
    done: bool  # o log já foi fechado (`.gz`) ou não existe: não vem mais nada


def _inside(root: Path, path: str) -> bool:
    return Path(path).resolve().is_relative_to(root)


def _skip(fh: BinaryIO, offset: int) -> None:
    """Pula `offset` bytes descomprimidos (o gzip não tem seek eficiente)."""
    remaining = offset
    while remaining > 0:
        data = fh.read(min(remaining, _SKIP_CHUNK))
        if not data:
            return
        remaining -= len(data)


def _parse(data: bytes, offset: int) -> tuple[list[dict[str, Any]], int]:
    end = data.rfind(b"\n")
    if end < 0:
        return [], offset
    lines: list[dict[str, Any]] = []
    for raw in data[: end + 1].decode("utf-8", errors="replace").splitlines():
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        if isinstance(entry, dict):
            lines.append(entry)
    return lines, offset + end + 1


def read_log(log_dir: str, path: str, offset: int = 0) -> LogChunk:
    """Linhas completas do log a partir de `offset` (bytes). Caminho fora de `log_dir` levanta `ValueError`."""
    if offset < 0:
        raise ValueError(f"offset negativo: {offset}")
    root = Path(log_dir).resolve()
    base = path.removesuffix(".gz")
    gz = base + ".gz"
    if not _inside(root, base) or not _inside(root, gz):
        raise ValueError(f"log fora de {log_dir}: {path}")

    if not path.endswith(".gz"):
        try:
            with open(base, "rb") as fh:
                fh.seek(offset)
                lines, next_offset = _parse(fh.read(), offset)
            return LogChunk(lines, next_offset, False)
        except FileNotFoundError:
            pass  # o worker já trocou pelo `.gz` (ou o log não existe)
    try:
        with gzip.open(gz, "rb") as fh:
            _skip(fh, offset)
            lines, next_offset = _parse(fh.read(), offset)
    except FileNotFoundError:
        return LogChunk([], offset, True)
    return LogChunk(lines, next_offset, True)
