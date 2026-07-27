"""Feed a folder of saved emails through the REAL engine, end to end.

    py tools/run_mail_folder.py "Email samples" [--dry]

Every file is parsed to Pepper's provider-agnostic message shape, PDF attachments are
extracted with pdftotext, and the result goes through handle_email — the same
injection screen, the same deterministic scrape, the same LLM gap-fill, the same
materiality gate that a live webhook would hit. Nothing special-cased for a demo.

--dry parses and extracts but does NOT call handle_email, so the extraction can be
inspected without writing drafts or halts into the books.

The address registry is a bearer capability: an unknown recipient is dropped by
design. So the run mints (or reuses) one address for the tenant and rewrites `to`,
which is the ONLY thing it fakes — everything downstream is the real path.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def main(argv):
    folder = argv[0] if argv else os.path.join(ROOT, "Email samples")
    dry = "--dry" in argv
    from backend.pepper.ingestion import mail_formats as mf, email_in, pdf_text
    from backend.pepper.orchestrator.pipeline import Pepper

    print("folder    : %s" % folder)
    print("pdftotext : %s" % (pdf_text.poppler_path() or "NOT FOUND (pypdf fallback)"))
    p = Pepper(ROOT)
    bk = p._paths["books"]
    reg = email_in.AddressRegistry(os.path.join(bk, "email_addresses.json"),
                                   p.cfg.inbound_email_domain or "in.invalid")
    tenant = (p.cfg.entity or "tenant").split(",")[0][:24]
    addr = next((a for a, r in reg.by_addr.items()
                 if r.get("tenant") == tenant and not r.get("revoked")), None) \
        or reg.mint(tenant)
    print("inbox     : %s\n" % addr)

    rows, results = mf.load_folder(folder), []
    for path, msgs, err in rows:
        name = os.path.basename(path)
        if err:
            print("  %-42s REFUSED  %s" % (name[:42], err[:60]))
            results.append({"file": name, "refused": err})
            continue
        for msg in msgs:
            atts = []
            for a in (msg.get("attachments") or []):
                try:
                    _t, meta = pdf_text.extract(a["content"])
                    atts.append("%s:%d%s" % (a["filename"][:14], meta["chars"],
                                             "!" if meta["degraded"] else ""))
                except Exception as e:
                    atts.append("%s:ERR" % a["filename"][:14])
            if dry:
                print("  %-42s body=%-5d pdf=[%s]" % (name[:42], len(msg.get("text") or ""),
                                                      ", ".join(atts)))
                continue
            msg = dict(msg, to=addr)
            try:
                out = email_in.handle_email(p, msg)
            except Exception as e:
                print("  %-42s RAISED %s: %s" % (name[:42], type(e).__name__, str(e)[:60]))
                results.append({"file": name, "raised": str(e)[:200]})
                continue
            draft = None
            if out.get("draft_id"):
                draft = email_in.load_drafts(p).get(out["draft_id"])
            facts = (draft or {}).get("facts", {})
            print("  %-42s %-16s total=%-10s %s" % (
                name[:42], out.get("action") or ("ok" if out.get("ok") else "FAIL"),
                facts.get("total", "-"),
                ("pdf[%s]" % ", ".join(atts)) if atts else ""))
            if facts:
                keep = {k: v for k, v in facts.items() if k != "description"}
                print("      facts: %s" % json.dumps(keep, default=str)[:150])
            results.append({"file": name, "result": out, "facts": facts})
    if not dry:
        p.save()
        print("\nsaved. halts=%d  drafts=%d" % (
            len(p.halts), len(email_in.load_drafts(p))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
