---
id: IFRS16.61
name: lessor-classification
description: A lessor classifies each lease as a FINANCE lease if it transfers substantially all the risks and rewards incidental to ownership, otherwise an OPERATING lease. A sublease is classified against the head-lease ROU asset, not the underlying asset.
rule: {"triggers": ["sublease", "we lease out", "lessor", "tenant rent received"], "effect": "CLASSIFY_LESSOR", "priority": 60}
---
A lessor shall classify each of its leases as either an operating lease or a finance
lease. A lease is classified as a FINANCE lease if it transfers substantially all the
risks and rewards incidental to ownership of an underlying asset. A lease is
classified as an OPERATING lease if it does not. [IFRS 16 paras 61-62]

Examples that individually or in combination would normally lead to classification as
a finance lease: transfer of ownership by the end of the lease term; a purchase option
the lessee is reasonably certain to exercise; the lease term is for the major part of
the economic life; the present value of the lease payments amounts to at least
substantially all of the fair value; the asset is of such a specialised nature that
only the lessee can use it without major modifications. [para 63]

THE LESSEE MODEL HAS NO SUCH SPLIT. A lessee recognises an asset and a liability for
every non-exempt lease; only a LESSOR classifies.

An intermediate lessor classifies a SUBLEASE by reference to the RIGHT-OF-USE ASSET
arising from the head lease, not by reference to the underlying asset.
