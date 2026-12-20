"""Energy and resource measurement around one investigation (used by src/agent/run_batch.py only).

Written by Claude (2026-12-20). Nothing here touches the agent: it measures from the outside,
and reads token / call counts AFTER a run from the files the agent already writes.

Three measurements, all over the same window as the latency timer:
  GpuEnergyClient  the GPU energy logger on the remote Ollama server (via SSH tunnel, default
                   http://127.0.0.1:8900): POST /start, POST /stop, GET /hardware, POST /idle.
  LocalEnergy      CodeCarbon OfflineEmissionsTracker on this machine, one per batch,
                   start_task / stop_task per case: CPU and RAM energy (kWh -> J).
  RssSampler       peak resident memory (RSS) of the batch runner and the case's agent process
                   (each case runs as a child process), sampled every 100 ms with psutil.

Any failure gives None (an empty CSV field) and a printed warning: values are never estimated
here beyond what CodeCarbon itself does (see cpu_measured).
"""
import json
import os
import platform
import threading
import urllib.error
import urllib.request
from importlib import metadata

import psutil

COUNTRY_ISO_CODE = 'LKA'          # only affects CodeCarbon's CO2 figure, not the energy
KWH_TO_J = 3.6e6
RSS_INTERVAL_S = 0.1
KEY_PACKAGES = ['codecarbon', 'psutil', 'langchain-core', 'langchain-ollama', 'langgraph', 'lightgbm',
                'shap', 'scikit-learn', 'numpy', 'pandas', 'pydantic', 'rank_bm25']


def warn(message):
    print(f'WARNING (energy): {message}', flush=True)


# ---- GPU server --------------------------------------------------------------------------

class GpuEnergyClient:
    """The GPU energy logger on the Ollama server. Every method returns None on failure."""

    def __init__(self, url, timeout_s=10):
        self.url = url.rstrip('/')
        self.timeout_s = timeout_s

    def _call(self, method, path, body=None, timeout_s=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=data, method=method,
                                         headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=timeout_s or self.timeout_s) as response:
                return json.loads(response.read() or b'{}')
        except (urllib.error.URLError, OSError, ValueError) as error:
            warn(f'{method} {self.url}{path} failed: {error}')
            return None

    def hardware(self):
        return self._call('GET', '/hardware')

    def idle(self, seconds):
        return self._call('POST', '/idle', {'seconds': seconds}, timeout_s=seconds + 30)

    def start(self, run_id, case_id, config, repeat):
        return self._call('POST', '/start', {'run_id': run_id, 'case_id': case_id,
                                             'config': config, 'repeat': repeat})

    def stop(self, run_id):
        return self._call('POST', '/stop', {'run_id': run_id})


# ---- this machine: CodeCarbon ------------------------------------------------------------

class LocalEnergy:
    """One CodeCarbon OfflineEmissionsTracker for the whole batch; start()/stop() per case."""

    def __init__(self, output_dir):
        self.tracker = None
        self.cpu_mode = None
        try:
            from codecarbon import OfflineEmissionsTracker
            self.tracker = OfflineEmissionsTracker(
                country_iso_code=COUNTRY_ISO_CODE, measure_power_secs=1, output_dir=str(output_dir),
                project_name='ids-agent-batch', log_level='warning')
        except Exception as error:                     # not installed, or failed to initialise
            warn(f'CodeCarbon unavailable, local energy fields stay empty: {error}')

    def cpu_measured(self):
        """True if CPU power is read from RAPL, False if CodeCarbon estimates it (TDP / CPU load).

        CodeCarbon only picks its CPU backend once hardware is set up (first start_task), so call
        this after the first case. The backend is read from the tracker's CPU object (_mode):
        'intel_rapl' = measured; 'constant' / 'cpu_load' = estimated from the CPU's TDP.
        """
        if self.tracker is None:
            return None
        for hardware in getattr(self.tracker, '_hardware', []):
            if type(hardware).__name__ == 'CPU':
                self.cpu_mode = getattr(hardware, '_mode', None)
                return self.cpu_mode == 'intel_rapl'
        return None

    def start(self, task_name):
        if self.tracker is None:
            return False
        try:
            self.tracker.start_task(task_name)
            return True
        except Exception as error:
            warn(f'CodeCarbon start_task failed: {error}')
            return False

    def stop(self, task_name):
        """{'cpu_J', 'ram_J', 'cpu_measured'} for the task, or Nones on failure."""
        empty = {'cpu_J': None, 'ram_J': None, 'cpu_measured': None}
        if self.tracker is None:
            return empty
        try:
            data = self.tracker.stop_task(task_name)
        except Exception as error:
            warn(f'CodeCarbon stop_task failed: {error}')
            return empty
        if data is None:
            return empty
        return {'cpu_J': data.cpu_energy * KWH_TO_J, 'ram_J': data.ram_energy * KWH_TO_J,
                'cpu_measured': self.cpu_measured()}

    def close(self):
        if self.tracker is not None:
            try:
                self.tracker.stop()
            except Exception as error:
                warn(f'CodeCarbon stop failed: {error}')

    def detected_hardware(self):
        try:
            return self.tracker.get_detected_hardware() if self.tracker else None
        except Exception:
            return None


# ---- this machine: peak RSS --------------------------------------------------------------

class RssSampler:
    """Peak RSS (MB) of this process plus all its children (the case's agent process), every 100 ms.

    The investigation runs in a child process (python -m src.agent.main_agent), so this process
    alone would miss it: the sum over the process tree at each sample is what is tracked.
    """

    def __init__(self, interval_s=RSS_INTERVAL_S):
        self.interval_s = interval_s
        self.peak_bytes = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._me = psutil.Process(os.getpid())

    def _sample(self):
        total = 0
        for process in [self._me] + self._me.children(recursive=True):
            try:
                total += process.memory_info().rss
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        self.peak_bytes = max(self.peak_bytes, total)

    def _run(self):
        while not self._stop.is_set():
            self._sample()
            self._stop.wait(self.interval_s)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join()
        return round(self.peak_bytes / 2**20, 1) if self.peak_bytes else None


# ---- counts from the agent's own output files --------------------------------------------

def read_run_usage(folder):
    """Tokens and call counts of one finished run, read from files the agent already wrote.

    tokens_in / tokens_out  sum of Ollama's prompt_eval_count / eval_count in llm_calls.jsonl
                            (response_metadata); a call without them adds nothing and the total
                            is left empty if NO call has them.
    llm_calls / tool_calls  'llm_call' / 'tool_call' events in trace.jsonl
    decision                assessment.json
    """
    usage = {'tokens_in': None, 'tokens_out': None, 'llm_calls': None, 'tool_calls': None, 'decision': None}
    if folder is None:
        return usage
    llm_file, trace_file, assessment_file = (folder / name for name in
                                             ('llm_calls.jsonl', 'trace.jsonl', 'assessment.json'))
    if llm_file.exists():
        records = [json.loads(line) for line in llm_file.open() if line.strip()]
        metas = [r.get('response_metadata') or {} for r in records]
        if any('prompt_eval_count' in m for m in metas):
            usage['tokens_in'] = sum(m.get('prompt_eval_count') or 0 for m in metas)
        if any('eval_count' in m for m in metas):
            usage['tokens_out'] = sum(m.get('eval_count') or 0 for m in metas)
    if trace_file.exists():
        events = [json.loads(line).get('event') for line in trace_file.open() if line.strip()]
        usage['llm_calls'] = events.count('llm_call')
        usage['tool_calls'] = events.count('tool_call')
    if assessment_file.exists():
        usage['decision'] = json.loads(assessment_file.read_text()).get('decision')
    return usage


# ---- hardware description ----------------------------------------------------------------

def cpu_model_name():
    try:
        for line in open('/proc/cpuinfo'):
            if line.startswith('model name'):
                return line.split(':', 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or None


def package_versions():
    versions = {}
    for name in KEY_PACKAGES:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def ollama_model_info(base_url, model):
    """The model's entry in Ollama's /api/tags (tag, digest, size, quantisation), or None."""
    try:
        with urllib.request.urlopen(base_url.rstrip('/') + '/api/tags', timeout=10) as response:
            tags = json.loads(response.read())
    except (urllib.error.URLError, OSError, ValueError) as error:
        warn(f'could not read the Ollama model tag from {base_url}: {error}')
        return None
    return next((m for m in tags.get('models', []) if m.get('name') == model), None)


def local_hardware(config):
    memory = psutil.virtual_memory()
    llm = config['llm']
    return {
        'cpu_model': cpu_model_name(),
        'cpu_threads': psutil.cpu_count(logical=True),
        'cpu_cores': psutil.cpu_count(logical=False),
        'ram_total_GB': round(memory.total / 2**30, 1),
        'os': platform.platform(),
        'python': platform.python_version(),
        'packages': package_versions(),
        'llm_provider': llm.get('provider'),
        'ollama_model_tag': llm['model'],
        'ollama_model': ollama_model_info(llm['base_url'], llm['model'])
                        if llm.get('provider') == 'ollama' and llm.get('base_url') else None,
    }
