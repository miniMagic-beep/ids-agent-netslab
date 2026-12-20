"""Add a 100-case evaluation set (E001-E100) with hard cases, next to the 12 random cases C001-C012.

Written by Claude (2026-12-18). Same split as make_cases.py (test split only). The detector is run
over the whole test split, and cases are drawn (fixed seed) from four groups:
  random              40  normal traffic: 10 benign + 6 per attack class
  wrong_unsure        25  detector predicts the wrong class, below the policy thresholds
  wrong_confident     15  detector predicts the wrong class, above the thresholds
  correct_unsure      20  detector is right, but below the thresholds
"Below the thresholds" = score < attack_min_score or margin < attack_min_margin (configs, 0.80 / 0.30).
Within each hard group the cases are spread as evenly as possible over the true classes.

Appends to artifacts/cases.parquet and artifacts/labels.csv (rows C001-C012 are kept unchanged;
earlier E rows are replaced). The group of each case goes to artifacts/eval100_groups.csv, which,
like labels.csv, is read only after the runs. IDs are shuffled so they reveal neither class nor group.

Usage: python -m src.prep.make_eval100 [--seed 0]
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

import ids_pipeline as P
from src.prep.make_cases import FIELDS, TARGET, load_split
from src.tools.common import bundle

OUT = Path('artifacts')
MIN_SCORE, MIN_MARGIN = 0.80, 0.30
GROUPS = {'wrong_unsure': 25, 'wrong_confident': 15, 'correct_unsure': 20}
RANDOM_PER_CLASS = {'benign': 10}          # other classes: 6
RANDOM_DEFAULT = 6


def spread_sample(df, n, seed):
    """n rows, as evenly as possible over the true classes (small classes give all they have)."""
    rng = np.random.default_rng(seed)
    pools = {c: g.sample(frac=1, random_state=seed) for c, g in df.groupby(TARGET)}
    taken = {c: 0 for c in pools}
    picked = []
    while len(picked) < n and any(taken[c] < len(pools[c]) for c in pools):
        for c in rng.permutation(sorted(pools)):
            if len(picked) < n and taken[c] < len(pools[c]):
                picked.append(pools[c].iloc[taken[c]])
                taken[c] += 1
    return pd.DataFrame(picked)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed', type=int, default=0)
    seed = ap.parse_args().seed

    _, test = load_split()
    test = test.reset_index(drop=True)
    out = P.predict(bundle(), test[FIELDS])
    probs = np.sort(out[[f'p_{c}' for c in bundle()['classes']]].values, axis=1)
    test['det_pred'] = out['predicted'].values
    test['det_score'] = probs[:, -1]
    test['det_margin'] = probs[:, -1] - probs[:, -2]
    wrong = test['det_pred'] != test[TARGET]
    unsure = (test['det_score'] < MIN_SCORE) | (test['det_margin'] < MIN_MARGIN)
    pools = {'wrong_unsure': test[wrong & unsure], 'wrong_confident': test[wrong & ~unsure],
             'correct_unsure': test[~wrong & unsure]}

    parts = [g.sample(RANDOM_PER_CLASS.get(c, RANDOM_DEFAULT), random_state=seed).assign(group='random')
             for c, g in test.groupby(TARGET)]
    parts += [spread_sample(pools[name], n, seed).assign(group=name) for name, n in GROUPS.items()]
    picked = pd.concat(parts).sample(frac=1, random_state=seed).reset_index(drop=True)
    picked.insert(0, 'case_id', [f'E{i + 1:03d}' for i in range(len(picked))])

    cases = pd.read_parquet(OUT / 'cases.parquet')
    labels = pd.read_csv(OUT / 'labels.csv')
    cases = pd.concat([cases[~cases['case_id'].str.startswith('E')], picked[['case_id'] + FIELDS]])
    labels = pd.concat([labels[~labels['case_id'].str.startswith('E')],
                        picked[['case_id', TARGET]].rename(columns={TARGET: 'label'})])
    cases.to_parquet(OUT / 'cases.parquet', index=False)
    labels.to_csv(OUT / 'labels.csv', index=False)
    picked[['case_id', TARGET, 'group', 'det_pred', 'det_score', 'det_margin']].round(4) \
        .rename(columns={TARGET: 'label'}).to_csv(OUT / 'eval100_groups.csv', index=False)
    print(picked.groupby(['group', TARGET]).size().unstack(fill_value=0))
    print(f'wrote {len(picked)} cases (E001-E{len(picked):03d}); cases.parquet now has {len(cases)} rows')


if __name__ == '__main__':
    main()
