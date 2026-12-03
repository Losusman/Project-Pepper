"""Install or refresh the ECB euro reference rates that IAS 21 translation reads.

    py tools/fx_rates.py                      download the full history from the ECB
    py tools/fx_rates.py --from FILE.csv      install a history you already have
    py tools/fx_rates.py --check              what is installed: dates, currencies

The European Central Bank publishes one reference rate per currency per TARGET business
day, against the euro, free and public. Pepper crosses them through the euro (GBP->USD =
USD per EUR / GBP per EUR) and carries a rate forward over a weekend or holiday only
(ledger/fx.py, MAX_AGE_DAYS). The file lives in `the_mind/fx/` because rates are shared
knowledge, not one company's data - and every test root copies the mind, so a test
company translates with the same history as production.

Nothing about a company leaves the machine: this is a plain GET of a public file.
"""
import argparse
import io
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from backend.pepper.ledger import fx  # noqa: E402

URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"
TARGET = os.path.join(ROOT, "the_mind", fx.ECB_FILE)


def _download():
    try:
        import urllib.request
        return urllib.request.urlopen(URL, timeout=60).read()
    except Exception as exc:                 # Windows Python often lacks the CA bundle;
        tmp = os.path.join(tempfile.mkdtemp(), "ecb.zip")   # the system curl has it
        r = subprocess.run(["curl", "-sS", "-o", tmp, URL], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit("download failed: %s / %s" % (exc, r.stderr.strip()))
        with open(tmp, "rb") as fh:
            return fh.read()


def _install_csv(text):
    lines = text.splitlines()
    if not lines or not lines[0].startswith("Date,") or "USD" not in lines[0]:
        raise SystemExit("not an ECB eurofxref-hist.csv (header: %r)" % lines[:1])
    os.makedirs(os.path.dirname(TARGET), exist_ok=True)
    tmp = TARGET + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")
    os.replace(tmp, TARGET)


def check():
    table = fx.load_ecb_csv(TARGET)
    if not table:
        print("no ECB history installed at %s" % TARGET)
        return 1
    days = sorted(table)
    latest = table[days[-1]]
    print("ECB history: %d business days, %s .. %s" % (len(days), days[0], days[-1]))
    print("currencies on %s: %s" % (days[-1], " ".join(sorted(latest))))
    r = fx.RateRegister(reference=TARGET)
    for pair in ("GBPUSD", "EURUSD", "EURGBP"):
        print("  %s on %s: %s (%s)" % ((pair, days[-1]) + r.get(pair, days[-1])))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src", default="", help="an eurofxref-hist.csv or .zip")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        return check()
    if a.src:
        if a.src.lower().endswith(".zip"):
            z = zipfile.ZipFile(a.src)
            _install_csv(z.read(z.namelist()[0]).decode("utf-8"))
        else:
            with io.open(a.src, encoding="utf-8") as fh:
                _install_csv(fh.read())
    else:
        z = zipfile.ZipFile(io.BytesIO(_download()))
        _install_csv(z.read(z.namelist()[0]).decode("utf-8"))
    return check()


if __name__ == "__main__":
    sys.exit(main())
