"""Benign reference for the inspect_traffic tool: percentiles of every flow field.

Built from BENIGN rows of the TRAIN split only (same split as the detector and the cases),
leaving out the bulk sessions: 2 uids with 9,720 near-identical HTTP flows each, which are
39 % of benign train flows and would otherwise set the median (see reports/BENIGN_PROFILE.md).

  numeric field     -> percentiles p1 p5 p25 p50 p75 p95 p99, plus min, max, iqr, zero_share
  categorical field -> share of benign flows for every value seen

Writes artifacts/statistics/benign_reference.json
Usage: python -m src.prep.benign_reference
"""
import json
from pathlib import Path

import pandas as pd

import ids_pipeline as P
from src.prep.make_cases import TARGET, load_split

OUT = Path('artifacts/statistics/benign_reference.json')
BULK_MIN = 1000                              # a uid with this many benign flows is a bulk session
PERCENTILES = [1, 5, 25, 50, 75, 95, 99]


def numeric_reference(x):
    q = x.quantile([p / 100 for p in PERCENTILES])
    ref = {f'p{p}': float(q[p / 100]) for p in PERCENTILES}
    ref.update(min=float(x.min()), max=float(x.max()),
               iqr=ref['p75'] - ref['p25'], zero_share=round(float((x == 0).mean()), 4))
    return ref


def categorical_reference(s):
    shares = s.astype(str).value_counts(normalize=True)
    return {'n_values': int(len(shares)), 'shares': shares.round(5).to_dict()}


def build_reference(train):
    benign = train[train[TARGET] == 'benign']
    flows_per_uid = benign['uid'].map(benign['uid'].value_counts())
    reference = benign[flows_per_uid < BULK_MIN]          # drop bulk sessions

    numeric = {c: numeric_reference(pd.to_numeric(reference[c], errors='coerce').dropna())
               for c in P.RAW_NUM_COLS}
    categorical = {c: categorical_reference(reference[c]) for c in P.CAT_COLS}
    return {
        'description': 'benign TRAIN-split flows, bulk sessions excluded (see src/prep/benign_reference.py)',
        'n_flows': int(len(reference)),
        'n_bulk_flows_excluded': int(len(benign) - len(reference)),
        'bulk_session_min_flows': BULK_MIN,
        'numeric': numeric,
        'categorical': categorical,
    }


def main():
    train, _ = load_split()                  # test split is never read here
    ref = build_reference(train)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(ref, indent=1))
    print(f'wrote {OUT}: {ref["n_flows"]:,} benign flows '
          f'({ref["n_bulk_flows_excluded"]:,} bulk-session flows excluded), '
          f'{len(ref["numeric"])} numeric + {len(ref["categorical"])} categorical fields')


if __name__ == '__main__':
    main()
