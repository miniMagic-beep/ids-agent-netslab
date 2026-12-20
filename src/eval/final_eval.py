"""Final evaluation of one model: run the final case set with energy measurement, then score it.

Written by Claude (2026-12-20). The agent is run unchanged, through src/agent/run_batch.py.

Usage
-----
    python -m src.eval.final_eval --config configs/final_27b.yaml --cases cases/final60.csv --repeats 1
    python -m src.eval.final_eval --config configs/final_9b.yaml --cases cases/final60.csv --only B008 E013 --name test_final
    python -m src.eval.final_eval --mode normal        # = --config configs/final_9b.yaml
    python -m src.eval.final_eval --mode efficient     # = --config configs/final_9b_efficient.yaml, folder <name>_eff_...
    python -m src.eval.final_eval --mode efficient --one B013
        # energy of ONE investigation: no idle baseline (energy_above_idle_J empty), no warm-up case

What it does
  1. Checks with the Ollama API (/api/ps) that this model, and no other, is loaded and 100 % on the GPU
     (loads it first, with the config's num_ctx and keep_alive, if nothing is loaded). Aborts otherwise.
  2. For each repeat k: runs src.agent.run_batch with energy on (hardware.json, 60 s idle, one warm-up
     case, then every case once) into runs/<name>_<model>_r<k>/. Prints the average time per case
     after the first 3 cases.
  3. Scores every repeat against the labels (cases/final60_labels.csv, read only here) and writes
     runs/<name>_<model>/final_results.csv and final_results.md: quality and resources (warm-up
     excluded, mean ± std per investigation) in the blocks EASY, HARD, OVERALL (all cases,
     case-weighted) and GROUP AVG (simple mean of EASY and HARD). With --repeats > 1 also the mean ±
     std across repeats (rows with repeat = 'all').

Run folder location: the final configs keep runs_dir: runs/main_agent (they differ from the main
config only in the model). To put the runs in runs/<name>_<model>_r<k>/, this script writes a copy of
the config into runs/<name>_<model>/ with ONLY runs_dir changed to 'runs', and runs the agent with
that copy (same file name, so resources.csv's config column is unchanged).
Metric definitions: src/eval/scoring.py.
"""
import argparse
import csv
import json
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pandas as pd
import yaml

from src.eval.scoring import QUALITY, predicted_label, quality
from src.eval.summarise_resources import METRICS as RESOURCES, drop_warmups
from src.eval.modes import MODES

BLOCKS = ['EASY', 'HARD', 'OVERALL']
GROUP_AVG = 'GROUP AVG'
FIRST_N = 3


def model_slug(model):
    return model.replace(':', '-').replace('/', '-')          # as batch_folder_name in main_agent


# ---- 1. Ollama check -----------------------------------------------------------------------

def ollama(base_url, path, body=None, timeout=30):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(base_url.rstrip('/') + path, data=data,
                                     headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read() or b'{}')


def check_ollama(config):
    """Abort unless this model, and only this model, is loaded and fully on the GPU."""
    llm = config['llm']
    base, model, num_ctx = llm['base_url'], llm['model'], llm.get('num_ctx')
    unload = 'curl {base}/api/generate -d \'{{"model": "{name}", "keep_alive": 0}}\''
    try:
        loaded = ollama(base, '/api/ps')['models']
    except Exception as error:
        sys.exit(f'ABORT: cannot reach Ollama at {base}/api/ps: {error}')
    others = [m['name'] for m in loaded if m['name'] != model]
    if others:
        sys.exit(f'ABORT: other model(s) loaded on the server: {others}. Unload them first, e.g.\n  '
                 + '\n  '.join(unload.format(base=base, name=name) for name in others))
    if not loaded:
        print(f'loading {model} (num_ctx {num_ctx}) ...', flush=True)
        options = {'num_ctx': num_ctx} if num_ctx else {}
        ollama(base, '/api/generate', {'model': model, 'keep_alive': llm.get('keep_alive', '5m'),
                                       'options': options}, timeout=900)
        loaded = ollama(base, '/api/ps')['models']
    entry = next((m for m in loaded if m['name'] == model), None)
    if entry is None:
        sys.exit(f'ABORT: {model} is not loaded (loaded: {[m["name"] for m in loaded]})')
    size, vram = entry.get('size', 0), entry.get('size_vram', 0)
    if not size or vram < size:
        sys.exit(f'ABORT: {model} is only {vram / size:.0%} on the GPU ({vram} of {size} bytes)'
                 if size else f'ABORT: /api/ps gives no size for {model}')
    if num_ctx and entry.get('context_length') and entry['context_length'] != num_ctx:
        sys.exit(f'ABORT: {model} is loaded with context {entry["context_length"]}, the config uses {num_ctx}; '
                 f'unload it ({unload.format(base=base, name=model)}) and rerun')
    print(f'Ollama check OK: only {model} loaded, 100% on GPU ({vram / 2**30:.1f} GiB), '
          f'context {entry.get("context_length")}', flush=True)


def check_energy_server(url):
    """Abort unless the GPU energy server can start and stop a measurement. A final run needs energy;
    e.g. a measurement left open by a killed run makes the server refuse every /start (409)."""
    from src.eval.energy import GpuEnergyClient
    gpu, probe = GpuEnergyClient(url), f'final_eval_probe_{int(time.time())}'
    started = gpu.start(probe, 'none', 'none', 0)
    stopped = gpu.stop(probe) if started is not None else None
    if stopped is None or stopped.get('gpu_energy_J') is None:
        sys.exit(f'ABORT: the energy server at {url} cannot start/stop a measurement (see the warning above). '
                 'If a run was killed mid-case, POST /stop its run_id first.')
    print(f'Energy server check OK ({stopped.get("energy_method")})', flush=True)


# ---- 2. running -------------------------------------------------------------------------------

def derived_config(config_path, results_dir):
    """A copy of the config with only runs_dir changed to 'runs' (see module docstring)."""
    text = Path(config_path).read_text()
    new, count = re.subn(r'^runs_dir:.*$', 'runs_dir: runs', text, flags=re.M)
    if count != 1:
        sys.exit(f'ABORT: expected one runs_dir line in {config_path}, found {count}')
    path = results_dir / Path(config_path).name
    path.write_text(f'# Copy of {config_path} made by src/eval/final_eval.py: only runs_dir changed.\n' + new)
    return path


def report_first_cases(resources_file, n_cases, process):
    """Print the average time per case once the first 3 (non-warm-up) cases are done."""
    target = min(FIRST_N, n_cases)
    while True:
        finished = process.poll() is not None          # checked first: one last look after the batch ends
        if resources_file.exists():
            rows = [r for r in csv.DictReader(resources_file.open()) if r['group'] != 'warmup']
            if len(rows) >= target:
                mean = sum(float(r['latency_s']) for r in rows[:target]) / target
                left = n_cases - len(rows)
                print(f'>>> average {mean:.1f} s per case over the first {target} cases; '
                      f'~{left * mean / 60:.0f} min left for this repeat ({left} cases)', flush=True)
                return
        if finished:
            return
        time.sleep(2)


def run_repeat(repeat, config_copy, args, case_ids, batch_dir):
    command = [sys.executable, '-m', 'src.agent.run_batch', '--config', str(config_copy),
               '--cases-file', args.cases, '--cases', *case_ids, '--repeats', '1',
               '--first-repeat', str(repeat), '--batch-started', args.name, '--batch', f'r{repeat}',
               '--energy-url', args.energy_url] + (['--no-idle', '--no-warmup'] if args.one else [])
    print(f'\n=== repeat {repeat}: {batch_dir}/\n$ {" ".join(command)}', flush=True)
    process = subprocess.Popen(command)
    watcher = threading.Thread(target=report_first_cases,
                               args=(batch_dir / 'resources.csv', len(case_ids), process), daemon=True)
    watcher.start()
    process.wait()
    watcher.join()
    if process.returncode != 0:
        sys.exit(f'ABORT: run_batch failed (exit {process.returncode})')


# ---- 3. scoring -----------------------------------------------------------------------------

def load_repeat(batch_dir, cases, labels):
    """One row per case: group, true_class, pred, quality inputs and resource columns."""
    rows = []
    batch = {r['case_id']: r for r in csv.DictReader((batch_dir / 'batch.csv').open())}
    for case_id, group in cases.items():
        row = {'case_id': case_id, 'group': group, 'true_class': labels[case_id], 'pred': 'failed',
               'incomplete': True, 'tools_ok': False, 'cited_ids': 0, 'resolved_ids': 0}
        folder = batch_dir / batch.get(case_id, {}).get('run_folder', '-')
        if (folder / 'assessment.json').exists():
            assessment = json.loads((folder / 'assessment.json').read_text())
            validation = json.loads((folder / 'validation.json').read_text())
            row |= {'pred': predicted_label(assessment['decision'], assessment.get('suspected_class')),
                    'incomplete': bool(assessment.get('incomplete')),
                    'tools_ok': bool(validation.get('required_tools_ok')),
                    'cited_ids': validation.get('cited_ids', 0), 'resolved_ids': validation.get('resolved_ids', 0)}
        rows.append(row)
    df = pd.DataFrame(rows)
    resources = drop_warmups(pd.read_csv(batch_dir / 'resources.csv'))
    resources['local_energy_J'] = resources['local_cpu_energy_J'] + resources['local_ram_energy_J']
    resources = resources[['case_id'] + RESOURCES].drop_duplicates('case_id', keep='last')
    return df.merge(resources, on='case_id', how='left')


def resource_stats(df):
    out = {}
    for metric in RESOURCES:
        values = pd.to_numeric(df[metric], errors='coerce').dropna()
        out[f'{metric}_mean'] = values.mean() if len(values) else None
        out[f'{metric}_std'] = values.std(ddof=1) if len(values) > 1 else None
        out[f'{metric}_n'] = len(values)
    return out


def block_rows(df, classes):
    """{block: metrics} for EASY, HARD, OVERALL and GROUP AVG."""
    parts = {'EASY': df[df['group'] == 'easy'], 'HARD': df[df['group'] == 'hard'], 'OVERALL': df}
    blocks = {name: quality(part, classes) | resource_stats(part) for name, part in parts.items()}
    avg = {'n_cases': None}
    for key in QUALITY + [f'{m}_mean' for m in RESOURCES]:
        pair = [blocks['EASY'].get(key), blocks['HARD'].get(key)]
        avg[key] = None if None in pair or any(pd.isna(pair)) else sum(pair) / 2
    blocks[GROUP_AVG] = avg
    return blocks


def across_repeats(per_repeat, pooled):
    """Rows with repeat='all': quality = mean (± sd) over repeats; resources = pooled per investigation
    (mean ± std within runs) plus the sd of the per-repeat means."""
    result = {}
    for block in BLOCKS + [GROUP_AVG]:
        row = dict(pooled[block])
        for key in QUALITY:
            values = pd.Series([r[block].get(key) for r in per_repeat], dtype=float).dropna()
            row[key] = values.mean() if len(values) else None
            row[f'{key}_sd_repeats'] = values.std(ddof=1) if len(values) > 1 else None
        for metric in RESOURCES:
            values = pd.Series([r[block].get(f'{metric}_mean') for r in per_repeat], dtype=float).dropna()
            row[f'{metric}_sd_repeats'] = values.std(ddof=1) if len(values) > 1 else None
        result[block] = row
    return result


# ---- 4. writing ---------------------------------------------------------------------------

def fmt(value, digits=3):
    return '–' if value is None or pd.isna(value) else f'{value:,.{digits}f}'


def md_tables(blocks, across=False):
    columns = BLOCKS + [GROUP_AVG]
    head = ['| metric | ' + ' | '.join(columns) + ' |', '|---|' + '---:|' * len(columns)]
    quality_lines = list(head)
    for key in QUALITY:
        cells = []
        for b in columns:
            cell = fmt(blocks[b].get(key))
            if across and blocks[b].get(f'{key}_sd_repeats') is not None:
                cell += f' ± {fmt(blocks[b][f"{key}_sd_repeats"])}'
            cells.append(cell)
        quality_lines.append(f'| {key} | ' + ' | '.join(cells) + ' |')
    resource_lines = list(head)
    for metric in RESOURCES:
        cells = []
        for b in columns:
            mean, std = blocks[b].get(f'{metric}_mean'), blocks[b].get(f'{metric}_std')
            cell = fmt(mean, 1) + (f' ± {fmt(std, 1)}' if std is not None and not pd.isna(std) else '')
            if b != GROUP_AVG and blocks[b].get(f'{metric}_n') is not None and mean is not None and not pd.isna(mean):
                cell += f' (n={blocks[b][f"{metric}_n"]})'
            if across and blocks[b].get(f'{metric}_sd_repeats') is not None:
                cell += f' [sd over repeats {fmt(blocks[b][f"{metric}_sd_repeats"], 1)}]'
            cells.append(cell)
        resource_lines.append(f'| {metric} | ' + ' | '.join(cells) + ' |')
    n = ' | '.join(str(blocks[b].get('n_cases') or '–') for b in columns)
    return (['', f'Cases per block: {n} (EASY | HARD | OVERALL | GROUP AVG)', '', '**Quality**', ''] + quality_lines
            + ['', '**Resources per investigation** (warm-up excluded; mean ± std'
               + (' within runs, pooled over repeats' if across else '') + ')', ''] + resource_lines)


def main():
    parser = argparse.ArgumentParser(description='Final evaluation of one model (energy on).')
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--config', help='any config file')
    choice.add_argument('--mode', choices=sorted(MODES),
                        help='qwen3.5:9b normal or energy-efficient config (efficient adds _eff to the folder name)')
    parser.add_argument('--cases', default='cases/final60.csv', help='CSV: case_id, group, hard_subtype')
    parser.add_argument('--labels', default='cases/final60_labels.csv', help='CSV: case_id, true_class')
    parser.add_argument('--repeats', type=int, default=1)
    parser.add_argument('--energy-url', default='http://127.0.0.1:8900')
    parser.add_argument('--name', default='final', help='folder prefix (use e.g. test_final for tests)')
    parser.add_argument('--only', nargs='+', help='run only these case IDs (tests)')
    parser.add_argument('--score-only', action='store_true', help='do not run; score existing run folders')
    parser.add_argument('--one', metavar='CASE_ID',
                        help='measure one investigation only: no idle baseline, no warm-up, one repeat; '
                             'folder runs/one_<time>[_eff]_<model>/ unless --name is given')
    args = parser.parse_args()
    if args.mode:
        args.config = MODES[args.mode]
    if args.one:
        args.only, args.repeats = [args.one], 1
        if args.name == 'final':
            args.name = 'one_' + time.strftime('%Y%m%d-%H%M')
    if args.mode == 'efficient':
        args.name += '_eff'

    config = yaml.safe_load(open(args.config))
    model = config['llm']['model']
    slug = model_slug(model)
    results_dir = Path('runs') / f'{args.name}_{slug}'
    batch_dirs = [Path('runs') / f'{args.name}_{slug}_r{k}' for k in range(1, args.repeats + 1)]

    cases = {r['case_id']: r['group'] for r in csv.DictReader(open(args.cases))}
    if args.only:
        cases = {c: cases[c] for c in args.only}
    labels = {r['case_id']: r['true_class'] for r in csv.DictReader(open(args.labels))}
    classes = sorted(set(labels.values()))

    if not args.score_only:
        existing = [str(d) for d in batch_dirs + [results_dir] if d.exists()]
        if existing:
            sys.exit(f'ABORT: already exists (move or rename it, nothing is overwritten): {existing}')
        check_ollama(config)                          # before anything is written
        check_energy_server(args.energy_url)
        results_dir.mkdir(parents=True)
        config_copy = derived_config(args.config, results_dir)
        for repeat, batch_dir in enumerate(batch_dirs, 1):
            if repeat > 1:
                check_ollama(config)
                check_energy_server(args.energy_url)
            run_repeat(repeat, config_copy, args, list(cases), batch_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    missing = [str(d) for d in batch_dirs if not (d / 'batch.csv').exists()]
    if missing:
        sys.exit(f'ABORT: nothing to score, no batch.csv in {missing}')
    per_repeat_df = [load_repeat(d, cases, labels) for d in batch_dirs]
    per_repeat = [block_rows(df, classes) for df in per_repeat_df]
    pooled = block_rows(pd.concat(per_repeat_df), classes)
    sections = [(str(k), blocks) for k, blocks in enumerate(per_repeat, 1)]
    if args.repeats > 1:
        sections.append(('all', across_repeats(per_repeat, pooled)))

    rows = [{'model': model, 'config': Path(args.config).name, 'block': block, 'repeat': repeat} | metrics
            for repeat, blocks in sections for block, metrics in blocks.items()]
    pd.DataFrame(rows).to_csv(results_dir / 'final_results.csv', index=False)
    pd.concat([df.assign(repeat=k) for k, df in enumerate(per_repeat_df, 1)]) \
        .to_csv(results_dir / 'final_cases.csv', index=False)

    hardware = json.loads((batch_dirs[0] / 'hardware.json').read_text())
    resources = pd.concat([pd.read_csv(d / 'resources.csv') for d in batch_dirs])
    measured = drop_warmups(resources)
    lines = [f'# Final evaluation: {model}', '',
             f'- config: `{args.config}` (run with a copy that changes only runs_dir: `{results_dir}/{Path(args.config).name}`)',
             f'- cases: `{args.cases}`' + (f' (only {list(cases)})' if args.only else '')
             + f'; labels: `{args.labels}`; repeats: {args.repeats}',
             f'- run folders: ' + ', '.join(f'`{d}/`' for d in batch_dirs),
             f'- GPU idle power: {hardware.get("idle_W")} W; GPU energy method: '
             f'{sorted(measured["gpu_energy_method"].dropna().unique().tolist()) or "none recorded"}; '
             f'local CPU measured via RAPL: {hardware.get("local", {}).get("codecarbon", {}).get("cpu_measured")}',
             f'- investigations without GPU energy: {measured["gpu_energy_J"].isna().sum()} of {len(measured)}',
             '- OVERALL = all cases, case-weighted. **GROUP AVG = simple mean of the EASY and HARD values** '
             '(not case-weighted; no std).',
             '- Undecided (insufficient_evidence) and failed runs count as wrong. Definitions: `src/eval/scoring.py`.']
    for repeat, blocks in sections:
        title = (f'## Across {args.repeats} repeats (quality: mean ± sd over repeats)' if repeat == 'all'
                 else f'## Repeat {repeat}')
        lines += ['', title] + md_tables(blocks, across=repeat == 'all')
    (results_dir / 'final_results.md').write_text('\n'.join(lines) + '\n')
    print('\n'.join(lines))
    print(f'\nwritten: {results_dir}/final_results.csv, final_results.md, final_cases.csv')


if __name__ == '__main__':
    main()
