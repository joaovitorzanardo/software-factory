"""CLI `software-factory-providers`: config de provedores e credenciais cifradas no banco.

Monta o registry direto do ambiente, sem `FactorySettings` (não exige E2B, GitHub nem Linear).
O valor de uma credencial nunca é impresso nem aceito por argumento.
"""

import argparse
import getpass
import os
import sqlite3
import sys
from typing import TextIO

from dotenv import load_dotenv

from software_factory.config import PROVIDERS
from software_factory.orchestration.activities import REPO_DIR
from software_factory.providers.config_store import MasterKeyMissing, ProviderConfig, ProviderStore
from software_factory.providers.credentials import CredentialKind, EnvCredentials
from software_factory.providers.registry import EnvManagedCredential, ProviderRegistry
from software_factory.providers.secrets import SecretBox
from software_factory.providers.session_models import format_models, parse_model_map

_CHOICES = sorted(PROVIDERS)


def _registry() -> ProviderRegistry:
    key = os.environ.get("FACTORY_CREDENTIALS_KEY") or None
    store = ProviderStore(
        os.environ.get("TOKEN_USAGE_DB", "token_usage.db"), SecretBox(key) if key else None
    )
    return ProviderRegistry(
        EnvCredentials.from_env(),
        store,
        REPO_DIR,
        os.environ.get("CODEX_MODEL", "gpt-6.2-sol"),
        claude_models=parse_model_map("CLAUDE_MODELS", os.environ.get("CLAUDE_MODELS")),
        codex_models=parse_model_map("CODEX_MODELS", os.environ.get("CODEX_MODELS")),
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="software-factory-providers")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("show", help="mostra a config e a origem das credenciais (sem valores)")
    cfg = sub.add_parser("set-config", help="define primário, fallback e failover")
    cfg.add_argument("--primary", required=True, choices=_CHOICES)
    cfg.add_argument("--fallback", choices=_CHOICES, default=None)
    cfg.add_argument("--failover", action=argparse.BooleanOptionalAction, default=False)
    cred = sub.add_parser("set-credential", help="grava a credencial cifrada (valor via stdin)")
    cred.add_argument("provider", choices=_CHOICES)
    cred.add_argument("--kind", required=True, choices=[str(k) for k in CredentialKind])
    delete = sub.add_parser("delete-credential", help="remove a credencial do banco")
    delete.add_argument("provider", choices=_CHOICES)
    return parser


def _origin(registry: ProviderRegistry, provider: str) -> tuple[str, str]:
    env = registry.credentials.for_provider(provider)
    if env is not None:
        return str(env.kind), "env (somente leitura)"
    kind = registry.store.credential_kind(provider)
    if kind is not None:
        return str(kind), "banco"
    return "—", "—"


def _show(registry: ProviderRegistry, stdout: TextIO) -> None:
    config = registry.config()
    print(f"primário: {config.primary}", file=stdout)
    print(f"fallback: {config.fallback or '—'}", file=stdout)
    print(f"failover: {'sim' if config.failover else 'não'}", file=stdout)
    for provider in _CHOICES:
        kind, origin = _origin(registry, provider)
        print(f"{provider}: tipo {kind}, origem {origin}", file=stdout)
    claude = format_models(None, registry.claude_models) or "padrão do Claude Code"
    print(f"claude modelos: {claude}", file=stdout)
    print(f"codex modelos: {format_models(registry.codex_model, registry.codex_models)}", file=stdout)


def _read_value(stdin: TextIO) -> str:
    if stdin.isatty():
        return getpass.getpass("valor da credencial: ").strip()
    return stdin.read().strip()


def main(
    argv: list[str] | None = None,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
    stderr: TextIO = sys.stderr,
) -> int:
    args = _parser().parse_args(argv)
    load_dotenv()
    try:
        registry = _registry()
        if args.command == "show":
            _show(registry, stdout)
        elif args.command == "set-config":
            registry.save_config(ProviderConfig(args.primary, args.fallback, args.failover))
            print("config salva", file=stdout)
        elif args.command == "set-credential":
            registry.set_credential(args.provider, CredentialKind(args.kind), _read_value(stdin))
            print(f"credencial de {args.provider} gravada", file=stdout)
        else:
            removed = registry.delete_credential(args.provider)
            print(
                f"credencial de {args.provider} " + ("removida" if removed else "não existia"),
                file=stdout,
            )
    except (
        ValueError, RuntimeError, sqlite3.Error, EnvManagedCredential, MasterKeyMissing
    ) as exc:
        print(f"erro: {exc}", file=stderr)
        return 1
    return 0
