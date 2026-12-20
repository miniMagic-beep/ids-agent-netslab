"""Compare the final evaluations of all models, plus two non-LLM baselines.

Written by Claude (2026-12-20).

Usage
-----
    python -m src.eval.compare_final
    python -m src.eval.compare_final --glob 'runs/test_final_*/final_results.csv' --out-dir runs/test_final_comparison

Reads every runs/final_*/final_results.csv (the 'all' rows if a model has several repeats, else
repeat 1) and adds two rows computed from the saved detector outputs (artifacts/case_sets/*/detector.csv)
on the same cases:
  detector alone                                   the detector's predicted class, always decides
  threshold baseline (decline if margin < 0.4)     the same, but undecided when det_margin < 0.4
The baselines have quality metrics only (they were not run inside the measured harness).

Writes <out-dir>/final_comparison.md (tables EASY, HARD, OVERALL) and <out-dir>/energy_vs_f1.png
(total energy per investigation vs macro F1, one colour per model, one marker per block).
"""
import argparse
import csv
import glob
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pandas as pd

from src.eval.scoring import detector_predictions, quality

BLOCKS = ['EASY', 'HARD', 'OVERALL']
THRESHOLD = 0.4
COLUMNS = [('accuracy', 'accuracy', 3), ('macro_f1', 'macro F1', 3), ('fpr', 'FPR', 3),
           ('coverage', 'coverage', 3), ('abstention_rate', 'abstention', 3),
           ('total_energy_J_mean', 'total energy / inv. (J)', 0),
           ('energy_above_idle_J_mean', 'energy above idle / inv. (J)', 0),
           ('latency_s_mean', 'latency / inv. (s)', 1), ('peak_vram_MB_mean', 'peak VRAM (MB)', 0)]
SERIES_COLORS = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17']   # fixed order, never cycled
MARKERS = {'EASY': 'o', 'HARD': '^', 'OVERALL': 's'}


def model_rows(pattern):
    rows = []
    for path in sorted(glob.glob(pattern)):
        df = pd.read_csv(path, dtype={'repeat': str})
        chosen = df[df['repeat'] == 'all'] if (df['repeat'] == 'all').any() else df[df['repeat'] == '1']
        rows.append(chosen.assign(source=path, pod=pod_of(path)))
    if not rows:
        raise SystemExit(f'no final_results.csv matches {pattern}')
    out = pd.concat(rows, ignore_index=True)
    base = out['model'].copy()
    configs_per_model = out.groupby(base)['config'].transform('nunique')
    if (configs_per_model > 1).any():                 # same model, several configs: add the config name
        out['model'] = out['model'] + out['config'].where(configs_per_model > 1, '').map(
            lambda c: f' ({Path(c).stem})' if c else '')
    if out['pod'].nunique() > 1:                      # runs on different GPU servers: label each row with its pod
        out['model'] = out['model'] + ' [pod ' + out['pod'].str[:6] + ']'
    return out


def pod_of(final_results_path):
    """Hostname of the GPU server a run was measured on (hardware.json of its first repeat)."""
    hardware = Path(str(Path(final_results_path).parent) + '_r1') / 'hardware.json'
    try:
        return json.loads(hardware.read_text())['gpu_server']['hostname']
    except Exception:
        return 'unknown'


def case_ids_of(results):
    """The case IDs the models were scored on (final_cases.csv next to each final_results.csv)."""
    ids = None
    for source in results['source'].unique():
        cases = pd.read_csv(Path(source).parent / 'final_cases.csv')
        these = list(dict.fromkeys(cases['case_id']))
        if ids is not None and set(ids) != set(these):
            print(f'WARNING: {source} was scored on different cases than the others')
        ids = ids or these
    return ids


def baseline_rows(case_ids, cases_file, labels_file):
    groups = {r['case_id']: r['group'] for r in csv.DictReader(open(cases_file))}
    labels = {r['case_id']: r['true_class'] for r in csv.DictReader(open(labels_file))}
    classes = sorted(set(labels.values()))
    df = pd.DataFrame({'case_id': case_ids, 'group': [groups[c] for c in case_ids],
                       'true_class': [labels[c] for c in case_ids]})
    rows = []
    for name, threshold in [('detector alone', None),
                            (f'threshold baseline (decline if margin < {THRESHOLD})', THRESHOLD)]:
        df['pred'] = detector_predictions(case_ids, threshold).values
        parts = {'EASY': df[df['group'] == 'easy'], 'HARD': df[df['group'] == 'hard'], 'OVERALL': df}
        rows += [{'model': name, 'block': block} | quality(part, classes) for block, part in parts.items()]
    return pd.DataFrame(rows)


def fmt(value, digits):
    return '–' if value is None or pd.isna(value) else f'{value:,.{digits}f}'


def table(df, block):
    part = df[df['block'] == block]
    lines = ['| model | ' + ' | '.join(label for _, label, _ in COLUMNS) + ' |',
             '|---|' + '---:|' * len(COLUMNS)]
    for _, row in part.iterrows():
        lines.append(f'| {row["model"]} | ' + ' | '.join(fmt(row.get(key), d) for key, _, d in COLUMNS) + ' |')
    n = part['n_cases'].dropna()
    return [f'## {block}' + (f' ({int(n.iloc[0])} cases)' if len(n) else ''), ''] + lines + ['']


def plot(models, path):
    fig, ax = plt.subplots(figsize=(7, 4.5), dpi=150)
    plotted = 0
    for i, (model, part) in enumerate(models.groupby('model', sort=False)):
        color = SERIES_COLORS[i % len(SERIES_COLORS)]
        for block in BLOCKS:
            row = part[part['block'] == block]
            x, y = row['total_energy_J_mean'].iloc[0], row['macro_f1'].iloc[0]
            if pd.isna(x) or pd.isna(y):
                continue
            ax.scatter(x, y, s=70, marker=MARKERS[block], color=color, edgecolor='white', linewidth=1.5, zorder=3)
            plotted += 1
        overall = part[part['block'] == 'OVERALL']
        if overall['total_energy_J_mean'].notna().any():
            ax.annotate(model, (overall['total_energy_J_mean'].iloc[0], overall['macro_f1'].iloc[0]),
                        textcoords='offset points', xytext=(8, 4), fontsize=9, color='#191919')
    handles = [plt.Line2D([], [], marker=m, linestyle='', color='#666666', label=b) for b, m in MARKERS.items()]
    handles += [plt.Line2D([], [], marker='o', linestyle='', color=SERIES_COLORS[i % len(SERIES_COLORS)], label=m)
                for i, m in enumerate(models['model'].unique())]
    ax.legend(handles=handles, frameon=False, fontsize=8, loc='best')
    if not plotted:
        ax.text(0.5, 0.5, 'no total energy recorded for any model\n(GPU energy server unreachable?)',
                transform=ax.transAxes, ha='center', va='center', color='#666666')
    ax.set_xlabel('total energy per investigation (J): GPU + local CPU + local RAM')
    ax.set_ylabel('macro F1')
    ax.set_ylim(-0.04, 1.04)                     # room for markers at F1 = 0 or 1
    ax.grid(color='#e5e5e5', linewidth=0.8, zorder=0)
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    ax.set_title('Energy vs macro F1 per model (EASY / HARD / OVERALL)', fontsize=10, loc='left')
    fig.tight_layout()
    fig.savefig(path)


def main():
    parser = argparse.ArgumentParser(description='Compare final evaluations of all models plus baselines.')
    parser.add_argument('--glob', default='runs/final_*/final_results.csv')
    parser.add_argument('--cases', default='cases/final60.csv')
    parser.add_argument('--labels', default='cases/final60_labels.csv')
    parser.add_argument('--out-dir', default='results')
    args = parser.parse_args()

    models = model_rows(args.glob)
    models = models[models['block'].isin(BLOCKS)]
    baselines = baseline_rows(case_ids_of(models), args.cases, args.labels)
    combined = pd.concat([models, baselines], ignore_index=True)

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    lines = ['# Final comparison', '',
             'Models: one row per `runs/final_*/final_results.csv` (mean over repeats if there are several). '
             'Baselines: the saved detector outputs on the same cases, quality only (not measured: –). '
             'Energy, latency and VRAM are means per investigation, warm-up excluded. '
             'Undecided and failed cases count as wrong; definitions in `src/eval/scoring.py`.', '']
    for block in BLOCKS:
        lines += table(combined, block)
    (out / 'final_comparison.md').write_text('\n'.join(lines))
    plot(models, out / 'energy_vs_f1.png')
    print('\n'.join(lines))
    print(f'written: {out}/final_comparison.md, {out}/energy_vs_f1.png')


if __name__ == '__main__':
    main()
