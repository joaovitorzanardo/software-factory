"""Tipos de credencial dos provedores de IA."""

from enum import StrEnum


class CredentialKind(StrEnum):
    API_KEY = "api_key"
    ACCOUNT = "account"
