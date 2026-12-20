# NetsLab IDS Investigation Agent

An LLM agent that investigates one network flow from the **NetsLab-5GORAN-IDD** dataset and
decides **benign**, an attack class (**bruteforce, ddos, dos, probe, web**) or
**insufficient_evidence**. It runs on a local model (Qwen 3.5 in Ollama) and uses four tools.
It may cite only **evidence IDs** that our code created for real tool results, and a validator
checks every assessment afterwards.

Full write-up with all tables: [`docs/agent_report.html`](docs/agent_report.html).
Detector write-up: [`reports/REPORT.md`](reports/REPORT.md).

## Results in brief

60 test flows (`cases/final60.csv`): 40 easy flows, where the detector is right, and 20 hard
flows, where it is wrong or unsure. Each model ran every case once at temperature 0 with seed 42.
Undecided and crashed runs count as wrong.

| Run | Accuracy | Easy | Hard | Macro F1 | FPR | Total energy / investigation | Latency |
|---|---:|---:|---:|---:|---:|---:|---:|
| qwen3.5:35b-a3b (MoE) | 70.0% | 95.0% | 20.0% | 0.734 | 11.1% | 9.4 kJ | 26.2 s |
| qwen3.5:9b | 66.7% | 95.0% | 10.0% | 0.689 | 33.3% | 11.4 kJ | 29.0 s |
| qwen3.5:9b, **efficient config** | 73.3% | 100.0% | 20.0% | 0.740 | 22.2% | **6.5 kJ** | 16.5 s |
| qwen3.5:27b | 65.0% | 92.5% | 10.0% | 0.716 | 11.1% | 38.4 kJ | 94.1 s |
| detector alone (no LLM) | 73.3% | 100.0% | 20.0% | 0.740 | 22.2% | – | – |

The 27b row is from the first GPU server. Its rerun on the second server has no GPU energy
reading but the same accuracy (65.0%). All runs, both servers: [`results/final_comparison.md`](results/final_comparison.md).

- **100% of cited evidence IDs resolve** in every run, and every assessment validates.
- **No run beats the detector alone.** On easy flows the agent confirms the detector. On hard
  flows it mostly repeats the detector's wrong class or declines to decide. Today the agent adds
  traceability, not accuracy.
- **The efficient config cuts energy by 43%** (11.4 → 6.5 kJ per investigation) with no loss of
  accuracy, but it gave the detector's answer on all 60 flows.
- On 100 random test flows (`B001–B100`), the efficient agent scored 97.0%, the same as the
  detector, with all 100 assessments valid.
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

You also need these files. They are git-ignored because of their size:

- `ids/Network_Dataset.csv`: the NetsLab-5GORAN-IDD dataset
- `ids_lgbm_bundle.joblib`: the trained detector, produced by `ids_lightgbm.ipynb`
- `artifacts/`: the case files, rebuilt from the dataset with:

```bash
python -m src.prep.make_cases          # split + C001–C012, benign reference stats
python -m src.prep.make_eval100        # E001–E100 (includes hard cases)
python -m src.prep.make_balanced100    # B001–B100 (random, balanced)
python -m src.prep.make_hard50         # artifacts/case_sets/hard50
python -m src.prep.benign_profile      # benign profile used by inspect_traffic
python -m src.prep.attack_signals
```

You also need a local [Ollama](https://ollama.com) server (default `http://127.0.0.1:11434`)
with the model from the config pulled, e.g. `ollama pull qwen3.5:9b`. Energy measurement needs a
GPU energy logger at `http://127.0.0.1:8900`. Without one, pass `--no-energy`.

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

# tests (scripted fake LLM, no model calls)
python -m pytest
```

Each investigation writes `runs/<batch>/<investigation-id>/`, containing `trace.jsonl`,
`llm_calls.jsonl`, `conversation.json`, `assessment.json`, `validation.json` and `report.md`.

### Configs

| Config | Model | Notes |
|---|---|---|
| `configs/final_9b.yaml` | qwen3.5:9b | normal config, prompt v3 (`--mode normal`) |
| `configs/final_9b_efficient.yaml` | qwen3.5:9b | compact prompt, fixed tool path, smaller budgets (`--mode efficient`) |
| `configs/final_27b.yaml` | qwen3.5:27b | normal config, model tag changed |
| `configs/final_35b_moe.yaml` | qwen3.5:35b-a3b | normal config, model tag changed |
| `configs/main_agent*.yaml` | various | development configs used by the reports in `reports/` |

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
reports/        detector report, benign profile, development evaluation reports
docs/           agent report (HTML), agent graph, requirements checklist
tests/          agent wiring tests (fake LLM) and tool tests
ids_pipeline.py preprocessing + predict(), used by the tools
ids_lightgbm.ipynb  detector training notebook
predict.py      standalone detector inference on a CSV
```

## Limits and next steps

1. The agent doesn't add accuracy over the detector. On hard flows it repeats the detector's
   mistake or declines.
2. Only one run per model. `--repeats 3` would give a spread.
3. A malformed tool call from the model ends the investigation without an assessment
   (seen once, on case B035).
4. The validator doesn't check yet whether the numbers in claims match the cited evidence.
5. The efficient config never disagrees with the detector. A compact prompt that keeps a
   reasoning step might keep the energy saving without losing that judgement.
6. Still to do: a diagnostic run with a tool disabled or failing, and a manual audit of about 6 cases.
