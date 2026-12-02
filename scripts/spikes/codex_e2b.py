"""Spike PER-38: roda um comando num sandbox E2B novo e mata o sandbox no fim.

Uso:
    python scripts/spikes/codex_e2b.py [--template NOME] [--env NOME ...] \
        [--upload LOCAL:REMOTO ...] [--download REMOTO:LOCAL ...] [--timeout S] -- '<comando>'

Lê o .env só para E2B_API_KEY e as envs pedidas em --env (os valores nunca são impressos).
Imprime stdout, stderr e exit code; em stderr, create_s=<s> e run_s=<s>.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from pathlib import Path

from dotenv import dotenv_values
from e2b import AsyncSandbox, CommandExitException


def _pair(value: str) -> tuple[str, str]:
    src, sep, dst = value.partition(":")
    if not sep or not src or not dst:
        raise argparse.ArgumentTypeError(f"esperado ORIGEM:DESTINO, veio {value!r}")
    return src, dst


def _parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--template", default="claude")
    parser.add_argument("--env", action="append", default=[], metavar="NOME")
    parser.add_argument("--upload", action="append", default=[], type=_pair, metavar="LOCAL:REMOTO")
    parser.add_argument("--download", action="append", default=[], type=_pair, metavar="REMOTO:LOCAL")
    parser.add_argument("--timeout", type=float, default=600, help="timeout do comando, em segundos")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.command and args.command[0] == "--":
        args.command = args.command[1:]
    if not args.command:
        parser.error("faltou o comando depois de --")
    args.command = " ".join(args.command)
    return args


def _lookup(name: str, dotenv: dict[str, str | None]) -> str:
    value = os.environ.get(name) or dotenv.get(name)
    if not value:
        sys.exit(f"env {name} não encontrada no ambiente nem no .env")
    return value


async def main(argv: list[str]) -> int:
    args = _parse(argv)
    dotenv = dotenv_values(".env")
    api_key = _lookup("E2B_API_KEY", dotenv)
    envs = {name: _lookup(name, dotenv) for name in args.env}

    t0 = time.monotonic()
    sandbox = await AsyncSandbox.create(
        template=args.template, timeout=int(args.timeout) + 300, api_key=api_key
    )
    print(f"create_s={time.monotonic() - t0:.2f}", file=sys.stderr)
    exit_code = 0
    try:
        for local, remote in args.upload:
            await sandbox.files.write(remote, Path(local).read_bytes())
        t1 = time.monotonic()
        try:
            result = await sandbox.commands.run(args.command, envs=envs, timeout=args.timeout)
        except CommandExitException as exc:
            result = exc
        run_s = time.monotonic() - t1
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        exit_code = result.exit_code
        print(f"\nexit_code={exit_code}", file=sys.stderr)
        print(f"run_s={run_s:.2f}", file=sys.stderr)
        for remote, local in args.download:
            try:
                data = await sandbox.files.read(remote, format="bytes")
            except Exception as exc:  # noqa: BLE001 - spike: só relata
                print(f"download {remote} falhou: {exc}", file=sys.stderr)
                continue
            Path(local).parent.mkdir(parents=True, exist_ok=True)
            Path(local).write_bytes(bytes(data))
    finally:
        await sandbox.kill()
    return exit_code


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
