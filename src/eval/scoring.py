"""Quality metrics for the final evaluation (shared by final_eval.py and compare_final.py).

Written by Claude (2026-12-20). Labels are read here only, after the runs: the agent never sees them.

Each investigation gets one predicted label:
  decision 'attack'                -> its suspected_class ('attack_unspecified' if it named none)
  decision 'benign'                -> 'benign'
  decision 'insufficient_evidence' -> 'undecided'   (abstained)
  no assessment (crashed)          -> 'failed'
A case is correct if the predicted label equals the true class; undecided and failed count as wrong.

Metrics over a block of cases (EASY / HARD / OVERALL):
  accuracy              correct / n
  selective_accuracy    correct / decided      (decided = not undecided and not failed)
  coverage              decided / n
  macro_f1              unweighted mean F1 over the true classes of the whole case set (fixed list, so
                        blocks are comparable); undecided / failed only count as a miss for the true class
  fpr                   true benign cases decided 'attack' / true benign cases (benign -> attack)
  abstention_rate       undecided / n
  incomplete_rate       (assessment marked incomplete, or failed) / n
  tool_completion_rate  required tools all succeeded (validation.required_tools_ok) / n; failed = no
  evidence_resolution   cited evidence IDs that exist / cited evidence IDs, pooled over the block
"""
import pandas as pd
from sklearn.metrics import f1_score

QUALITY = ['accuracy', 'selective_accuracy', 'coverage', 'macro_f1', 'fpr', 'abstention_rate',
           'incomplete_rate', 'tool_completion_rate', 'evidence_resolution']


def predicted_label(decision, suspected_class):
    if decision == 'attack':
        return suspected_class if suspected_class and suspected_class != 'none' else 'attack_unspecified'
    if decision == 'benign':
        return 'benign'
    if decision == 'insufficient_evidence':
        return 'undecided'
    return 'failed'


def quality(df, classes):
    """Quality metrics of one block.

    df: one row per investigation with columns true_class, pred, and (optional, agent runs only)
        incomplete, tools_ok, cited_ids, resolved_ids.
    classes: the true classes of the whole case set (for macro F1).
    """
    n = len(df)
    if n == 0:
        return {m: None for m in QUALITY} | {'n_cases': 0}
    correct = df['pred'] == df['true_class']
    decided = ~df['pred'].isin(['undecided', 'failed'])
    benign = df['true_class'] == 'benign'
    result = {
        'n_cases': n,
        'accuracy': correct.mean(),
        'selective_accuracy': correct[decided].mean() if decided.any() else None,
        'coverage': decided.mean(),
        'macro_f1': f1_score(df['true_class'], df['pred'], labels=classes, average='macro', zero_division=0),
        'fpr': ((df['pred'] != 'benign') & decided)[benign].mean() if benign.any() else None,
        'abstention_rate': (df['pred'] == 'undecided').mean(),
        'incomplete_rate': None, 'tool_completion_rate': None, 'evidence_resolution': None,
    }
    if 'incomplete' in df:
        result['incomplete_rate'] = df['incomplete'].astype(bool).mean()
        result['tool_completion_rate'] = df['tools_ok'].astype(bool).mean()
        cited = pd.to_numeric(df['cited_ids'], errors='coerce').fillna(0).sum()
        resolved = pd.to_numeric(df['resolved_ids'], errors='coerce').fillna(0).sum()
        result['evidence_resolution'] = resolved / cited if cited else None
    return result


def detector_predictions(case_ids, margin_threshold=None):
    """Predicted labels from the saved detector outputs (artifacts/case_sets/*/detector.csv).

    margin_threshold: if given, a case with det_margin below it is 'undecided' (threshold baseline).
    """
    det = pd.concat([pd.read_csv(f'artifacts/case_sets/{s}/detector.csv') for s in ('balanced50', 'hard50')])
    det = det.drop_duplicates('case_id').set_index('case_id').loc[list(case_ids)]
    pred = det['det_pred'].astype(str)
    if margin_threshold is not None:
        pred = pred.where(det['det_margin'] >= margin_threshold, 'undecided')
    return pred
