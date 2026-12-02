from cryptography.fernet import Fernet, InvalidToken


class SecretDecryptError(Exception):
    """Credencial não pôde ser decifrada (chave errada ou valor corrompido)."""


class SecretBox:
    """Cifra e decifra credenciais com Fernet (AES-128-CBC + HMAC-SHA256).

    A chave vem de `FACTORY_CREDENTIALS_KEY`. Nem a chave nem o token aparecem
    em mensagens de erro ou em `repr`.
    """

    def __init__(self, key: str) -> None:
        try:
            self._fernet = Fernet(key)
        except (ValueError, TypeError):
            raise ValueError(
                "FACTORY_CREDENTIALS_KEY inválida: gere uma chave com "
                'python -c "from cryptography.fernet import Fernet; '
                'print(Fernet.generate_key().decode())"'
            ) from None

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeError):
            raise SecretDecryptError(
                "não foi possível decifrar a credencial: "
                "FACTORY_CREDENTIALS_KEY diferente da usada para gravá-la "
                "ou valor corrompido"
            ) from None

    def __repr__(self) -> str:
        return "SecretBox(<chave oculta>)"
