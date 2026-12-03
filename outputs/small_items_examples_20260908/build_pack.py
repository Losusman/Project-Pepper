"""Generate offline examples from the supplied workbooks, without engine imports."""
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parent
SOURCE = Path('C:/Users/losus/OneDrive/Documents/plaid-synth/excel')

import openpyxl


def read_rows(sheet):
    rows = sheet.iter_rows(values_only=True)
    headers = next(rows)
    return [(n, dict(zip(headers, row))) for n, row in enumerate(rows, 2)]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


paths = [SOURCE / 'Small Items FEED.xlsx', SOURCE / 'Small Items LABELS.xlsx']
before = {p.name: sha(p) for p in paths}
feed = openpyxl.load_workbook(paths[0], read_only=True, data_only=True)
labels = openpyxl.load_workbook(paths[1], read_only=True, data_only=True)
bank = read_rows(feed['Bank feed'])
answers = read_rows(labels['Answers'])
catalogue = read_rows(labels['Item catalogue'])
groups = read_rows(labels['Ambiguity groups'])
feed.close()
labels.close()
answer_map = {r['txn_uid']: (n, r) for n, r in answers}
catalogue_map = {(r['vendor'], r['item']): (n, r) for n, r in catalogue}
assert len(bank) == len(answers) == len(answer_map) == 600
assert len({r['txn_uid'] for _, r in bank}) == 600
assert {r['txn_uid'] for _, r in bank} == set(answer_map)
assert len(catalogue) == len(catalogue_map) == 79

questions = {
    'amazon_299': 'Was this a monitor, a gift-card top-up, or annual Business Prime membership?',
    'apple_54': 'Was this an accessory, a gift card, or an App Store/iCloud service charge?',
    'apple_199': 'Was this a keyboard, battery repair, or prepaid AppleCare cover?',
    'currys_249': 'Was this a printer or a prepaid Care & Repair plan?',
    'microsoft_219': 'Was this a perpetual Office licence or an annual Microsoft 365 subscription?',
    'screwfix_639': 'Was this a saw or a gift-card top-up?',
    'travis_495': 'Was this a refundable deposit or materials? If materials, were they for a new fit-out or routine repairs?',
}
route_notes = {
    'OPEX': 'Expense candidate. Establish consumption/service timing and business use; do not invent a useful life.',
    'IAS16_CANDIDATE': 'Send to asset assessment. Confirm own use, full unit or project cost, company materiality policy and any aggregation. Candidate does not mean post PPE immediately.',
    'IAS16_PPE': 'Send to replacement-asset assessment. Confirm recognition criteria, asset linkage and carrying amount of the component replaced before posting.',
    'PREPAYMENT': 'Send to prepayment assessment. Obtain service start/end dates and release basis; bank date is not automatically the coverage start.',
    'ASSET_NOT_EXPENSE': 'Identify the balance-sheet type: refundable deposit versus stored-value credit. Preserve it until refund, use or another supported event.',
    'IAS38_INTANGIBLE': 'Send to software-right assessment. Confirm the licence terms, control, recognition and company materiality policy.',
}


def flags_for(item):
    name = item['item'].lower()
    flags = []
    if 'timber and fixings for fit-out' in name:
        flags.append('REVIEW: source OPEX label does not establish whether materials are directly attributable to a qualifying fit-out asset. Preserve the label, but resolve purpose before treating it as a gold answer.')
    if any(s in name for s in ['cable', 'adapter', 'extension lead', 'drill bit', 'box files', 'dust sheets']) and item['treatment'] == 'OPEX':
        flags.append('REVIEW RATIONALE: the item name does not prove consumption within one period. OPEX may rely on a documented low-value or servicing policy; the source rationale alone does not establish that policy.')
    if 'stand adjustment' in name:
        flags.append('REVIEW: clarify whether this describes hardware, an upgrade or an adjustment service before using IAS16_CANDIDATE as the answer.')
    if 'battery service' in name:
        flags.append('CONTEXT: source treats this as routine servicing. Do not generalise to every replacement battery or every replacement component.')
    return flags


def candidates_for(item):
    # Sort independently of the hidden purchased item, so candidate order cannot disclose it.
    if item['ambiguity_group']:
        peers = [(n, c) for n, c in catalogue if c['ambiguity_group'] == item['ambiguity_group']]
    else:
        peers = [(n, c) for n, c in catalogue if c['vendor'] == item['vendor'] and c['list_price_gbp'] == item['list_price_gbp']]
    return [dict(item=c['item'], catalogue_price_gbp=c['list_price_gbp'], corpus_treatment=c['treatment'],
                 source_range=f'A{n}:G{n}', review_flags=flags_for(c))
            for n, c in sorted(peers, key=lambda x: x[1]['item'])]


inputs, targets = [], []
by_item = defaultdict(list)
for feed_row, raw in bank:
    answer_row, answer = answer_map[raw['txn_uid']]
    catalogue_row, item = catalogue_map[(answer['vendor'], answer['item'])]
    assert answer['treatment'] == item['treatment']
    assert answer['list_price_gbp'] == item['list_price_gbp']
    assert raw['currency'] == 'GBP' and raw['amount'] > 0
    peers = candidates_for(item)
    agreement = len({c['corpus_treatment'] for c in peers}) == 1
    assert answer['candidates_agree'] == agreement
    assert answer['engine_should'] == ('decide' if agreement else 'ask')
    eligible = raw['amount'] < 1000
    review_flags = sorted({flag for candidate in peers for flag in candidate['review_flags']})
    if not eligible:
        stage = 'BYPASS_SMALL_ITEM_MODULE'
    elif not agreement:
        stage = 'ASK_WHAT_WAS_PURCHASED'
    elif any(f.startswith('REVIEW') for f in review_flags):
        stage = 'REVIEW_LABEL_OR_MISSING_POLICY'
    else:
        stage = 'PROCEED_TO_' + answer['treatment'] + '_ASSESSMENT'
    entry = {'example_id': raw['txn_uid'], 'input': {k: raw[k] for k in ['date_transacted', 'amount', 'currency', 'description']}}
    target = {
        'example_id': raw['txn_uid'],
        'source': {'feed_workbook': paths[0].name, 'feed_sheet': 'Bank feed', 'feed_range': f'A{feed_row}:E{feed_row}',
                   'labels_workbook': paths[1].name, 'labels_sheet': 'Answers', 'labels_range': f'A{answer_row}:K{answer_row}',
                   'catalogue_sheet': 'Item catalogue', 'catalogue_range': f'A{catalogue_row}:G{catalogue_row}'},
        'corpus_answer': answer,
        'identification_example': {'known_only_from_answer_key': answer['item'], 'plausible_catalogue_candidates': peers,
            'candidate_set_basis': 'Supplied ambiguity group, or same vendor and catalogue price. Not an exhaustive real-world merchant catalogue.',
            'exact_item_established_by_bank_feed': False, 'useful_life_months': None},
        'engine_example': {'in_small_item_scope': eligible, 'scope_basis': 'GBP bank amount strictly below 1000; unit cost and VAT basis are not supplied.',
            'corpus_ask_or_decide': answer['engine_should'], 'candidate_treatments_agree_within_catalogue': agreement,
            'proposed_next_stage': stage, 'clarifying_question': questions.get(item['ambiguity_group']),
            'after_identity_confirmed': route_notes[answer['treatment']], 'ready_to_post': False,
            'missing_shared_context': ['Company accounting policy', 'Business use and purchase purpose', 'Invoice quantity, full cost and tax basis', 'Service dates or asset information where applicable']},
        'review_flags': review_flags,
        'split_group': item['ambiguity_group'] or f"{item['vendor']}|{item['list_price_gbp']:.2f}",
    }
    inputs.append(entry)
    targets.append(target)
    by_item[(item['vendor'], item['item'])].append((entry, target))


def write_jsonl(name, records):
    (OUT / name).write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in records), encoding='utf-8')


write_jsonl('moduler_inputs.jsonl', inputs)
write_jsonl('example_targets.jsonl', targets)
group_examples = []
for row, group in groups:
    members = [t for t in targets if t['split_group'] == group['group']]
    assert members
    group_examples.append({'group': group['group'], 'source_range': f'A{row}:E{row}', 'corpus_group': group,
        'candidates': members[0]['identification_example']['plausible_catalogue_candidates'],
        'question': questions.get(group['group']),
        'lesson': 'Ask which purchase occurred; do not pick a candidate by list order.' if not group['candidates_agree'] else 'Agreement establishes a shared candidate treatment within this catalogue, not an exact item or permission to post.',
        'transaction_ids': [t['example_id'] for t in members]})
write_jsonl('ambiguity_examples.jsonl', group_examples)

lines = ['# Small Items: Moduler examples', '',
    '79 worked item examples and 10 ambiguity-group exercises, backed by all 600 supplied transactions. This is a separate pack; the previous five-company examples are unchanged.', '',
    '## Files and scope', '',
    '- `moduler_inputs.jsonl`: all 600 bank-only inputs. No item, vendor answer, treatment or catalogue price is supplied to Moduler.',
    '- `example_targets.jsonl`: original answers, catalogue candidate sets, source rows, engine-stage examples and review flags. Join on `example_id`. This file is for grading/review, not blind identification input.',
    '- `ambiguity_examples.jsonl`: the 10 supplied candidate-disagreement exercises, with questions and linked transactions.', '',
    '558 payments are below £1,000. The other 42 are included only as upper-limit routing controls. Use `engine_example.in_small_item_scope` to select the small-item cases. No company threshold is invented. A bank payment does not establish unit cost, VAT treatment, invoice total or whether it is a deposit.', '',
    'The supplied catalogue prices are test-data values, not independently verified current retail prices. Actual bank amounts vary from catalogue prices. Candidate sets are limited to the supplied groups or same-vendor/same-price catalogue items; they do not prove that other real-world products are impossible.', '',
    '## What the two stages should learn', '',
    'Moduler identifies plausible purchases from the visible packet and can say the exact item is unknown. The engine uses confirmed identity, purpose and policy to assess treatment. A hidden purchased item in the answer key must not be reported as bank-established fact.', '',
    '`IAS16_CANDIDATE` means continue asset assessment. It is not an instruction to post PPE or calculate depreciation. Agreement among candidates means a shared candidate route, not that every posting prerequisite is satisfied. Different routes require a purchase-identification question.', '',
    'Original labels are retained unchanged. Separate review flags identify uncertain expense rationales, fit-out materials, and the ambiguous stand-adjustment description. No final accounting decision is encoded for these disputed cases.', '',
    'Keep the same `split_group` together in any future train/test split so repeated purchases or alternative items from one ambiguity group do not leak between sets. This pack has not been used to measure engine performance.', '',
    '## Ambiguity exercises', '']
for g in group_examples:
    lines += [f"### {g['group']}", '', f"Corpus action: {g['corpus_group']['engine_should']}.", '']
    lines += [f"- {c['item']} — catalogue £{c['catalogue_price_gbp']:,.2f}; {c['corpus_treatment']}." for c in g['candidates']]
    lines += ['', g['lesson'], '']
    if g['question']:
        lines += ['Ask: ' + g['question'], '']
    lines += [f"Source: Small Items LABELS.xlsx / Ambiguity groups / {g['source_range']}.", '']

lines += ['## Worked item examples', '', 'One real transaction illustrates each catalogue item. Alternative possibilities remain visible even though the answer key names the purchased item.', '']
for index, ((vendor, name), cases) in enumerate(sorted(by_item.items()), 1):
    entry, target = min(cases, key=lambda pair: (abs(pair[0]['input']['amount'] - pair[1]['corpus_answer']['list_price_gbp']), pair[0]['example_id']))
    inp, answer, eng, src = entry['input'], target['corpus_answer'], target['engine_example'], target['source']
    candidates = target['identification_example']['plausible_catalogue_candidates']
    lines += [f'### {index:02d}. {vendor}: {name}', '',
        f"Bank packet: {entry['example_id']}; {inp['date_transacted']}; £{inp['amount']:,.2f}; {inp['description']}.", '',
        f"Answer-key item: {name}. Catalogue price £{answer['list_price_gbp']:,.2f}. {len(cases)} source transactions cover this item.", '',
        'Candidate identification: ' + '; '.join(c['item'] for c in candidates) + '.', '',
        f"Corpus result: {answer['treatment']}; {answer['engine_should']}.", '',
        'Corpus reasoning (unchanged): ' + answer['ifrs_basis'], '',
        'Proposed next stage: ' + eng['proposed_next_stage'] + '.', '',
        'Once identity is confirmed: ' + eng['after_identity_confirmed'], '']
    if eng['clarifying_question']:
        lines += ['Ask: ' + eng['clarifying_question'], '']
    if not eng['in_small_item_scope']:
        lines += ['Scope: this payment is at least £1,000. Bypass Moduler; keep the existing normal assessment route.', '']
    lines += ['Review: ' + f for f in target['review_flags']]
    lines += ['', f"Source: FEED / Bank feed / {src['feed_range']}; LABELS / Answers / {src['labels_range']}; Item catalogue / {src['catalogue_range']}.", '']
(OUT / 'EXAMPLES.md').write_text('\n'.join(lines), encoding='utf-8')

manifest = {'source_directory': str(SOURCE), 'source_sha256': before, 'transactions': len(inputs),
    'distinct_item_examples': len(by_item), 'vendors': len({key[0] for key in by_item}),
    'small_item_transactions': sum(t['engine_example']['in_small_item_scope'] for t in targets),
    'above_limit_controls': sum(not t['engine_example']['in_small_item_scope'] for t in targets),
    'ambiguity_groups': len(groups), 'corpus_actions': dict(Counter(t['corpus_answer']['engine_should'] for t in targets)),
    'corpus_treatments': dict(Counter(t['corpus_answer']['treatment'] for t in targets)),
    'source_files_unchanged': before == {p.name: sha(p) for p in paths}, 'engine_modified': False}
assert manifest['source_files_unchanged']
assert len(by_item) == 79 and len(groups) == 10
assert manifest['small_item_transactions'] == 558 and manifest['above_limit_controls'] == 42
(OUT / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')

# Reload deliverables and independently compare every input/label with its source row.
saved_inputs = [json.loads(s) for s in (OUT / 'moduler_inputs.jsonl').read_text(encoding='utf-8').splitlines()]
saved_targets = [json.loads(s) for s in (OUT / 'example_targets.jsonl').read_text(encoding='utf-8').splitlines()]
raw_by_id = {r['txn_uid']: r for _, r in bank}
assert len(saved_inputs) == len(saved_targets) == 600
assert {r['example_id'] for r in saved_inputs} == {r['example_id'] for r in saved_targets}
for i, t in zip(saved_inputs, saved_targets):
    assert i['example_id'] == t['example_id']
    assert set(i['input']) == {'date_transacted', 'amount', 'currency', 'description'}
    assert all(v == raw_by_id[i['example_id']][k] for k, v in i['input'].items())
    assert t['corpus_answer'] == answer_map[i['example_id']][1]
print(json.dumps(manifest, indent=2))
print('Validation passed: unique joins, all catalogue items, candidate agreement, input isolation, unchanged original answers, saved-file reload, and unchanged source hashes.')
