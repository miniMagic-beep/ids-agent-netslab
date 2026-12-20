"""Store 50 hard cases as their own case set: artifacts/case_sets/hard50/.

Written by Claude (2026-12-19). No new cases or IDs: the 50 are chosen from the 60 hard cases that
already exist in E001-E100 (src/prep/make_eval100.py, test split only, see artifacts/eval100_groups.csv):
  - all 40 where the detector is wrong   (wrong_unsure 25, wrong_confident 15)
  - 10 of the 20 where it is right but unsure (correct_unsure), taken round-robin over the true
    classes, the class with the fewest cases so far first, in case-ID order (deterministic)

Writes cases.parquet (no labels), labels.csv, detector.csv, case_ids.txt and README.md.
The agent still loads the flows from artifacts/cases.parquet (same rows).

Usage: python -m src.prep.make_hard50
Run:   python -m src.agent.run_batch --cases $(cat artifacts/case_sets/hard50/case_ids.txt) --batch hard50
"""
from pathlib import Path

import pandas as pd

ART = Path('artifacts')
OUT = ART / 'case_sets' / 'hard50'
N_CORRECT_UNSURE = 10


def main():
    groups = pd.read_csv(ART / 'eval100_groups.csv').sort_values('case_id')
    wrong = groups[groups['group'].isin(['wrong_unsure', 'wrong_confident'])]
    pool = groups[groups['group'] == 'correct_unsure']

    counts = wrong['label'].value_counts().to_dict()
    queues = {label: list(g['case_id']) for label, g in pool.groupby('label')}
    extra = []
    while len(extra) < N_CORRECT_UNSURE:
        label = min((l for l in queues if queues[l]), key=lambda l: (counts.get(l, 0), l))
        extra.append(queues[label].pop(0))
        counts[label] = counts.get(label, 0) + 1

    picked = groups[groups['case_id'].isin(set(wrong['case_id']) | set(extra))]
    ids = list(picked['case_id'])
    cases = pd.read_parquet(ART / 'cases.parquet').set_index('case_id').loc[ids].reset_index()
    assert not {'label', 'attack_category'} & set(cases.columns)

    OUT.mkdir(parents=True, exist_ok=True)
    cases.to_parquet(OUT / 'cases.parquet', index=False)
    picked[['case_id', 'label']].to_csv(OUT / 'labels.csv', index=False)
    picked.to_csv(OUT / 'detector.csv', index=False)
    (OUT / 'case_ids.txt').write_text('\n'.join(ids) + '\n')
    mix = pd.crosstab(picked['group'], picked['label'], margins=True)
    (OUT / 'README.md').write_text(
        '# hard50\n\n50 hard flows from the test split, reusing case IDs from E001-E100 '
        '(no new cases). Made by `python -m src.prep.make_hard50`: all 40 cases where the detector '
        'is wrong, plus 10 where it is right but unsure (score < 0.80 or margin < 0.30).\n\n'
        + '```\n' + mix.to_string() + '\n```\n\n'
        '- cases.parquet  case_id + dataset fields only (no labels): what the agent may see\n'
        '- labels.csv     case_id,label: for scoring only, never read by the agent\n'
        '- detector.csv   group, detector prediction, score, margin: for scoring only\n'
        '- case_ids.txt   for: python -m src.agent.run_batch --cases $(cat artifacts/case_sets/hard50/case_ids.txt)\n')
    print(mix)
    print(f'wrote {len(ids)} cases to {OUT}/')


if __name__ == '__main__':
    main()
