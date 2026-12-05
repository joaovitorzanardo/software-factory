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


def _parse(
    data: bytes, offset: int, limit: int | None = None
) -> tuple[list[dict[str, Any]], int, bool]:
    """Linhas completas de `data` (no máximo `limit` válidas), o offset logo depois da última linha
    consumida e se sobrou linha completa sem ler."""
    lines: list[dict[str, Any]] = []
    position = 0
    while limit is None or len(lines) < limit:
        end = data.find(b"\n", position)
        if end < 0:
            break
        raw = data[position:end].decode("utf-8", errors="replace")
        position = end + 1
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        if isinstance(entry, dict):
            lines.append(entry)
    return lines, offset + position, data.find(b"\n", position) >= 0


def read_log(log_dir: str, path: str, offset: int = 0, limit: int | None = None) -> LogChunk:
    """Linhas completas do log a partir de `offset` (bytes). Caminho fora de `log_dir` levanta `ValueError`.

    Com `limit`, devolve no máximo `limit` linhas; `next_offset` fica logo depois da última e, no
    `.gz`, `done` só é `True` quando não sobrou linha completa."""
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
                lines, next_offset, _ = _parse(fh.read(), offset, limit)
            return LogChunk(lines, next_offset, False)
        except FileNotFoundError:
            pass  # o worker já trocou pelo `.gz` (ou o log não existe)
    try:
        with gzip.open(gz, "rb") as fh:
            _skip(fh, offset)
            lines, next_offset, more = _parse(fh.read(), offset, limit)
    except FileNotFoundError:
        return LogChunk([], offset, True)
    return LogChunk(lines, next_offset, not more)
