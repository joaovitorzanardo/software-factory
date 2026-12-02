import unittest

from cryptography.fernet import Fernet

from software_factory.providers.secrets import SecretBox, SecretDecryptError

KEY = Fernet.generate_key().decode()


class TestSecretBox(unittest.TestCase):
    def test_round_trip(self):
        box = SecretBox(KEY)
        self.assertEqual(box.decrypt(box.encrypt("sk-ant-segredo")), "sk-ant-segredo")

    def test_ciphertext_hides_plaintext(self):
        self.assertNotIn("sk-ant-segredo", SecretBox(KEY).encrypt("sk-ant-segredo"))

    def test_wrong_key_raises_decrypt_error(self):
        token = SecretBox(KEY).encrypt("x")
        with self.assertRaises(SecretDecryptError):
            SecretBox(Fernet.generate_key().decode()).decrypt(token)

    def test_decrypt_error_does_not_leak_token(self):
        token = SecretBox(KEY).encrypt("x")
        with self.assertRaises(SecretDecryptError) as ctx:
            SecretBox(Fernet.generate_key().decode()).decrypt(token)
        self.assertNotIn(token, str(ctx.exception))

    def test_invalid_token_raises_decrypt_error_without_leaking_it(self):
        token = "lixo-nao-fernet"
        with self.assertRaises(SecretDecryptError) as ctx:
            SecretBox(KEY).decrypt(token)
        self.assertNotIn(token, str(ctx.exception))

    def test_invalid_key_raises_value_error(self):
        with self.assertRaises(ValueError) as ctx:
            SecretBox("curta")
        self.assertIn("FACTORY_CREDENTIALS_KEY", str(ctx.exception))

    def test_invalid_key_error_does_not_leak_key(self):
        with self.assertRaises(ValueError) as ctx:
            SecretBox("chave-curta-secreta")
        self.assertNotIn("chave-curta-secreta", str(ctx.exception))

    def test_repr_hides_key(self):
        self.assertNotIn(KEY, repr(SecretBox(KEY)))


if __name__ == "__main__":
    unittest.main()
