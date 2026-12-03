"""Encryption at rest — IMPLEMENTED, zero-dependency.

Windows DPAPI (CryptProtectData / CryptUnprotectData via ctypes): ciphertext is bound to
the logged-in Windows account, so a synced/stolen copy of the file is unreadable anywhere
else. No pip packages, no key files lying about.

Provides:
  encrypt(b) / decrypt(b)          the skeleton's original contract, DPAPI-backed
  get_secret(root)                 the 32-byte HMAC ROOT KEY that keys every chain
                                   (env PEPPER_HMAC_KEY > DPAPI file .pepper.secret > create)
  get_api_key(root, name)          the encrypted key store ONLY (no plaintext fallback)
  secure_keys(root)                import the plaintext key .txts into the encrypted store

FAIL-CLOSED. Where DPAPI does not exist (any non-Windows runtime), encrypt()/decrypt()
RAISE EncryptionUnavailableError naming the remedy. They used to hand the plaintext
back unchanged, so "encrypted" files on a Linux box were plaintext with a flag on them.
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


_DPAPI = os.name == "nt"           # decided once, at import


def dpapi_available():
    return _DPAPI


class KeyUnavailableError(RuntimeError):
    """The root secret exists but THIS runtime cannot decrypt it (DPAPI is bound to
    the original Windows account). Carries the remedy, not just the failure."""


class EncryptionUnavailableError(KeyUnavailableError):
    """No encryption backend in this runtime. Raised instead of passing plaintext
    through: data that cannot be protected is not written, and is never read as if
    it had been."""


_NO_BACKEND = ("no encryption backend in this runtime (Windows DPAPI is unavailable). "
               "Refusing to store or read secrets as plaintext.\nRemedy: set "
               "PEPPER_HMAC_KEY=<hex root key> for the chains and sealed tokens, and "
               "configure a key source for API keys (run on Windows, or add an "
               "encryption backend) - see docs/THREAT-MODEL.md.")


if _DPAPI:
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
else:                                                   # FAIL CLOSED: no backend, no
    def encrypt(plaintext: bytes) -> bytes:             # "encryption" that is plaintext
        raise EncryptionUnavailableError(_NO_BACKEND)

    def decrypt(ciphertext: bytes) -> bytes:
        raise EncryptionUnavailableError(_NO_BACKEND)


def secret_mode(root):
    if os.environ.get("PEPPER_HMAC_KEY"):
        return "env"
    if os.path.exists(os.path.join(root, _SECRET_FILE)):
        return "dpapi" if dpapi_available() else "unreadable"
    return "unset"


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


_warned_plaintext = set()


def get_api_key(root, name):
    """The encrypted store ONLY. The plaintext .txt fallback is gone: a key that sits
    in a .txt beside the books is readable by anything that can read the folder, and
    the fallback meant copies of those files were what actually ran the engine.

    A key missing from the store returns None. If a plaintext file for it is lying
    there, say so once (name and remedy only, never the value) - a feature quietly
    switching off because a key was not migrated must not pass for success."""
    store = _load_store(root)
    if name in store:
        return decrypt(base64.b64decode(store[name]["blob"])).decode("utf-8")
    fname = _KEY_SOURCES.get(name)
    if fname and os.path.exists(os.path.join(root, fname)) and name not in _warned_plaintext:
        _warned_plaintext.add(name)
        import sys
        print("pepper: key '%s' is not in the encrypted store (a plaintext '%s' exists but "
              "is no longer read). Run `py backend/pepper/main.py secure-keys`."
              % (name, fname), file=sys.stderr)
    return None


def secure_keys(root):
    """Import every plaintext key file into the DPAPI-encrypted store. Non-destructive:
    the .txt files are left in place (delete them yourself once happy)."""
    store, imported = _load_store(root), []
    for name, fname in _KEY_SOURCES.items():
        src = os.path.join(root, fname)
        if os.path.exists(src):
            with open(src, encoding="utf-8-sig") as fh:
                k = extract_key(fh.read())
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


_DPAPI_MAGIC = bytes.fromhex("01000000d08c9ddf")


def load_secret_strict(root):
    """get_secret with FAIL-CLOSED semantics for foreign runtimes. Order:
    PEPPER_HMAC_KEY env -> decrypt .pepper.secret -> create new. A DPAPI blob this
    machine/user cannot open raises KeyUnavailableError with the recovery path —
    it is NEVER passed through as if it were the key (silent wrong-key would make
    intact chains look broken)."""
    env = os.environ.get("PEPPER_HMAC_KEY")
    if env:
        return bytes.fromhex(env) if all(c in "0123456789abcdefABCDEF" for c in env) \
            else env.encode()
    path = os.path.join(root, _SECRET_FILE)
    remedy = ("this runtime cannot decrypt .pepper.secret (DPAPI is bound to the "
              "original Windows account).\nRecovery: on the ORIGINAL machine run "
              "`py backend/pepper/main.py key-export`, store the hex in your "
              "password manager,\nthen here set PEPPER_HMAC_KEY=<hex> (or run "
              "key-import <file>).")
    if os.path.exists(path):
        with open(path, "rb") as fh:
            blob = fh.read()
        if not dpapi_available():           # DPAPI blob OR a legacy plaintext file:
            raise KeyUnavailableError(remedy)    # neither is read as a key off Windows
        try:
            return decrypt(blob)
        except OSError:
            raise KeyUnavailableError(remedy)
    key = os.urandom(32)
    blob = encrypt(key)                     # raises off Windows BEFORE any file exists
    with open(path, "wb") as fh:
        fh.write(blob)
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
    is re-protected with THIS runtime's DPAPI. Off Windows there is nothing to protect
    it with: encrypt() raises and no file is written (use PEPPER_HMAC_KEY instead)."""
    with open(hex_path, encoding="utf-8") as fh:
        key = bytes.fromhex(fh.read().strip())
    blob = encrypt(key)
    with open(os.path.join(root, _SECRET_FILE), "wb") as fh:
        fh.write(blob)
    return len(key)
