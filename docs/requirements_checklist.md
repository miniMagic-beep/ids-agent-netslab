# Requirements checklist (from the assignment brief)

Brief: `docs/Code_Exercise_Evidence_Based_Network_Security_Agent (1).pdf`. Status: ✅ done · 🟡 partial · ⬜ not started.

## Part 1: Detector
| # | Requirement | Where it's met | Status |
|---|---|---|---|
| 1.1 | Document dataset version, selected files, any sampling | `reports/REPORT.md` (files yes; Kaggle version not stated) | 🟡 |
| 1.2 | Benign + ≥3 attack classes; class distribution + feature analysis | `reports/REPORT.md` §1–2 (all 5 attack classes) | ✅ |
| 1.3 | Missing values, categoricals, imbalance handled | `ids_pipeline.py`, REPORT §5 | ✅ |
| 1.4 | Train/val/test; preprocessing + benign reference fitted on train only | `FlowPreprocessor.fit` (train only) | ✅ |
| 1.5 | Lightweight model, justified | LightGBM, REPORT | ✅ |
| 1.6 | Split that limits duplicate/session/temporal leakage | dedup + `uid`-grouped hash split; host-pair check | ✅ |
| 1.7 | Accuracy, precision, recall, macro F1, per-class F1, confusion matrix | `reports/metrics.json`, `figures/confusion_matrix.png` | ✅ |
| 1.8 | Keep predictions + class scores for the tools | needs `artifacts/` export (CLAUDE.md §5) | ⬜ |
| 1.9 | Agent never sees test labels, label-derived fields or revealing filenames | `cases.parquet` without labels; opaque case IDs | ⬜ |

## Part 2: Agent and tools
| # | Requirement | Where it's met | Status |
|---|---|---|---|
| 2.1 | Objective, tool descriptions, architecture, I/O schemas, structured final format documented | | ⬜ |
| 2.2 | Agent chooses tool order, arguments and follow-ups from earlier results | | ⬜ |
| 2.3 | **Demonstrated** case where incomplete/conflicting evidence → extra call or insufficient_evidence | | ⬜ |
| 2.4 | Documented limits: tool calls, LLM tokens, duration | | ⬜ |
| 2.5 | Defined behaviour for tool failures, **invalid inputs**, exhausted budgets | | ⬜ |
| 2.6 | Detector tool: predicted class, class scores, **model identifier** | | ⬜ |
| 2.7 | Inspect tool: **record IDs**, observed values, benign-reference comparison, **dataset fields only** | | ⬜ |
| 2.8 | Explain tool: target class, feature names + values, contributions | | ⬜ |
| 2.9 | Knowledge tool: passages, source titles, **URLs/bibliographic records**, passage IDs | | ⬜ |
| 2.10 | Each standard investigation: ≥1 successful call per required tool; failed calls kept; retry or mark incomplete | | ⬜ |
| 2.11 | Open-weight models with a licence; everything local; no proprietary model as agent/baseline/judge | | ⬜ |
| 2.12 | Document model source, licence, version, parameter count, quantisation, prompts, generation settings, hardware | | ⬜ |
| 2.13 | Local knowledge collection + its sources + retrieval method documented | | ⬜ |

## Part 3: Verifiable justifications
| # | Requirement | Where it's met | Status |
|---|---|---|---|
| 3.1 | Trace per call: investigation ID, call ID, tool, args, timestamp, status, duration, result or file ref | | ⬜ |
| 3.2 | Evidence IDs for observations, predictions, explanations, passages; results preserved | | ⬜ |
| 3.3 | Trace exported as JSON/JSONL + rerun command for a chosen investigation | | ⬜ |
| 3.4 | Validator: required tools completed, every cited ID resolves; cached results marked **with their origin** | | ⬜ |
| 3.5 | Justification covers: observed behaviour + records + benign deviation; SHAP features for/against, class + scale; passage ID **and** source; uncertainty, alternatives, human review; classifier score ≠ assessment certainty | | ⬜ |
| 3.6 | Structured assessment + readable report with all required fields | | ⬜ |

## Part 4: Evaluation
| # | Requirement | Where it's met | Status |
|---|---|---|---|
| 4.1 | ≥20 fixed held-out cases, all classes, incl. hard/misclassified; selection explained; labels hidden | | ⬜ |
| 4.2 | Accuracy, macro F1, FPR, abstention/incomplete rate; how undecided cases are counted; coverage | | ⬜ |
| 4.3 | Tool-completion rate, evidence-resolution rate, defined unsupported-claim rate | | ⬜ |
| 4.4 | Manual audit (benign, attack, difficult): numbers, SHAP agreement, passage support, uncertainty | | ⬜ |
| 4.5 | One evidence-removal / tool-failure diagnostic run, labelled separately | | ⬜ |
| 4.6 | Baseline vs efficient config, same cases + hardware, what changed, quality loss reported | | ⬜ |
| 4.7 | Latency, tokens in/out, tool + LLM call counts, peak memory (tools + retrieval inside the boundary) | | ⬜ |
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
| # | Requirement | Status |
|---|---|---|
| 6.1 | Report ≤6 pages: intro, background (attacks, tool-use, SHAP, justification criteria, with sources), method + architecture figure, results, discussion | ⬜ |
| 6.2 | Public repo + video link | ⬜ |
| 6.3 | One sample incident report + its assessment JSON + matching trace with referenced results | ⬜ |
| 6.4 | Code, dependency versions, model download links + licences, configs + prompts, dataset prep, knowledge-source list, commands for training/eval/rerun | ⬜ |
| 6.5 | Baseline + improved results with raw resource/energy logs | ⬜ |
