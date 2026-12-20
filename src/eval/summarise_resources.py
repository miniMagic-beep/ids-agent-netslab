"""Mean ± std per investigation of the resources.csv written by src/agent/run_batch.py.

Written by Claude (2026-12-20).

Usage
-----
    python -m src.eval.summarise_resources runs/main_agent/<batch>/resources.csv [more.csv ...]
    python -m src.eval.summarise_resources runs/main_agent/*/resources.csv --by-group --out summary.csv

Warm-up rows are excluded. Rows are grouped by config (and by group, easy/hard, with --by-group).
energy above idle = total_energy_J - idle_W x latency_s: the energy_above_idle_J column of resources.csv,
or for older files computed with idle_W from the hardware.json next to it (the GPU server's idle power). Empty values (not measured) are skipped, never
filled in: n_<metric> says how many runs each mean is over.
Writes the table to summary.csv (default: next to the first input file).
"""
import argparse
import json
from pathlib import Path

import pandas as pd

METRICS = ['latency_s', 'tokens_in', 'tokens_out', 'llm_calls', 'tool_calls', 'peak_vram_MB',
           'peak_rss_MB', 'gpu_energy_J', 'local_energy_J', 'total_energy_J', 'energy_above_idle_J']


def load(path):
    path = Path(path)
    df = pd.read_csv(path)
    hardware = path.parent / 'hardware.json'
    idle_w = json.loads(hardware.read_text()).get('idle_W') if hardware.exists() else None
    df['idle_W'] = idle_w
    df['source'] = str(path)
    return df


def drop_warmups(df):
    """Rows that are not warm-ups: group == 'warmup' (current files) or warmup == True (older files)."""
    keep = df['group'].astype(str).ne('warmup')
    if 'warmup' in df:
        keep &= ~df['warmup'].astype(str).str.lower().eq('true')
    return df[keep].copy()


def summarise(df, by_group=False):
    df = drop_warmups(df)
    for column in METRICS + ['local_cpu_energy_J', 'local_ram_energy_J', 'idle_W']:
        if column in df:
            df[column] = pd.to_numeric(df[column], errors='coerce')
    df['local_energy_J'] = df['local_cpu_energy_J'] + df['local_ram_energy_J']        # NaN if either is missing
    if 'energy_above_idle_J' not in df:                                                # older resources.csv
        df['energy_above_idle_J'] = df['total_energy_J'] - df['idle_W'] * df['latency_s']

    keys = ['config', 'model'] + (['group'] if by_group else [])
    rows = []
    for key, part in df.groupby(keys, dropna=False):
        row = dict(zip(keys, key)) | {'n_runs': len(part)}
        for metric in METRICS:
            values = part[metric].dropna()
            row[f'{metric}_mean'] = values.mean() if len(values) else None
            row[f'{metric}_std'] = values.std(ddof=1) if len(values) > 1 else None
            row[f'n_{metric}'] = len(values)
        rows.append(row)
    return pd.DataFrame(rows), keys


def pretty(table, keys):
    """One line per metric, one column per config/group: 'mean ± std (n)'."""
    def cell(row, metric):
        mean, std, n = row[f'{metric}_mean'], row[f'{metric}_std'], row[f'n_{metric}']
        if n == 0 or pd.isna(mean):
            return '–'
        return f'{mean:,.1f}' + (f' ± {std:,.1f}' if pd.notna(std) else '') + f' (n={n})'
    columns = {' / '.join(str(row[k]) for k in keys): {m: cell(row, m) for m in METRICS}
               for _, row in table.iterrows()}
    return pd.DataFrame(columns)


def main():
    parser = argparse.ArgumentParser(description='Summarise resources.csv files (mean ± std per investigation).')
    parser.add_argument('files', nargs='+', help='one or more resources.csv')
    parser.add_argument('--by-group', action='store_true', help='also split by group (easy / hard)')
    parser.add_argument('--out', help='output CSV (default: summary.csv next to the first input)')
    args = parser.parse_args()

    df = pd.concat([load(path) for path in args.files], ignore_index=True)
    table, keys = summarise(df, args.by_group)
    with pd.option_context('display.width', 200, 'display.max_columns', None, 'display.max_colwidth', 40):
        print(f'per investigation, mean ± std (warm-ups excluded), {len(args.files)} file(s)\n')
        print(pretty(table, keys).to_string())
    out = Path(args.out) if args.out else Path(args.files[0]).parent / 'summary.csv'
    table.to_csv(out, index=False)
    print(f'\nwritten: {out}')


if __name__ == '__main__':
    main()
