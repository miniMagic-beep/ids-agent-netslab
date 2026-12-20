# Agent evaluation: 12-case set, local `qwen3.5:2b`, 2026-12-18

- Cases: `artifacts/cases.parquet` (C001–C012), labels: `artifacts/labels.csv`
- Config: `configs/main_agent_qwen2b.yaml` (Ollama `qwen3.5:2b`, 1.9B parameters, Q8_0; same tools, policy and prompt as `configs/main_agent_ollama.yaml`)
- Command: `python -m src.agent.main_agent --case <ID> --config configs/main_agent_qwen2b.yaml` for each case, one at a time
- Known gap: `make_llm` passes only `model` and `temperature` to Ollama, so `num_ctx`, `seed` and `keep_alive` from the config were not applied (same as the 9B run)

## Result

**Completed runs: 1/12.** 11 runs crashed in the final step (`finalize_node`, [main_agent.py:408](../src/agent/main_agent.py#L408)): the model's final assessment did not match the `Assessment` schema, so no `assessment.json` or `validation.json` was written. Scored as a pipeline, agent accuracy is **1/12**.

The investigation itself worked. Every run called `inspect_traffic` and `explain_prediction` with the detector's class, and the decision the model was trying to submit (from the raw reply in `llm_calls.jsonl`) was the right class in all 12 cases. The model reaches the right answer but cannot hand it over in the required format.

| case | true | attempted decision | outcome | why it failed | run folder |
|---|---|---|---|---|---|
| C001 | dos | attack / dos | crash | `limitations` is a string ("None - ...") | C001-20261218-054808-f1ef |
| C002 | web | attack / web | crash | `limitations` is a string | C002-20261218-054820-cd6f |
| C003 | ddos | attack / ddos | crash | `key_findings` sent as a JSON string; `limitations` is a string | C003-20261218-054836-19f2 |
| C004 | web | attack / web | crash | `limitations` is a string | C004-20261218-054849-31be |
| C005 | bruteforce | attack / bruteforce | crash | `limitations` is a string | C005-20261218-054902-91dd |
| C006 | probe | attack / probe | **valid** | – | C006-20261218-054913-8579 |
| C007 | benign | benign (in its text summary) | crash | called `run_detector` in the final step instead of `Assessment` | C007-20261218-054926-b239 |
| C008 | dos | attack / dos | crash | `limitations` items are finding objects, not strings | C008-20261218-054935-c73b |
| C009 | probe | attack / probe | crash | `limitations` is a string | C009-20261218-054949-274e |
| C010 | bruteforce | attack / bruteforce | crash | `severity` missing; `limitations` is a string | C010-20261218-055000-8357 |
| C011 | benign | benign (as plain text) | crash | answered in markdown, made no `Assessment` call | C011-20261218-055012-3a5c |
| C012 | ddos | attack / ddos | crash | `limitations` items are finding objects | C012-20261218-055024-5b1a |

Failure causes (some runs have more than one): `limitations` as a single string 7, wrong item type in `limitations` 2, `key_findings` as a string 1, missing `severity` 1, no `Assessment` call 2.

## Investigation behaviour

- **Tools:** in 11/12 runs the model called `run_detector` a second time after the other two tools, although the harness had already run it and given it the result. The duplicate call is harmless but wastes a step: 5 LLM calls per case instead of 3.
- **Time:** 9–16 s per case, about the same as 9B (12–16 s), because of the extra calls.

## Quality of the attempted assessments

These assessments never passed validation. They were read from the raw replies to judge whether the model would be usable once the format problem is fixed.

**Factual errors** (checked against each run's tool results):
- C005: "Service is SSH ... 74.9% of bruteforce flows". 74.9% is the share for `proto=tcp`, not `service=ssh`.
- C008: "TCP protocol (port 6)". 6 is `ip_proto`, not a port. It also says "source bytes unusually high for benign", but the value sits at the 50–75th benign percentile.
- C010: "high dst_bytes (127)" sits at the 25–50th benign percentile. It also says "SF (Synchronize)", but SF means a normal connection that was opened and closed.
- C001: "Connection state is S0 (bulk session)". S0 means no reply to the connection attempt, not a bulk session.
- C009: reads history `Sr` as "SYN sent, no response". `r` is a reset from the responder.
- C003: mixes a fraction and a percentage in one claim ("0.731 share ... vs only 10.1%").
- C012: says the SHAP values show features "unusual for benign traffic". The explanation was run for ddos and says nothing about benign.

**Little or no reasoning:**
- `alternatives` is just a list of the other class names in all 12 runs. No alternative explanation is ever given.
- `limitations` is "None" in 7 runs. The two that list one (C008, C012) send it in the wrong format.
- C002 lists 11 findings, each saying the value is "high", including ranges like "> 0 and <= 1".
- Severity is "high" in 11 of 12 cases, including probes, and confidence is "high" in all 12. The recommended responses are one generic line.

## Comparison with the other runs

| | DeepSeek | qwen3.5:9b | qwen3.5:2b |
|---|---|---|---|
| Completed, valid runs | 12/12 | 12/12 | **1/12** |
| Correct (completed runs) | 12/12 | 12/12 | 1/1 |
| Right class in the attempted answer | 12/12 | 12/12 | 12/12 |
| Factual errors in claims | none found | none found | at least 7 cases |
| Time per case | 56–66 s | 12–16 s | 9–16 s |
| Quality rating (out of 10) | 8.5 | 7 | about 2 |

## Verdict

`qwen3.5:2b` is **not usable** for this agent. Its tool calls and class choice are fine, which is also what the detector alone gives you. But it fails the output format in 11/12 runs, and even its attempted assessments contain factual errors and no real reasoning. `qwen3.5:9b` is the smallest model tested that works.

## Fixes that would help any small model (not applied)

1. **Let Ollama enforce the schema.** `finalize_node` uses `with_structured_output(..., method='function_calling')`, chosen because DeepSeek ignores `json_schema`. On Ollama, `method='json_schema'` constrains the output to the schema, which would remove most of these crashes. The method could depend on the provider.
2. **Retry once on a parse error**, sending the validation error back to the model.
3. **Accept small shape mistakes:** a Pydantic `mode='before'` validator that turns a single string into a one-item list for `limitations` and `alternatives`.
4. **Stop the duplicate detector call:** tell the model the detector has already run, or stop offering `run_detector` to the model.

Fixes 1–3 would turn crashes into completed runs. They would not fix the factual errors or the missing reasoning.

## Caveats

- One run per case, with no seed (`make_llm` does not pass it).
- 12 cases only, and the detector was right on all of them, so these runs cannot show whether a model adds anything beyond the detector.
