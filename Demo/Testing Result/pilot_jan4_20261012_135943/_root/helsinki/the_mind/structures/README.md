# Structure library — founder-authored

One file per kind of business. Drop a `.json` in here and the test suite picks it up on
the next run: no test edit, no registration list.

What runs against every file automatically:

- **`t_every_structure_in_the_library_is_sound`** — every account the `statement` tree
  presents must exist in the chart the template produces, every `postings` override must
  name a real event and a real account, every declared account must carry a real type.
- **`t_a_template_boots_as_a_working_chart`** — the template is loaded as a real entity
  chart and a `Pepper` is constructed on it. A schema that validates and then fails to
  build a ledger has proved nothing.

## Shape

```json
{
  "id": "saas",
  "name": "SaaS and software",
  "when": "One sentence: when should someone pick this?",

  "accounts": {
    "Hosting and infrastructure": {"type": "expense", "code": "5010",
                                   "caption": "Cost of sales"}
  },
  "postings": { "PROCESSOR_FEE": {"debit": "Merchant fees"} },

  "statement": {
    "is": [ {"caption": "Revenue", "accounts": ["Revenue"]},
            {"caption": "Gross profit", "total": true} ],
    "bs": { "left":  [ {"caption": "Current assets", "children": [
                          {"caption": "Cash", "accounts": ["Bank"]} ]} ],
            "right": [ {"caption": "Equity", "accounts": ["Retained earnings"]} ] }
  },

  "notes": { "Hosting and infrastructure": "why it sits in cost of sales" },
  "open_question": "anything deliberately left for a human"
}
```

`accounts` + `postings` **are** the `chart.json` schema (`backend/pepper/ledger/chart.py`),
so accepting a template writes the entity chart through the same code path as any other
chart — not a second path that can drift.

## The two rules

- **`type`** must be one of `asset` / `liability` / `equity` / `income` / `expense`.
- **`postings`** may set `debit` and `credit` and nothing else. A template renames the
  accounts an event posts to; it never restates what an event *means*. Archetype and
  posting direction stay in `the_mind/events/`.

Account names must match the chart exactly. To see what exists:

```bash
py -c "import sys;sys.path.insert(0,'.');from backend.pepper.orchestrator.pipeline import COA;from backend.pepper.ledger import domain_impls as di;from backend.pepper import domains as dom;c=dict(COA);c.update(dom.Registry(list(di.ALL)).chart());[print('%-42s %s'%(k,v)) for k in sorted(c) for v in [c[k]]]"
```

Names that do not exist are the failure this validator was written for: a caption
presenting a phantom account renders with no balance behind it and drops silently out of
its total, and nothing in the statements looks wrong.
