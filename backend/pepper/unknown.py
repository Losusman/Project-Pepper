"""UNKNOWN — the value that means "I could not determine this", and cannot be mistaken
for an answer.

THE BUG CLASS THIS CLOSES
Pepper's third recurring failure is the PLAUSIBLE DEFAULT: a component that cannot do
its job returns a well-formed WRONG answer instead of an error, and everything
downstream treats it as fact. Shipped instances:

    deepseek_function   returns ("administrative", "refiner unavailable") when the LLM
                        is unreachable. "administrative" is a real IAS 1 function, so
                        the cost posts to the wrong caption and the shadow harness even
                        scored it as the MODEL's wrong answer rather than as no answer.
    _INVNO              matched the word "illustration" — a well-formed reference that
                        then COLLIDED as two decisions' `ref`, making them
                        indistinguishable when reversing.
    capture_draft       falls back to date.today() for a missing invoice date, posting
                        real cost into whatever period the import happened to run in.
    OCR (proposed)      an empty extraction becomes an invoice with no total, which the
                        materiality gate then auto-posts under the review threshold.

The common shape: `""`, `None` and a plausible string are all indistinguishable from a
determined answer once they are one field in a dict. The fix is not more checking —
checking is what failed four times. It is to make "I don't know" a DIFFERENT TYPE, so
the distinction survives being passed around, serialised and compared.

HOW IT BEHAVES, and why each choice
    falsy               `if not total:` keeps working at every existing callsite
    == only itself      UNKNOWN != "administrative", and never equals a real value
    repr is loud        "UNKNOWN(no refiner)" in a log or a JSON blob is unmissable
    carries its reason  the WHY travels with the absence, so a park can explain itself
    refuses arithmetic  Decimal(UNKNOWN) raises rather than silently becoming 0

DELIBERATELY NOT a None replacement. None still means "this field was not asked for".
UNKNOWN means "this field WAS asked for and could not be answered" — the difference
between a question nobody put and a question nobody could answer.
"""


class Unknown:
    """A singleton-ish absence that carries its reason. Falsy, loud, and unusable as a
    value — any attempt to treat it AS an answer raises."""

    __slots__ = ("reason",)

    def __init__(self, reason=""):
        self.reason = str(reason)[:120]

    def __bool__(self):
        return False

    def __eq__(self, other):
        return isinstance(other, Unknown)

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash("__pepper_unknown__")

    def __repr__(self):
        return "UNKNOWN(%s)" % self.reason if self.reason else "UNKNOWN"

    __str__ = __repr__

    # An absence must never silently become a number, a date or a concatenation.
    def _refuse(self, *_a, **_k):
        raise TypeError(
            "UNKNOWN reached a computation (%s). Something could not be determined and "
            "the caller used it anyway — park the item or ask, never compute." % self.reason)

    __add__ = __radd__ = __sub__ = __rsub__ = _refuse
    __mul__ = __rmul__ = __truediv__ = __rtruediv__ = _refuse
    __float__ = __int__ = __index__ = _refuse


UNKNOWN = Unknown()


def unknown(reason=""):
    """An absence that says why. `UNKNOWN` itself is the reasonless singleton."""
    return Unknown(reason) if reason else UNKNOWN


def is_unknown(v):
    return isinstance(v, Unknown)


def drop_unknown(d):
    """A dict with every undetermined field REMOVED — for the boundary where a record
    is persisted. Absence must be absence in the store, not the string "UNKNOWN"."""
    return {k: v for k, v in (d or {}).items() if not is_unknown(v)}


def reasons(d):
    """{field: why} for everything that could not be determined — what a parked item
    should tell a human."""
    return {k: v.reason for k, v in (d or {}).items() if is_unknown(v)}
