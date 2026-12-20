# CLAUDE.md — NetsLab Exercise: Evidence-Based Network Intrusion Investigation Agent

Read this whole file before doing any work. It sets the design and rules.

## 0. The official assignment brief
The original brief is at **`docs/assignment.pdf`**. Read it fully at the start of your first session.
- **The brief wins.** If this file conflicts with the PDF, follow the PDF and tell the owner about the conflict.
- Check every deliverable, metric and constraint in the PDF against §7–§10. Add anything missing to §2 as a TODO and tell the owner.
- Keep a short checklist of the brief's requirements in `docs/requirements_checklist.md` (requirement → where it's met → status), and update it as work progresses.

## 1. What we are building
A **tool-using local LLM agent** that investigates network flows from the **NetsLab-5GORAN-IDD** dataset.
For each case it collects evidence with tools, then outputs a traceable assessment: benign / attack / insufficient_evidence.
Every claim must be backed by evidence IDs that the harness generated.

**Deadline:** Sun 20 Dec 2026, 23:59 Ireland time (= Mon 21 Dec 05:29 Sri Lanka). Treat Sun 20 Dec evening SL time as the real deadline.

## 2. Current status (update this section as work progresses)
- [x] Dataset downloaded, EDA done
- [x] Detector trained: **gradient boosting model (LightGBM / GBM)**
- [ ] Save detector artefacts in the format in §5 (check what exists first)
- [x] Four tools (§6) as tested functions (`tests/test_tools.py`, `tests/test_explainer.py`, `tests/test_detector.py`)
- [x] Knowledge base + BM25 retriever (18 Dec): `knowledge/passages.jsonl` (19 verified passages), `knowledge/sources.csv`, `src/tools/retrieve_knowledge.py`
- [~] Main agent (toy started 13 Dec, renamed 16 Dec): `src/agent/main_agent.py` + `configs/main_agent.yaml` + `prompts/main_agent_system.md`, LangGraph; the detector runs first as a fixed node, then the LLM calls `inspect_traffic`; 12 test cases in `artifacts/`. Evidence IDs, retry, cache, trace and a basic validator all work (tested with a scripted fake LLM). Budgets back on 19 Dec (brief 2.4/2.5): `budget:` in every config (10 tool calls, 100k tokens, 120 s), `budget_check` after each tool round, a `budget_warning` node before the last two turns, then `finalize`; a budget stop is flagged (`budget_exhausted`) but not marked incomplete (owner's decision, overrides §7). As of 18 Dec all four tools are connected; the system also gives the LLM 12 raw flow fields (`Flow.summary`) at the start; `src/agent/run_batch.py` runs a batch into `runs/main_agent/<date>_<time>_<model>[_<name>]/` with `batch.csv`. DeepSeek: 12/12 correct and valid on the 12 cases; local qwen3.5:2b: 1/12 completed (schema errors).
  - Dev-only exception to rule 1, owner's decision: the main agent uses the **DeepSeek API** for now (`configs/main_agent.yaml`, key from `DEEPSEEK_API_KEY`). Switch to local Ollama before any evaluation or submission.
- [x] LangGraph agent + harness features (§7) → **first end-to-end investigation = MVP** (the numbers check in the validator still missing)
- [ ] Evaluation, efficiency comparison, energy, audits, report, video

TODO (owner fills in): attack classes used = `...`; split method = `...`; hardware (CPU/GPU/RAM) = `...`

TODO: gaps found by checking the brief (see `docs/requirements_checklist.md`):
- [x] `run_detector` also returns a **model identifier** (brief Part 2.2)
- [~] `inspect_traffic` returns **record IDs** (field is there but null: uid is stripped from cases.parquet) and compares **raw dataset fields** only (no engineered `bz_*` or ratio features) (Part 2.2)
- [x] `passages.jsonl` / `retrieve_knowledge` include a **URL or bibliographic record** (Part 2.2)
- [x] Trace marks cached results **with their origin** (the original call ID) (Part 3.1)
- [x] Define and log the behaviour for **invalid tool inputs** from the LLM, e.g. an unknown feature or case (Part 2.1)
- [ ] **Show** at least one case where conflicting or incomplete evidence leads to an extra call or `insufficient_evidence` (Part 2.1)
- [ ] Document the dataset's Kaggle version, files used and sampling (Part 1.1)
- [ ] Document each LLM: source, licence, version, parameter count, quantisation, generation settings (Part 2.3)
- [ ] Report setup/training separately from steady-state runs; state warm-up/cache conditions and what is outside the energy boundary (Part 4.2)
- [ ] Knowledge base / report background cites ReAct, SHAP (Lundberg & Lee), Jacovi & Goldberg, CodeCarbon methodology (brief's suggested sources)

## 3. Hard rules (never break these)
1. **Local LLM only inside the agent.** Use Ollama (or a llama.cpp server). Never call Claude, OpenAI or any cloud API from the agent.
2. **No label leakage.** The agent sees only opaque case IDs (`C001`…). Labels live in a separate file the agent code never imports. `cases.parquet` must not contain a label column.
3. **Leak-free split.** Split by capture file/session/time where possible. Drop IPs, ports used as identifiers, timestamps, flow IDs and filenames from the features. Do not change the split without asking.
4. **The benign reference stats come from the TRAIN split only.**
5. **Traceability lives in the harness, not the LLM.** The harness creates evidence IDs. The LLM may only cite IDs that exist.
6. **The LLM must not overrule the detector on a hunch.** Decision policy: say `attack` only if the detector is confident AND the traffic + SHAP evidence agree. If they conflict, or the score/margin is below the threshold, say `insufficient_evidence`.
7. Fixed seeds everywhere. Every result must be reproducible from a command in the README.
8. Never commit `data/`, model weights or large run outputs. Ask before deleting anything or rewriting git history.

## 4. Tech stack
| Layer | Choice |
|---|---|
| Detector | LightGBM (already trained), class weights |
| Explanations | `shap.TreeExplainer`, raw margin (log-odds) scale, for one target class |
| Retrieval | `rank_bm25` over local passages (embeddings = optional extra, skip if short on time) |
| Agent framework | **LangGraph** with **direct `@tool` Python functions** (no MCP: one agent, one machine) |
| LLM runtime | **Ollama** via `langchain-ollama` `ChatOllama` |
| Baseline LLM | Qwen3-8B Q4_K_M |
| Efficient LLM | Qwen3-4B Q4 (or 1.7B) + compact tool outputs + tool-result caching |
| Output schema | Pydantic model + structured output |
| Energy | CodeCarbon (RAPL CPU, NVML GPU) + own wall-clock, token, peak-RSS logs |

Keep each tool in its own module with no LangGraph imports in the core logic, so the tools could later be wrapped as an MCP server without changes.

## 5. Detector artefacts (`artifacts/`)
The tools load only these:
- `model.joblib`: fitted LightGBM classifier
- `features.json`: ordered feature list used in training
- `classes.json`: class names in `model.classes_` order
- `cases.parquet`: `case_id` + feature columns only, **no labels**
- `labels.csv`: `case_id,label`, used ONLY by `src/eval/`, never by the agent
- `benign_stats.json`: `{feature: {median, iqr, p5, p95}}` from train-split benign rows
- `metrics.json`: detector test metrics + confusion matrix
- `passages.jsonl` (in `knowledge/`): `{passage_id, source, title, text}`

## 6. Tools (`src/tools/`)
Each one is a pure function returning a JSON-serialisable dict. Unknown IDs/features raise a clear error.

| Tool | Args | Returns |
|---|---|---|
| `run_detector` | `case_id` | predicted_class, score, margin_top1_top2, class_probabilities |
| `inspect_traffic` | `case_id, features?, top_k?` | per feature: value, benign median/p5/p95, robust z = (x−median)/IQR, outside-range flag. With no features given, return the top_k most deviant ones |
| `explain_prediction` | `case_id, target_class?, top_k?` | base_value, top features with value, SHAP value, direction. State the class and the "log-odds" scale. Handle the shap output shapes for binary vs multiclass |
| `retrieve_knowledge` | `query, k` | passages with passage_id, source, title, BM25 score, truncated text |

Round numbers (3 dp). In the efficient config, return fewer features and shorter passages.
Write `tests/test_tools.py`: every tool returns valid output for one real case, and errors work.

**Knowledge base:** ~20–40 passages from MITRE ATT&CK techniques that match our attack classes (e.g. T1046, T1498, T1499, T1110 as relevant), NIST SP 800-94, CISA DDoS guidance, and 3–5 papers on the dataset/attacks. Record the source + licence in `knowledge/sources.csv`.

## 7. Agent + harness (`src/agent/`)
**Graph:** `agent (LLM) → tools → agent …` loop → `finalize` node → `validate`.

**State** holds: messages, case_id, evidence store `{evidence_id: result}`, counters (tool calls, tokens in/out, elapsed time), failures, and an incomplete flag.

**Harness features (we own these, not the framework):**
- **Evidence IDs:** after each tool call, the harness assigns `EV-<inv_id>-<tool>-<n>`, stores the result, and sends `{evidence_id, result}` back to the LLM. Passages also keep their own `passage_id`.
- **Budgets:** max 8 tool calls, a token cap and 120 s per investigation (in config). When a budget runs out → route to `finalize` with "answer using only collected evidence" and mark the investigation incomplete.
- **Failures:** retry once, log the failure in the trace, and mark incomplete if a required tool (detector, explainer, inspect) never succeeds.
- **Caching:** cache on (tool, args), with a `cached` flag in the trace.
- **Trace:** `runs/<config>/<inv_id>/trace.jsonl`, one line per event: investigation_id, call_id, tool, args, timestamp, status, duration_ms, result (or a file ref), evidence_ids, cached. Also log the LLM calls with token counts.
- **Final assessment** (Pydantic → `assessment.json`): case_id, decision {benign|attack|insufficient_evidence}, suspected_class, severity, key_findings[{claim, evidence_ids}], citations, alternatives, limitations, recommended_response, confidence (separate from the detector score), incomplete flag.
- **Report:** also render `report.md` from the assessment.
- **Validator** (`validate.py`): required tools succeeded; every cited ID resolves; numbers in claims match the cited evidence (with tolerance); uncited claims and policy violations (attack while the detector is not confident) are flagged. Output `validation.json`.
- **Prompts** live in `prompts/` (system prompt with the decision policy and citation rules).
- **CLI:** `python -m src.agent.run --case C017 --config configs/baseline.yaml`

## 8. Evaluation (`src/eval/`)
- **Case set:** ~30 cases (≥20 required), stratified over benign + each attack class, plus ~6 hard cases (misclassified, low-margin, borderline). Fixed seed; selection rule documented in `select_cases.py`.
- **Metrics:** accuracy, macro F1, FPR, abstention/incomplete rate, coverage. Report undecided cases both as errors and as excluded-with-coverage. Plus: tool-completion rate, evidence-resolution rate, unsupported-claim rate.
- **Unsupported claim** = no cited ID, an ID that doesn't resolve, or a number/feature/passage that doesn't match the evidence. Check automatically first, then audit by hand.
- **Diagnostic run:** knowledge tool disabled OR explainer forced to fail, on the same subset. Check whether the agent abstains, lists limitations, or invents evidence. Label it separately.
- **Efficiency:** baseline vs efficient config, same cases and hardware. Latency, tokens in/out, LLM + tool call counts, peak memory, energy per investigation (mean ± std over 3 runs, warm-up excluded), and the quality change.
- **Manual audit:** ~6 cases (2 benign, 2 attack, 2 hard), with a rubric: numbers correct, agrees with the SHAP direction, the passage supports the claim, alternatives/uncertainty handled.

**Hypotheses for the report:**
- H1: grounding decisions in tools lowers FPR versus the raw detector, at some cost in coverage.
- H2: a smaller quantised LLM + compact tool outputs cuts energy per investigation by ≥X% with ≤Y drop in macro F1 and in the rate of claims the evidence supports.
- Also measure the framework overhead (LangGraph loop vs a direct function call) once.

## 9. Repo layout
```
docs/{assignment.pdf,requirements_checklist.md}
artifacts/ (gitignored)   data/ (gitignored)
configs/{baseline,efficient}.yaml
prompts/
knowledge/{sources.csv,passages.jsonl}
src/detector/{prep,train,evaluate}.py
src/tools/{inspect,detect,explain,retrieve}.py
src/agent/{graph,state,harness,trace,budget,schema,validate,run}.py
src/eval/{select_cases,run_eval,claims_check,energy}.py
tests/
runs/<config>/<inv_id>/{trace.jsonl,assessment.json,report.md,validation.json}
report/   README.md
```

## 10. Schedule (Sri Lanka time)
| Day | Goal | Done when |
|---|---|---|
| Sun 13 | Save artefacts (§5); four tools + tests; knowledge base + BM25 | Each tool returns real output for one case |
| Mon 14 | LangGraph agent + harness features + schema + validator | **MVP: first end-to-end investigation with a valid trace** |
| Tue 15 | Case selection, eval script, claims checker, full baseline run | Baseline results table |
| Wed 16 | Efficient config, energy runs ×3, diagnostic run | Comparison table + raw logs |
| Thu 17 | Manual audits, fix failure modes, sample incident report (MD + JSON + trace) | Audit table, sample artefacts |
| Fri 18 | Report draft (≤6 pages) + architecture figure | Full draft |
| Sat 19 | Demo video (≤5 min), README (commands, licences, model links, dataset prep) | Repo public |
| Sun 20 | Buffer, proofread, submit | Submitted |

**If short on time, cut in this order:** fine-tuning (never do it), measuring each efficiency lever separately, embedding retrieval, the 4th attack class, extra audits.
**Never cut:** the leak-free split, the four tools with traces, the validator, the diagnostic run, the efficiency comparison.

## 11. How to work (instructions for Claude Code)
- Build the **thinnest end-to-end pipeline first**, then deepen. A working MVP on Mon 14 beats a perfect component.
- Before starting a task, check the existing code and artefacts. Don't duplicate or retrain unless asked.
- After each step, run it for real (one case) and run the tests. Show the actual output; don't assume it works.
- Keep code simple and explainable: this will be defended in an interview.
- Ask before: changing the split or features, retraining the detector, changing the schema, adding new dependencies beyond the stack, or deleting files.
- Pin dependencies in `requirements.txt`. Use config files, not hard-coded paths.
- Update §2 Current status when a milestone is done.
