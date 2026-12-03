"""Why do table rows split? Compare y-centres of words that share a baseline on the
page, under three de-skew hypotheses. Diagnostic only."""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ocr_layout  # noqa: E402

data = json.load(open(os.path.join(HERE, "out", "winocr_scan_degraded.json"),
                     encoding="utf-8-sig"))
words = [{"t": w["t"], "x": w["x"], "y": w["y"], "w": w["w"], "h": w["h"]}
         for ln in data["lines"] for w in ln["words"]]
W, H, ANG = data["width"], data["height"], data["angle"]
probes = ["DESCRIPTION", "AMOUNT", "Due", "1,284.60", "Subtotal", "069.60", "Number:",
          "NG-2026-0481"]

for label, ang in (("raw (no deskew)", 0.0), ("-angle", ANG), ("+angle", -ANG)):
    ws = ocr_layout._deskew(words, W, H, ang)
    hs = ocr_layout._median([w["h"] for w in ws if w["h"] > 0])
    print("\n%-18s angle=%+.2f  median_h=%.1f  tol=%.1f" % (label, ang, hs, hs * 0.55))
    for p in probes:
        for w in ws:
            if w["t"] == p:
                print("   %-14s x=%7.1f  ycentre=%8.2f" % (p, w["x"], w["y"] + w["h"] / 2))
                break
