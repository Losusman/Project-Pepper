"""Mind area-modules — one per IFRS standard (skeleton).

Each module is the deterministic lifecycle engine for an accounting area, with
its own asset/liability state and a closed set of events. The authored knowledge
(principle layer) lives in the_mind/principles/<standard>.md.

  ias16_ppe  — IAS 16 Property, Plant & Equipment (tangible)   [first module]
  (planned)  — IAS 38 Intangible assets
  (planned)  — IAS 40 Investment property

Area-modules differ from vendor rules (the_mind/rules/): a rule is one
transaction -> one balanced entry, whereas an area carries per-asset STATE and
moves it through lifecycle events. A rule resolves "what is this"; an area
governs "what happens to it over its life".
"""
