# Requirements checklist (from the assignment brief)

Brief: the assignment PDF (not included in this repo). Status: ✅ done · 🟡 partial · ⬜ not started.
Last checked against the code and runs: 2026-12-19.

## Biggest gaps
1. **Not local yet (2.11):** every complete evaluation so far used the hosted DeepSeek API. The local Ollama runs (`qwen3.5:2b`) finished only 1 of 12 cases, because the final answer didn't match the `Assessment` schema. Also, `make_llm` ignores the `num_ctx`, `seed` and `keep_alive` settings in the config.
2. **Budgets (2.4, 2.5): done 19 Dec,** but not yet covered by the test suite, and the token/time estimate can still overshoot a little (see 2.4).
3. **No insufficient_evidence demo (2.3):** all 81 saved assessments say attack (69) or benign (12).
4. **Evaluation too small (4.1):** 12 cases instead of at least 20, with no hard or misclassified cases. The detector got all 12 right.
5. **Not done yet:** the efficient config and the baseline comparison (4.6), energy (4.8), the evidence-removal run (4.5), the video (Part 5) and the final report (6.1).

## Part 1: Detector
| # | Requirement | Where it's met | Status |
|---|---|---|---|
| 1.1 | Document dataset version, selected files, any sampling | `reports/REPORT.md` (files yes; Kaggle version not stated) | 🟡 |
| 1.2 | Benign + ≥3 attack classes; class distribution + feature analysis | `reports/REPORT.md` §1–2 (all 5 attack classes) | ✅ |
| 1.3 | Missing values, categoricals, imbalance handled | `ids_pipeline.py`, REPORT §5–6 | ✅ |
| 1.4 | Train/val/test; preprocessing + benign reference fitted on train only | `FlowPreprocessor.fit` (train only); `src/prep/benign_reference.py` (train benign) | ✅ |
| 1.5 | Lightweight model, justified | LightGBM, REPORT §7 | ✅ |
| 1.6 | Split that limits duplicate/session/temporal leakage | dedup + `uid`-grouped hash split; host-pair check (REPORT §3, §4, §8.3) | ✅ |
| 1.7 | Accuracy, precision, recall, macro F1, per-class F1, confusion matrix | `reports/metrics.json`, `reports/figures/confusion_matrix.png` | ✅ |
| 1.8 | Keep predictions + class scores for the tools | `run_detector` computes them live from `ids_lgbm_bundle.joblib`. No saved prediction file for the test split | 🟡 |
| 1.9 | Agent never sees test labels, label-derived fields or revealing filenames | `artifacts/cases.parquet` has no labels, uid or IPs; IDs C001–C012 are shuffled; `labels.csv` is read only by `run_batch` after the runs finish | ✅ |

## Part 2: Agent and tools
| # | Requirement | Where it's met | Status |
|---|---|---|---|
| 2.1 | Objective, tool descriptions, architecture, I/O schemas, structured final format documented | In code and prompt: `prompts/main_agent_system.md`, tool docstrings, `Assessment` in `src/agent/main_agent.py`, `docs/agent_graph.png`. `README.md` is out of date (it lists 2 tools and says SHAP and knowledge aren't connected) | 🟡 |
| 2.2 | Agent chooses tool order, arguments and follow-ups from earlier results | The LLM picks the inspect/explain arguments, the class to explain and the knowledge query. The system runs `run_detector` first, before the LLM | ✅ |
| 2.3 | **Demonstrated** case where incomplete/conflicting evidence → extra call or insufficient_evidence | Policy rule exists (`check_decision_policy`, prompt) but no run shows it; 0 insufficient_evidence decisions so far | ⬜ |
| 2.4 | Documented limits: tool calls, LLM tokens, duration | `budget:` in every config: `max_tool_calls: 10`, `max_tokens: 100000` (input + output, whole investigation), `max_wall_s: 120`. Enforced by `Investigation.turns_left` + `budget_check` after every tool round; one LLM call is kept back for `finalize`. Tokens and time are checked between turns from an estimate (last turn's cost / average turn time), so one long call can go past the limit: a 12k-token test run used 13.2k. Not yet described in the report | ✅ |
| 2.5 | Defined behaviour for tool failures, **invalid inputs**, exhausted budgets | `call_tool`: a crash is retried once and then reported; invalid input goes back to the LLM without a retry; an unknown tool returns an error. Exhausted budget: the LLM is warned before the last two turns (`budget_warning`), then `finalize` is told the system stopped it and writes the assessment from the evidence collected; `budget_exhausted` + `budget_exhausted_by` in `assessment.json`, `validation.json` and the trace. Owner's decision: a budget stop alone does not mark the run incomplete. Tested on qwen3.5:27b (C002, 12k-token budget). Missing: a schema mismatch in `finalize_node` crashes the run instead of being handled | 🟡 |
| 2.6 | Detector tool: predicted class, class scores, **model identifier** | `src/tools/detect.py` (`model_id` e.g. `lightgbm-ids-7f294e6a805e`) | ✅ |
| 2.7 | Inspect tool: **record IDs**, observed values, benign-reference comparison, **dataset fields only** | `src/tools/inspect.py`. Has values, benign percentiles and class shares. `record_id` is `flow.uid`, which is **null** for every case because the uid was removed from `cases.parquet`. The flow-summary evidence ID is the only record reference | 🟡 |
| 2.8 | Explain tool: target class, feature names + values, contributions | `src/tools/explain.py` (LightGBM `pred_contrib`) | ✅ |
| 2.9 | Knowledge tool: passages, source titles, **URLs/bibliographic records**, passage IDs | `src/tools/retrieve_knowledge.py` returns passage_id, source, title, section, url, text; `knowledge/sources.csv` | ✅ |
| 2.10 | Each standard investigation: ≥1 successful call per required tool; failed calls kept; retry or mark incomplete | `required_tools` in the config, `missing_required_tools` → `incomplete_reasons`, failed calls logged. `retrieve_knowledge` is not in `required_tools` | 🟡 |
| 2.11 | Open-weight models with a licence; everything local; no proprietary model as agent/baseline/judge | Ollama configs exist (`main_agent_ollama.yaml` 9B, `main_agent_qwen2b.yaml` 2B), but all complete evaluations used DeepSeek over its API. The local 2B model completed 1/12 (`reports/EVAL_12CASES_QWEN2B_20261218.md`) | 🟡 |
| 2.12 | Document model source, licence, version, parameter count, quantisation, prompts, generation settings, hardware | Only partly, in the qwen2b eval report (1.9B, Q8_0). No single write-up; hardware not recorded | 🟡 |
| 2.13 | Local knowledge collection + its sources + retrieval method documented | `knowledge/passages.jsonl` (19 passages verified word for word), `knowledge/sources.csv` (11 sources with licences), BM25 described in the tool docstring. Not yet written up in the report | 🟡 |

## Part 3: Verifiable justifications
| # | Requirement | Where it's met | Status |
|---|---|---|---|
| 3.1 | Trace per call: investigation ID, call ID, tool, args, timestamp, status, duration, result or file ref | `trace.jsonl` in each run folder (`Investigation.log`, `call_tool`) | ✅ |
| 3.2 | Evidence IDs for observations, predictions, explanations, passages; results preserved | `EV-<investigation>-<tool>-<n>` for flow_summary, detector, inspect, explain, retrieve_knowledge; results stored in the trace | ✅ |
| 3.3 | Trace exported as JSON/JSONL + rerun command for a chosen investigation | JSONL ✅. `--case` starts a **new** run, `--show <run>` prints the old prompts and replies, and `tests/run_retrieve_knowledge.py --runs` replays only the retrieval. No command re-runs a recorded investigation's tool calls | 🟡 |
| 3.4 | Validator: required tools completed, every cited ID resolves; cached results marked **with their origin** | `validate_assessment` → `validation.json`; cache hits logged with `cached_from`. Not checked: numbers in claims, passage quotes, knowledge_check | ✅ |
| 3.5 | Justification covers: observed behaviour + records + benign deviation; SHAP features for/against, class + scale; passage ID **and** source; uncertainty, alternatives, human review; classifier score ≠ assessment certainty | Prompt asks for most of this. The schema has findings, alternatives, limitations, knowledge_check, and confidence kept separate from the detector score. Missing: a human-review field, separate SHAP for/against fields, and checks that the source is named | 🟡 |
| 3.6 | Structured assessment + readable report with all required fields | `assessment.json` ✅; no readable incident report generated per run (`docs/agent_report.html` is a design write-up, not a per-case report) | 🟡 |

## Part 4: Evaluation
| # | Requirement | Where it's met | Status |
|---|---|---|---|
| 4.1 | ≥20 fixed held-out cases, all classes, incl. hard/misclassified; selection explained; labels hidden | `src/prep/make_cases.py`: 12 cases (2 per class, random, seed 0), labels hidden. Too few, and no hard or misclassified cases | 🟡 |
| 4.2 | Accuracy, macro F1, FPR, abstention/incomplete rate; how undecided cases are counted; coverage | Accuracy and the valid/incomplete counts are in the `reports/EVAL_12CASES_*` files and `batch.csv`. No macro F1, FPR or abstention definition yet | 🟡 |
| 4.3 | Tool-completion rate, evidence-resolution rate, defined unsupported-claim rate | `validation.json` has `cited_ids` and `resolved_ids`, and `run_batch` counts valid runs. The unsupported-claim check was only a scratch script, not in the repo | 🟡 |
| 4.4 | Manual audit (benign, attack, difficult): numbers, SHAP agreement, passage support, uncertainty | Informal per-case notes in `reports/EVAL_12CASES_FLOWSUMMARY_20261218.md` and `reports/EVAL_12CASES_KNOWLEDGE_20261218.md`. No structured audit | 🟡 |
| 4.5 | One evidence-removal / tool-failure diagnostic run, labelled separately | | ⬜ |
| 4.6 | Baseline vs efficient config, same cases + hardware, what changed, quality loss reported | No efficient config yet (`configs/efficient.yaml` doesn't exist; `knowledge.max_chars` is ready for it) | ⬜ |
| 4.7 | Latency, tokens in/out, tool + LLM call counts, peak memory (tools + retrieval inside the boundary) | `validation.json` and `batch.csv` have elapsed time, tokens and both call counts. No peak memory | 🟡 |
| 4.8 | Energy per investigation: method, scope, measured vs modelled, repeats + variation | | ⬜ |
| 4.9 | Setup/training reported separately; warm-up + cache conditions; CPU/GPU; components outside the boundary | | ⬜ |

## Part 5: Video (≤5 min)
| # | Requirement | Status |
|---|---|---|
| 5.1 | Model identifier + local environment; pick a held-out case; submit the request | ⬜ |
| 5.2 | Tools running with call IDs + evidence visible | ⬜ |
| 5.3 | Prediction, explanation, traffic observations, passages | ⬜ |
| 5.4 | Final assessment with citations, justification, uncertainty, response | ⬜ |
| 5.5 | Validation result + baseline vs improved resource comparison | ⬜ |

## Part 6: Report and submission
| # | Requirement | Where it's met | Status |
|---|---|---|---|
| 6.1 | Report ≤6 pages: intro, background (attacks, tool-use, SHAP, justification criteria, with sources), method + architecture figure, results, discussion | `reports/REPORT.md` covers the detector only | ⬜ |
| 6.2 | Public repo + video link | Remote set (`github.com/miniMagic-beep/ids-agent-netslab`); only the initial commit, so this session's work isn't pushed; no video | ⬜ |
| 6.3 | One sample incident report + its assessment JSON + matching trace with referenced results | Every run folder has `assessment.json` + `trace.jsonl`; no readable incident report picked out | 🟡 |
| 6.4 | Code, dependency versions, model download links + licences, configs + prompts, dataset prep, knowledge-source list, commands for training/eval/rerun | `requirements.txt` (pinned), `configs/`, `prompts/`, `src/prep/make_cases.py`, `knowledge/sources.csv`, `run_batch`. README out of date; no model download links or licences | 🟡 |
| 6.5 | Baseline + improved results with raw resource/energy logs | | ⬜ |
