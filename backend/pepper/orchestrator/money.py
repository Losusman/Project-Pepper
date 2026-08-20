"""The primitives every part of the orchestrator shares.

Extracted so the mixins can use them without importing back from `pipeline`, which would
be a cycle. Two functions and a constant — small enough that the extraction costs nothing
and precise enough that having two copies would eventually cost something."""
from decimal import Decimal, ROUND_HALF_UP

ZERO = Decimal("0.00")


def money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)



def _month_after(start, n):
    """The same day-of-month, n months on — how a lease charges interest."""
    y, m = int(str(start)[:4]), int(str(start)[5:7])
    d = str(start)[8:10] or "01"
    total = (m - 1) + int(n)
    y2, m2 = y + total // 12, total % 12 + 1
    day = min(int(d), 28)                 # never roll into the next month
    return "%04d-%02d-%02d" % (y2, m2, day)
