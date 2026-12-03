# -*- coding: utf-8 -*-
"""What the engine is actually doing, while it does it.

    py tools/watch_live.py              one panel, then exit
    py tools/watch_live.py --every 20   redraw every 20 seconds until the run ends
    py tools/watch_live.py --run <dir>  a specific run instead of the newest

WHY THIS EXISTS, AND WHY IT IS NOT THE OTHER WATCHER

`run_watch.py` answers "is it alive and how far has it got". That is the right question
while you are waiting for a run to finish, and it is the wrong one while you are trying
to find out whether the engine is any good. A line of journal counts cannot tell you that
a class of transaction is being understood rather than parked, or that the reasoning is
reaching IFRS 15 and never IFRS 16, or that everything posting is posting on the weakest
evidence the tier will accept.

So this reads the same books and asks five different questions:

  1  WHAT IT IS SEEING     which economic events it is finding, and what it does with them
  2  WHAT PARKED, AND WHY  the REASON, not the count - and who can actually fix each one
  3  IFRS REACH            which standards it is reasoning in, and how deep
  4  BANK EVENTS           the class that used to park entirely, tracked on its own
  5  HEALTH & TRAJECTORY   the instruments, and the failure modes that have bitten before

EVERY NUMBER HERE IS READ FROM THE BOOKS, NEVER COMPUTED BY THIS FILE. A watcher that
derives its own figures is a second implementation of the engine that nobody tests, and
when the two disagree the pretty one wins. Where a file is missing or half-written this
says so; it never renders absence as a zero. That rule is the whole reason the six
`.catch(() => null)` fetches in the dashboard are a known defect rather than a style
quibble - a failed request there draws as 0 and reads as "nothing wrong".
"""
import argparse
import collections
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = (os.environ.get("PEPPER_RESULTS") or os.path.join(ROOT, "Demo", "Testing Result"))  # backend/pepper/results.py

# What each park reason means for the person reading the queue. The codes come from
# recognition/park_reason.py; this is only how they are SHOWN.
WHO_FIXES = {
    "unidentified": ("a person", "nobody can say what this is"),
    "named_fact_required": ("a person", "one stated fact is missing"),
    "sources_conflict": ("a person, urgently", "two sources disagree"),
    "evidence_below_bar": ("a witness", "identified, short of its own bar"),
    "recurrence_insufficient": ("time", "young standing charge"),
    "balance_history_short": ("more statement", "period not covered by history"),
    "provider_unavailable": ("a retry", "never judged - a service was down"),
    "budget_exhausted": ("a retry", "never judged - ran out of time"),
}

BANK_EVENTS = ("BANK_FEE", "INTEREST_EARNED", "INTEREST_CHARGED",
               "OVERDRAFT_INTEREST", "OVERDRAFT_FEE")


# ─────────────────────────────────────────────────────────────────────────────
# reading, defensively: these files are being written while we read them
# ─────────────────────────────────────────────────────────────────────────────

def _json(path, default=None):
    """Returns (value, note). `note` is non-empty when the answer is not the file's
    content - missing, unreadable, half-written. Never silently returns a default."""
    if not os.path.exists(path):
        return default, "not written yet"
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh), ""
    except ValueError:
        # a whole-file JSON caught mid-write. Real, and not an error worth stopping for.
        return default, "being written"
    except OSError as exc:
        return default, "unreadable (%s)" % type(exc).__name__


def _lines(path, limit=None):
    """JSONL, tolerant of a torn final line - the writer may be mid-append."""
    rows = []
    if not os.path.exists(path):
        return rows, "not written yet"
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue          # the tail, still being written
    except OSError as exc:
        return rows, "unreadable (%s)" % type(exc).__name__
    if limit:
        rows = rows[-limit:]
    return rows, ""


def newest_run():
    best, best_m = None, -1
    try:
        for name in os.listdir(OUT):
            d = os.path.join(OUT, name)
            if os.path.isdir(d) and os.stat(d).st_mtime > best_m:
                best, best_m = d, os.stat(d).st_mtime
    except OSError:
        pass
    return best


def entities(run_dir):
    """(entity_id, books_dir) for each company in the run, in run order."""
    reg, _ = _json(os.path.join(run_dir, "entities.json"), {})
    out = []
    for eid, rec in (reg.get("entities") or {}).items():
        root = os.path.join(run_dir, *(rec.get("root") or "").split("/"))
        out.append((eid, rec.get("name") or eid, os.path.join(root, "books")))
    return out


def _bar(n, top, width=18):
    if not top:
        return ""
    return "#" * max(1, int(round(width * n / float(top)))) if n else ""


# ─────────────────────────────────────────────────────────────────────────────
# the five questions
# ─────────────────────────────────────────────────────────────────────────────

def seeing(decisions):
    """1. WHICH ECONOMIC EVENTS, and what the engine did with each.

    A record with no `route` is not a routeless decision - it is an onboarding fact
    (`ACCOUNT_REGISTERED` and friends) sharing the same hash-chained log. Showing those
    as "(none)" invents a category of confused decisions that does not exist."""
    out = collections.Counter()
    for d in decisions:
        r = d.get("route")
        if not r:
            k = d.get("kind")
            r = ("onboarding: %s" % k.lower()) if k else "(no route, no kind)"
        out[r] += 1
    return out


def parked(books):
    """2. WHAT PARKED AND WHY. The reason codes are the point: a queue that cannot be
    sorted by who can fix an item is a queue nobody works through."""
    susp, note = _json(os.path.join(books, "suspense.json"), {})
    items = susp if isinstance(susp, list) else list((susp or {}).values())
    items = [i for i in items if isinstance(i, dict)]
    by_reason = collections.Counter(i.get("reason") or "(no reason recorded)"
                                    for i in items)
    value = 0.0
    for i in items:
        try:
            value += abs(float(i.get("amount") or 0))
        except (TypeError, ValueError):
            pass
    # THE DEFECT THIS REPLACED, kept on screen so a regression is visible immediately.
    # BOTH halves, because they fail separately: a row can name what it lacks in prose
    # and still carry no CODE, and then the queue cannot sort it. Six did exactly that -
    # identified purchases from BP and Halfords sitting among genuine mysteries - while
    # this line, checking only `missing`, reported "all parked rows name what they lack".
    naked = sum(1 for i in items if not i.get("missing") or not i.get("reason"))
    return by_reason, len(items), value, naked, note


def ifrs_reach(decisions):
    """3. WHICH STANDARDS IT IS REASONING IN - and only the ones that are standards.

    `FER EV-FEE`, `FER EV-UNKNOWN` and the rest are the FER event chain's own reference
    codes, not accounting standards. Counting them beside IFRS 15 makes the engine look
    like it reasons across fourteen standards when it reasons across five, and this
    panel exists to answer how deep the IFRS reasoning goes - so inflating that number
    is the one lie it must not tell.

    Counting standards is a crude proxy for depth and it is an honest one: an engine
    citing IFRS 15 three hundred times and IFRS 16 three times is not "doing IFRS", it is
    doing revenue with a lease footnote. The PARAGRAPH count is the better half of the
    signal - a standard reached through one paragraph is a lookup, through a dozen it is
    a judgement."""
    std, fer = collections.Counter(), collections.Counter()
    paras = collections.defaultdict(set)
    for d in decisions:
        name = (d.get("standard") or "").strip()
        if not name or name in ("-", "—"):
            continue
        if name.upper().startswith("FER "):
            fer[name] += 1
            continue
        std[name] += 1
        p = (d.get("paragraph") or "").strip()
        if p:
            paras[name].add(p[:60])
    return std, paras, fer


def bank_events(events):
    """4. THE CLASS THAT USED TO PARK ENTIRELY.

    107 of 107 bank charges once posted at CORROBORATED citing `merchant:none`, and later
    the whole class parked instead. Both were wrong in the same way - the tier was being
    decided by an absence. This tracks what the class actually earns now, and on what."""
    rows = [r for r in events if r.get("event") in BANK_EVENTS]
    by = collections.Counter((r.get("event"), r.get("status")) for r in rows)
    atoms = collections.Counter()
    for r in rows:
        for a in (r.get("evidence") or []):
            atoms[a] += 1
    ties = atoms.get("consistency:interest-ties", 0) + atoms.get("arith:interest-ties", 0)
    basis = ("bank-printed" if atoms.get("arith:interest-ties")
             else ("reconstructed" if atoms.get("consistency:interest-ties") else "-"))
    return by, atoms, ties, basis, len(rows)


def health(books, run_dir):
    """5. THE INSTRUMENTS, AND THE FAILURE MODES THAT HAVE BITTEN BEFORE."""
    h = {}
    stages, note = _json(os.path.join(books, "llm_stages.json"), None)
    if stages is None:
        h["llm"] = "no stage log yet" if not note else note
        h["llm_active"] = None
    elif stages.get("active") is False:
        # An unbudgeted run is allowed; an unbudgeted run that LOOKS budgeted is not.
        h["llm"] = "NOT BUDGETED - " + str(stages.get("why", ""))[:60]
        h["llm_active"] = False
    else:
        s = stages.get("summary") or {}
        h["llm_active"] = True
        h["llm"] = ("%d calls, %d timeouts, %d retries, %d refused by breaker"
                    % (s.get("attempts", 0), s.get("timeouts", 0),
                       s.get("retries", 0), s.get("refused_open", 0)))
        slow = (stages.get("slowest") or [{}])[0]
        if slow.get("seconds"):
            h["slowest"] = "%.1fs %s" % (slow["seconds"], slow.get("task", ""))
    gate, _ = _json(os.path.join(books, "period_gate.json"), {})
    h["mode"] = (gate or {}).get("mode", "?")
    h["open_periods"] = len((gate or {}).get("open_periods") or [])
    h["closed_through"] = (gate or {}).get("closed_through") or "nothing sealed"
    h["blockers"] = [b.get("blocker", "")[:64] for b in (gate or {}).get("blockers") or []]
    retry, _ = _json(os.path.join(books, "retry.json"), {})
    h["retry"] = len(retry or {})
    err = os.path.join(run_dir, "errors.log")
    h["errors"] = os.path.getsize(err) if os.path.exists(err) else None
    return h


# ─────────────────────────────────────────────────────────────────────────────
# the panel
# ─────────────────────────────────────────────────────────────────────────────

def state_of(run_dir):
    """running / finished / quiet - and never a death that was not observed.

    `run.json` IS NOT AN END MARKER. The runner refreshes reports as it goes, so the
    file appears after the first entity and is rewritten repeatedly - and a watcher that
    reads it as "done" quietly exits four entities early, which is exactly what this one
    did at 22:00 while the run carried on for another hour. The only honest end signal is
    that nothing has been written for a while AND the summary is present."""
    newest = 0
    for base, _dirs, files in os.walk(run_dir):
        for f in files:
            try:
                newest = max(newest, os.stat(os.path.join(base, f)).st_mtime)
            except OSError:
                pass
    idle = time.time() - newest if newest else 0
    done = os.path.exists(os.path.join(run_dir, "run.json"))
    if done and idle > 120:
        return "FINISHED"
    if idle > 900:
        return "QUIET %dm - nothing written; not the same as dead" % (idle // 60)
    return "RUNNING (last write %ds ago%s)" % (int(idle),
                                               ", summary refreshed" if done else "")


def panel(run_dir, width=94):
    name = os.path.basename(run_dir)
    # THE DIRECTORY MTIME IS NOT A START TIME - it moves every time anything inside is
    # written, so "up 0m11s" was being printed an hour into a run. The run's own name
    # carries the start.
    started = _started_from_name(os.path.basename(run_dir)) or os.stat(run_dir).st_mtime
    out = []
    out.append("=" * width)
    out.append("PEPPER LIVE   %s   up %s   %s"
               % (name, _dur(time.time() - started), state_of(run_dir)))
    out.append("=" * width)

    ents = entities(run_dir)
    if not ents:
        out.append("  entities.json not written yet - the run is still building roots")
        return "\n".join(out)

    tot_dec, tot_ev = [], []
    out.append("")
    out.append("WHERE IT IS")
    for eid, ename, books in ents:
        dec, dnote = _lines(os.path.join(books, "decisions.jsonl"))
        jrn, _ = _lines(os.path.join(books, "journal.jsonl"))
        ev, _ = _lines(os.path.join(books, "events.jsonl"))
        tot_dec.extend(dec)
        tot_ev.extend(ev)
        gate, _ = _json(os.path.join(books, "period_gate.json"), {})
        openp = (gate or {}).get("open_periods") or []
        where = openp[-1] if openp else "-"
        closed = (gate or {}).get("closed_through") or "none"
        rate = ""
        if dec:
            span = _span(dec)
            if span > 1:
                rate = "%5.2f dec/s" % (len(dec) / span)
        out.append("  %-14s %-11s %6d jrnl %6d dec %5d ev  sealed:%-11s %s%s"
                   % (eid[:14], where, len(jrn), len(dec), len(ev), closed, rate,
                      ("  [%s]" % dnote) if dnote else ""))

    # ── 1 ────────────────────────────────────────────────────────────────────
    routes = seeing(tot_dec)
    out.append("")
    out.append("1  WHAT IT IS SEEING                       what the engine decided each row was")
    if not routes:
        out.append("     nothing decided yet")
    else:
        top = max(routes.values())
        for r, n in routes.most_common(12):
            out.append("     %-26s %6d  %s" % (r[:26], n, _bar(n, top)))

    # ── 2 ────────────────────────────────────────────────────────────────────
    out.append("")
    out.append("2  WHAT PARKED, AND WHY                    the reason, and who can fix it")
    total_naked = total_parked = 0
    for eid, ename, books in ents:
        by, n, value, naked, note = parked(books)
        total_naked += naked
        total_parked += n
        if note:
            out.append("     %-14s suspense.json %s" % (eid[:14], note))
            continue
        if not n:
            out.append("     %-14s nothing parked" % eid[:14])
            continue
        out.append("     %-14s %d parked, %s at stake" % (eid[:14], n, _money(value)))
        for code, cnt in by.most_common():
            who, says = WHO_FIXES.get(code, ("?", ""))
            out.append("        %-24s %4d  %-34s -> %s" % (code[:24], cnt, says, who))
    # A CLAIM WITH NOTHING BEHIND IT IS NOT A PASS. With nothing parked yet, "no parked
    # row is missing its explanation" is vacuously true and reads exactly like a checked
    # result - which is the failure mode this whole panel exists to make visible. Say
    # how many rows the claim was actually tested against, or say there were none.
    if total_naked:
        out.append("     *** %d of %d parked row(s) carry no reason code or name nothing "
                   "they lack ***" % (total_naked, total_parked))
    elif total_parked:
        out.append("     all %d parked rows carry a reason code and name what they lack"
                   % total_parked)
    else:
        out.append("     nothing parked yet - nothing to check")

    # ── 3 ────────────────────────────────────────────────────────────────────
    std, paras, fer = ifrs_reach(tot_dec)
    out.append("")
    out.append("3  IFRS REACH                              which standards it reasons in")
    if not std:
        out.append("     no accounting standard cited yet")
    else:
        top = max(std.values())
        for nm, n in std.most_common(10):
            out.append("     %-10s %6d  %-14s %d paragraph(s): %s"
                       % (nm[:10], n, _bar(n, top, 12), len(paras[nm]),
                          "; ".join(sorted(paras[nm])[:2])[:46]))
        deep = [nm for nm in std if len(paras[nm]) >= 3]
        out.append("     %d accounting standards, %d distinct paragraphs"
                   % (len(std), sum(len(v) for v in paras.values())))
        out.append("     reached through 3+ paragraphs (judgement, not lookup): %s"
                   % (", ".join(sorted(deep)) if deep else "none - every standard is "
                      "being reached through one or two paragraphs"))
    if fer:
        out.append("     FER event refs (NOT standards, shown apart): %d across %d codes"
                   % (sum(fer.values()), len(fer)))

    # ── 4 ────────────────────────────────────────────────────────────────────
    by, atoms, ties, basis, n = bank_events(tot_ev)
    out.append("")
    out.append("4  BANK EVENTS                             the class that used to park entirely")
    if not n:
        out.append("     none seen yet")
    else:
        for (evt, status), cnt in sorted(by.items()):
            out.append("     %-20s %-14s %4d" % (evt, status, cnt))
        out.append("     arithmetic ties: %d of %d   basis: %s" % (ties, n, basis))
        if atoms:
            out.append("     evidence earned: %s"
                       % ", ".join("%s x%d" % (k, v) for k, v in atoms.most_common(6)))
        if basis == "reconstructed":
            out.append("     (reconstructed = the feed checked against a rate the feed "
                       "states. A +/-20% identification band, not a reconciliation.)")

    # ── 5 ────────────────────────────────────────────────────────────────────
    out.append("")
    out.append("5  HEALTH & TRAJECTORY")
    for eid, ename, books in ents:
        h = health(books, run_dir)
        flag = {True: "on", False: "*** OFF ***", None: "-"}[h.get("llm_active")]
        out.append("     %-14s mode:%-9s budget:%-12s open:%d sealed:%s retry-queue:%d"
                   % (eid[:14], h["mode"], flag, h["open_periods"],
                      h["closed_through"], h["retry"]))
        if h.get("llm_active"):
            out.append("        llm: %s%s" % (h["llm"],
                                              ("   slowest %s" % h["slowest"])
                                              if h.get("slowest") else ""))
        elif h.get("llm_active") is False:
            out.append("        llm: %s" % h["llm"])
        for b in h["blockers"][:3]:
            out.append("        waiting on: %s" % b)
    errs = os.path.join(run_dir, "errors.log")
    sz = os.path.getsize(errs) if os.path.exists(errs) else None
    out.append("     errors.log: %s"
               % ("not written" if sz is None else
                  ("empty - and an empty error log is not proof of health"
                   if sz == 0 else "%d bytes *** READ IT ***" % sz)))
    rj, _ = _json(os.path.join(run_dir, "run.json"), None)
    if rj:
        wall = rj.get("wall_secs")
        out.append("     live root unchanged: %s   wall %s"
                   % (rj.get("live_root_unchanged"),
                      ("%.0fs" % wall) if isinstance(wall, (int, float))
                      else "not recorded yet"))
    out.append("=" * width)
    return "\n".join(out)


def _started_from_name(name):
    """part_A_20260921_214138 -> epoch seconds, or None if the name says nothing."""
    import re
    from datetime import datetime
    m = re.search(r"(\d{8})_(\d{6})$", name or "")
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").timestamp()
    except ValueError:
        return None


def _span(decisions):
    try:
        a = decisions[0].get("ts") or ""
        b = decisions[-1].get("ts") or ""
        from datetime import datetime
        return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()
    except Exception:
        return 0


def _dur(s):
    s = int(s)
    return "%dh%02dm" % (s // 3600, (s % 3600) // 60) if s >= 3600 else "%dm%02ds" % (s // 60, s % 60)


def _money(v):
    return "{:,.0f}".format(v)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="", help="run directory; default is the newest")
    ap.add_argument("--every", type=int, default=0,
                    help="seconds between redraws; 0 = draw once and exit")
    ap.add_argument("--out", default="",
                    help="also write the current panel here, overwritten each tick, so "
                         "it can be left open in an editor and watched")
    ap.add_argument("--history", default="",
                    help="append every panel here as well, so the run can be read back "
                         "afterwards - the live view is gone the moment it redraws")
    args = ap.parse_args(argv)

    while True:
        run_dir = args.run or newest_run()
        if not run_dir or not os.path.isdir(run_dir):
            print("no run directory under %s yet" % OUT)
            if not args.every:
                return 1
        else:
            try:
                text = panel(run_dir)
            except Exception as exc:
                # A WATCHER MUST NOT KILL WHAT IT WATCHES, nor go quiet on its own bug.
                text = "watcher error: %s: %s" % (type(exc).__name__, exc)
            print(text)
            for target, mode in ((args.out, "w"), (args.history, "a")):
                if not target:
                    continue
                try:
                    with open(target, mode, encoding="utf-8") as fh:
                        fh.write(text + chr(10))
                except OSError as exc:
                    print("could not write %s: %s" % (target, exc))
            if not args.every:
                return 0
            if state_of(run_dir) == "FINISHED":
                return 0
        sys.stdout.flush()
        time.sleep(max(5, args.every))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
