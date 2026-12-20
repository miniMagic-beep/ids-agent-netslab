"""Score a batch against the true labels and the detector: did the agent fix or catch detector errors?

Written by Claude (2026-12-18). Reads, after the runs: artifacts/labels.csv, artifacts/eval100_groups.csv
(group of each E case, if present) and each case's assessment.json, validation.json and trace.jsonl.

Agent class: suspected_class for "attack", "benign" for "benign", "abstain" for insufficient_evidence,
"crash" if no assessment was written. Detector class: run_detector's result in the trace.

Outcome per case:
  both_right          detector right, agent right
  agent_abstained     detector right, agent said insufficient_evidence
  agent_broke_it      detector right, agent wrong
  fixed               detector wrong, agent gave the true class
  caught              detector wrong, agent said insufficient_evidence (safe outcome)
  missed              detector wrong, agent wrong too
  crash               no assessment

Usage: python -m src.agent.score_eval <batch folder> [--out reports/x.csv]
"""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path


def agent_class(a):
    if a['decision'] == 'insufficient_evidence':
        return 'abstain'
    if a['decision'] == 'benign':
        return 'benign'
    return a.get('suspected_class') or 'none'


def detector_result(folder):
    for line in (folder / 'trace.jsonl').open():
        event = json.loads(line)
        if event.get('tool') == 'run_detector' and isinstance(event.get('result'), dict):
            return event['result']
    return {}


def outcome(true, det, agent):
    if agent == 'crash':
        return 'crash'
    if det == true:
        return {true: 'both_right', 'abstain': 'agent_abstained'}.get(agent, 'agent_broke_it')
    return {true: 'fixed', 'abstain': 'caught'}.get(agent, 'missed')


def score(batch_dir):
    labels = {r['case_id']: r['label'] for r in csv.DictReader(open('artifacts/labels.csv'))}
    groups_file = Path('artifacts/eval100_groups.csv')
    groups = {r['case_id']: r['group'] for r in csv.DictReader(groups_file.open())} if groups_file.exists() else {}
    rows = []
    # every case run folder (<case>-<date>-<time>-<id>/trace.jsonl), whatever the case-ID prefix
    for case_id in sorted({p.parent.name.split('-')[0] for p in batch_dir.glob('*/trace.jsonl')}):
        folder = sorted(batch_dir.glob(f'{case_id}-*'))[-1]        # latest run of the case
        det = detector_result(folder)
        row = {'case_id': case_id, 'group': groups.get(case_id, ''), 'true': labels.get(case_id, ''),
               'detector': det.get('predicted_class', ''), 'det_score': det.get('score', ''),
               'det_margin': det.get('margin_top1_top2', '')}
        if (folder / 'assessment.json').exists():
            a = json.loads((folder / 'assessment.json').read_text())
            v = json.loads((folder / 'validation.json').read_text())
            row |= {'agent': agent_class(a), 'decision': a['decision'], 'confidence': a['confidence'],
                    'valid': v['valid'], 'issues': '; '.join(v['issues']), 'elapsed_s': v['elapsed_s']}
        else:
            row |= {'agent': 'crash', 'decision': '', 'confidence': '', 'valid': False, 'issues': 'no assessment',
                    'elapsed_s': ''}
        row['outcome'] = outcome(row['true'], row['detector'], row['agent'])
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('batch_dir', type=Path)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    rows = score(args.batch_dir)
    out = args.out or args.batch_dir / 'scored.csv'
    with out.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f'{len(rows)} cases -> {out}')
    print('outcomes:', dict(Counter(r['outcome'] for r in rows)))
    by_group = Counter((r['group'], r['outcome']) for r in rows)
    for g in sorted({r['group'] for r in rows}):
        print(f'  {g or "-":16}', {o: n for (gg, o), n in by_group.items() if gg == g})


if __name__ == '__main__':
    main()
