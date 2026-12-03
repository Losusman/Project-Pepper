"""Publish the user's requested plain examples, without speculative alternatives."""
import json
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parent
OLD = OUT.parent / 'moduler_examples_20260908'


def read(name):
    return [json.loads(line) for line in name.read_text(encoding='utf-8').splitlines()]


def write(name, rows):
    name.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')


new_inputs = read(OUT / 'moduler_inputs.jsonl')
new_targets = read(OUT / 'example_targets.jsonl')
simple, targets, by_item = [], [], defaultdict(list)
for inp, target in zip(new_inputs, new_targets):
    assert inp['example_id'] == target['example_id']
    # Idempotent: also accept the cleaned target schema on a later rerun.
    answer = target['corpus_answer']
    row = {'bank_description': inp['input']['description'], 'amount_gbp': inp['input']['amount'],
           'item': answer['item'], 'result': answer['treatment']}
    simple.append(row)
    by_item[(answer['vendor'], answer['item'])].append((row, answer['list_price_gbp']))
    targets.append({'example_id': inp['example_id'], 'source': target['source'],
        'item': answer['item'], 'result': answer['treatment'], 'corpus_answer': answer,
        'item_basis': 'Supplied answer key, not identified from the bank narrative.',
        'below_1000_gbp': inp['input']['amount'] < 1000,
        'review_flags': target.get('review_flags', [])})
write(OUT / 'examples.jsonl', simple)
write(OUT / 'example_targets.jsonl', targets)
lines = ['# Small Items examples', '',
    'All 600 transaction examples from the supplied answer key.', '',
    'Items and results below are the supplied labels, not guesses from the statement. IAS16_CANDIDATE remains an asset candidate, not a final capitalisation decision. Source references and label-review notes are kept separately in example_targets.jsonl.', '']
for row in simple:
    lines += [f"Bank description: {row['bank_description']}",
              f"Amount: £{row['amount_gbp']:,.2f}",
              f"Item: {row['item']}",
              f"Result: {row['result']}", '', '---', '']
(OUT / 'EXAMPLES.md').write_text('\n'.join(lines), encoding='utf-8')

# Correct the earlier pack as well: its source names categories, not exact products.
old_inputs = read(OLD / 'moduler_inputs.jsonl')
old_targets = read(OLD / 'example_targets.jsonl')
old_simple, cleaned_inputs, cleaned_targets = [], [], []
for inp, target in zip(old_inputs, old_targets):
    assert inp['example_id'] == target['example_id']
    answer = target['corpus_expected']
    old_simple.append({'bank_description': inp['input']['description'], 'amount_gbp': inp['input']['amount'],
        'source_category': answer['category'], 'result': answer['ifrs_hint']})
    cleaned_inputs.append({'example_id': inp['example_id'], 'input': inp['input']})
    cleaned_targets.append({'example_id': target['example_id'], 'source': target['source'],
        'corpus_expected': answer, 'review_flags': target.get('review_flags', []),
        'exact_item': None, 'item_basis': 'The source supplies an accounting category, not an exact purchased item.'})
write(OLD / 'examples.jsonl', old_simple)
write(OLD / 'moduler_inputs.jsonl', cleaned_inputs)
write(OLD / 'example_targets.jsonl', cleaned_targets)
old_lines = ['# Bank description examples', '',
    '373 examples. The supplied labels identify categories, not exact products. No hardware, software, repair or part-payment alternatives have been invented. Source references remain in example_targets.jsonl.', '']
for row in old_simple:
    old_lines += [f"Bank description: {row['bank_description']}", f"Amount: £{row['amount_gbp']:,.2f}",
                  f"Source category: {row['source_category']}", f"Result: {row['result']}", '', '---', '']
(OLD / 'EXAMPLES.md').write_text('\n'.join(old_lines), encoding='utf-8')

for directory, count in [(OUT, 600), (OLD, 373)]:
    saved = read(directory / 'examples.jsonl')
    assert len(saved) == count
    assert all('company' not in r and 'candidate_items' not in r for r in saved)
    manifest_path = directory / 'manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    manifest['plain_examples_count'] = count
    manifest['format'] = 'Bank description, amount, supplied item/category, single original result. No speculative identification.'
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
assert len(by_item) == 79
assert [r['result'] for r in simple] == [t['corpus_answer']['treatment'] for t in targets]
assert [r['result'] for r in old_simple] == [t['corpus_expected']['ifrs_hint'] for t in cleaned_targets]
print('Verified: 79 worked items, 600 plain new examples, 373 corrected earlier examples; results preserved; company context and speculative alternatives removed from example inputs/views.')
