"""How long one row may spend waiting on a model, and when to stop asking.

WHAT HAPPENED WITHOUT THIS

On 14 September a five-entity run reached 15,144 decisions in 43 minutes and then
produced THIRTEEN in the next 45. It was not hung: 0.7s of CPU over 20s, working set
growing, `errors.log` empty at 0 bytes. It was blocked on a socket, and the arithmetic of
why is worth writing down, because nothing in the system was broken:

    urlopen(..., timeout=120)            one attempt
    primary -> one retry                 240s per call site
    several LLM-consulting stages a row  4 stages -> 960s, 8 -> 1,920s

The two longest gaps measured were 865s and 1,815s. For ONE ROW. Nobody chose that; it
is the product of a per-call timeout, a retry, and a row that asks more than one
question. No single number in that chain looks unreasonable, which is exactly why the
limit has to be on the TOTAL and not on the parts.

THREE MECHANISMS, DOING THREE DIFFERENT JOBS

  RowBudget       a wall clock shared by every call on one row. Attempts get the time
                  that is LEFT, not a fresh 120s each, so a row cannot cost more than its
                  budget however many stages it has.
  CircuitBreaker  after repeated failures the provider is presumed down and calls stop
                  being made at all. Without it, every row pays the full budget
                  discovering the same outage, and 2,318 rows x 90s is a run that never
                  finishes for a reason that was known by row three.
  stages          every attempt records start, finish, retry, timeout, fallback. The 14
                  September diagnosis had to be inferred from gaps between unrelated
                  timestamps; it should have been a log line.

WHAT THIS IS NOT

It is not a way to make answers cheaper or a licence to accept worse ones. A row whose
budget runs out is UNRESOLVED and says so, in those words - it has not been judged and
must not be recorded as though it had. The local model is not the safety net either: it
is optional, it meets the same evidence bar as anything else, and a run must survive an
outage whether or not one is installed.
"""
import threading
import time


class BudgetExhausted(Exception):
    """The row spent its wall clock. Not an error in the row - an absence of an answer."""


class ProviderDown(Exception):
    """The breaker is open. No call was attempted, so nothing was learned about this row."""


class RowBudget:
    """A wall clock shared by every model call on one row."""

    def __init__(self, seconds, key=""):
        self.seconds = float(seconds)
        self.key = key
        self.started = time.time()
        self.spent_calls = 0

    def remaining(self):
        return max(0.0, self.seconds - (time.time() - self.started))

    def exhausted(self):
        return self.remaining() <= 0.0

    def slice_for(self, want):
        """The timeout this attempt may have: what it wants, or what is left, whichever
        is smaller. Returns 0 when there is nothing left, and the caller must not dial."""
        return max(0.0, min(float(want), self.remaining()))


class CircuitBreaker:
    """Closed -> (failures) -> open -> (cooldown) -> half-open -> closed or open again.

    Counts CONSECUTIVE failures: one timeout in an otherwise healthy hour is weather, six
    in a row is an outage. Half-open lets exactly one call through, so recovery costs one
    attempt rather than a thundering herd of them.
    """

    CLOSED, OPEN, HALF = "closed", "open", "half-open"

    def __init__(self, threshold=5, cooldown=120.0, name="provider"):
        self.threshold = int(threshold)
        self.cooldown = float(cooldown)
        self.name = name
        self._fails = 0
        self._opened_at = 0.0
        self._state = self.CLOSED
        self._lock = threading.Lock()
        self.trips = 0

    @property
    def state(self):
        with self._lock:
            return self._resolve()

    def _resolve(self):
        if self._state == self.OPEN and \
                (time.time() - self._opened_at) >= self.cooldown:
            self._state = self.HALF
        return self._state

    def allow(self):
        """May a call be attempted? Open means no, and that is an answer, not a failure."""
        with self._lock:
            return self._resolve() != self.OPEN

    def record_success(self):
        with self._lock:
            self._fails = 0
            self._state = self.CLOSED

    def record_failure(self):
        with self._lock:
            self._fails += 1
            # A FAILURE WHILE HALF-OPEN RE-OPENS IMMEDIATELY. The probe was the test; it
            # failed; waiting out another full cooldown is the whole point of the probe.
            if self._state == self.HALF or self._fails >= self.threshold:
                if self._state != self.OPEN:
                    self.trips += 1
                self._state = self.OPEN
                self._opened_at = time.time()

    def cooling_for(self):
        with self._lock:
            if self._resolve() != self.OPEN:
                return 0.0
            return max(0.0, self.cooldown - (time.time() - self._opened_at))


class StageLog:
    """Every attempt, with its outcome. Bounded, because this runs for hours.

    The 14 September stall had to be reconstructed from gaps between timestamps in
    unrelated files, and the conclusion - "consistent with waiting" - was as far as the
    evidence went. It could not say WHICH call waited. This says which call waited.
    """

    def __init__(self, limit=5000):
        self.limit = int(limit)
        self.rows = []
        self.totals = {"attempts": 0, "timeouts": 0, "retries": 0, "fallbacks": 0,
                       "refused_open": 0, "budget_exhausted": 0, "seconds": 0.0}

    def record(self, task, provider, outcome, seconds, attempt=1, row="", detail=""):
        self.totals["attempts"] += 1
        self.totals["seconds"] += float(seconds)
        if outcome in self.totals:
            self.totals[outcome] += 1
        if attempt > 1:
            self.totals["retries"] += 1
        self.rows.append({"row": row, "task": task, "provider": provider,
                          "attempt": attempt, "outcome": outcome,
                          "seconds": round(float(seconds), 2),
                          "detail": str(detail)[:200],
                          "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
        if len(self.rows) > self.limit:
            # KEEP THE TAIL. A stall is diagnosed from what happened last.
            del self.rows[:len(self.rows) - self.limit]

    def slowest(self, n=10):
        return sorted(self.rows, key=lambda r: -r["seconds"])[:n]

    def summary(self):
        out = dict(self.totals)
        out["seconds"] = round(out["seconds"], 1)
        return out
