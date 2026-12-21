# Example investigation: case B013, qwen3.5:9b, efficient config

One complete run folder, copied unchanged from the final evaluation
(`runs/final_eff_qwen3.5-9b_r1/B013-20261220-160920-25ba/`, 20 Dec 2026). The other run folders are
not in the repo because of their size.

- Model: qwen3.5:9b in Ollama, config `configs/final_9b_efficient.yaml` (compact prompt, `v3-compact`)
- True class: benign (from `cases/final60_labels.csv`; the agent never sees it)
- Agent's answer: benign, confidence high. The validation passed with no issues.

| File | Contents |
|---|---|
| `report.md` | the readable incident report (start here) |
| `assessment.json` | the structured final answer, with the evidence IDs each finding cites |
| `validation.json` | the validator's result: required tools, citations, policy |
| `trace.jsonl` | one line per event: LLM calls with tokens, tool calls with arguments, results and evidence IDs |
| `conversation.json` | the whole conversation in order |
| `llm_calls.jsonl` | the exact prompt and raw reply of every LLM call |

The same flow, run with qwen3.5:35b-a3b and the normal config, is walked through step by step in
`docs/agent_report.html`.
