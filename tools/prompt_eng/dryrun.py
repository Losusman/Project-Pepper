"""Render a variant's prompts without calling the model. Catches a typo before it
costs a 7-minute run."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import runner
import variants as V

name = sys.argv[1] if len(sys.argv) > 1 else "v3_rules_fewshot"
var = V.VARIANTS[name]
item = {"amount": "42.00", "desc": "BANK LINE"}
for direction, reply in (("outflow", "petrol for the van"),
                         ("inflow", "took the notes to the bank")):
    s, u = var["prompt"](item, reply, direction)
    print("=" * 70)
    print("VARIANT %s  [%s]" % (name, direction))
    print("=" * 70)
    print("--- SYSTEM (%d chars) ---" % len(s))
    print(s)
    print("--- USER (%d chars) ---" % len(u))
    print(u)
print("\nall variants load:", list(V.VARIANTS))
