"""RECOGNITION — deciding WHAT something is, kept apart from deciding what to DO about it.

The row-centric engine fused the two: `_fee_family` recognised "this is a fee" and chose the
posting in the same function, which is exactly why it could post on nothing. Recognition
produces CLAIMS with evidence and a computed tier; treatment consumes them. Nothing in here
posts.
"""
