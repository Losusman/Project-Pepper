"""FER stage 5 — the Reconciliation Prover. Not matching: PROOF, with the gap explained.

    Book bank balance  =  statement movement
                          - bank-side rows not in the books
                          + book-side postings not from this statement

Every term is computed, every gap is CATEGORISED (founder's ruling: the recon engine
must explain the difference, not just detect it):

    bank_side_not_in_books   statement rows never ingested (with examples)
    book_side_not_in_bank    GL postings that came from elsewhere (another feed,
                             opening balances, manual journals)
    duplicate_source_rows    identical rows appearing twice in the FILE
    source_balance_breaks    the statement's own running balance does not walk

PROVED means: zero unposted rows, zero unexplained book-side residual, zero source
breaks — the books and the bank agree to the penny, and the statement itself is
internally consistent.
"""
from decimal import Decimal

from . import normalizer as norm

ZERO = Decimal("0.00")


def prove(pipeline, path):
    txns, dialect, breaks = norm.normalize_file(path, pipeline.dialects)
    have_bal = [t for t in txns if t.balance_after is not None]
    stmt_close = have_bal[-1].balance_after if have_bal else None
    stmt_open = (have_bal[0].balance_after - have_bal[0].amount) if have_bal else None
    movement = sum((t.amount for t in txns), ZERO)
    gl = pipeline.ledger.balance("Bank")

    unposted = [t for t in txns if t.bank_id not in pipeline.processed]
    unposted_amt = sum((t.amount for t in unposted), ZERO)
    seen, dups = set(), 0
    for t in txns:
        if t.bank_id in seen:
            dups += 1
        seen.add(t.bank_id)

    posted_movement = movement - unposted_amt
    book_only = gl - posted_movement          # explained only by other feeds/openings
    proved = not unposted and book_only == ZERO and breaks == 0
    return {
        "dialect": dialect, "rows": len(txns),
        "statement_open": stmt_open, "statement_close": stmt_close,
        "statement_movement": movement, "gl_bank": gl,
        "gap": {
            "bank_side_not_in_books": {
                "count": len(unposted), "amount": unposted_amt,
                "examples": [(t.date, t.description[:30], str(t.amount))
                             for t in unposted[:6]]},
            "book_side_not_in_bank": book_only,
            "duplicate_source_rows": dups,
            "source_balance_breaks": breaks,
        },
        "equation": "GL %s = movement %s - unposted %s + book-only %s"
                    % (gl, movement, unposted_amt, book_only),
        "proved": proved,
    }
