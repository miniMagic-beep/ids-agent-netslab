#!/usr/bin/env python3
"""energy_server.py - GPU energy logger for LLM investigation runs.

Runs next to Ollama on the GPU host and does nothing to it: it only reads NVML
counters. An agent harness on another machine brackets each investigation with
POST /start and POST /stop and gets back the GPU energy that run consumed.

    uvicorn energy_server:app --host 127.0.0.1 --port 8900

Energy comes from NVML, two ways:

  nvml_counter       nvmlDeviceGetTotalEnergyConsumption, a millijoule counter
                     maintained by the driver. This is the number to trust: it
                     does not care how often we sample.
  power_integration  trapezoid integration of the 100 ms power samples. Always
                     computed as a cross-check, and promoted to the primary
                     method on cards where the counter is unsupported
                     (pre-Volta). Expect the two to agree within a few percent;
                     a large gap means the sampler was starved.

Both are WHOLE-DEVICE measurements. NVML cannot attribute energy to a process,
so anything else using GPU 0 during a run lands in that run's total. Keep the
box to one investigation at a time, and use POST /idle to get the floor.

Files written to $ENERGY_DATA_DIR (default: the working directory):
  hardware.json  one-shot machine description, also at GET /hardware
  samples.csv    every 100 ms sample, appended forever
  runs.csv       one row per completed run
  idle.json      the most recent POST /idle result
"""

from __future__ import annotations

import csv
import json
import os
import platform
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Optional, Tuple

import psutil
import pynvml
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

# ---------------------------------------------------------------- settings

DATA_DIR = os.environ.get("ENERGY_DATA_DIR", ".")
GPU_INDEX = int(os.environ.get("ENERGY_GPU_INDEX", "0"))
SAMPLE_INTERVAL_S = float(os.environ.get("ENERGY_SAMPLE_INTERVAL", "0.1"))
MAX_IDLE_SECONDS = 3600.0
# 100 ms samples kept in memory for integration. 200k = ~5.5 h of history; a run
# longer than that would integrate only its tail, which /stop reports via
# n_samples (duration_s * 10 is the number you should see).
SAMPLE_BUFFER = 200_000

HARDWARE_JSON = os.path.join(DATA_DIR, "hardware.json")
SAMPLES_CSV = os.path.join(DATA_DIR, "samples.csv")
RUNS_CSV = os.path.join(DATA_DIR, "runs.csv")
IDLE_JSON = os.path.join(DATA_DIR, "idle.json")

SAMPLE_COLUMNS = [
    "t_monotonic",
    "t_wall_utc",
    "run_id",
    "power_W",
    "vram_used_MB",
    "gpu_util_pct",
    "temperature_C",
]
RUN_COLUMNS = [
    "run_id",
    "case_id",
    "config",
    "repeat",
    "duration_s",
    "gpu_energy_J_counter",
    "gpu_energy_J_integrated",
    "mean_power_W",
    "peak_power_W",
    "peak_vram_MB",
    "mean_gpu_util",
    "energy_method",
    # provenance, so a suspicious row can be audited against samples.csv
    "n_samples",
    "started_at_utc",
    "ended_at_utc",
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _log(msg: str) -> None:
    print(f"[energy_server] {msg}", file=sys.stderr, flush=True)


def _text(value: Any) -> str:
    """NVML returns str on nvidia-ml-py >= 12 and bytes on older builds."""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


# ---------------------------------------------------------------- NVML

class Gpu:
    """Thin NVML wrapper. Every reader returns None instead of raising, so one
    unsupported or transient counter cannot take the sampler down."""

    def __init__(self, index: int) -> None:
        pynvml.nvmlInit()
        self.index = index
        self.count = pynvml.nvmlDeviceGetCount()
        if index >= self.count:
            raise RuntimeError(f"GPU {index} requested but only {self.count} present")
        self.handle = pynvml.nvmlDeviceGetHandleByIndex(index)
        self.name = _text(pynvml.nvmlDeviceGetName(self.handle))
        # Probed once; /start and /stop downgrade to integration if it later fails.
        self.energy_counter_supported = self.total_energy_mj() is not None

    def shutdown(self) -> None:
        try:
            pynvml.nvmlShutdown()
        except pynvml.NVMLError:
            pass

    def total_energy_mj(self) -> Optional[int]:
        """Millijoules since the last driver reload, or None if unsupported."""
        try:
            return int(pynvml.nvmlDeviceGetTotalEnergyConsumption(self.handle))
        except pynvml.NVMLError_NotSupported:
            return None
        except pynvml.NVMLError as exc:
            _log(f"total energy counter read failed: {exc}")
            return None

    def power_w(self) -> Optional[float]:
        try:
            return pynvml.nvmlDeviceGetPowerUsage(self.handle) / 1000.0  # mW -> W
        except pynvml.NVMLError:
            return None

    def vram_used_mb(self) -> Optional[float]:
        try:
            return pynvml.nvmlDeviceGetMemoryInfo(self.handle).used / (1024 * 1024)
        except pynvml.NVMLError:
            return None

    def util_pct(self) -> Optional[int]:
        try:
            return int(pynvml.nvmlDeviceGetUtilizationRates(self.handle).gpu)
        except pynvml.NVMLError:
            return None

    def temperature_c(self) -> Optional[int]:
        try:
            return int(pynvml.nvmlDeviceGetTemperature(
                self.handle, pynvml.NVML_TEMPERATURE_GPU))
        except pynvml.NVMLError:
            return None

    def power_limit_w(self) -> Optional[float]:
        """The enforced power limit, i.e. the C API's
        nvmlDeviceGetEnforcedPowerManagementLimit. nvidia-ml-py exposes it as
        nvmlDeviceGetEnforcedPowerLimit (and 13.x dropped the long alias
        entirely), so resolve whichever name this build has and fall back to the
        requested, not enforced, limit."""
        for fn in ("nvmlDeviceGetEnforcedPowerLimit",
                   "nvmlDeviceGetEnforcedPowerManagementLimit",
                   "nvmlDeviceGetPowerManagementLimit"):
            getter = getattr(pynvml, fn, None)
            if getter is None:
                continue
            try:
                return getter(self.handle) / 1000.0  # mW -> W
            except pynvml.NVMLError:
                continue
        return None

    def total_vram_mb(self) -> Optional[float]:
        try:
            return pynvml.nvmlDeviceGetMemoryInfo(self.handle).total / (1024 * 1024)
        except pynvml.NVMLError:
            return None


# ---------------------------------------------------------------- metadata

def _cpu_model() -> Optional[str]:
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or None


def _ollama_version() -> Optional[str]:
    try:
        out = subprocess.run(
            ["ollama", "--version"],
            capture_output=True, text=True, timeout=15,
        )
        return (out.stdout + out.stderr).strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _cuda_version() -> Optional[str]:
    """NVML reports the driver's CUDA version as e.g. 12080 -> '12.8'."""
    for fn in ("nvmlSystemGetCudaDriverVersion_v2", "nvmlSystemGetCudaDriverVersion"):
        getter = getattr(pynvml, fn, None)
        if getter is None:
            continue
        try:
            raw = int(getter())
            return f"{raw // 1000}.{(raw % 1000) // 10}"
        except pynvml.NVMLError:
            continue
    return None


def collect_hardware(gpu: Gpu) -> Dict[str, Any]:
    try:
        driver = _text(pynvml.nvmlSystemGetDriverVersion())
    except pynvml.NVMLError:
        driver = None
    return {
        "hostname": socket.gethostname(),
        "gpu_name": gpu.name,
        "gpu_count": gpu.count,
        "gpu_index_measured": gpu.index,
        "driver_version": driver,
        "cuda_version": _cuda_version(),
        "total_vram_MB": gpu.total_vram_mb(),
        "power_limit_W": gpu.power_limit_w(),
        "energy_counter_supported": gpu.energy_counter_supported,
        "cpu_model": _cpu_model(),
        "cpu_count_logical": psutil.cpu_count(logical=True),
        "cpu_count_physical": psutil.cpu_count(logical=False),
        "total_ram_MB": psutil.virtual_memory().total / (1024 * 1024),
        "os": f"{platform.system()} {platform.release()}",
        "os_full": platform.platform(),
        "python_version": platform.python_version(),
        "ollama_version": _ollama_version(),
        "sample_interval_s": SAMPLE_INTERVAL_S,
        "recorded_at_utc": _utc_now(),
    }


# ---------------------------------------------------------------- sampler

class Sample:
    __slots__ = ("mono", "power_w", "vram_mb", "util")

    def __init__(self, mono: float, power_w: Optional[float],
                 vram_mb: Optional[float], util: Optional[int]) -> None:
        self.mono = mono
        self.power_w = power_w
        self.vram_mb = vram_mb
        self.util = util


class ActiveRun:
    def __init__(self, run_id: str, case_id: str, config: str, repeat: int,
                 t0_mono: float, energy0_mj: Optional[int]) -> None:
        self.run_id = run_id
        self.case_id = case_id
        self.config = config
        self.repeat = repeat
        self.t0_mono = t0_mono
        self.t0_wall = _utc_now()
        self.energy0_mj = energy0_mj
        self.peak_power_w = 0.0
        self.peak_vram_mb = 0.0


class Collector:
    """Owns the sampler thread, the in-memory sample window and the active run."""

    def __init__(self, gpu: Gpu) -> None:
        self.gpu = gpu
        self.lock = threading.Lock()
        self.samples: Deque[Sample] = deque(maxlen=SAMPLE_BUFFER)
        self.active: Optional[ActiveRun] = None
        self.finished: Dict[str, Dict[str, Any]] = {}
        self.samples_written = 0
        self.sampler_errors = 0
        self.last_error: Optional[str] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._csv_lock = threading.Lock()
        self.started_mono = time.monotonic()

    # -- lifecycle ------------------------------------------------------
    def start(self) -> None:
        _ensure_csv(SAMPLES_CSV, SAMPLE_COLUMNS)
        _ensure_csv(RUNS_CSV, RUN_COLUMNS)
        self._thread = threading.Thread(
            target=self._loop, name="gpu-sampler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2 * SAMPLE_INTERVAL_S + 1.0)

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # -- the thread -----------------------------------------------------
    def _loop(self) -> None:
        """Fixed-rate sampling on an absolute schedule, so a slow NVML call
        does not make the interval drift. Nothing in here may raise."""
        tick = 0
        base = time.monotonic()
        while not self._stop.is_set():
            try:
                self._sample_once()
            except Exception as exc:                      # noqa: BLE001
                # A sampler that dies silently would turn every later run into a
                # plausible-looking lie, so swallow everything and keep count.
                self.sampler_errors += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                if self.sampler_errors in (1, 10, 100) or self.sampler_errors % 1000 == 0:
                    _log(f"sampler error #{self.sampler_errors}: {self.last_error}")
            tick += 1
            sleep_for = base + tick * SAMPLE_INTERVAL_S - time.monotonic()
            if sleep_for < 0:
                # Fell behind (host stall, NVML hiccup): resync rather than spin.
                base = time.monotonic()
                tick = 0
                sleep_for = SAMPLE_INTERVAL_S
            self._stop.wait(sleep_for)

    def _sample_once(self) -> None:
        mono = time.monotonic()
        wall = _utc_now()
        power = self.gpu.power_w()
        vram = self.gpu.vram_used_mb()
        util = self.gpu.util_pct()
        temp = self.gpu.temperature_c()

        with self.lock:
            self.samples.append(Sample(mono, power, vram, util))
            run = self.active
            run_id = ""
            if run is not None:
                run_id = run.run_id
                if power is not None:
                    run.peak_power_w = max(run.peak_power_w, power)
                if vram is not None:
                    run.peak_vram_mb = max(run.peak_vram_mb, vram)

        self._append_sample_row(mono, wall, run_id, power, vram, util, temp)

    def _append_sample_row(self, mono: float, wall: str, run_id: str,
                           power: Optional[float], vram: Optional[float],
                           util: Optional[int], temp: Optional[int]) -> None:
        row = [
            f"{mono:.4f}",
            wall,
            run_id,
            "" if power is None else f"{power:.3f}",
            "" if vram is None else f"{vram:.1f}",
            "" if util is None else util,
            "" if temp is None else temp,
        ]
        with self._csv_lock:
            with open(SAMPLES_CSV, "a", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerow(row)
        self.samples_written += 1

    # -- windows --------------------------------------------------------
    def window(self, t0: float, t1: float) -> List[Sample]:
        with self.lock:
            return [s for s in self.samples if t0 <= s.mono <= t1]

    def append_run_row(self, result: Dict[str, Any]) -> None:
        with self._csv_lock:
            with open(RUNS_CSV, "a", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerow(
                    ["" if result.get(c) is None else result[c] for c in RUN_COLUMNS])


def _ensure_csv(path: str, columns: List[str]) -> None:
    exists = os.path.exists(path) and os.path.getsize(path) > 0
    if not exists:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", newline="", encoding="utf-8") as fh:
            csv.writer(fh).writerow(columns)


def integrate_energy_j(samples: List[Sample]) -> Tuple[Optional[float], int]:
    """Trapezoid integration of W over s -> J. Returns (joules, n_used)."""
    pts = [(s.mono, s.power_w) for s in samples if s.power_w is not None]
    if len(pts) < 2:
        return (None, len(pts))
    total = 0.0
    for (t0, p0), (t1, p1) in zip(pts, pts[1:]):
        total += (p0 + p1) / 2.0 * (t1 - t0)
    return (total, len(pts))


# ---------------------------------------------------------------- schemas

class StartRequest(BaseModel):
    run_id: str = Field(min_length=1)
    case_id: str = ""
    config: str = ""
    repeat: int = 0


class StopRequest(BaseModel):
    run_id: str = Field(min_length=1)


class IdleRequest(BaseModel):
    seconds: float = Field(default=60.0, gt=0, le=MAX_IDLE_SECONDS)


# ---------------------------------------------------------------- app

GPU: Optional[Gpu] = None
COLLECTOR: Optional[Collector] = None
HARDWARE: Dict[str, Any] = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    global GPU, COLLECTOR, HARDWARE
    os.makedirs(DATA_DIR, exist_ok=True)
    GPU = Gpu(GPU_INDEX)
    HARDWARE = collect_hardware(GPU)
    with open(HARDWARE_JSON, "w", encoding="utf-8") as fh:
        json.dump(HARDWARE, fh, indent=2)
    _log(f"{HARDWARE['gpu_name']} x{HARDWARE['gpu_count']}, "
         f"energy counter {'supported' if GPU.energy_counter_supported else 'NOT supported'}, "
         f"writing to {os.path.abspath(DATA_DIR)}")
    COLLECTOR = Collector(GPU)
    COLLECTOR.start()
    try:
        yield
    finally:
        COLLECTOR.stop()
        GPU.shutdown()


app = FastAPI(title="GPU energy logger", version="1.0", lifespan=lifespan)


def _collector() -> Collector:
    if COLLECTOR is None:
        raise HTTPException(status_code=503, detail="collector not started")
    return COLLECTOR


@app.get("/health")
def health() -> Dict[str, Any]:
    col = _collector()
    with col.lock:
        active = col.active.run_id if col.active else None
    return {
        "status": "ok" if col.alive else "sampler_dead",
        "uptime_s": round(time.monotonic() - col.started_mono, 3),
        "sampler_alive": col.alive,
        "sample_interval_s": SAMPLE_INTERVAL_S,
        "samples_written": col.samples_written,
        "sampler_errors": col.sampler_errors,
        "last_sampler_error": col.last_error,
        "active_run": active,
        "energy_counter_supported": col.gpu.energy_counter_supported,
        "data_dir": os.path.abspath(DATA_DIR),
    }


@app.get("/hardware")
def hardware() -> Dict[str, Any]:
    if not HARDWARE:
        raise HTTPException(status_code=503, detail="hardware metadata not collected yet")
    return HARDWARE


@app.post("/start")
def start_run(req: StartRequest) -> Dict[str, Any]:
    col = _collector()
    with col.lock:
        if col.active is not None:
            raise HTTPException(
                status_code=409,
                detail=f"run '{col.active.run_id}' is already active; POST /stop it first")
        if req.run_id in col.finished:
            raise HTTPException(
                status_code=409,
                detail=f"run_id '{req.run_id}' was already measured; use a new one")
        energy0 = col.gpu.total_energy_mj()
        if energy0 is None and col.gpu.energy_counter_supported:
            _log("energy counter stopped responding; falling back to integration")
            col.gpu.energy_counter_supported = False
        run = ActiveRun(req.run_id, req.case_id, req.config, req.repeat,
                        time.monotonic(), energy0)
        col.active = run
    return {
        "run_id": run.run_id,
        "case_id": run.case_id,
        "config": run.config,
        "repeat": run.repeat,
        "started_at_utc": run.t0_wall,
        "energy_method": "nvml_counter" if energy0 is not None else "power_integration",
        "energy_counter_start_mJ": energy0,
    }


@app.post("/stop")
def stop_run(req: StopRequest) -> Dict[str, Any]:
    col = _collector()
    t1 = time.monotonic()
    energy1 = col.gpu.total_energy_mj()

    with col.lock:
        run = col.active
        if run is None:
            if req.run_id in col.finished:
                raise HTTPException(
                    status_code=409,
                    detail=f"run '{req.run_id}' was already stopped")
            raise HTTPException(
                status_code=404,
                detail=f"no active run; '{req.run_id}' was never started")
        if run.run_id != req.run_id:
            raise HTTPException(
                status_code=409,
                detail=f"active run is '{run.run_id}', not '{req.run_id}'")
        col.active = None

    duration = t1 - run.t0_mono
    samples = col.window(run.t0_mono, t1)
    integrated, n_power = integrate_energy_j(samples)

    counter_j: Optional[float] = None
    if run.energy0_mj is not None and energy1 is not None:
        delta = energy1 - run.energy0_mj
        # The driver counter resets on reload; a negative delta means that
        # happened mid-run and the value is meaningless.
        counter_j = delta / 1000.0 if delta >= 0 else None
        if counter_j is None:
            _log(f"run {run.run_id}: energy counter went backwards, ignoring it")

    powers = [s.power_w for s in samples if s.power_w is not None]
    utils = [s.util for s in samples if s.util is not None]

    result: Dict[str, Any] = {
        "run_id": run.run_id,
        "case_id": run.case_id,
        "config": run.config,
        "repeat": run.repeat,
        "duration_s": round(duration, 4),
        "gpu_energy_J_counter": None if counter_j is None else round(counter_j, 3),
        "gpu_energy_J_integrated": None if integrated is None else round(integrated, 3),
        "mean_power_W": round(sum(powers) / len(powers), 3) if powers else None,
        "peak_power_W": round(run.peak_power_w, 3) if run.peak_power_w else None,
        "peak_vram_MB": round(run.peak_vram_mb, 1) if run.peak_vram_mb else None,
        "mean_gpu_util": round(sum(utils) / len(utils), 2) if utils else None,
        "energy_method": "nvml_counter" if counter_j is not None else "power_integration",
        "n_samples": len(samples),
        "started_at_utc": run.t0_wall,
        "ended_at_utc": _utc_now(),
    }
    # The chosen energy, so a caller does not have to branch on energy_method.
    result["gpu_energy_J"] = (
        result["gpu_energy_J_counter"] if result["energy_method"] == "nvml_counter"
        else result["gpu_energy_J_integrated"]
    )
    if n_power < 2:
        result["warning"] = (
            f"only {n_power} power samples in a {duration:.2f} s window; "
            "integration is unreliable")

    col.finished[run.run_id] = result
    col.append_run_row(result)
    return result


@app.post("/idle")
async def idle(req: IdleRequest) -> Dict[str, Any]:
    import asyncio

    col = _collector()
    with col.lock:
        if col.active is not None:
            raise HTTPException(
                status_code=409,
                detail=f"run '{col.active.run_id}' is active; idle power needs an idle GPU")

    t0 = time.monotonic()
    await asyncio.sleep(req.seconds)          # async, so /health stays answerable
    t1 = time.monotonic()

    samples = col.window(t0, t1)
    powers = [s.power_w for s in samples if s.power_w is not None]
    if not powers:
        raise HTTPException(
            status_code=503,
            detail="no power samples in the idle window; check /health for sampler errors")
    utils = [s.util for s in samples if s.util is not None]
    vrams = [s.vram_mb for s in samples if s.vram_mb is not None]

    result = {
        "idle_W": round(sum(powers) / len(powers), 3),
        "idle_W_min": round(min(powers), 3),
        "idle_W_max": round(max(powers), 3),
        "seconds": round(t1 - t0, 3),
        "n_samples": len(samples),
        "mean_gpu_util": round(sum(utils) / len(utils), 2) if utils else None,
        "vram_used_MB": round(sum(vrams) / len(vrams), 1) if vrams else None,
        "gpu_name": col.gpu.name,
        "measured_at_utc": _utc_now(),
    }
    if result["mean_gpu_util"]:
        result["warning"] = (
            f"GPU was {result['mean_gpu_util']}% busy during the idle window; "
            "this is not a true idle floor (a model may still be resident)")
    with open(IDLE_JSON, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
    return result


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("ENERGY_PORT", "8900")))
