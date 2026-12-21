# NetsLab IDS Investigation Agent

An LLM agent that investigates one network flow from the **NetsLab-5GORAN-IDD** dataset and
decides **benign**, an attack class (**bruteforce, ddos, dos, probe, web**) or
**insufficient_evidence**. It runs on a local model (Qwen 3.5 in Ollama) and uses four tools.
It may cite only **evidence IDs** that our code created for real tool results, and a validator
checks every assessment afterwards.

Full write-up with all tables: [`docs/agent_report.html`](docs/agent_report.html).
Detector write-up: [`reports/REPORT.md`](reports/REPORT.md).
Example investigation, with every file the harness writes:
[`runs/final_eff_qwen3.5-9b_r1/B013-20261220-160920-25ba/`](runs/final_eff_qwen3.5-9b_r1/B013-20261220-160920-25ba/)
(qwen3.5:9b, efficient config; start with `report.md`).

## Results in brief

Accuracy is reported on the **40 easy flows** of the final case set (`cases/final60.csv`): test
flows drawn at random and stratified over the 6 classes, on which the detector is right. Each
model ran every case once at temperature 0 with seed 42. Undecided and crashed runs count as wrong.

| Run | Accuracy | Macro F1 | FPR | Coverage | Total energy / investigation | Latency |
|---|---:|---:|---:|---:|---:|---:|
| qwen3.5:35b-a3b (MoE) | 95.0% | 0.972 | 0.0% | 95.0% | 9.0 kJ | 25.1 s |
| qwen3.5:9b | 95.0% | 0.961 | 14.3% | 97.5% | 11.4 kJ | 28.8 s |
| qwen3.5:9b, **efficient config** | 100.0% | 1.000 | 0.0% | 100.0% | **6.5 kJ** | 16.4 s |
| qwen3.5:27b | 92.5% | 0.948 | 0.0% | 95.0% | 36.2 kJ | 88.6 s |
| detector alone (no LLM) | 100.0% | 1.000 | 0.0% | 100.0% | – | – |

FPR is benign flows called an attack (7 benign flows among the 40). Coverage is the share of
flows where the agent decided instead of answering `insufficient_evidence`. The 27b row is from
the first GPU server; its rerun on the second server has no GPU energy reading but nearly the
same quality (92.5% accuracy). All runs: [`results/final_comparison.md`](results/final_comparison.md).

- **100% of cited evidence IDs resolve** in every run, and every assessment validates.
- On easy flows the agent **confirms a correct, confident detector**: 92.5–100% accuracy. It
  rarely contradicts it; the few misses are mostly `insufficient_evidence`.
- **The efficient config cuts energy by 43%** (11.4 → 6.5 kJ per investigation) with no loss of
  accuracy, but it gave the detector's answer on every flow.
- Run-to-run noise is about 3 points, so the models can't be ranked on accuracy from one run each.

Energy is the GPU's NVML counter (NVIDIA A40) plus a CodeCarbon estimate for the local CPU and RAM.
The method is described in the report.

## How one investigation works

![agent graph](docs/agent_graph.png)

1. **detector**: our code stores the flow's 12 raw fields as evidence and runs the detector.
2. **agent ⇄ tools**: the LLM chooses which tools to call and with which arguments. Our code runs
   them and returns each result with a new evidence ID: `EV-<investigation-id>-<tool>-<n>`.
3. **finalize**: the LLM fills a fixed `Assessment` schema with a decision, class, severity,
   findings that cite evidence IDs, alternatives, limitations, recommended response and confidence.
4. **validate**: our code checks the required tools, the citations and the decision policy. A
   failed assessment goes back to the LLM once with the list of issues.
5. **report**: our code writes `report.md` without an LLM call.

| The LLM decides | The harness (our code) controls |
|---|---|
| which tools to call after the detector, and their arguments | evidence IDs (the LLM can't invent them) |
| when to stop collecting evidence | budgets: 10 tool calls, 100k tokens, 120 s |
| the decision, the class and the wording | retries, caching, error handling |
| | validation, trace files and the report |

### Decision policy (analyst mode, prompt v3)

- The agent calls `inspect_traffic` (all classes), `explain_prediction` and `retrieve_knowledge`
  once each, then decides from all the evidence.
- It may choose a class other than the detector's, but it must cite `inspect_traffic` or
  `explain_prediction` evidence for it.
- If the evidence points to classes it can't separate, it answers `insufficient_evidence` and
  asks for human review.
- Knowledge passages give context and the recommended response only. They are never evidence
  that a flow is malicious.

The earlier threshold mode, which accepts the detector only with score ≥ 0.80 and margin ≥ 0.30,
can still be selected with `policy.mode` in a config.

### Tools (`src/tools/`)

| Tool | Returns |
|---|---|
| `run_detector` | LightGBM class, probability, margin between the top two classes, all class probabilities, model ID |
| `inspect_traffic` | for each raw field, the share of each class's training flows with a similar value, and the benign percentile |
| `explain_prediction` | SHAP contributions for one class (log-odds) |
| `retrieve_knowledge` | BM25 over 19 cited passages (MITRE ATT&CK, NIST, OWASP, IETF, Nmap) in `knowledge/passages.jsonl` |

### The detector

LightGBM over Zeek connection fields plus engineered features. IPs, ports and `uid` are not
features. The data is de-duplicated (1.72 M → 0.80 M rows) and split by session 70/15/15.
On the test split: accuracy 0.945, macro F1 0.908. Details are in `reports/REPORT.md`.

## Setup

```bash
# Python 3.12, from the project root
pip install -r requirements.txt
```

Then get the data and the model. Both are git-ignored because of their size.

1. **Dataset:** NetsLab-5GORAN-IDD on Kaggle (`netslabdemo/netslab-5g-oran-idd`, version 4).
   Only two of the top-level files are needed, not the raw captures (about 136 GB). Put them in `ids/`:
   - `ids/Network_Dataset.csv`: used by the notebook and the case scripts
   - `ids/Network_Dataset.db`: the same table in SQLite, used only by `tests/test_detector.py`
2. **Detector:** run `ids_lightgbm.ipynb` top to bottom. It trains the LightGBM detector (seed 42)
   and saves `ids_lgbm_bundle.joblib` and `reports/metrics.json`.
3. **Case files** in `artifacts/`: these commands rebuild exactly the cases used in the report
   (fixed seeds, about 30 s in all):

```bash
python -m src.prep.make_cases          # split + C001–C012, benign reference stats
python -m src.prep.make_eval100        # E001–E100 (includes hard cases)
python -m src.prep.make_balanced100    # B001–B100 (random, balanced)
python -m src.prep.make_hard50         # artifacts/case_sets/hard50
python -m src.prep.benign_profile      # benign profile used by inspect_traffic
python -m src.prep.attack_signals
```

Already in the repo, so you don't need to rebuild them: `cases/final60.csv`, the final 60-case set
(made by `src/eval/make_final_cases.py`, seed 42), and `artifacts/case_sets/balanced50/` and
`hard50/`, the two sets it draws from, with the saved detector outputs used for the baselines.

You also need a local [Ollama](https://ollama.com) server (default `http://127.0.0.1:11434`)
with the model from the config pulled, e.g. `ollama pull qwen3.5:9b`.

### GPU energy server (`energy_server/`)

Energy measurement uses a small FastAPI service that runs next to Ollama on the GPU host. It only
reads NVML counters and never touches Ollama. The harness calls `POST /start` and `POST /stop`
around each investigation (`src/eval/energy.py`) and gets back the GPU energy for that window.
It uses the driver's energy counter (`nvmlDeviceGetTotalEnergyConsumption`), with 100 ms power
samples integrated as a cross-check. Other endpoints: `GET /health`, `GET /hardware`, and
`POST /idle`, which measures idle power before a run.

```bash
# on the GPU host
pip install -r energy_server/requirements.txt
cd energy_server && ENERGY_DATA_DIR=./energy_logs uvicorn energy_server:app --host 127.0.0.1 --port 8900

# on the harness machine, if the GPU host is remote: forward the port
ssh -N -L 8900:127.0.0.1:8900 -L 11434:127.0.0.1:11434 <gpu-host>
```

It writes `hardware.json`, `samples.csv`, `runs.csv` and `idle.json` to `ENERGY_DATA_DIR`. The
reading covers the whole GPU, so run one investigation at a time. Without the server, pass
`--no-energy` to `run_batch`.

## How to run

```bash
# one investigation
python -m src.agent.main_agent --case B013 --config configs/final_35b_moe.yaml
python -m src.agent.main_agent --show runs/<batch>/<investigation-id>      # replay prompts, no LLM call

# a batch
python -m src.agent.run_batch --mode efficient --cases-file cases/final60.csv
python -m src.agent.run_batch --config configs/final_9b.yaml --cases B001 B002 --no-energy

# final evaluation: run + score one model, then compare all models and baselines
python -m src.eval.final_eval --config configs/final_27b.yaml --cases cases/final60.csv --repeats 1
python -m src.eval.final_eval --mode efficient
python -m src.eval.compare_final        # -> results/final_comparison.md, results/energy_vs_f1.png

# tests: a scripted fake LLM, no model calls, but they need the dataset, model and artifacts/ above
python -m pytest

# redraw docs/agent_graph.png from the compiled graph (no LLM call)
python -m src.agent.draw_graph
```

Each investigation writes `runs/<batch>/<investigation-id>/`, containing `trace.jsonl`,
`llm_calls.jsonl`, `conversation.json`, `assessment.json`, `validation.json` and `report.md`.
### Final run outputs in the repo

`src.eval.final_eval` writes two folders per model, and the repo keeps the small parts of both:

- `runs/final_<model>/`: the scored results (`final_results.md` and `.csv`), the config used and
  the case list.
- `runs/final_<model>_r1/`: the run itself. The repo keeps `hardware.json` (the GPU server and
  local machine), `resources.csv` (latency, tokens and energy for each case) and `batch.csv`.
  The per-investigation folders, about 50 MB in all, are left out, except one complete example:
  [`runs/final_eff_qwen3.5-9b_r1/B013-20261220-160920-25ba/`](runs/final_eff_qwen3.5-9b_r1/B013-20261220-160920-25ba/).
  That's case B013 (true class benign) run with qwen3.5:9b and the efficient config. The agent
  answered benign with high confidence, and the validation passed. Start with its `report.md`.

`python -m src.eval.compare_final` rebuilds `results/final_comparison.md` and
`results/energy_vs_f1.png` from these files, without running any model.

### Configs

| Config | Model | Notes |
|---|---|---|
| `configs/final_9b.yaml` | qwen3.5:9b | normal config, prompt v3 (`--mode normal`) |
| `configs/final_9b_efficient.yaml` | qwen3.5:9b | compact prompt, fixed tool path, smaller budgets (`--mode efficient`) |
| `configs/final_27b.yaml` | qwen3.5:27b | normal config, model tag changed |
| `configs/final_35b_moe.yaml` | qwen3.5:35b-a3b | normal config, model tag changed |
| `configs/main_agent*.yaml` | various | development configs used by the reports in `reports/`; `main_agent.yaml` uses the DeepSeek API and needs `DEEPSEEK_API_KEY` in a `.env` file |

## Repository layout

```
src/agent/      main_agent.py (graph, harness, validator, CLI), run_batch.py, draw_graph.py
src/tools/      the four tools + shared loading (common.py)
src/eval/       final_eval, compare_final, scoring, energy measurement, case selection
src/prep/       case sets and benign/attack reference statistics
prompts/        system prompts (normal, compact, finalize rules); archive/ holds earlier versions
configs/        agent configs (see above)
knowledge/      retrieval passages and their sources
cases/          the final 60-case set; labels kept in a separate file, read only by the scorer
results/        final comparison table and energy-vs-F1 plot
runs/final_*/   final runs: scored results, run metadata, one example investigation (B013)
artifacts/case_sets/  balanced50 and hard50: the case sets behind cases/final60.csv
reports/        detector report, benign profile, development evaluation reports
docs/           agent report (HTML), agent graph, requirements checklist, CLAUDE.md (project notes)
tests/          agent wiring tests (fake LLM) and tool tests
energy_server/  GPU energy logger (FastAPI + NVML), runs on the Ollama host
ids_pipeline.py preprocessing + predict(), used by the tools
ids_lightgbm.ipynb  detector training notebook
predict.py      standalone detector inference on a CSV
```

## Limits and next steps

1. The agent doesn't add accuracy over the detector: it confirms the detector's answer rather
   than checking it independently.
2. Only one run per model. `--repeats 3` would give a spread.
3. A malformed tool call from the model ends the investigation without an assessment
   (seen once, on case B035).
4. The validator doesn't check yet whether the numbers in claims match the cited evidence.
5. The efficient config never disagrees with the detector. A compact prompt that keeps a
   reasoning step might keep the energy saving without losing that judgement.
6. Still to do: a diagnostic run with a tool disabled or failing, and a manual audit of about 6 cases.
