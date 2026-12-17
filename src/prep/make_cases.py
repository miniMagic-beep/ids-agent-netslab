"""Export the agent's inputs from the already-trained detector (no retraining).

Recreates the notebook's split exactly (de-duplicate, then hash `uid` into 20 buckets:
14 train / 3 val / 3 test), then writes to artifacts/:
  cases.parquet      case_id + dataset fields only (no labels, no IPs/ports/uid)
  labels.csv         case_id,label   (for evaluation only; the agent never reads it)
  benign_stats.json  benign reference for each dataset field, from TRAIN benign rows only

Usage: python -m src.prep.make_cases [--per-class 2] [--seed 0]
"""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

import ids_pipeline as P

DATA = Path('ids/Network_Dataset.csv')
OUT = Path('artifacts')
TARGET = 'attack_category'
FIELDS = P.CAT_COLS + P.RAW_NUM_COLS          # the dataset fields the agent may see


def load_split():
    raw = pd.read_csv(DATA, low_memory=False)
    df = raw.drop_duplicates(subset=FIELDS + [TARGET]).copy()
    amb = df.groupby(FIELDS, dropna=False)[TARGET].transform('nunique') > 1
    df = df[~amb].reset_index(drop=True)
    bucket = (pd.util.hash_pandas_object(df['uid'], index=False).values % 20).astype(int)
    part = np.select([bucket < 14, bucket < 17], ['train', 'val'], 'test')
    return df[part == 'train'], df[part == 'test']


def benign_stats(train):
    b = train[train[TARGET] == 'benign']
    stats = {}
    for c in P.RAW_NUM_COLS:
        x = pd.to_numeric(b[c], errors='coerce').dropna()
        q = x.quantile([.05, .25, .5, .75, .95])
        stats[c] = {'type': 'numeric', 'median': float(q[.5]), 'iqr': float(q[.75] - q[.25]),
                    'p5': float(q[.05]), 'p95': float(q[.95])}
    for c in P.CAT_COLS:
        freq = b[c].astype(str).value_counts(normalize=True)
        stats[c] = {'type': 'categorical', 'top_values': freq.head(10).round(4).to_dict()}
    return {'n_benign_train_rows': int(len(b)), 'fields': stats}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--per-class', type=int, default=2)
    ap.add_argument('--seed', type=int, default=0)
    a = ap.parse_args()

    train, test = load_split()
    print('test rows per class:', test[TARGET].value_counts().to_dict())
    picked = (test.groupby(TARGET).sample(a.per_class, random_state=a.seed)
              .sample(frac=1, random_state=a.seed).reset_index(drop=True))   # shuffle so IDs don't reveal class
    picked.insert(0, 'case_id', [f'C{i + 1:03d}' for i in range(len(picked))])

    OUT.mkdir(exist_ok=True)
    picked[['case_id'] + FIELDS].to_parquet(OUT / 'cases.parquet', index=False)
    picked[['case_id', TARGET]].rename(columns={TARGET: 'label'}).to_csv(OUT / 'labels.csv', index=False)
    (OUT / 'benign_stats.json').write_text(json.dumps(benign_stats(train), indent=1))
    print(f'wrote {len(picked)} cases, labels and benign stats to {OUT}/')


if __name__ == '__main__':
    main()
