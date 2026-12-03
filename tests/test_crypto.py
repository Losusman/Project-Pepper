"""The crypto boundary, held in place (Stage A of the production plan).

    py tests/test_crypto.py

WHY THIS FILE EXISTS

Three ways a secret used to leave its box, each quiet:
  - off Windows, crypto.encrypt() returned the plaintext unchanged, so the "encrypted"
    root key and key store on a Linux host were plaintext with a flag on them;
  - get_api_key() fell back to the plaintext "API Key.txt" files beside the books;
  - the test runner copied those .txt files into every run root, so the plaintext copies
    (not the encrypted store) were what actually ran the engine.
Each test below fails if one of those comes back. The "off Windows" tests load a fresh
copy of crypto.py exactly as a non-Windows runtime would (os.name != "nt" at import),
so they run on the Windows dev machine too. Every key value here is a fake; none is
printed.
"""
import base64
import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from backend.pepper.governance import crypto            # noqa: E402

CRYPTO_PY = os.path.join(ROOT, "backend", "pepper", "governance", "crypto.py")
FAKE_KEY = "sk-test-" + "0123456789abcdef" * 2          # not a real credential


def _load_as_non_windows():
    """A fresh copy of crypto.py as a Linux/macOS runtime would import it. os.name is
    swapped only while the module body runs; the real module is untouched."""
    spec = importlib.util.spec_from_file_location("_crypto_non_windows", CRYPTO_PY)
    mod = importlib.util.module_from_spec(spec)
    saved = os.name
    os.name = "posix"
    try:
        spec.loader.exec_module(mod)
    finally:
        os.name = saved
    return mod


@contextlib.contextmanager
def _no_env_key():
    saved = os.environ.pop("PEPPER_HMAC_KEY", None)
    try:
        yield
    finally:
        if saved is not None:
            os.environ["PEPPER_HMAC_KEY"] = saved
        else:
            os.environ.pop("PEPPER_HMAC_KEY", None)


def _tmp():
    return tempfile.mkdtemp(prefix="pepper_crypto_test_")


# ---- 1. FAIL CLOSED off Windows ---------------------------------------------------

def t_non_windows_encrypt_refuses_instead_of_passing_plaintext():
    m = _load_as_non_windows()
    for fn in (m.encrypt, m.decrypt):
        try:
            out = fn(b"secret bytes")
        except m.KeyUnavailableError as e:
            assert "PEPPER_HMAC_KEY" in str(e), "the error must name the remedy"
            assert isinstance(e, m.EncryptionUnavailableError)
            continue
        raise AssertionError("%s returned %s instead of refusing"
                             % (fn.__name__, "the plaintext" if out == b"secret bytes" else "bytes"))
    assert not m.dpapi_available(), "a non-Windows runtime reports DPAPI"


def t_non_windows_never_writes_a_plaintext_root_key():
    m = _load_as_non_windows()
    root = _tmp()
    try:
        with _no_env_key():
            try:
                m.load_secret_strict(root)
                raise AssertionError("a root key was created with no way to protect it")
            except m.KeyUnavailableError as e:
                assert "PEPPER_HMAC_KEY" in str(e)
        assert not os.path.exists(os.path.join(root, ".pepper.secret")), \
            "no .pepper.secret may be written (not even an empty one)"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def t_non_windows_does_not_read_a_plaintext_root_key_file():
    m = _load_as_non_windows()
    root = _tmp()
    try:
        with open(os.path.join(root, ".pepper.secret"), "wb") as fh:
            fh.write(b"k" * 32)                          # legacy "plain-file" mode
        with _no_env_key():
            try:
                m.load_secret_strict(root)
                raise AssertionError("a plaintext root key file was accepted as the key")
            except m.KeyUnavailableError as e:
                assert "PEPPER_HMAC_KEY" in str(e)
        assert m.secret_mode(root) != "plain-file"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def t_non_windows_env_root_key_still_works():
    """The portable path is unchanged: PEPPER_HMAC_KEY wins, no encryption needed."""
    m = _load_as_non_windows()
    root = _tmp()
    saved = os.environ.get("PEPPER_HMAC_KEY")
    try:
        os.environ["PEPPER_HMAC_KEY"] = "ab" * 32
        assert m.load_secret_strict(root) == bytes.fromhex("ab" * 32)
        assert m.secret_mode(root) == "env"
    finally:
        if saved is None:
            os.environ.pop("PEPPER_HMAC_KEY", None)
        else:
            os.environ["PEPPER_HMAC_KEY"] = saved
        shutil.rmtree(root, ignore_errors=True)


def t_one_key_error_class_catches_both():
    """Callers (main.py) catch crypto.KeyUnavailableError; the new 'no backend' error
    must be caught by that same clause, so there must be exactly one base class."""
    assert issubclass(crypto.EncryptionUnavailableError, crypto.KeyUnavailableError)
    try:
        raise crypto.EncryptionUnavailableError("x")
    except crypto.KeyUnavailableError:
        pass
    with open(CRYPTO_PY, encoding="utf-8") as fh:
        src = fh.read()
    assert src.count("class KeyUnavailableError") == 1, "KeyUnavailableError defined twice"


def t_windows_dpapi_unchanged():
    if not crypto.dpapi_available():
        print("        (skipped: DPAPI is Windows-only)")
        return
    blob = crypto.encrypt(b"the pepper root key")
    assert blob.startswith(bytes.fromhex("01000000d08c9ddf")), "still a DPAPI blob"
    assert crypto.decrypt(blob) == b"the pepper root key"


# ---- 2. NO PLAINTEXT CREDENTIAL FALLBACK ------------------------------------------

def t_api_key_is_never_read_from_a_plaintext_file():
    root = _tmp()
    try:
        with open(os.path.join(root, "API Key.txt"), "w", encoding="utf-8") as fh:
            fh.write(FAKE_KEY)
        getattr(crypto, "_warned_plaintext", set()).discard("deepseek")   # warn afresh
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            got = crypto.get_api_key(root, "deepseek")
        assert got is None, "the plaintext .txt was read as a key"
        said = err.getvalue()
        assert "secure-keys" in said, "an unmigrated key must say so, with the remedy"
        assert FAKE_KEY not in said, "the warning must never carry the key"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def t_api_key_is_read_from_the_encrypted_store():
    if not crypto.dpapi_available():
        print("        (skipped: the store needs DPAPI here)")
        return
    root = _tmp()
    try:
        with open(os.path.join(root, "API Key.txt"), "w", encoding="utf-8") as fh:
            fh.write(FAKE_KEY)
        assert crypto.secure_keys(root) == ["deepseek"]
        os.remove(os.path.join(root, "API Key.txt"))     # the store alone must suffice
        with open(os.path.join(root, ".pepper.keys"), encoding="utf-8") as fh:
            raw = fh.read()
        assert FAKE_KEY not in raw and FAKE_KEY.encode() not in base64.b64decode(
            json.loads(raw)["deepseek"]["blob"]), "the store holds ciphertext only"
        assert crypto.get_api_key(root, "deepseek") == FAKE_KEY
    finally:
        shutil.rmtree(root, ignore_errors=True)


def t_non_windows_store_is_not_read_as_plaintext():
    """A store whose 'blob' is really base64 plaintext (what secure_keys wrote off
    Windows before) must not hand the key back."""
    m = _load_as_non_windows()
    root = _tmp()
    try:
        with open(os.path.join(root, ".pepper.keys"), "w", encoding="utf-8") as fh:
            json.dump({"deepseek": {"dpapi": False,
                                    "blob": base64.b64encode(FAKE_KEY.encode()).decode()}}, fh)
        try:
            got = m.get_api_key(root, "deepseek")
        except m.KeyUnavailableError:
            return
        assert got != FAKE_KEY, "a plaintext 'store' was read as encrypted"
    finally:
        shutil.rmtree(root, ignore_errors=True)


# ---- 3. THE RUNNER COPIES NO PLAINTEXT KEYS ---------------------------------------

def t_runner_gives_run_roots_the_store_not_the_txt_files():
    import testdata_run as T
    src, run_dir = _tmp(), _tmp()
    saved = T.ROOT
    try:
        os.makedirs(os.path.join(src, "the_mind"))
        for name, body in (("pepper.config.json", "{}"), ("API Key.txt", FAKE_KEY),
                           ("Open AI Key.txt", FAKE_KEY), ("Open Router API.txt", FAKE_KEY),
                           (".pepper.keys", "{}")):
            with open(os.path.join(src, name), "w", encoding="utf-8") as fh:
                fh.write(body)
        T.ROOT = src
        troot = T.build_test_root(run_dir, "acme")
        held = set(os.listdir(troot))
        leaked = [n for n in held if n.lower().endswith(".txt")]
        assert not leaked, "plaintext key files copied into the run root: %s" % leaked
        assert ".pepper.keys" in held, "the run root must get the encrypted store"
        assert "pepper.config.json" in held
    finally:
        T.ROOT = saved
        shutil.rmtree(src, ignore_errors=True)
        shutil.rmtree(run_dir, ignore_errors=True)


# ---- 4. PREFLIGHT FAILS WHILE A PLAINTEXT KEY FILE EXISTS -------------------------

def t_preflight_fails_on_plaintext_key_files_and_names_folders_only():
    import preflight as PF
    top = _tmp()
    saved = (PF.ROOT, list(PF.results), list(PF.lines))
    try:
        nested = os.path.join(top, "Demo", "Testing Result", "run1", "_root", "acme")
        os.makedirs(nested)
        os.makedirs(os.path.join(top, ".git"))
        for d, n in ((top, "API Key.txt"), (nested, "Open Router API.txt"),
                     (nested, "WhatsApp Token.txt"), (os.path.join(top, ".git"), "API Key.txt")):
            with open(os.path.join(d, n), "w", encoding="utf-8") as fh:
                fh.write(FAKE_KEY)
        with open(os.path.join(top, "notes.txt"), "w", encoding="utf-8") as fh:
            fh.write("not a key")
        found = PF.find_plaintext_keys(top)
        assert sum(found.values()) == 3, found            # .git excluded, notes.txt ignored
        assert found.get(".") == 1 and found.get(os.path.relpath(nested, top)) == 2
        PF.ROOT = top
        del PF.results[:], PF.lines[:]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            PF.check_plaintext_keys()
        assert [r for r in PF.results if r[0] == "FAIL" and "plaintext key" in r[2]], \
            "preflight must FAIL while plaintext key files exist"
        assert FAKE_KEY not in out.getvalue() + "\n".join(PF.lines), "contents never shown"
        assert "3 file(s) in 2 folder(s)" in out.getvalue()
        for f in os.listdir(top):                        # all clean -> PASS
            if f.endswith(".txt"):
                os.remove(os.path.join(top, f))
        shutil.rmtree(os.path.join(top, "Demo"))
        del PF.results[:]
        with contextlib.redirect_stdout(io.StringIO()):
            PF.check_plaintext_keys()
        assert PF.results and PF.results[-1][0] == "PASS"
    finally:
        PF.ROOT = saved[0]
        PF.results[:] = saved[1]
        PF.lines[:] = saved[2]
        shutil.rmtree(top, ignore_errors=True)


TESTS = [v for k, v in sorted(globals().items()) if k.startswith("t_") and callable(v)]

if __name__ == "__main__":
    failed = 0
    for t in TESTS:
        try:
            t()
            print("  PASS  %s" % t.__name__)
        except Exception as e:
            failed += 1
            print("  FAIL  %s - %s: %s" % (t.__name__, type(e).__name__, str(e)[:170]))
    print("\n%d/%d passed" % (len(TESTS) - failed, len(TESTS)))
    raise SystemExit(1 if failed else 0)
