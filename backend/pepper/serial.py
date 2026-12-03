"""MONEY OVER A WIRE — the one place a Decimal becomes text.

THE RULE, AND IT IS NOT NEGOTIABLE

    Decimal -> string. NEVER float.

`json.dumps(Decimal("0.10"))` raises, so every module that needed JSON reached for
`default=str` locally — five places at last count, each an independent decision. That is
survivable while the only readers are our own files. It stops being survivable the moment
an API serialises a balance, because the obvious fix for a raising Decimal is `float(x)`,
and `float(Decimal("0.1")) + float(Decimal("0.2")) == 0.30000000000000004`. A penny lost
that way is lost silently, in a system whose entire claim is that the books tie.

So the conversion lives here, once, and it produces a STRING. A JSON number cannot hold
2 decimal places reliably; a string can, exactly, and the client parses it into whatever
decimal type it has. Every API response goes through `jsonable`.

WHAT ELSE IT HANDLES

The engine's read methods return plain Python, but not all of it is JSON: `date` objects
from the schedules, tuples from `verify()` and `t_accounts()`, sets from the reachability
checks. Those convert to the obvious thing. Anything genuinely unknown raises rather than
being coerced through `str()` — a silent `str()` on an unexpected object is how a Card or
an Event ends up in an API response as `<Card object at 0x...>`.
"""
import datetime
import decimal

_PRIMITIVES = (str, int, bool, type(None))


def jsonable(obj):
    """Recursively convert engine output into JSON-safe Python.

    Decimal -> str (exact, 2dp preserved), date/datetime -> ISO, tuple/set -> list,
    dict keys -> str. Raises TypeError on anything it does not recognise, because a
    guess here becomes a wrong number on a screen."""
    if isinstance(obj, _PRIMITIVES):
        return obj
    if isinstance(obj, decimal.Decimal):
        # str(), not float(). The whole point of the module.
        return str(obj)
    if isinstance(obj, float):
        # A float that reaches here is already a bug upstream — money must never have
        # been a float — but refusing it outright would break legitimate non-money floats
        # (a ratio, a rate). It passes through, and the linting of money paths is done by
        # the ledger, which only accepts Decimal.
        return obj
    if isinstance(obj, (datetime.date, datetime.datetime)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [jsonable(v) for v in obj]
    if isinstance(obj, (set, frozenset)):
        return sorted(jsonable(v) for v in obj)
    if isinstance(obj, bytes):
        return obj.decode("utf-8", "replace")
    raise TypeError(
        "%s is not JSON-safe and has no declared conversion. Add one here rather than "
        "letting str() guess — an object stringified into an API response is a defect "
        "the client cannot detect." % type(obj).__name__)


def dumps(obj, **kw):
    """json.dumps over `jsonable`. Use this, not json.dumps, for anything outbound."""
    import json
    kw.setdefault("ensure_ascii", False)
    return json.dumps(jsonable(obj), **kw)


def write_json(path, value, **kw):
    """Write a state file so a concurrent reader NEVER sees half of it.

    `open(path, "w")` truncates in place and fills the file back up over the following
    milliseconds. That is invisible while the engine is the only process touching its own
    books — and the moment the dashboard reads a run that is still going, every one of these
    files is a race. The symptom was a JSONDecodeError whose position moved on every request
    (char 593196, then 830516, then 1305058: three different partial writes of the same
    file), and then an endpoint that dropped the connection outright while a 1.1 MB contract
    registry was being rewritten under it.

    Write beside it, flush, then rename. `os.replace` is atomic on POSIX and on Windows, so
    a reader opening the path gets the whole previous file or the whole new one and there is
    no third possibility. The temp file sits in the SAME directory because a rename across
    filesystems is a copy, and a copy is exactly the torn write being avoided.

    This changes durability, not content: same bytes, same order, same callers."""
    import json
    import os
    tmp = "%s.%d.tmp" % (path, os.getpid())
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(value, fh, **kw)
        fh.flush()
        os.fsync(fh.fileno())
    # WINDOWS REFUSES THE RENAME WHILE ANOTHER PROCESS HAS THE FILE OPEN.
    #
    # `os.replace` is atomic on both platforms, but on Windows it raises WinError 5 if a
    # reader holds a handle — and the first run with this helper died exactly there: the
    # dashboard was reading `revenue_contracts.json` at the instant the engine rewrote it,
    # the processor sync raised, no contracts were captured, and 482 charges parked. A fix
    # that trades a torn READ for a failed WRITE is not a fix.
    #
    # The handle is released in milliseconds, so a short retry clears it. If it never does,
    # the write still happens — degraded to the old truncate-in-place, because a stale
    # ledger is a worse outcome than a reader that has to try again.
    import time
    for attempt in range(6):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 5:
                break
            time.sleep(0.05 * (attempt + 1))
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(value, fh, **kw)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
