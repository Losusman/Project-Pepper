"""Compare the authored principle files against the standards they came from.

    py tools/principle_gap.py                     the gap map
    py tools/principle_gap.py --standard IAS_38   one standard, with paragraph text
    py tools/principle_gap.py --failing           only paragraphs the harness needs

WHY THIS EXISTS
the_mind/principles/<std>/*.md is hand-authored from the standard. Hand-authored
means partial, and partial in a way nothing currently reports: a paragraph that was
never written up produces no error, no warning and no failing test — the engine simply
answers ASK forever and the gap is invisible. That is the same absence-looks-like-
success shape as everywhere else in this project, applied to the Mind itself.

So: parse the paragraph numbers out of the source PDF text, parse the citations out of
the authored files, and print what is in the standard but not in the Mind.

WHAT A GAP DOES AND DOES NOT MEAN
Not every paragraph needs a principle. Scope notes, disclosure lists and transition
provisions carry no posting decision. The column that matters is the one cross-
referenced against the harness: paragraphs the failing cases actually cite. Those are
gaps with a measured cost.
"""
import argparse
import collections
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(os.environ.get("TEMP", "/tmp"), "claude",
                   "C--Users-losus-OneDrive-Documents-Haiku",
                   "8c2face8-4b3b-4ecd-9e25-fb56ccde0d01", "scratchpad", "ifrs")
PRINCIPLES = os.path.join(ROOT, "the_mind", "principles")
CASES = os.path.join(ROOT, "the_mind", "cases", "ifrs_testset.jsonl")

MAP = {"IAS_16": ("ias16", "IAS 16"), "IAS_38": ("ias38", "IAS 38"),
       "IFRS_15": ("ifrs15", "IFRS 15")}

# Paragraphs that carry a recognition/measurement DECISION. Everything else in the
# standard is scope, disclosure or transition — real text, but nothing for a trigger
# rule to execute. Curated from the standards themselves, not from the test cases:
# authoring rules from the failing tests is teaching to the test.
DECISION_PARAS = {
 "IAS 16": ["7", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20",
            "20A", "22", "23", "43", "44", "45", "46", "47", "48", "50", "51", "53",
            "54", "55", "56", "58", "60", "61", "62", "63", "65", "66", "67", "68",
            "69", "70", "71", "72", "31", "35", "39", "40", "41"],
 "IAS 38": ["9", "10", "11", "12", "13", "14", "15", "17", "18", "21", "22", "23",
            "24", "25", "26", "27", "28", "29", "30", "33", "34", "48", "51", "52",
            "54", "55", "56", "57", "58", "59", "62", "63", "64", "65", "66", "67",
            "68", "69", "70", "71", "88", "89", "90", "91", "92", "94", "96", "97",
            "98", "100", "102", "104", "107", "108", "109", "111", "112", "113"],
 "IFRS 15": ["9", "14", "15", "17", "18", "20", "21", "22", "26", "27", "29", "31",
             "32", "35", "36", "38", "39", "46", "47", "50", "51", "53", "55", "56",
             "57", "58", "59", "60", "63", "65", "70", "71", "73", "74", "76", "79",
             "81", "82", "84", "85", "87", "88", "91", "95", "97", "99", "105", "106",
             "107", "108", "B20", "B21", "B28", "B29", "B30", "B34", "B35", "B36",
             "B37", "B40", "B49"],
}


def source_paras(fname):
    """Paragraph number -> first line of its text, from the extracted standard."""
    path = os.path.join(SRC, fname + ".txt")
    if not os.path.exists(path):
        return {}, "NOT EXTRACTED"
    t = open(path, encoding="utf-8").read()
    out = {}
    for m in re.finditer(r"^\s{0,8}(B?\d{1,3}[A-Z]?)\s+([A-Z(‘“].{20,120})",
                         t, re.M):
        num, line = m.group(1), m.group(2).strip()
        out.setdefault(num, line)
    return out, "%d chars" % len(t)


def authored(dirname):
    """Paragraph numbers cited anywhere in the authored .md files, plus file count."""
    d = os.path.join(PRINCIPLES, dirname)
    if not os.path.isdir(d):
        return set(), 0, {}
    cited, per_file = set(), {}
    files = [f for f in os.listdir(d) if f.endswith(".md")]
    for f in files:
        txt = open(os.path.join(d, f), encoding="utf-8").read()
        # "[IAS 16 paras 16-17]", "IAS 38.57", "para 20A", "IFRS 15.B34"
        hits = set()
        for m in re.finditer(r"(?:IAS\s*\d+|IFRS\s*\d+)[\s.]*(?:para(?:graph)?s?\s*)?"
                             r"(B?\d{1,3}[A-Z]?)(?:\s*[–—-]\s*(B?\d{1,3}[A-Z]?))?",
                             txt):
            a, b = m.group(1), m.group(2)
            hits.add(a)
            if b and a.isdigit() and b.isdigit():
                for n in range(int(a), min(int(b), int(a) + 30) + 1):
                    hits.add(str(n))
        cited |= hits
        per_file[f] = sorted(hits)
    return cited, len(files), per_file


def failing_paras():
    """IFRS paragraphs cited by checkpoints the ENGINE currently gets wrong or ASKs.

    Read from the engine report so the 'costed' column reflects a measurement rather
    than an opinion."""
    rep = os.path.join(ROOT, "books", "ifrs_engine_report.json")
    if not os.path.exists(rep):
        return {}
    r = json.load(open(rep, encoding="utf-8"))
    bad = {x["id"] for x in r["results"] if not x["effect_ok"]}
    rows = {json.loads(l)["id"]: json.loads(l)
            for l in open(CASES, encoding="utf-8") if l.strip()}
    out = collections.Counter()
    for cid in bad:
        for c in rows.get(cid, {}).get("checkpoints", []):
            for m in re.finditer(r"(IAS\s*\d+|IFRS\s*\d+)[\s.]*(B?\d{1,3}[A-Z]?)",
                                 c["ifrs"]):
                out[(m.group(1).replace(" ", " ").strip(), m.group(2))] += 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--standard")
    ap.add_argument("--failing", action="store_true")
    args = ap.parse_args()

    costed = failing_paras()

    print("=" * 84)
    print("PRINCIPLE GAP — the standard as published vs the Mind as authored")
    print("=" * 84)

    for fname, (dirname, std) in MAP.items():
        if args.standard and args.standard.upper().replace(" ", "_") != fname:
            continue
        src, note = source_paras(fname)
        cited, nfiles, per_file = authored(dirname)
        decision = DECISION_PARAS[std]
        have = [p for p in decision if p in cited]
        missing = [p for p in decision if p not in cited]

        print("\n%s   (%s, %d .md files, %d paragraph markers in source)"
              % (std, note, nfiles, len(src)))
        print("  decision paragraphs: %d | authored %d | MISSING %d  (%.0f%% covered)"
              % (len(decision), len(have), len(missing),
                 100.0 * len(have) / len(decision) if decision else 0))

        # which missing paragraphs the harness is actually paying for
        pay = [(p, costed.get((std, p), 0)) for p in missing]
        pay = [x for x in pay if x[1]]
        if pay:
            print("\n  MISSING AND COSTED — cited by checkpoints the engine gets wrong:")
            for p, n in sorted(pay, key=lambda x: -x[1]):
                line = src.get(p, "")
                print("    %-6s x%-2d %s" % (std + "." + p, n, line[:64]))

        if missing:
            print("\n  MISSING, not currently costed:")
            chunk = [p for p, _ in [(m, 0) for m in missing] if not costed.get((std, p))]
            for i in range(0, len(chunk), 14):
                print("    %s" % " ".join(chunk[i:i + 14]))

        if args.standard:
            print("\n  AUTHORED FILES AND WHAT THEY CITE:")
            for f in sorted(per_file):
                print("    %-34s %s" % (f, " ".join(per_file[f][:16]) or "(no citations)"))

    if not args.standard:
        print("\n" + "-" * 84)
        print("Run --standard IAS_38 for the per-file citation map.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
