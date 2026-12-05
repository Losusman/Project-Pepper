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
import re

_SECRET_FILE = ".pepper.secret"
_KEYS_FILE = ".pepper.keys"
_KEY_SOURCES = {"deepseek": "API Key.txt", "openai": "Open AI Key.txt",
                "openrouter": "Open Router API.txt",    # many models, one endpoint
                "stripe": "Stripe Key.txt",             # RESTRICTED read-only key (rk_...)
                "stripe_platform": "Stripe Platform Secret.txt",   # Connect OAuth exchange
                "stripe_webhook": "Stripe Webhook Secret.txt",     # whsec_... signature key
                "paypal_id": "PayPal Client ID.txt",
                "paypal_secret": "PayPal Secret.txt",
                "email_webhook": "Email Webhook Secret.txt",       # inbound-mail signatures
                "whatsapp_token": "WhatsApp Token.txt",            # Cloud API access token
                "whatsapp_app_secret": "WhatsApp App Secret.txt"}  # webhook signatures


def extract_key(text):
    """The credential out of a pasted key file. Provider dashboards hand you a code
    SAMPLE, not a bare key ("Open Router API.txt" arrived as 23 lines of JavaScript
    with the key on line 3), and storing the whole blob would encrypt a snippet and
    then send it as a bearer token. One line -> that line; otherwise the first
    credential-shaped token found."""
    t = (text or "").strip()
    if not t:
        return ""
    lines = [l.strip() for l in t.splitlines() if l.strip()]
    if len(lines) == 1:
        return lines[0]
    for line in lines:                                  # a bare key on its own line
        if re.fullmatch(r"[A-Za-z0-9_\-\.]{20,}", line):
            return line
    m = re.search(r"\b((?:sk|rk|pk|whsec|xoxb)[-_][A-Za-z0-9_\-\.]{16,})", t)
    return m.group(1) if m else lines[0]                # embedded in quotes/headers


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


def _write_private(path, data):
    if dpapi_available():
        with open(path, "wb") as fh:
            fh.write(data)
        return
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def get_secret(root):
    """The HMAC root key protecting every chain. Never printed, never committed.
    FAIL-CLOSED: a foreign runtime that cannot decrypt the DPAPI blob gets a
    KeyUnavailableError with the recovery path — never a silent wrong key."""
    return load_secret_strict(root)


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
        record = store[name]
        if "sealed" in record:
            secret = load_secret_strict(root)
            return unseal(record["sealed"], _subkey(secret, b"keystore"))
        if "blob" in record:
            return decrypt(base64.b64decode(record["blob"])).decode("utf-8")
    src = os.path.join(root, _KEY_SOURCES.get(name, ""))
    if os.path.exists(src):
        with open(src, encoding="utf-8-sig") as fh:
            k = extract_key(fh.read())
        return k or None
    return None


def secure_keys(root):
    """Import every plaintext key file into the protected store. Non-destructive:
    the .txt files are left in place (delete them yourself once happy)."""
    store, imported = _load_store(root), []
    root_secret = None
    for name, fname in _KEY_SOURCES.items():
        src = os.path.join(root, fname)
        if os.path.exists(src):
            with open(src, encoding="utf-8-sig") as fh:
                k = extract_key(fh.read())
            if k:
                if dpapi_available():
                    store[name] = {"dpapi": True,
                                   "blob": base64.b64encode(encrypt(k.encode())).decode()}
                else:
                    if root_secret is None:
                        root_secret = load_secret_strict(root)
                    store[name] = {"sealed": seal(k, _subkey(root_secret, b"keystore"))}
                imported.append(name)
    _write_private(os.path.join(root, _KEYS_FILE),
                   json.dumps(store, indent=1).encode("utf-8"))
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


def _subkey(secret, label):
    return _hmac.new(secret, b"pepper-subkey|" + label, _hl.sha256).digest()


def seal(text, secret):
    """text (str) -> versioned base64 token: nonce || ciphertext || tag."""
    data = text.encode("utf-8")
    nonce = _secrets.token_bytes(16)
    enc_key, mac_key = _subkey(secret, b"seal-enc"), _subkey(secret, b"seal-mac")
    ct = bytes(a ^ b for a, b in zip(data, _keystream(enc_key, nonce, len(data))))
    tag = _hmac.new(mac_key, b"tag|" + nonce + ct, _hl.sha256).digest()
    return "v2:" + base64.b64encode(nonce + ct + tag).decode()


def unseal(token, secret):
    """Verify the tag (constant-time) then decrypt. Raises ValueError on tamper."""
    if token.startswith("v2:"):
        raw = base64.b64decode(token[3:])
        enc_key, mac_key = _subkey(secret, b"seal-enc"), _subkey(secret, b"seal-mac")
    else:
        raw = base64.b64decode(token)
        enc_key = mac_key = secret
    nonce, ct, tag = raw[:16], raw[16:-32], raw[-32:]
    want = _hmac.new(mac_key, b"tag|" + nonce + ct, _hl.sha256).digest()
    if not _hmac.compare_digest(want, tag):
        raise ValueError("sealed token failed integrity check")
    return bytes(a ^ b for a, b in zip(ct, _keystream(enc_key, nonce, len(ct)))).decode("utf-8")


class KeyUnavailableError(RuntimeError):
    """The root secret exists but THIS runtime cannot decrypt it (DPAPI is bound to
    the original Windows account). Carries the remedy, not just the failure."""


_DPAPI_MAGIC = bytes.fromhex("01000000d08c9ddf")


def load_secret_strict(root):
    """get_secret with FAIL-CLOSED semantics for foreign runtimes. Order:
    PEPPER_HMAC_KEY env -> decrypt .pepper.secret -> create new. A DPAPI blob this
    machine/user cannot open raises KeyUnavailableError with the recovery path —
    it is NEVER passed through as if it were the key (silent wrong-key would make
    intact chains look broken)."""
    env = os.environ.get("PEPPER_HMAC_KEY")
    if env:
        key = bytes.fromhex(env) if all(c in "0123456789abcdefABCDEF" for c in env) \
            else env.encode()
        if len(key) < 32:
            raise KeyUnavailableError(
                "PEPPER_HMAC_KEY must be at least 32 bytes (64 hex characters) for use.")
        return key
    path = os.path.join(root, _SECRET_FILE)
    remedy = ("this runtime cannot decrypt .pepper.secret (DPAPI is bound to the "
              "original Windows account).\nRecovery: on the ORIGINAL machine run "
              "`py backend/pepper/main.py key-export`, store the hex in your "
              "password manager,\nthen here set PEPPER_HMAC_KEY=<hex> (or run "
              "key-import <file>).")
    if os.path.exists(path):
        with open(path, "rb") as fh:
            blob = fh.read()
        if blob.startswith(_DPAPI_MAGIC) and not dpapi_available():
            raise KeyUnavailableError(remedy)
        try:
            return decrypt(blob)
        except OSError:
            raise KeyUnavailableError(remedy)
    key = os.urandom(32)
    _write_private(path, encrypt(key))
    return key


def export_secret(root, out_path=None):
    """Write the root key as hex to a file (NEVER printed, never logged). Store it
    in a password manager, set it as PEPPER_HMAC_KEY on other runtimes, then DELETE
    the file. The file is gitignored either way."""
    key = load_secret_strict(root)
    out_path = out_path or os.path.join(root, ".pepper.secret.hex")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(key.hex())
    return out_path


def import_secret(root, hex_path):
    """Recreate .pepper.secret on THIS machine from an exported hex file — the blob
    is re-protected with THIS runtime's DPAPI (or plain-file mode off Windows)."""
    with open(hex_path, encoding="utf-8") as fh:
        key = bytes.fromhex(fh.read().strip())
    _write_private(os.path.join(root, _SECRET_FILE), encrypt(key))
    return len(key)
