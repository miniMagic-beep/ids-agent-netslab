"""Run many cases as one batch: one shared, timestamped run folder and a batch.csv summary.

Usage
-----
    python -m src.agent.run_batch --batch rerun                    # all cases, configs/main_agent.yaml, 4 at a time
    python -m src.agent.run_batch --cases C001 C006 --batch quick
    python -m src.agent.run_batch --config configs/main_agent_ollama.yaml --parallel 1
    python -m src.agent.run_batch --config configs/main_agent_ollama.yaml --cases C001 C002 --repeats 3
    python -m src.agent.run_batch --config configs/final_9b.yaml --cases-file cases/final60.csv   # IDs + groups from a CSV
    python -m src.agent.run_batch ... --no-energy                  # no measurement, cases run in parallel as before

Output: runs/main_agent/<date>_<time>_<model>[_<batch>]/
    <case run folders>   one per case, as written by src.agent.main_agent
    logs/<case>.log      what each case printed
    batch.csv            one row per case: decision, correctness (if labels exist), validation, time
    resources.csv        one row per investigation: latency, energy, memory, tokens (not with --no-energy)
    hardware.json        GPU server + local hardware, package versions, Ollama model, idle power

Energy and resources (added by Claude, 2026-12-20; helpers in src/eval/energy.py, summary in
src/eval/summarise_resources.py). Unless --no-energy is given, the batch first saves hardware.json,
measures the GPU server's idle power for 60 s, runs one warm-up case (row with group=warmup), then
runs every case --repeats times, ONE AT A TIME (so energy belongs to one case). Around each case:
GPU logger /start + CodeCarbon start_task + RSS sampler -> the case process -> /stop + stop_task
+ sampler stop; latency_s is a perf_counter over the same window (it includes the case process's
Python start-up). Tokens and call counts are read afterwards from the run's own files. A failed or
unreachable measurement leaves its fields empty and prints a warning; the case still runs.
group in resources.csv: easy / hard (from --cases-file, else from the case-set files, random -> easy)
or warmup. energy_above_idle_J = total_energy_J - idle_W x latency_s (empty if either is missing).
Each case runs as its own process (python -m src.agent.main_agent --case ...), exactly like a single
run. The batch start time is chosen once here and passed to every case, so they share one folder.
Labels (artifacts/labels.csv) are read only here, after the runs, to score them: the agent never sees them.
"""
import argparse
import csv
import json
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import yaml

from src.agent.main_agent import batch_folder_name
from src.eval.modes import MODES
from src.eval.energy import COUNTRY_ISO_CODE, GpuEnergyClient, LocalEnergy, RssSampler, local_hardware, read_run_usage, warn
from src.tools.common import cases

LABELS_FILE = Path('artifacts/labels.csv')
GROUPS_FILE = Path('artifacts/eval100_groups.csv')       # E001-E100: 'random' or one of the hard groups
BALANCED_FILE = Path('artifacts/balanced100.csv')        # B001-B100: drawn at random from the test split
IDLE_SECONDS = 60
RESOURCE_COLUMNS = ['config', 'model', 'case_id', 'group', 'repeat', 'latency_s',
                    'gpu_energy_J', 'gpu_energy_method', 'local_cpu_energy_J', 'local_ram_energy_J',
                    'cpu_measured', 'total_energy_J', 'energy_above_idle_J', 'peak_vram_MB', 'peak_power_W', 'peak_rss_MB',
                    'tokens_in', 'tokens_out', 'llm_calls', 'tool_calls', 'decision']


def run_case(case_id, args, started, log_dir, log_name=None):
    """Run one case in its own process; its output goes to logs/<log_name or case>.log."""
    command = [sys.executable, '-m', 'src.agent.main_agent', '--case', case_id,
               '--config', args.config, '--batch-started', started]
    if args.batch:
        command += ['--batch', args.batch]
    log = log_dir / f'{log_name or case_id}.log'
    with log.open('w') as f:
        exit_code = subprocess.run(command, stdout=f, stderr=subprocess.STDOUT).returncode
    print(f'{case_id}: ' + ('done' if exit_code == 0 else f'FAILED (exit {exit_code}), see {log}'), flush=True)
    return exit_code


def summary_row(case_id, batch_dir, labels, folder=None):
    """One batch.csv row from the case's assessment.json and validation.json.

    folder: the run folder to read; default the latest run of this case in the batch.
    """
    row = {'case_id': case_id, 'true_label': labels.get(case_id, '')}
    if folder is None:
        runs = sorted(batch_dir.glob(f'{case_id}-*/assessment.json'))
        folder = runs[-1].parent if runs else None    # the latest run of this case in the batch
    if folder is None or not (folder / 'assessment.json').exists():
        return row | {'status': 'no assessment (crashed, see logs/)'}
    assessment = json.loads((folder / 'assessment.json').read_text())
    validation = json.loads((folder / 'validation.json').read_text())
    decision, suspected = assessment['decision'], assessment.get('suspected_class')   # 'none' or a class (null in older runs)
    true_label = labels.get(case_id)
    correct = '' if true_label is None else (
        (decision == 'attack' and suspected == true_label) or (decision == 'benign' and true_label == 'benign'))
    knowledge = assessment.get('knowledge_check') or {}
    return row | {
        'status': 'ok', 'decision': decision, 'suspected_class': suspected or '', 'correct': correct,
        'valid': validation['valid'], 'issues': '; '.join(validation['issues']),
        'confidence': assessment['confidence'], 'knowledge_check': knowledge.get('matches_detector', ''),
        'tool_calls': validation['tool_calls'], 'llm_calls': validation['llm_calls'],
        'tokens_in': validation['tokens_in'], 'tokens_out': validation['tokens_out'],
        'elapsed_s': validation['elapsed_s'], 'run_folder': folder.name,
    }


def case_groups(cases_file=None):
    """case_id -> 'easy' / 'hard', read here only (like labels): the agent never sees it.

    With --cases-file: its 'group' column. Otherwise from the case-set files (random -> easy):
    E cases: artifacts/eval100_groups.csv ('random' -> easy, any hard group -> hard).
    B cases: artifacts/balanced100.csv, all drawn at random. C001-C012 are the 12 random cases
    (src/prep/make_eval100.py docstring). Anything else: empty.
    """
    if cases_file:
        return {r['case_id']: r.get('group', '') for r in csv.DictReader(open(cases_file))}
    groups = {f'C{i:03d}': 'easy' for i in range(1, 13)}
    if BALANCED_FILE.exists():
        groups |= {r['case_id']: 'easy' for r in csv.DictReader(BALANCED_FILE.open())}
    if GROUPS_FILE.exists():
        groups |= {r['case_id']: 'easy' if r['group'] == 'random' else 'hard'
                   for r in csv.DictReader(GROUPS_FILE.open())}
    return groups


def new_run_folder(batch_dir, case_id, before):
    """The run folder the case process just created (cases run one at a time here)."""
    created = sorted(set(batch_dir.glob(f'{case_id}-*')) - before)
    return created[-1] if created else None


def measured_case(case_id, repeat, warmup, args, started, batch_dir, log_dir, gpu, local, config, groups,
                  idle_w=None):
    """Run one case exactly as run_case does, with energy/resource measurement around it.

    Returns (resources.csv row, run folder)."""
    run_id = f'{batch_dir.name}/{case_id}/' + ('warmup' if warmup else f'r{repeat}')
    before = set(batch_dir.glob(f'{case_id}-*'))

    gpu_started = gpu.start(run_id, case_id, args.config, repeat) is not None
    local_started = local.start(run_id)
    sampler = RssSampler()
    sampler.start()
    t0 = time.perf_counter()
    try:
        run_case(case_id, args, started, log_dir, log_name=f'{case_id}_warmup' if warmup else
                 (f'{case_id}_r{repeat}' if args.repeats > 1 else case_id))
    except BaseException:                            # stopped mid-case: close the GPU measurement, or the
        if gpu_started:                              # energy server refuses every later /start (409)
            gpu.stop(run_id)
        sampler.stop()
        raise
    latency_s = time.perf_counter() - t0
    gpu_result = gpu.stop(run_id) if gpu_started else None
    local_result = local.stop(run_id) if local_started else {'cpu_J': None, 'ram_J': None, 'cpu_measured': None}
    peak_rss_mb = sampler.stop()

    gpu_result = gpu_result or {}
    gpu_j = gpu_result.get('gpu_energy_J')
    parts = [gpu_j, local_result['cpu_J'], local_result['ram_J']]
    total = None if None in parts else sum(parts)                          # only if all three were measured
    above_idle = None if total is None or idle_w is None else total - idle_w * latency_s
    folder = new_run_folder(batch_dir, case_id, before)
    row = {
        'config': Path(args.config).stem, 'model': config['llm']['model'], 'case_id': case_id,
        'group': 'warmup' if warmup else groups.get(case_id, ''), 'repeat': repeat,
        'latency_s': round(latency_s, 3),
        'gpu_energy_J': gpu_j, 'gpu_energy_method': gpu_result.get('energy_method'),
        'local_cpu_energy_J': None if local_result['cpu_J'] is None else round(local_result['cpu_J'], 3),
        'local_ram_energy_J': None if local_result['ram_J'] is None else round(local_result['ram_J'], 3),
        'cpu_measured': local_result['cpu_measured'],
        'total_energy_J': None if total is None else round(total, 3),
        'energy_above_idle_J': None if above_idle is None else round(above_idle, 3),
        'peak_vram_MB': gpu_result.get('peak_vram_MB'), 'peak_power_W': gpu_result.get('peak_power_W'),
        'peak_rss_MB': peak_rss_mb,
    } | read_run_usage(folder)
    with (batch_dir / 'resources.csv').open('a', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=RESOURCE_COLUMNS)
        if f.tell() == 0:
            writer.writeheader()
        writer.writerow({k: '' if v is None else v for k, v in row.items()})
    if gpu_j is None:
        warn(f'{run_id}: no GPU energy recorded (fields left empty)')
    return row, folder


def run_measured_batch(case_ids, args, started, batch_dir, log_dir, config):
    """hardware.json, idle power, one warm-up case, then every case --repeats times, one at a time.

    Returns [(case_id, repeat, run folder)] of the measured (non-warm-up) runs."""
    gpu = GpuEnergyClient(args.energy_url)
    local = LocalEnergy(batch_dir)
    groups = case_groups(args.cases_file)
    hardware_file = batch_dir / 'hardware.json'
    hardware = {'energy_url': args.energy_url, 'gpu_server': gpu.hardware(), 'local': local_hardware(config)}
    hardware_file.write_text(json.dumps(hardware, indent=2))

    if args.no_idle:                                  # raw energy only: energy_above_idle_J stays empty
        print('idle power not measured (--no-idle)', flush=True)
        hardware['idle'], hardware['idle_W'] = None, None
    else:
        print(f'measuring GPU-server idle power for {IDLE_SECONDS} s ...', flush=True)
        idle = gpu.idle(IDLE_SECONDS)
        hardware['idle'] = idle
        hardware['idle_W'] = (idle or {}).get('idle_W')
        if idle is not None and hardware['idle_W'] is None:
            warn(f'/idle answered without an idle_W field: {idle}')
    hardware_file.write_text(json.dumps(hardware, indent=2))

    if args.no_warmup:
        print('no warm-up case (--no-warmup)', flush=True)
    else:
        print(f'warm-up: {case_ids[0]}', flush=True)
        measured_case(case_ids[0], 0, True, args, started, batch_dir, log_dir, gpu, local, config, groups,
                      hardware['idle_W'])

    runs = []
    for repeat in range(args.first_repeat, args.first_repeat + args.repeats):
        for case_id in case_ids:
            _, folder = measured_case(case_id, repeat, False, args, started, batch_dir, log_dir,
                                      gpu, local, config, groups, hardware['idle_W'])
            runs.append((case_id, repeat, folder))
    local.close()

    hardware['local']['codecarbon'] = {'cpu_mode': local.cpu_mode, 'cpu_measured': local.cpu_measured(),
                                       'detected_hardware': local.detected_hardware(),
                                       'country_iso_code': COUNTRY_ISO_CODE}
    hardware_file.write_text(json.dumps(hardware, indent=2, default=str))
    return runs


def main():
    # a kill (SIGTERM) becomes an exception, so measured_case can close the open GPU measurement
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(128 + signum))
    parser = argparse.ArgumentParser(description='Run many cases as one batch.')
    parser.add_argument('--cases', nargs='+', help='case IDs (default: every case in artifacts/cases.parquet)')
    parser.add_argument('--config', default='configs/main_agent.yaml')
    parser.add_argument('--mode', choices=['normal', 'efficient'],
                        help='qwen3.5:9b normal or energy-efficient config (replaces --config)')
    parser.add_argument('--batch', help='short name added to the batch folder name, e.g. rerun')
    parser.add_argument('--parallel', type=int, default=4,
                        help='cases run at the same time (local models: 1); only with --no-energy')
    parser.add_argument('--cases-file', help="CSV with case_id and group columns (e.g. cases/final60.csv); "
                                             "gives the case IDs (unless --cases) and the easy/hard group")
    parser.add_argument('--repeats', type=int, default=1, help='run every case N times')
    parser.add_argument('--first-repeat', type=int, default=1,
                        help='number of the first repeat (src/eval/final_eval.py runs one repeat per folder)')
    parser.add_argument('--batch-started', metavar='NAME',
                        help='first part of the batch folder name instead of the start time '
                             '(src/eval/final_eval.py: "final" -> runs/final_<model>_r<k>/)')
    parser.add_argument('--no-energy', action='store_true',
                        help='skip all energy/resource measurement (no warm-up, idle, hardware.json, resources.csv)')
    parser.add_argument('--energy-url', default='http://127.0.0.1:8900', help='GPU energy logger (SSH tunnel)')
    parser.add_argument('--no-idle', action='store_true',
                        help='skip the 60 s idle-power measurement (energy_above_idle_J left empty)')
    parser.add_argument('--no-warmup', action='store_true', help='skip the warm-up case')
    args = parser.parse_args()

    if args.mode:
        args.config = MODES[args.mode]
    config = yaml.safe_load(open(args.config))
    if args.cases:
        case_ids = args.cases
    elif args.cases_file:
        case_ids = [r['case_id'] for r in csv.DictReader(open(args.cases_file))]
    else:
        case_ids = list(cases().index)
    started = args.batch_started or datetime.now().strftime('%Y-%m-%d_%H%M')
    batch_dir = Path(config['runs_dir']) / batch_folder_name(config, args.batch, started)
    log_dir = batch_dir / 'logs'
    log_dir.mkdir(parents=True, exist_ok=True)
    labels = {}
    if LABELS_FILE.exists():
        labels = {r['case_id']: r['label'] for r in csv.DictReader(LABELS_FILE.open())}

    if args.no_energy:
        print(f'{len(case_ids)} cases x {args.repeats}, {args.parallel} at a time, '
              f'model {config["llm"]["model"]} -> {batch_dir}/')
        jobs = [(case_id, repeat) for repeat in range(1, args.repeats + 1) for case_id in case_ids]
        with ThreadPoolExecutor(max_workers=args.parallel) as pool:
            list(pool.map(lambda job: run_case(job[0], args, started, log_dir, log_name=(
                f'{job[0]}_r{job[1]}' if args.repeats > 1 else None)), jobs))
        if args.repeats == 1:
            rows = [summary_row(case_id, batch_dir, labels) for case_id in case_ids]
        else:                                         # every run of each case, in folder (= time) order
            rows = [{'repeat': i} | summary_row(case_id, batch_dir, labels, folder)
                    for case_id in case_ids
                    for i, folder in enumerate(sorted(batch_dir.glob(f'{case_id}-*')), 1)]
    else:
        if args.parallel != 1:
            print(f'note: energy measurement runs cases one at a time (--parallel {args.parallel} ignored)')
        print(f'{len(case_ids)} cases x {args.repeats}' + ('' if args.no_warmup else ' + 1 warm-up')
              + ', one at a time, '
              f'model {config["llm"]["model"]} -> {batch_dir}/')
        runs = run_measured_batch(case_ids, args, started, batch_dir, log_dir, config)
        rows = [({'repeat': repeat} if args.repeats > 1 else {}) | summary_row(case_id, batch_dir, labels, folder)
                for case_id, repeat, folder in runs]
    columns = list(dict.fromkeys(key for row in rows for key in row))
    with (batch_dir / 'batch.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)

    scored = [r for r in rows if r.get('correct') != '' and r.get('status') == 'ok']
    print(f'\ncompleted {sum(r.get("status") == "ok" for r in rows)}/{len(rows)}, '
          f'valid {sum(r.get("valid") is True for r in rows)}/{len(rows)}'
          + (f', correct {sum(r["correct"] is True for r in scored)}/{len(scored)}' if scored else ''))
    print(f'summary: {batch_dir}/batch.csv')
    if not args.no_energy:
        print(f'resources: {batch_dir}/resources.csv, hardware: {batch_dir}/hardware.json')


if __name__ == '__main__':
    main()
