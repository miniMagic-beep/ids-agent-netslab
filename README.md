# NetsLab IDS Investigation Agent — working README (temporary)

> Working notes on the project as it stands now (14 Dec 2026). The final README (licences,
> model links, full reproduction commands) gets written near the end; see CLAUDE.md §10.

## What this is

An LLM agent that investigates one network flow from the **NetsLab-5GORAN-IDD** dataset and
decides **benign**, **attack** or **insufficient_evidence**. It doesn't guess: it calls tools
(the trained intrusion detector, for now), and every claim in its answer must cite an
**evidence ID** created by the harness for a real tool result. A validator checks this afterwards.

The current version has two tools (the detector, run first by the system, and the traffic inspector), with the LLM accessed through the DeepSeek API.
The brief requires a **local** open model and **at least 3 tools** for the final submission.

---

## Project status

| Part | State |
|---|---|
| Detector (LightGBM, 6 classes) | ✅ Done: test accuracy 0.945, macro F1 0.908, false-alarm rate 0.082 (`reports/REPORT.md`) |
| Cases for the agent | ✅ 12 test-split flows (2 per class), IDs C001–C012, no labels |
| Tool: `run_detector` | ✅ Working, connected to the agent |
| Tool: `inspect_traffic` | ✅ Working, connected to the agent |
| Tool: `explain_prediction` (SHAP) | 🟡 Working, **not connected** yet |
| Tool: `retrieve_knowledge` + knowledge base | ⬜ Not started |
| Agent loop (LangGraph) + harness + validator | ✅ Working (detector node + LLM tool loop) |
| Local LLM (Ollama) | ⬜ Not installed yet; DeepSeek API used for development |
| Evaluation, efficiency/energy, report, video | ⬜ Not started |

Full requirement-by-requirement list: `docs/requirements_checklist.md`.

---

## Setup

```bash
# Python 3.12, from the project root
pip install -r requirements.txt

# API key for the LLM (development only); .env is git-ignored
#   open .env and fill in:  DEEPSEEK_API_KEY=sk-...

# Build the agent's input files (only needed once; ~3 s; does NOT retrain the model)
python -m src.prep.make_cases

# Benign traffic profile + report (~4 s): reports/BENIGN_PROFILE.md, artifacts/benign_profile.json
python -m src.prep.benign_profile

# Which parameters flag each attack class vs benign (~4 s): reports/figures/attack_signals_heatmap.png,
# artifacts/attack_signals.json and the dashboard's data files in artifacts/dashboard/
python -m src.prep.attack_signals
```

Needs `ids/Network_Dataset.csv` (the dataset) and `ids_lgbm_bundle.joblib` (the trained model).

---

## How to run

```bash
python -m src.agent.main_agent --list                        # show the case IDs
python -m src.agent.main_agent --case C002                   # investigate one case
python -m src.agent.main_agent --case C002 --show-llm        # ...and print every prompt + raw LLM reply
python -m src.agent.main_agent --show runs/main_agent/<run-id>      # print the prompts/replies of an earlier run

python -m tests.test_main_agent                        # wiring tests (fake LLM, no API calls)
python -m src.agent.draw_graph                        # redraw docs/agent_graph.png
```

Each run takes ~5–7 s and costs ~3,000 input + ~800 output tokens.

---

## How one investigation works

![agent graph](docs/agent_graph.png)

1. **agent**: the LLM gets the system prompt and "Investigate case C002." It replies with a
   tool call: `run_detector(case_id="C002")`.
2. **tools**: the harness runs the tool, stores the result as
   `EV-<investigation-id>-run_detector-1`, and sends `{evidence_id, result}` back to the LLM.
3. Back to **agent**: the LLM can call another tool or stop. This repeats until it stops
   (no budgets for now).
4. **finalize**: the LLM must return a structured `Assessment` (decision, suspected class,
   severity, findings with evidence IDs, alternatives, limitations, response, confidence).
5. **validate**: the harness checks the assessment and writes all files.

**Who does what:**

| The LLM decides... | The harness (our code) controls... |
|---|---|
| which tool to call, with which arguments | evidence IDs (the LLM can't make them up) |
| when to stop | (budgets removed for now) |
| the wording of the assessment | retry once on a crash; invalid inputs go back to the LLM as errors |
| | caching: same tool + same args → reuse, marked `cached_from` |
| | whether the run is complete (required tools succeeded?) |
| | validation and all saved files |

**Decision policy** (system prompt + validator, thresholds in `configs/main_agent.yaml`):
- `attack` only if the detector predicts an attack class with score ≥ 0.80 **and** a gap of
  ≥ 0.30 between the top two classes. The suspected class must equal the detector's class.
- `benign` only under the same confidence conditions for the benign class.
- Otherwise `insufficient_evidence` and human review.

---

## Output of a run: `runs/main_agent/<investigation-id>/`

| File | Contents |
|---|---|
| `trace.jsonl` | One line per event: start, each LLM call (tokens), each tool call (call ID, args, status, duration, evidence ID, result, cached?), validation |
| `llm_calls.jsonl` | Exact prompt sent and raw reply for every LLM call, plus tool definitions and token usage |
| `assessment.json` | The final structured assessment (+ `incomplete` flag set by the harness) |
| `validation.json` | `valid`, list of `issues`, cited vs resolved IDs, tool/LLM call counts, tokens, time |

**What the validator checks:** required tools succeeded · case ID matches · every cited evidence ID
exists · every finding cites at least one ID · the decision follows the policy.
**Not yet checked:** whether numbers inside a claim match the evidence.

---

## Files

```
README.md                       this file
requirements.txt                pinned package versions
.env                            API key (git-ignored, never commit)

configs/main_agent.yaml                LLM choice, tools, policy thresholds, paths
prompts/main_agent_system.md           system prompt: task, tool description, decision policy, citation rules

src/agent/main_agent.py         THE AGENT: prompts, Assessment schema, LLM, harness, graph, validator, CLI
src/agent/draw_graph.py         draws docs/agent_graph.png from the real graph

src/tools/common.py             loads model/cases/stats once; ToolError; model ID
src/tools/detect.py             run_detector        (connected)
src/tools/inspect.py            inspect_traffic     (not connected yet)
src/tools/explain.py            explain_prediction  (not connected yet)

src/prep/make_cases.py          rebuilds the notebook's split -> artifacts/
src/prep/benign_profile.py      benign traffic statistics (train split) -> reports/BENIGN_PROFILE.md
src/prep/attack_signals.py      flags parameters that separate each attack class from benign

artifacts/ (git-ignored)
  cases.parquet                 C001–C012: dataset fields only (no labels, IPs, ports or uid)
  labels.csv                    true labels: evaluation only, the agent never reads it
  benign_stats.json             benign reference (median, IQR, p5, p95) from TRAIN benign rows

tests.test_main_agent.py         3 wiring tests with a fake LLM

ids_pipeline.py                 preprocessing + predict(): used by the tools
ids_lgbm_bundle.joblib          trained model (preprocessor + LightGBM + class names)
ids_lightgbm.ipynb              detector notebook: EDA, split, training, evaluation
reports/REPORT.md, metrics.json detector write-up and metrics
infer.py, predict.py            standalone scripts that run the detector on CSVs (not used by the agent)
docs/                           brief (PDF), CLAUDE.md, requirements checklist, agent graph
```

---

## The detector in one paragraph

LightGBM, multiclass: benign + bruteforce, ddos, dos, probe, web. Features: the Zeek connection fields
(protocol, service, connection state, TCP flag history, bytes, packets, duration, HTTP fields) plus
engineered ones (flag counts, ratios, bytes/packet, packets/second, distance from the benign profile).
IPs, source port and `uid` are **not** features. Data is de-duplicated first (1.72 M → 0.80 M rows),
then split **by session** (`uid` hashed into 20 buckets → 70/15/15), so a session never spans train and test.
A stricter split by host pair is reported as a robustness check: attacks are still caught, but benign
false alarms rise to 0.28.

---

## Next steps

1. Connect `inspect_traffic` and `explain_prediction` → 3 tools per investigation (brief minimum).
2. Knowledge base (~20–40 passages: MITRE ATT&CK, NIST, CISA, papers) + BM25 `retrieve_knowledge`.
3. Install Ollama + a local Qwen3 model and switch `configs/main_agent.yaml` to it.
4. `report.md` per run; numeric check in the validator.
5. Evaluation on ≥20 cases, diagnostic run, baseline vs efficient config with energy measurement.
