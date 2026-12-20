"""Choose the 60 final evaluation cases: 40 easy + 20 hard, from the existing 100-case set.

Written by Claude (2026-12-20). No new cases or IDs: all 60 come from the two existing case sets
  easy  artifacts/case_sets/balanced50/  50 flows drawn at random from the test split (B ids)
  hard  artifacts/case_sets/hard50/      50 hard flows (E ids), each with a recorded hard subtype
                                         (wrong_unsure / wrong_confident / correct_unsure)

Rule (seed 42):
  easy  40 of 50, stratified by true class: each class gets its share of 40 (largest remainder,
        proportional to its count in balanced50), at least 3 per class where available;
        the cases inside a class are drawn at random (seed 42).
  hard  20 of 50, split over the hard subtypes in proportion to hard50 (largest remainder); inside
        each subtype the cases are spread over the true classes round-robin (classes in seeded random
        order, cases in seeded random order), so every subtype is mixed across classes.
The 60 rows are then shuffled (seed 42) so case order reveals neither group nor class.

Writes (labels kept apart; the agent never reads cases/):
  cases/final60.csv            case_id, group, hard_subtype      (no labels)
  cases/final60_labels.csv     case_id, true_class               (scoring only)
  cases/final60_selection.md   rule, seed, count tables

Usage: python -m src.eval.make_final_cases
"""
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
N_EASY, N_HARD, MIN_PER_CLASS = 40, 20, 3
SETS = Path('artifacts/case_sets')
OUT = Path('cases')


def largest_remainder(counts, total, minimum=0):
    """Split `total` over the keys of `counts` in proportion, each at least min(minimum, count)."""
    shares = {k: total * c / sum(counts.values()) for k, c in counts.items()}
    alloc = {k: min(c, max(int(shares[k]), minimum)) for k, c in counts.items()}
    order = sorted(counts, key=lambda k: (-(shares[k] - int(shares[k])), k))
    while sum(alloc.values()) < total:
        for k in order:
            if sum(alloc.values()) < total and alloc[k] < counts[k]:
                alloc[k] += 1
    while sum(alloc.values()) > total:                 # only if the minimum pushed it over
        k = max((k for k in alloc if alloc[k] > minimum), key=lambda k: alloc[k] - shares[k])
        alloc[k] -= 1
    return alloc


def pick_easy(det):
    alloc = largest_remainder(det['label'].value_counts().to_dict(), N_EASY, MIN_PER_CLASS)
    parts = [g.sample(alloc[c], random_state=SEED) for c, g in det.groupby('label')]
    return pd.concat(parts).assign(group='easy', hard_subtype=''), alloc


def pick_hard(det):
    alloc = largest_remainder(det['group'].value_counts().to_dict(), N_HARD)
    rng = np.random.default_rng(SEED)
    picked = []
    for subtype in sorted(alloc):
        pool = det[det['group'] == subtype]
        classes = list(rng.permutation(sorted(pool['label'].unique())))
        queues = {c: list(pool[pool['label'] == c].sample(frac=1, random_state=SEED)['case_id']) for c in classes}
        chosen = []
        while len(chosen) < alloc[subtype]:
            for c in classes:
                if queues[c] and len(chosen) < alloc[subtype]:
                    chosen.append(queues[c].pop(0))
        picked.append(pool[pool['case_id'].isin(chosen)])
    hard = pd.concat(picked).rename(columns={'group': 'hard_subtype'}).assign(group='hard')
    return hard, alloc


def main():
    easy_det = pd.read_csv(SETS / 'balanced50' / 'detector.csv')
    hard_det = pd.read_csv(SETS / 'hard50' / 'detector.csv')
    assert set(easy_det['case_id']).isdisjoint(hard_det['case_id'])
    easy, easy_alloc = pick_easy(easy_det)
    hard, hard_alloc = pick_hard(hard_det)
    final = pd.concat([easy, hard]).sample(frac=1, random_state=SEED).reset_index(drop=True)
    assert len(final) == N_EASY + N_HARD and final['case_id'].is_unique

    OUT.mkdir(exist_ok=True)
    final[['case_id', 'group', 'hard_subtype']].to_csv(OUT / 'final60.csv', index=False)
    final[['case_id', 'label']].rename(columns={'label': 'true_class'}).to_csv(OUT / 'final60_labels.csv', index=False)

    by_class = pd.crosstab(final['label'], final['group'], margins=True, margins_name='total')
    by_subtype = pd.crosstab(hard['hard_subtype'], hard['label'], margins=True, margins_name='total')
    md = f"""# final60: the final evaluation cases

Made by `python -m src.eval.make_final_cases` (seed {SEED}). No new cases: all IDs come from the existing
100-case set, `artifacts/case_sets/balanced50` (random, B ids) and `artifacts/case_sets/hard50` (hard, E ids).

## Rule
- **easy, {N_EASY} of 50** from balanced50, stratified by true class: each class gets its proportional share of
  {N_EASY} (largest remainder), at least {MIN_PER_CLASS} per class where available; cases inside a class drawn at
  random (seed {SEED}). Allocation: {easy_alloc}.
- **hard, {N_HARD} of 50** from hard50, split over the recorded hard subtypes in proportion to hard50 (largest
  remainder): {hard_alloc}. Inside each subtype the cases are spread over the true classes round-robin
  (class order and case order seeded with {SEED}).
- The 60 rows are shuffled (seed {SEED}), so case order reveals neither group nor class.

## Files
- `final60.csv`: case_id, group, hard_subtype (**no labels**; this is what the batch runner reads)
- `final60_labels.csv`: case_id, true_class (scoring only; the agent never sees it)

## Class × group
```
{by_class.to_string()}
```

## Hard subtypes × class
```
{by_subtype.to_string()}
```
"""
    (OUT / 'final60_selection.md').write_text(md)
    print(md)


if __name__ == '__main__':
    main()
