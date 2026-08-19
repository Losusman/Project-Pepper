"""GATEWAY — the suspense queue, asked out loud in a terminal.

    py tools/gateway.py                    ask everything open, 30s per question
    py tools/gateway.py --limit 10         only the first ten
    py tools/gateway.py --seconds 60       a longer window
    py tools/gateway.py --dry-run          interpret and show, post nothing
    py tools/gateway.py --material 500     only items at or above this amount
    py tools/gateway.py --root <dir>       a different set of books

WHAT THIS IS FOR

Suspense is where Pepper puts what it will not guess. Reading that queue as a JSON file
tells you the engine parked something; it does not tell you whether the QUESTION was
answerable, whether a person's ordinary sentence gets understood, or whether the answer
actually lands in the books. This asks the question, takes an English reply, runs it
through the same clerk WhatsApp would, and posts the result — so the whole path is
exercised end to end rather than in pieces.

THE CLERK PROPOSES; IT NEVER POSTS

`interpret_reply` returns a CANDIDATE. Its own docstring is explicit that the caller must
route it through confirmation, and that contract exists because the model used to name the
accounting answer itself. So every answer here is shown back — the event, and why the
clerk read it that way — and nothing reaches the ledger until the human confirms. A
timeout at the confirmation step is a NO.

TIME-BOUNDED, AND THE TIMEOUT IS NOT AN ANSWER

No reply inside the window skips the item and leaves it open. Five consecutive skips end
the session, on the reasoning that somebody has walked away and a resolver talking to an
empty room should stop rather than march through a hundred items recording silence. The
counter resets on any real answer, so a pause in the middle of a long queue is not
punished.

Skipping is not a decision and is never recorded as one. The item stays exactly as it was.

IT WRITES TO THE LIVE BOOKS

Confirmed answers post through `resolve_suspense`, attributed and hash-chained like
everything else. `--dry-run` interprets and shows without posting, which is the right mode
for testing the clerk itself.
"""
import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

SKIP_LIMIT = 5              # consecutive silences before the session ends


def timed_input(prompt, seconds):
    """Read a line, or return None when the window closes.

    Windows has no select() on stdin, so the keyboard is polled. The cost is having to
    handle the line editing that a terminal would normally do for us — backspace and
    Ctrl-C — which is worth it to keep a hard time bound on an unattended session."""
    sys.stdout.write(prompt)
    sys.stdout.flush()
    started, buf = time.time(), ""
    try:
        import msvcrt
    except ImportError:
        import select
        ready, _, _ = select.select([sys.stdin], [], [], seconds)
        if not ready:
            sys.stdout.write("\n")
            return None
        return sys.stdin.readline().rstrip("\n")
    while True:
        if msvcrt.kbhit():
            ch = msvcrt.getwch()
            if ch in ("\r", "\n"):
                sys.stdout.write("\n")
                return buf
            if ch == "\x03":
                raise KeyboardInterrupt
            if ch in ("\b", "\x7f"):
                if buf:
                    buf = buf[:-1]
                    sys.stdout.write("\b \b")
                    sys.stdout.flush()
                continue
            buf += ch
            sys.stdout.write(ch)
            sys.stdout.flush()
        if time.time() - started > seconds:
            sys.stdout.write("   (no reply — skipped)\n")
            return None
        time.sleep(0.02)


def options_for(pepper, item):
    """What this item could legitimately be — the whitelist the clerk maps INTO.

    Two sources. The event registry supplies the ordinary answers for the direction, and
    the disposal hint supplies `disposal:<asset_id>` for each asset on the register that
    an auction or remarketing receipt could plausibly be. Without the second, an auction
    receipt has no answer a person could give that means "we sold the van"."""
    inflow = str(item.get("amount", "0")).lstrip("-") == str(item.get("amount", "0"))
    direction = "inflow" if inflow else "outflow"
    opts = []
    for e in getattr(pepper, "registry", []):
        posting = getattr(e, "posting", None) or {}
        if direction in posting and e.name not in opts:
            opts.append(e.name)
    for c in (item.get("disposal_hint") or {}).get("candidates", []):
        opts.append("disposal:" + c["asset_id"])
    return opts, direction


def show(n, total, bank_id, item):
    print()
    print("=" * 74)
    print("  [%d/%d]  %s   %s" % (n, total, item.get("date", ""), item.get("amount", "")))
    print("  %s" % item.get("desc", "")[:70])
    print("-" * 74)
    hint = item.get("disposal_hint")
    if hint:
        print("  %s paid IN — that is where assets get sold." % hint["matched"].upper())
        for c in hint["candidates"][:4]:
            print("     disposal:%-10s %-28s carrying %s"
                  % (c["asset_id"], c["description"][:28], c["carrying_value"]))
    print("  %s" % item.get("ask", "What economic event was this?"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=30)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--material", type=float, default=0.0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--root", default=ROOT, help="books to work on (default: the live root)")
    args = ap.parse_args()

    from backend.pepper.orchestrator.pipeline import Pepper
    from backend.pepper.messaging import evidence as ev
    p = Pepper(args.root)

    queue = [(k, v) for k, v in p.suspense.items() if v.get("state") == "open"]
    if args.material:
        queue = [(k, v) for k, v in queue
                 if abs(float(v.get("amount", 0))) >= args.material]
    queue.sort(key=lambda kv: -abs(float(kv[1].get("amount", 0))))
    if args.limit:
        queue = queue[:args.limit]

    print("=" * 74)
    print("PEPPER GATEWAY — %d open suspense item(s), %ds per question%s"
          % (len(queue), args.seconds, "   [DRY RUN — nothing posts]" if args.dry_run else ""))
    print("Answer in plain English. Enter alone skips. %d silences in a row ends it."
          % SKIP_LIMIT)
    if not queue:
        print("\nNothing parked. The books have no open questions.")
        return 0

    answered = skipped = posted = unsure = 0
    run = 0
    for n, (bank_id, item) in enumerate(queue, 1):
        show(n, len(queue), bank_id, item)
        opts, direction = options_for(p, item)
        text = timed_input("  > ", args.seconds)
        if text is None or not text.strip():
            skipped += 1
            run += 1
            if run >= SKIP_LIMIT:
                print("\n  %d questions in a row unanswered — ending the session." % run)
                print("  Nothing was recorded for them; every item is still open.")
                break
            continue
        run = 0                                     # a real answer resets the patience
        answered += 1

        question = {"options": opts, "direction": direction,
                    "amount": item.get("amount"), "desc": item.get("desc"),
                    "bank_id": bank_id}
        # A LITERAL OPTION IS THE OWNER'S OWN WORDS, not something to interpret. Typing
        # "disposal:VAN1" is unambiguous and sending it to a model could only lose that.
        if text.strip() in opts:
            choice, why = text.strip(), "typed exactly"
        else:
            choice, why = ev.interpret_reply(p, question, text.strip())
        print("     clerk reads this as: %s   (%s)" % (choice, why))
        if choice == "UNSURE" or not choice:
            unsure += 1
            print("     left open — an unread answer is not an answer.")
            continue

        if args.dry_run:
            print("     [dry run] would post %s" % choice)
            continue
        ok = timed_input("     post this? [y/N] ", min(args.seconds, 20))
        if not ok or ok.strip().lower() not in ("y", "yes"):
            print("     not posted — the item stays open.")
            continue
        try:
            p.resolve_suspense(bank_id, choice)
            posted += 1
            print("     POSTED.")
        except Exception as exc:
            print("     REFUSED by the engine: %s: %s" % (type(exc).__name__, exc))

    print()
    print("=" * 74)
    print("  answered %d   posted %d   unsure %d   skipped %d   still open %d"
          % (answered, posted, unsure, skipped,
             len([1 for v in p.suspense.values() if v.get("state") == "open"])))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\ninterrupted — nothing further was posted.")
        sys.exit(130)
