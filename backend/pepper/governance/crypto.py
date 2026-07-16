"""Encryption at rest — IMPLEMENTED, zero-dependency.

Windows DPAPI (CryptProtectData / CryptUnprotectData via ctypes): ciphertext is bound to
the logged-in Windows account, so a synced/stolen copy of the file is unreadable anywhere
else. No pip packages, no key files lying about.

Provides:
  encrypt(b) / decrypt(b)          the skeleton's original contract, DPAPI-backed
  get_secret(root)                 the 32-byte HMAC ROOT KEY that keys every chain
                                   (env PEPPER_HMAC_KEY > DPAPI file .pepper.secret > create)
  get_api_key(root, name)          encrypted key store first, plaintext .txt fallback
  secure_keys(root)                import the plaintext key .txts into the encrypted store
"""
import base64
import ctypes
import json
import os

_SECRET_FILE = ".pepper.secret"
_KEYS_FILE = ".pepper.keys"
_KEY_SOURCES = {"deepseek": "API Key.txt", "openai": "Open AI Key.txt",
                "stripe": "Stripe Key.txt",             # RESTRICTED read-only key (rk_...)
                "stripe_platform": "Stripe Platform Secret.txt",   # Connect OAuth exchange
                "stripe_webhook": "Stripe Webhook Secret.txt",     # whsec_... signature key
                "paypal_id": "PayPal Client ID.txt",
                "paypal_secret": "PayPal Secret.txt",
                "email_webhook": "Email Webhook Secret.txt"}       # inbound-mail signatures


def dpapi_available():
    return os.name == "nt"


if dpapi_available():
    import ctypes.wintypes

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", ctypes.wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _call(func, data):
        buf = ctypes.create_string_buffer(data, len(data))
        blob_in = _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        blob_out = _BLOB()
        if not func(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
            raise OSError("DPAPI call failed")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(blob_out.pbData)

    def encrypt(plaintext: bytes) -> bytes:
        return _call(ctypes.windll.crypt32.CryptProtectData, plaintext)

    def decrypt(ciphertext: bytes) -> bytes:
        return _call(ctypes.windll.crypt32.CryptUnprotectData, ciphertext)
else:                                                   # non-Windows fallback: no protection,
    def encrypt(plaintext: bytes) -> bytes:             # flagged so callers can warn
        return plaintext

    def decrypt(ciphertext: bytes) -> bytes:
        return ciphertext


def secret_mode(root):
    if os.environ.get("PEPPER_HMAC_KEY"):
        return "env"
    if os.path.exists(os.path.join(root, _SECRET_FILE)):
        return "dpapi" if dpapi_available() else "plain-file"
    return "unset"


def get_secret(root):
    """The HMAC root key protecting every chain. Never printed, never committed."""
    env = os.environ.get("PEPPER_HMAC_KEY")
    if env:
        return bytes.fromhex(env) if all(c in "0123456789abcdefABCDEF" for c in env) \
            else env.encode()
    path = os.path.join(root, _SECRET_FILE)
    if os.path.exists(path):
        with open(path, "rb") as fh:
            return decrypt(fh.read())
    key = os.urandom(32)
    with open(path, "wb") as fh:
        fh.write(encrypt(key))
    return key


def _load_store(root):
    path = os.path.join(root, _KEYS_FILE)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return {}


def get_api_key(root, name):
    """Encrypted store first; falls back to the plaintext .txt (legacy)."""
    store = _load_store(root)
    if name in store:
        return decrypt(base64.b64decode(store[name]["blob"])).decode("utf-8")
    src = os.path.join(root, _KEY_SOURCES.get(name, ""))
    if os.path.exists(src):
        with open(src, encoding="utf-8-sig") as fh:
            k = fh.read().strip()
        return k or None
    return None


def secure_keys(root):
    """Import every plaintext key file into the DPAPI-encrypted store. Non-destructive:
    the .txt files are left in place (delete them yourself once happy)."""
    store, imported = _load_store(root), []
    for name, fname in _KEY_SOURCES.items():
        src = os.path.join(root, fname)
        if os.path.exists(src):
            with open(src, encoding="utf-8-sig") as fh:
                k = fh.read().strip()
            if k:
                store[name] = {"dpapi": dpapi_available(),
                               "blob": base64.b64encode(encrypt(k.encode())).decode()}
                imported.append(name)
    with open(os.path.join(root, _KEYS_FILE), "w", encoding="utf-8") as fh:
        json.dump(store, fh, indent=1)
    return imported


# ---- portable sealing (OAuth tokens at rest; works on the deployed Linux box) ----
# DPAPI is Windows-only, so sealed records use sound stdlib primitives instead:
# encrypt-then-MAC with an HMAC-SHA256 counter keystream and a fresh 16-byte nonce
# per record. Key = the Pepper root secret (env PEPPER_HMAC_KEY in production).
import hashlib as _hl
import hmac as _hmac
import secrets as _secrets


def _keystream(secret, nonce, n):
    out = b""
    counter = 0
    while len(out) < n:
        out += _hmac.new(secret, b"seal|" + nonce + counter.to_bytes(8, "big"),
                         _hl.sha256).digest()
        counter += 1
    return out[:n]


def seal(text, secret):
    """text (str) -> base64 token: nonce || ciphertext || tag. Never logs plaintext."""
    data = text.encode("utf-8")
    nonce = _secrets.token_bytes(16)
    ct = bytes(a ^ b for a, b in zip(data, _keystream(secret, nonce, len(data))))
    tag = _hmac.new(secret, b"tag|" + nonce + ct, _hl.sha256).digest()
    return base64.b64encode(nonce + ct + tag).decode()


def unseal(token, secret):
    """Verify the tag (constant-time) then decrypt. Raises ValueError on tamper."""
    raw = base64.b64decode(token)
    nonce, ct, tag = raw[:16], raw[16:-32], raw[-32:]
    want = _hmac.new(secret, b"tag|" + nonce + ct, _hl.sha256).digest()
    if not _hmac.compare_digest(want, tag):
        raise ValueError("sealed token failed integrity check")
    return bytes(a ^ b for a, b in zip(ct, _keystream(secret, nonce, len(ct)))).decode("utf-8")
