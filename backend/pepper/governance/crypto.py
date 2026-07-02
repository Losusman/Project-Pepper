"""Encryption at rest (skeleton).

Encrypts/decrypts sensitive fields — above all bank access tokens
(`bank_connections.access_token_encrypted`). Uses PEPPER_ENCRYPTION_KEY (32-byte
key, from a real secret manager in prod). Intended: authenticated encryption via
the `cryptography` library.

Keep the surface tiny: encrypt(plaintext) / decrypt(ciphertext).
"""


def encrypt(plaintext: bytes) -> bytes:
    raise NotImplementedError("skeleton: encryption not implemented yet")


def decrypt(ciphertext: bytes) -> bytes:
    raise NotImplementedError("skeleton: decryption not implemented yet")
