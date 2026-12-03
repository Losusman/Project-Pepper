"""Assistant tasks: one request, its status, and everything it produced.

STATUS IS EXPLICIT: received -> processing -> completed | awaiting_information | failed.
`awaiting_approval` is reserved for the document-intake phase, where a task proposes
something for Pepper to post; a reporting task never reaches it because it never
proposes anything.

  awaiting_information  the report was produced from what the books hold, but part of
                        the question needs data they do not have (usage records,
                        capacity in units) or the model needed a clarification. The
                        partial result is kept; answering or sending the data and
                        retrying completes it.

SAFE RETRIES. A task is keyed by (person, request, the books as they are). Asking the
same thing again while the books are unchanged returns the existing task instead of
starting a second; retrying a failed task re-runs it IN PLACE. Nothing here writes to the
books, so there is nothing a retry could duplicate - the rule is kept anyway, because the
document phase will use this same store and there a duplicate is a double posting.

STORAGE. books/assistant/tasks.json holds the task list; each task's full results (with
refs, for tracing) are books/assistant/<id>.json. Neither is part of the ledger.
"""
import hashlib
import json
import os
import threading
import uuid
from datetime import datetime, timezone

from . import catalogue as cat
from . import planner as pl

STATUSES = ("received", "processing", "awaiting_information", "awaiting_approval",
            "completed", "failed")
_LOCK = threading.RLock()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def books_fingerprint(root):
    """What the books ARE right now - the journal and decision files' sizes and times.
    A report says which state of the books it was drawn from."""
    h = hashlib.sha256()
    for name in ("journal.jsonl", "decisions.jsonl"):
        try:
            st = os.stat(os.path.join(root, "books", name))
            h.update(("%s:%d:%d" % (name, st.st_size, st.st_mtime_ns)).encode())
        except OSError:
            h.update(name.encode())
    return h.hexdigest()[:16]


class TaskStore:
    def __init__(self, root):
        self.root = root
        self.dir = os.path.join(root, "books", "assistant")
        self.path = os.path.join(self.dir, "tasks.json")

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def _save(self, tasks):
        from .. import serial as sz
        os.makedirs(self.dir, exist_ok=True)
        sz.write_json(self.path, tasks, indent=1, default=str)

    def get(self, tid):
        return self._load().get(tid)

    def listing(self, actor=None):
        rows = [t for t in self._load().values() if actor is None or t["actor"] == actor]
        return sorted(rows, key=lambda t: t["created"], reverse=True)

    def results(self, tid):
        try:
            with open(os.path.join(self.dir, "%s.json" % tid), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def _set(self, tid, status=None, note="", **fields):
        with _LOCK:
            tasks = self._load()
            t = tasks[tid]
            if status:
                assert status in STATUSES, status
                t["status"] = status
                t["history"].append({"status": status, "ts": _now(), "note": note[:300]})
            t.update(fields)
            t["updated"] = _now()
            self._save(tasks)
            return t

    def open(self, actor, actor_name, request):
        """-> (task, created). The same request on the same books is the same task."""
        request = " ".join(str(request or "").split())[:2000]
        if not request:
            raise ValueError("ask something")
        fp = books_fingerprint(self.root)
        key = hashlib.sha256(("%s|%s|%s" % (actor, request.lower(), fp)).encode()).hexdigest()[:20]
        with _LOCK:
            tasks = self._load()
            for t in tasks.values():
                if t.get("key") == key and t["status"] != "failed":
                    return t, False
            tid = "t_" + uuid.uuid4().hex[:10]
            t = {"id": tid, "key": key, "kind": "report", "request": request,
                 "actor": actor, "actor_name": actor_name, "books": fp,
                 "status": "received", "created": _now(), "updated": _now(),
                 "history": [{"status": "received", "ts": _now(), "note": ""}]}
            tasks[tid] = t
            self._save(tasks)
            return t, True

    # ------------------------------------------------------------ documents
    def open_document(self, actor, actor_name, filename, data):
        """-> (task, created). A document is its bytes: the same file uploaded twice -
        by anyone - is the same task, unless that task failed."""
        from . import intake
        if not data or not bytes(data[:1024]).lstrip().startswith(b"%PDF"):
            raise ValueError("send a PDF")
        sha = intake.doc_sha(data)
        with _LOCK:
            tasks = self._load()
            for t in tasks.values():
                if t.get("key") == "doc:" + sha and t["status"] != "failed":
                    return t, False
            os.makedirs(os.path.join(self.dir, "docs"), exist_ok=True)
            with open(os.path.join(self.dir, "docs", sha + ".pdf"), "wb") as fh:
                fh.write(data)
            tid = "t_" + uuid.uuid4().hex[:10]
            name = os.path.basename(str(filename or "document.pdf"))[:120]
            t = {"id": tid, "key": "doc:" + sha, "kind": "document",
                 "request": "Process %s" % name, "doc": {"name": name, "sha": sha},
                 "actor": actor, "actor_name": actor_name,
                 "books": books_fingerprint(self.root), "answers": {},
                 "status": "received", "created": _now(), "updated": _now(),
                 "history": [{"status": "received", "ts": _now(), "note": "uploaded"}]}
            tasks[tid] = t
            self._save(tasks)
            return t, True

    def _as_message(self, tid, text):
        """Turn a chat task into a document task whose one page is the message."""
        from . import intake
        data = str(text).encode("utf-8")
        sha = intake.doc_sha(data)
        os.makedirs(os.path.join(self.dir, "docs"), exist_ok=True)
        with open(os.path.join(self.dir, "docs", sha + ".txt"), "wb") as fh:
            fh.write(data)
        self._set(tid, "received", "you told Pepper about something to record",
                  kind="document", doc={"name": "Your message", "sha": sha, "text": True},
                  answers={})
        return tid

    def _doc_state(self, tid):
        return self.results(tid) or {}

    def _write_state(self, tid, state):
        os.makedirs(self.dir, exist_ok=True)
        with open(os.path.join(self.dir, "%s.json" % tid), "w", encoding="utf-8") as fh:
            json.dump(state, fh, default=str)

    def run_document(self, pep, tid, clients=None):
        """Read, extract, check, ask or preview. Posts nothing - approval does that."""
        from . import intake
        t = self.get(tid)
        try:
            st = self._doc_state(tid)
            if "extraction" not in st:
                self._set(tid, "processing", "reading the pages")
                if t["doc"].get("text"):              # a message, not a PDF
                    with open(os.path.join(self.dir, "docs", t["doc"]["sha"] + ".txt"),
                              encoding="utf-8") as fh:
                        pages = [fh.read()]
                else:
                    with open(os.path.join(self.dir, "docs", t["doc"]["sha"] + ".pdf"),
                              "rb") as fh:
                        pages = intake.pages_of(fh.read())
                red, mapping = intake.redact(pages)
                self._set(tid, note="extracting facts from %d page(s)" % len(pages))
                clients = clients if clients is not None else \
                    pl.make_clients(pep.root, pep.cfg)
                ex = intake.extract(clients, red, mapping)
                st = {"pages": pages, "pages_redacted": red, "mapping": mapping,
                      "extraction": ex}
                self._write_state(tid, st)
            else:
                self._set(tid, "processing", "checking the answers")
            ex = st["extraction"]
            answers = t.get("answers") or {}
            chosen = answers.get("choice:kind")
            if ex["kind"] == "other" and chosen in intake.KINDS:
                ex = intake.as_kind(ex, chosen, st["pages_redacted"], st["mapping"])
            if ex["kind"] == "other" and chosen == "neither":
                return self._set(tid, "completed", "no module takes this document",
                                 result={"posted": False, "kept": True,
                                         "says": "Pepper has no module for this kind of "
                                                 "document; it is kept, nothing posted."})
            facts, obs, qs = intake.questions(pep, ex, answers)
            common = dict(extraction={k: v for k, v in ex.items() if k != "raw"},
                          facts=facts, obligations=obs, doc_kind=ex["kind"],
                          pages=len(st["pages"]), models={"extract": ex["model"]})
            if qs:
                return self._set(tid, "awaiting_information",
                                 "%d question(s) before Pepper can decide" % len(qs),
                                 questions=qs, preview=None, **common)
            prev = intake.preview(pep, t["doc"]["sha"], ex["kind"], facts, obs)
            return self._set(tid, "awaiting_approval", "ready for approval",
                             questions=[], preview=prev, **common)
        except Exception as exc:
            return self._set(tid, "failed", "%s: %s" % (type(exc).__name__, str(exc)[:240]),
                             error="%s: %s" % (type(exc).__name__, str(exc)[:400]))

    def answer_facts(self, tid, answers):
        t = self.get(tid)
        if not t or t.get("kind") != "document" or t["status"] != "awaiting_information":
            raise ValueError("that document is not waiting for answers")
        merged = dict(t.get("answers") or {})
        merged.update({str(k)[:60]: (v if isinstance(v, bool) else str(v)[:300])
                       for k, v in (answers or {}).items()})
        return self._set(tid, "received", "answered %d question(s)" % len(answers or {}),
                         answers=merged)

    def approve(self, pep, tid, actor, channel="web"):
        """A person approves; Pepper posts through its own module. The facts are rebuilt
        from the stored extraction and answers - never taken from the browser."""
        from . import intake
        t = self.get(tid)
        if not t or t.get("kind") != "document":
            raise KeyError("no document task %s" % tid)
        if t["status"] != "awaiting_approval":
            raise ValueError("this document is %s, not awaiting approval" % t["status"])
        st = self._doc_state(tid)
        ex = st["extraction"]
        answers = t.get("answers") or {}
        if ex["kind"] == "other" and answers.get("choice:kind") in intake.KINDS:
            ex = intake.as_kind(ex, answers["choice:kind"], st["pages_redacted"], st["mapping"])
        facts, obs, qs = intake.questions(pep, ex, answers)
        if qs:
            raise ValueError("questions are still open")
        self._set(tid, "processing", "submitting to Pepper")
        try:
            with pep.as_actor(actor, channel):
                result = pep.submit_document(dict(t["doc"]), ex["kind"], facts, obs)
        except PermissionError:
            self._set(tid, "awaiting_approval", "approval refused - not permitted")
            raise
        except Exception as exc:
            return self._set(tid, "failed", "%s: %s" % (type(exc).__name__, str(exc)[:240]),
                             error="%s: %s" % (type(exc).__name__, str(exc)[:400]))
        pending = result.get("pending")
        return self._set(tid, "completed", "posted" if result.get("posted") else
                         ("pending in Pepper" if pending else "recorded"),
                         result=result, approved_by=actor)

    def page(self, tid, n):
        st = self._doc_state(tid)
        pages = st.get("pages") or []
        n = int(n)
        if not 1 <= n <= len(pages):
            raise KeyError("no page %s" % n)
        return {"page": n, "of": len(pages), "text": pages[n - 1]}

    # ------------------------------------------------------------ the work
    def run(self, pep, tid, clients=None):
        """Plan, query, explain. Never posts: the only engine calls are reads."""
        t = self.get(tid)
        if t.get("kind") == "document":
            return self.run_document(pep, tid, clients)
        self._set(tid, "processing", "planning the queries")
        try:
            books = cat.Books(pep)
            coverage = cat.run(books, "coverage", {})
            clients = clients if clients is not None else pl.make_clients(pep.root, pep.cfg)
            request = t["request"] + ("\nClarification: " + t["answer"]
                                      if t.get("answer") else "")
            plan = pl.plan(clients, request, coverage)
            if plan.get("record"):
                # TOLD, NOT ASKED: the owner described a deal. It is read exactly as an
                # uploaded document is - the form, the checks, the questions, approval -
                # with their own words as the page. Nothing posts from chat.
                return self.run_document(pep, self._as_message(tid, request), clients)
            if plan["clarify"] and not t.get("answer"):
                return self._set(tid, "awaiting_information", "the model needs a detail",
                                 plan=plan, question=plan["clarify"])
            results = [cat.run(books, q["query"], q["args"]) for q in plan["queries"]]
            self._set(tid, note="explaining %d results" % len(results))
            story = pl.explain(clients, request, results, plan["cannot_answer"])
            # what is missing FOR THIS REQUEST: gaps in the queries that were run (the
            # coverage census lists every gap the books have - not all of them matter)
            # plus what the planner said no query provides
            missing = [m for r in results if r["query"] != "coverage"
                       for m in r.get("missing") or []] + plan["cannot_answer"]
            with open(os.path.join(self.dir, "%s.json" % tid), "w", encoding="utf-8") as fh:
                json.dump({"plan": plan, "results": results, "story": story}, fh,
                          default=str)
            status = "awaiting_information" if missing else "completed"
            return self._set(tid, status,
                             "report ready" + (" - data missing" if missing else ""),
                             plan=plan, story=story, missing=missing,
                             models={"plan": plan["model"], "explain": story["model"]},
                             queries=[{"query": r["query"], "args": r["args"],
                                       "rows": len(r.get("rows") or [])} for r in results],
                             unverified=sum(1 for f in story["findings"] if not f["verified"])
                             + (1 if story["headline_unverified"] else 0))
        except Exception as exc:
            return self._set(tid, "failed", "%s: %s" % (type(exc).__name__, str(exc)[:240]),
                             error="%s: %s" % (type(exc).__name__, str(exc)[:400]))

    def answer(self, tid, text):
        t = self.get(tid)
        if not t or t["status"] != "awaiting_information":
            raise ValueError("that task is not waiting for an answer")
        return self._set(tid, "received", "answered", answer=str(text)[:600])

    def retry(self, tid):
        t = self.get(tid)
        if not t:
            raise KeyError(tid)
        if t["status"] in ("processing", "received"):
            return t
        if t.get("kind") == "document" and t["status"] == "completed":
            return t                        # a submitted document is not re-run
        if t.get("kind") == "document" and t["status"] == "failed":
            # read again from scratch: the failure may have been in the reading
            try:
                os.remove(os.path.join(self.dir, "%s.json" % tid))
            except OSError:
                pass
        return self._set(tid, "received", "retry",
                         books=books_fingerprint(self.root), error=None)

    def trace(self, pep, tid, query_index, row_index, limit=200):
        """The records behind one figure: journal entries with their lines and the
        decision that made each - date, route, standard, paragraph."""
        res = self.results(tid)
        if not res:
            raise KeyError("no results for %s" % tid)
        row = res["results"][int(query_index)]["rows"][int(row_index)]
        refs = row.get("refs") or []
        want = {r["entry"] for r in refs[:limit]}
        decs = {d.get("decision_id"): d for d in (pep._decisions() or [])}
        out = []
        for e in pep.journal_records():
            if e.get("hash") in want:
                d = decs.get(e.get("did")) or {}
                out.append({"date": e.get("date"), "narrative": e.get("narrative"),
                            "entry": e.get("hash"), "decision": e.get("did"),
                            "lines": [[a, str(x), s] for a, x, s in e.get("lines") or []],
                            "route": d.get("route"), "standard": d.get("standard"),
                            "paragraph": d.get("paragraph"), "detail": d.get("detail"),
                            "actor": d.get("actor"), "source_ref": d.get("ref")})
        return {"figure": {k: v for k, v in row.items() if k != "refs"},
                "records": len(refs), "shown": len(out), "entries": out}
