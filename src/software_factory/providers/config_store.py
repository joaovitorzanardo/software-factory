"""Config de provedores e credenciais cifradas no SQLite (mesmo arquivo do `TokenStore`).

As chamadas são síncronas: em código async, use `asyncio.to_thread`.
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime

from software_factory.config import PROVIDERS
from software_factory.providers.credentials import CredentialKind
from software_factory.providers.secrets import SecretBox
from software_factory.storage import connect

_SCHEMA = """
CREATE TABLE IF NOT EXISTS provider_config(
    id INTEGER PRIMARY KEY CHECK (id = 1), primary_provider TEXT NOT NULL,
    fallback_provider TEXT, failover INTEGER NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS provider_credentials(
    provider TEXT PRIMARY KEY, kind TEXT NOT NULL, ciphertext TEXT NOT NULL,
    updated_at TEXT NOT NULL, expires_at TEXT);
"""


@dataclass(frozen=True)
class ProviderConfig:
    primary: str
    fallback: str | None = None
    failover: bool = False

    def __post_init__(self) -> None:
        if self.primary not in PROVIDERS:
            raise ValueError(f"provedor primário inválido: {self.primary!r}")
        if self.fallback is not None and self.fallback not in PROVIDERS:
            raise ValueError(f"provedor de fallback inválido: {self.fallback!r}")
        if self.fallback == self.primary:
            raise ValueError("o fallback não pode ser igual ao primário")
        if self.failover and self.fallback is None:
            raise ValueError("failover exige um provedor de fallback")


DEFAULT_PROVIDER_CONFIG = ProviderConfig("claude")


@dataclass(frozen=True)
class StoredCredential:
    provider: str
    kind: CredentialKind
    value: str = field(repr=False)
    updated_at: str
    expires_at: datetime | None = None


class MasterKeyMissing(Exception):
    """Há credencial no banco (ou gravação pedida), mas `FACTORY_CREDENTIALS_KEY` não está definida."""


def _utc(moment: datetime) -> datetime:
    """Datas sem fuso são tratadas como UTC (não como horário local)."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def _now() -> str:
    return datetime.now(UTC).isoformat()


class ProviderStore:
    def __init__(self, path: str, box: SecretBox | None) -> None:
        self._path = path
        self._box = box
        with closing(connect(path)) as conn, conn:
            conn.executescript(_SCHEMA)
            columns = {row[1] for row in conn.execute("PRAGMA table_info(provider_credentials)")}
            if "expires_at" not in columns:
                try:
                    conn.execute("ALTER TABLE provider_credentials ADD COLUMN expires_at TEXT")
                except sqlite3.OperationalError as error:
                    # Outro processo migrou entre o PRAGMA e o ALTER.
                    if "duplicate column" not in str(error):
                        raise

    def get_config(self) -> ProviderConfig:
        with closing(connect(self._path)) as conn:
            row = conn.execute(
                "SELECT primary_provider, fallback_provider, failover FROM provider_config WHERE id = 1"
            ).fetchone()
        if row is None:
            return DEFAULT_PROVIDER_CONFIG
        return ProviderConfig(row[0], row[1], bool(row[2]))

    def save_config(self, config: ProviderConfig) -> None:
        with closing(connect(self._path)) as conn, conn:
            conn.execute(
                "INSERT INTO provider_config(id, primary_provider, fallback_provider, failover, updated_at) "
                "VALUES (1, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "primary_provider=excluded.primary_provider, fallback_provider=excluded.fallback_provider, "
                "failover=excluded.failover, updated_at=excluded.updated_at",
                (config.primary, config.fallback, int(config.failover), _now()),
            )

    def get_credential(self, provider: str) -> StoredCredential | None:
        with closing(connect(self._path)) as conn:
            row = conn.execute(
                "SELECT kind, ciphertext, updated_at, expires_at FROM provider_credentials WHERE provider = ?",
                (provider,),
            ).fetchone()
        if row is None:
            return None
        if self._box is None:
            raise MasterKeyMissing("FACTORY_CREDENTIALS_KEY não está definida")
        expires_at = datetime.fromisoformat(row[3]) if row[3] else None
        return StoredCredential(
            provider, CredentialKind(row[0]), self._box.decrypt(row[1]), row[2], expires_at
        )

    def has_credential(self, provider: str) -> bool:
        with closing(connect(self._path)) as conn:
            row = conn.execute(
                "SELECT 1 FROM provider_credentials WHERE provider = ?", (provider,)
            ).fetchone()
        return row is not None

    def credential_kind(self, provider: str) -> CredentialKind | None:
        """Tipo da credencial gravada, sem decifrar (não exige a chave mestra)."""
        with closing(connect(self._path)) as conn:
            row = conn.execute(
                "SELECT kind FROM provider_credentials WHERE provider = ?", (provider,)
            ).fetchone()
        return CredentialKind(row[0]) if row else None

    def can_write(self) -> bool:
        return self._box is not None

    def set_credential(
        self, provider: str, kind: CredentialKind, value: str, expires_at: datetime | None = None
    ) -> None:
        if provider not in PROVIDERS:
            raise ValueError(f"provedor inválido: {provider!r}")
        if not value:
            raise ValueError("valor da credencial vazio")
        if self._box is None:
            raise MasterKeyMissing("FACTORY_CREDENTIALS_KEY não está definida")
        ciphertext = self._box.encrypt(value)
        with closing(connect(self._path)) as conn, conn:
            conn.execute(
                "INSERT INTO provider_credentials(provider, kind, ciphertext, updated_at, expires_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(provider) DO UPDATE SET "
                "kind=excluded.kind, ciphertext=excluded.ciphertext, updated_at=excluded.updated_at, "
                "expires_at=excluded.expires_at",
                (
                    provider,
                    str(kind),
                    ciphertext,
                    _now(),
                    _utc(expires_at).isoformat() if expires_at else None,
                ),
            )

    def delete_credential(self, provider: str) -> bool:
        with closing(connect(self._path)) as conn, conn:
            cur = conn.execute("DELETE FROM provider_credentials WHERE provider = ?", (provider,))
            return cur.rowcount > 0
