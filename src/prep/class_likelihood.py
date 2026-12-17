"""Per-class value statistics for the inspect_traffic tool (TRAIN split only).

For every field, how common each value range is in each class (benign + every attack class).
The inspector uses it to answer: "how often does a flow of class X have a value like this one?"

  numeric field     -> shared bin edges (every 5th percentile of all train flows),
                       then for each class the share of its flows that falls in each bin.
                       Bins are (edge[i-1], edge[i]]; bin 0 is "<= edge[0]", the last bin is "> edge[-1]".
  categorical field -> for each class, the share of its flows with each value.

Benign leaves out the bulk sessions, like benign_reference.py. Labels come from the train split
only; the test split (where the cases come from) is never read.

Writes artifacts/statistics/class_likelihood.json
Usage: python -m src.prep.class_likelihood
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

import ids_pipeline as P
from src.prep.benign_reference import BULK_MIN
from src.prep.make_cases import TARGET, load_split

OUT = Path('artifacts/statistics/class_likelihood.json')
EDGE_QUANTILES = np.linspace(0, 1, 21)      # 0 %, 5 %, ..., 100 %


def drop_bulk_sessions(train):
    benign = train[TARGET] == 'benign'
    flows_per_uid = train['uid'].map(train.loc[benign, 'uid'].value_counts()).fillna(0)
    return train[~(benign & (flows_per_uid >= BULK_MIN))]


def numeric_stats(x, labels):
    edges = np.unique(x.quantile(EDGE_QUANTILES).values)
    bins = np.searchsorted(edges, x.values, side='left')       # bin i = (edges[i-1], edges[i]]
    n_bins = len(edges) + 1
    shares = {}
    for cls in sorted(labels.unique()):
        counts = np.bincount(bins[(labels == cls).values], minlength=n_bins)
        shares[cls] = (counts / counts.sum()).round(5).tolist()
    return {'type': 'numeric', 'edges': edges.tolist(), 'shares': shares}


def categorical_stats(s, labels):
    s = s.astype(str)
    shares = {cls: s[labels == cls].value_counts(normalize=True).round(5).to_dict()
              for cls in sorted(labels.unique())}
    return {'type': 'categorical', 'shares': shares}


def build(train):
    train = drop_bulk_sessions(train)
    labels = train[TARGET]
    fields = {c: numeric_stats(pd.to_numeric(train[c], errors='coerce'), labels) for c in P.RAW_NUM_COLS}
    fields.update({c: categorical_stats(train[c], labels) for c in P.CAT_COLS})
    return {
        'description': 'per-class value shares, TRAIN split, benign bulk sessions excluded '
                       '(see src/prep/class_likelihood.py)',
        'n_flows': {cls: int(n) for cls, n in labels.value_counts().sort_index().items()},
        'fields': fields,
    }


def main():
    train, _ = load_split()                  # test split is never read here
    stats = build(train)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(stats, indent=1))
    print(f'wrote {OUT}: {stats["n_flows"]}')


if __name__ == '__main__':
    main()
