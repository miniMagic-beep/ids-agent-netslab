"""Add a balanced 100-case evaluation set (B001-B100): every class, drawn at random from the test split.

Written by Claude (2026-12-19). Unlike E001-E100 (src/prep/make_eval100.py), which is 60 % hard cases,
this set is an ordinary sample: the detector's mistakes appear only as often as they do in the data.
  - all six classes, as even as possible: 100 / 6 -> 17 for dos, web, probe, ddos; 16 for benign, bruteforce
    (the classes that are largest in the test split get the extra case)
  - rows already used as cases (C001-C012, E001-E100) are left out
  - fixed seed; IDs are shuffled so they reveal nothing about the class

Same split as make_cases.py (test split only). Appends to artifacts/cases.parquet and artifacts/labels.csv
(other rows unchanged; earlier B rows are replaced), after copying both to artifacts/backup_<date>/.
Labels and detector results go to artifacts/balanced100.csv, read only after the runs.
Also writes artifacts/case_sets/balanced50/case_ids.txt: a balanced half of the set (dos, web 9; others 8), the
first cases of each class in ID order (IDs are shuffled, so this is a random half).

Usage: python -m src.prep.make_balanced100 [--seed 0]
Run:   python -m src.agent.run_batch --cases B{001..100} --batch balanced100
       python -m src.agent.run_batch --cases $(cat artifacts/case_sets/balanced50/case_ids.txt) --batch balanced50
"""
import argparse
import shutil
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

import ids_pipeline as P
from src.prep.make_cases import FIELDS, TARGET, load_split
from src.tools.common import bundle

OUT = Path('artifacts')
N_CASES = 100
PREFIX = 'B'


def per_class_counts(test, n_cases=N_CASES):
    """n_cases split as evenly as possible; the classes with the most test rows get the remainder."""
    classes = test[TARGET].value_counts().index.tolist()          # largest first
    base, extra = divmod(n_cases, len(classes))
    return {c: base + (i < extra) for i, c in enumerate(classes)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed', type=int, default=0)
    seed = ap.parse_args().seed

    _, test = load_split()
    cases = pd.read_parquet(OUT / 'cases.parquet')
    labels = pd.read_csv(OUT / 'labels.csv')

    # leave out flows that are already cases (FIELDS are unique within the split: see load_split)
    used = cases[~cases['case_id'].str.startswith(PREFIX)][FIELDS].astype(str).agg('|'.join, axis=1)
    test = test[~test[FIELDS].astype(str).agg('|'.join, axis=1).isin(set(used))]

    counts = per_class_counts(test)
    picked = pd.concat([test[test[TARGET] == c].sample(n, random_state=seed) for c, n in counts.items()])
    picked = picked.sample(frac=1, random_state=seed).reset_index(drop=True)
    picked.insert(0, 'case_id', [f'{PREFIX}{i + 1:03d}' for i in range(len(picked))])

    # detector results, for scoring after the runs (the agent never reads this file)
    out = P.predict(bundle(), picked[FIELDS])
    probs = np.sort(out[[f'p_{c}' for c in bundle()['classes']]].values, axis=1)
    picked['det_pred'] = out['predicted'].values
    picked['det_score'] = probs[:, -1]
    picked['det_margin'] = probs[:, -1] - probs[:, -2]

    backup = OUT / f'backup_{date.today():%Y%m%d}'
    backup.mkdir(exist_ok=True)
    for name in ('cases.parquet', 'labels.csv'):
        if not (backup / name).exists():                   # keep the first backup of the day
            shutil.copy(OUT / name, backup / name)

    cases = pd.concat([cases[~cases['case_id'].str.startswith(PREFIX)], picked[['case_id'] + FIELDS]])
    labels = pd.concat([labels[~labels['case_id'].str.startswith(PREFIX)],
                        picked[['case_id', TARGET]].rename(columns={TARGET: 'label'})])
    cases.to_parquet(OUT / 'cases.parquet', index=False)
    labels.to_csv(OUT / 'labels.csv', index=False)
    picked[['case_id', TARGET, 'det_pred', 'det_score', 'det_margin']].round(4) \
        .rename(columns={TARGET: 'label'}).to_csv(OUT / 'balanced100.csv', index=False)

    # balanced half: same per-class rule, earliest IDs first
    half = per_class_counts(test, N_CASES // 2)
    ordered = picked.sort_values('case_id')
    half_ids = sorted(pd.concat([ordered[ordered[TARGET] == c].head(n) for c, n in half.items()])['case_id'])
    half_dir = OUT / 'case_sets' / f'balanced{N_CASES // 2}'
    half_dir.mkdir(parents=True, exist_ok=True)
    (half_dir / 'case_ids.txt').write_text('\n'.join(half_ids) + '\n')

    right = picked['det_pred'] == picked[TARGET]
    print(pd.DataFrame({'cases': picked[TARGET].value_counts(),
                        'detector_right': right.groupby(picked[TARGET]).sum()}))
    print(f'detector right on {right.sum()}/{len(picked)}; distinct services: {picked["service"].nunique()}, '
          f'conn_states: {picked["conn_state"].nunique()}')
    print(f'{half_dir}/case_ids.txt: {len(half_ids)} cases', half)
    print(f'wrote {len(picked)} cases ({PREFIX}001-{PREFIX}{len(picked):03d}); '
          f'cases.parquet now has {len(cases)} rows; backup in {backup}/')


if __name__ == '__main__':
    main()
