"""Roda a suíte em vários processos `python -m unittest`, só com a stdlib.

Os testes de workflow gastam o tempo na latência do servidor de teste do
Temporal, não em CPU do Python. Dividir os testes em N processos, cada um com
seu servidor, corta o tempo da suíte inteira em ~3x numa máquina de 4 núcleos.

Uso: `PYTHONPATH=src python3 -m tests.parallel [-j N] [nome ...]`. Sem nomes,
roda tudo o que `discover -s tests` acha; `-j` vale, por padrão, o número de
núcleos. Mostra a saída inteira só dos processos que falharam.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
import unittest


def test_ids(suite: unittest.TestSuite) -> list[str]:
    """Ids de todos os testes de uma suíte, na ordem do loader."""
    ids: list[str] = []
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            ids.extend(test_ids(test))
        else:
            ids.append(test.id())
    return ids


def shard(ids: list[str], processes: int) -> list[list[str]]:
    """Distribui os ids em rodízio; testes lentos da mesma classe se espalham."""
    processes = max(1, processes)
    return [group for group in (ids[i::processes] for i in range(processes)) if group]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m tests.parallel")
    parser.add_argument("-j", type=int, default=os.cpu_count() or 1, help="processos")
    parser.add_argument("names", nargs="*", help="módulos, classes ou testes")
    args = parser.parse_args(argv)

    loader = unittest.TestLoader()
    if args.names:
        suite = loader.loadTestsFromNames(args.names)
    else:
        suite = loader.discover("tests", top_level_dir=".")
    groups = shard(test_ids(suite), args.j)

    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, ["src", env.get("PYTHONPATH")]))
    started = time.monotonic()
    processes = [
        subprocess.Popen(
            [sys.executable, "-m", "unittest", *group],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        for group in groups
    ]
    total = 0
    failed = 0
    for process in processes:
        output, _ = process.communicate()
        ran = re.search(r"^Ran (\d+) tests?", output, re.MULTILINE)
        total += int(ran.group(1)) if ran else 0
        if process.returncode != 0:
            failed += 1
            print(output, file=sys.stderr)
    elapsed = time.monotonic() - started
    status = f"FAILED ({failed} de {len(processes)} processos)" if failed else "OK"
    print(f"Ran {total} tests in {elapsed:.1f}s, {len(processes)} processos: {status}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
