# Pepper — the app

The working SaaS front end. Not a mockup: it is served by the engine and every
figure on it is calculated by the engine.

## Run it

```
frontend-display\run.cmd
```

That starts the read API on `http://127.0.0.1:8790` and opens the browser. The
same server hands out this folder's `index.html` **and** the `/api/...` JSON, so
the page is same-origin and fetches without any CORS setup.

```
run.cmd                  read-only — answers cannot post to the ledger
run.cmd --writes         answers post through resolve_suspense
run.cmd 8790 --writes    pick the port
run.cmd --root DIR       point at another tenant root
```

Equivalent long form: `py backend/pepper/main.py api [port] [--root DIR] [--writes]`.

## It updates while a run is going

Open it, start a run, and leave the tab there — nothing needs reloading.

* The page polls every 5 seconds and redraws.
* The server re-reads `books/` on every request, and rebuilds the engine whenever
  those files change on disk (a stat-based fingerprint). A run in progress moves
  the files; the next poll picks the new state up.
* A hidden tab is not polled — browsers throttle background timers and there is
  no point asking. It catches up the moment you look at it again.

So the sequence that matters works: **start the app, start the run, watch it fill.**

## Where the numbers come from

Nothing here computes a balance. The page draws; the engine calculates.

| Screen | Endpoint | Engine |
|---|---|---|
| KPI cards | `/api/snapshot` | `Dashboard.snapshot()` — the five calculators |
| Sparklines | `/api/series` | `Dashboard.series()` — monthly buckets |
| Spotlight | `/api/spotlight` | `Dashboard.baseline()` — the immune system's statistic, per series per period |
| P&L | `/api/statements` | `presentation.statutory_pnl()` — IAS 1.103 by function |
| Balance sheet | `/api/statements` | `ledger/ias1.py` — each line cites its paragraph |
| Inbox | `/api/inbox` | `closing.inbox()` — questions with their whitelist inline |
| Answers | `POST /api/answer` | `resolve_suspense()` — the same resolver WhatsApp uses |

Money crosses the wire as exact strings via `serial.jsonable`. The browser parses
a number only to position a mark on a chart, never to display a figure.

## Two deliberate limits

**Writes are off by default.** `POST /api/answer` posts to the ledger, so it needs
`--writes`. Without it the Inbox still works and hands you the `resolve` commands
to run yourself; the banner says so plainly rather than looking like it saved.

**127.0.0.1 only.** No auth, same posture as the Connect surface. TLS and auth
belong at a reverse proxy before this is reachable from anywhere else.

## Still to wire

* **Three-month P&L comparison.** The columns are built; the figures need a
  period-scoped `statutory_pnl(ledger, start, end)` in the engine. Deriving one in
  the browser would be a second set of books, which `dashboard.py` warns against.
* **Downloads** is still a placeholder.
