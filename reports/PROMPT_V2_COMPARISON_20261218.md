# Prompt v2 (evidence-consistency check) vs prompt v1: 100-case set, local `qwen3.5:9b`, 2026-12-18

## Setup

| | v1 (before) | v2 (after) |
|---|---|---|
| Prompt | `prompts/archive/system_v1_20261218.md` (sha256 `536f07c51964`) | `prompts/main_agent_system.md` (sha256 `a15a5c0cc281`) |
| Run folder | `runs/main_agent/2026-12-18_1609_qwen3.5-9b_qwen9b-eval100/` | `runs/main_agent/2026-12-18_1711_qwen3.5-9b_qwen9b-promptv2/` |
| Cases run | E001–E100 (100) | the 50 cases with a confident detector (see below) |

- **Same for both:** model `qwen3.5:9b` (Ollama, Q4_K_M), config `configs/main_agent_ollama.yaml`, temperature 0, tools, validator, decision checks, detector and thresholds (score ≥ 0.80, margin ≥ 0.30). The only change is the system prompt.
- **Seed:** `make_llm` does not pass `seed` to Ollama, so neither run is seeded. Temperature 0 keeps them close to deterministic but does not guarantee it.
- **Scoring:** `python -m src.agent.score_eval <run folder>`. The groups come from `artifacts/eval100_groups.csv`, made by `src/prep/make_eval100.py` with seed 0.

**What v2 changes in the prompt:**
- A new rule 3, "Evidence consistency check":
  - **3a:** detector says benign, but at least 3 `inspect_traffic` fields have a `benign_percentile` outside p5–p95. Answer insufficient_evidence.
  - **3b:** detector says an attack class, but more than half of `explain_prediction`'s `top_features` have direction `"opposes <class>"`. Answer insufficient_evidence.
  - **3c:** confidence "high" only when the detector, the traffic and SHAP all agree.
  - **3d:** when abstaining, say which check failed.
- **Rule 2 reworded:** the agent may downgrade to insufficient_evidence but never change the class.
- **New rule on passages:** they are background, and the agent must never abstain because of one.

**Why only 50 cases were rerun:** v2 can only downgrade a decision. In the 50 cases where the detector is below the thresholds, rule 2 already forces insufficient_evidence under both prompts, so they cannot change. Those 50 results are carried over from v1 in every table below and were **not rerun**. The 50 rerun cases are all cases with a confident detector: 15 wrong-but-confident, 34 random correct, and E037.

**Note:** while confirming the tool field names before writing v2, the tool outputs for E024 (a wrong-but-confident case) were looked at once. The wording of v2 was not changed in response to them.

## Results per group

| Group | n | v1: correct / abstained / wrong | v2: correct / abstained / wrong |
|---|---|---|---|
| random | 40 | 34 / 6 / 0 | 34 / 6 / 0 |
| correct but unsure | 20 | 0 / 20 / 0 | 0 / 20 / 0 (carried over) |
| wrong and unsure | 25 | 0 / 25 / 0 (all caught) | 0 / 25 / 0 (carried over) |
| wrong but confident | 15 | 0 / 0 / 15 | 0 / 0 / 15 |
| **Total** | 100 | **34 / 51 / 15** | **34 / 51 / 15** |

| | v1 | v2 |
|---|---|---|
| Accuracy, abstentions counted as wrong | 34 % | 34 % |
| Selective accuracy (correct / decided) | 34 / 49 = 69.4 % | 34 / 49 = 69.4 % |
| Coverage (decided / 100) | 49 % | 49 % |
| Invalid cases | 1 (E100) | 1 (E100, carried over); 0 of the 50 rerun |
| Mean time per case | 19.1 s (all 100); 18.5 s (the 50 rerun cases) | 19.6 s (50 cases) |

## The 15 wrong-but-confident cases

**Caught: 0 of 15.** Neither check fired in any of them. All 15 were again answered with the detector's wrong class, 14 of them with "high" confidence (also 14 in v1).

To tell "the model ignored the rule" apart from "the rule did not apply", the checks were recomputed mechanically from each v2 trace (`benign_percentile` bands and SHAP `direction` values):

| Case | Detector | True | 3a: fields outside p5–p95 (needs ≥ 3) | 3b: SHAP features opposing (needs > 3/6) |
|---|---|---|---|---|
| E008 | benign | bruteforce | 0 | n/a |
| E024 | benign | probe | 0 | n/a |
| E079 | benign | web | 0 | n/a |
| E090 | benign | bruteforce | 1 | n/a |
| E005 | dos | benign | n/a | 2/6 |
| E013 | dos | ddos | n/a | 1/6 |
| E030 | ddos | dos | n/a | 1/6 |
| E034 | bruteforce | probe | n/a | 0/6 |
| E040 | dos | ddos | n/a | 1/6 |
| E063 | dos | ddos | n/a | 2/6 |
| E065 | bruteforce | benign | n/a | 0/6 |
| E076 | bruteforce | benign | n/a | 0/6 |
| E080 | bruteforce | dos | n/a | 0/6 |
| E086 | ddos | dos | n/a | 0/6 |
| E097 | ddos | web | n/a | 0/6 |

**The model followed the rule; the rule had nothing to catch.** In every one of these cases the traffic and SHAP evidence agreed with the detector's wrong class. The three attacks the detector called benign (E024, E079, E090) look like ordinary benign traffic in the fields inspect_traffic reports: 0–1 fields are outside the benign p5–p95 range.

## The 34 + 1 random cases

- **New abstentions on the 40 random cases: 1 (E003, benign, detector score 1.000).**
  - The model wrote "Rule 3a check failed: 3+ fields outside benign p5-p95 range".
  - The trace shows only 2 such fields, so this is a miscount by the model, not a real contradiction.
  - It also described the passage result as `not_checked` with the reason "no passage had the benign class", which is the same `knowledge_check` mislabelling seen before.
- **E037 is now correct.** v1 abstained because a passage was about DoS rather than DDoS. v2 answers attack / ddos, so rule e worked as intended.
- The other 33 random correct cases are unchanged. The 5 below-threshold random abstentions were not rerun.

## Conclusion

**v2 changed no outcome beyond what the thresholds already decide.** Totals are identical, because the only two changes cancel out: E037 was gained and E003 lost.

1. **The evidence-consistency checks can't catch the detector's confident mistakes on this data.** Rule 3b reads the detector's own SHAP explanation. When the detector is confident, its top features mostly push towards the class it predicted, so the explanation almost never "opposes" it: at most 2/6 here. Rule 3a reads the fields inspect_traffic ranks as most informative, and for the three missed attacks those fields are typical for benign. In these cases the detector's mistake is consistent with all the evidence the agent can see.
2. **The model applied the rules faithfully in 49 of 50 cases.** The one exception (E003) is a counting error that cost a correct answer. Counting is cheap to do in code and unreliable in a 9B model.
3. **Rule e works:** E037 no longer abstains because of a related-class passage.
4. **Rule 3c had no effect:** "high" confidence was given in 48/50 v2 cases (47/50 in v1), including 14 of the 15 wrong ones.
5. **Cost:** coverage is unchanged at 49 %. Time per case rose by about 1 s (19.6 s vs 18.5 s on the same 50 cases), and no rerun case was invalid.

**What this suggests (not tested here):**
- Catching confident detector mistakes needs evidence that does not come from the detector itself: for example the other classes' `share_of_flows` (inspect_traffic with `type="all"`), or SHAP for the runner-up class.
- The counting in 3a/3b should be done by the harness, and the result given to the LLM as evidence, instead of being left to the model.

## Addendum: same prompt v2 on `qwen3.5:35b`

- **Run:** `runs/main_agent/2026-12-18_1733_qwen3.5-35b_qwen35b-promptv2/`, with config `configs/main_agent_qwen35b.yaml`.
- **Model:** Mixture-of-experts, 34.7B parameters in total (about 3B active per token), Q4_K_M quantisation, fully on the GPU.
- **Setup:** same 50 cases, same prompt (sha256 `a15a5c0cc281`) and same settings as the 9B v2 run. Only the model changes.

| On the 50 rerun cases | 9B, prompt v2 | 35B, prompt v2 |
|---|---|---|
| Correct / abstained / wrong | 34 / 1 / 15 | 33 / 2 / 15 |
| Wrong-but-confident caught | 0 / 15 | 0 / 15 |
| "high" confidence on the 15 wrong cases | 14 | 15 |
| Invalid | 0 | 0 |
| Mean time per case | 19.6 s | 23.3 s |
| LLM calls per case | 4 | 4–7 (mostly 5–6) |
| Tokens in / out per case (mean) | about 17k / 1.5k | 27.3k / 2.3k |

Over all 100 cases, with the other 50 carried over from v1, the 35B totals are 33 correct / 52 abstained / 15 wrong. That is 33 % accuracy, 33 / 48 = 68.8 % selective accuracy and 48 % coverage.

**What changed against the 9B:**
- **E003 is now correct.** The 35B counted correctly: 2 fields outside p5–p95.
- **E041 was lost** (benign, detector score 1.000). The 35B claimed "3 fields outside p5–p95"; the trace shows 2. This is the same miscount the 9B made on E003.
- **E014 was lost** (bruteforce, detector score 1.000). The 35B abstained because "no retrieved passage matches the detector's class" and labelled this "Rule 3d". Rule e forbids exactly this. SHAP: 0 of 10 features opposing; 1 field outside p5–p95.

**Tool use:**
- The 35B calls tools more often: 66 detector calls for 50 cases (the system already runs it once), 61 `inspect_traffic` and 52 `retrieve_knowledge` calls.
- Once (E055) it called a tool that does not exist, `run_decision`. The harness reported `invalid_tool` and the run continued.

**Conclusion:** the larger model does not change the result. Neither model can catch the confident detector mistakes with these checks, because the checks do not apply to these cases. Both models sometimes miscount rule 3a. The 35B also once abstained over a retrieved passage, against rule e. For this agent, the 35B costs about 20 % more time and about 60 % more input tokens without better outcomes.

## Addendum 2 (2026-12-19): prompt v2 on DeepSeek, the 15 wrong-but-confident cases only

- **Run:** `runs/main_agent/2026-12-19_0552_deepseek-chat_deepseek-promptv2-wrong15/`, with config `configs/main_agent.yaml`.
- **Model:** `deepseek-chat`, a hosted API model. It is not local, so it is a reference point only, not a submission configuration.
- **Setup:** same prompt v2 (sha256 `a15a5c0cc281`).
- **Not run:** the 35 correct confident cases. The cost of DeepSeek's extra abstentions is therefore **unknown**.

**Caught 6 of 15:** E005, E030, E063, E065, E086 and E097. All 6 are cases where the detector predicted an attack. The other 9 were missed.
- Confidence: 6 low, 5 medium, 4 high. The Qwen models gave "high" in 14–15 of the 15.
- Time: 16.1 s per case. All 15 runs were valid.

**Missed 9:**
- **All 4 attacks the detector called benign** (E008, E024, E079, E090), each with "high" confidence. E079's limitations say: "No contradiction was found under rule 3a (zero fields outside the benign p5-p95 range) or rule 3b".
- **5 attack-for-attack mix-ups** (E013, E034, E040, E076, E080), with "medium" confidence.

**How it caught them: not through rule 3a or 3b.** In each of the 6 catches, DeepSeek's own limitations say rule 3b did *not* fire, which matches the mechanical check (0–2 of 6 SHAP features opposing). Instead it downgraded on other evidence:
- traffic fields more typical of benign (E065);
- a dominant SHAP feature built on `src_bytes`, which the prompt calls unreliable when the connection start was not captured (E086);
- reading rule 3c ("high" confidence only when detector, traffic and SHAP agree) as if it also governed the decision (E030).

The prompt says "only rule 3a and 3b count", so these downgrades go beyond the written policy. The validator accepts them, because it allows abstaining at any time.

**What this shows:**
- A stronger model weighing the whole evidence can catch some confident detector mistakes, where rules that apply mechanically catch none.
- It still caught none of the attacks the detector called benign. These are the most dangerous mistakes, and their traffic looks benign in every field the agent sees.
- Because DeepSeek does not stick to the written checks, it may also abstain on correct confident cases. The 35 correct cases must be run before any gain can be claimed.

## Addendum 3 (2026-12-19): prompt v3 ("the agent decides") on `qwen3.5:27b`

**Run:** `runs/main_agent/2026-12-19_0601_qwen3.5-27b_qwen27b-promptv3/`, config `configs/main_agent_qwen27b.yaml`.
- Model: dense, 26.9B parameters, Q4_K_M.
- Prompt: `prompts/main_agent_system.md`, sha256 `10d1e72903fb`.
- Policy mode: `analyst`.

**What prompt v3 changes:**
- The agent makes the decision, and the detector result is one piece of evidence that the system has already run.
- No score thresholds.
- `inspect_traffic` is always called with `type="all"`.
- The agent may answer a different class than the detector, but must cite the evidence for it.

**How the validator changes (`policy.mode: analyst`):** a class different from the detector's must cite `inspect_traffic` or `explain_prediction` evidence in a key finding. The older prompts keep the old checks: `configs/main_agent_ollama_promptv1.yaml` and `configs/main_agent_ollama_promptv2.yaml` (prompts archived in `prompts/archive/`).

**Same 50 confident cases. This run changes both the model and the prompt compared with the earlier runs:**

| On the 50 cases | v1, 9B | v2, 9B | v2, 35B | **v3, 27B** |
|---|---|---|---|---|
| Both right | 34 | 34 | 33 | 34 |
| Agent abstained, detector right | 1 | 1 | 2 | 0 |
| Agent broke a correct detector answer | 0 | 0 | 0 | **1** (E047) |
| Detector mistake fixed by the agent | 0 | 0 | 0 | **1** (E034) |
| Detector mistake caught by abstaining | 0 | 0 | 0 | 0 |
| Detector mistake missed | 15 | 15 | 15 | 14 |
| "high" confidence on the 15 wrong cases | 14 | 14 | 15 | **9** |
| Invalid | 0 | 0 | 0 | 0 |
| Mean time per case | 18.5 s | 19.6 s | 23.3 s | **49.5 s** |

**The three times the agent overruled the detector, all to probe:**

| Case | Truth | Detector | Agent | Result |
|---|---|---|---|---|
| E034 | probe | bruteforce (0.995) | **probe** | fixed |
| E030 | dos | ddos (0.909) | probe | still wrong, now a different wrong class |
| E047 | ddos | ddos (1.000) | probe | broke a correct answer |

**The reasoning behind the overrides:**
- Each override cites `inspect_traffic` evidence. The cited shares match the tool output. For example, `conn_state` REJ is in 0.84 of probe flows and history `Sr` in 0.78 (E034, E030); `src_pkts` is in 0.61 of probe flows (E047).
- E047 also argues that the detector relied on a `src_bytes` artefact (752,786,872 estimated bytes against 80 wire bytes). That is a plausible argument, but the truth was ddos.
- The overrides also cite retrieved passages as support. The prompt allows passages for context only, not as evidence about the flow.

**Other behaviour:**
- The agent never answered insufficient_evidence.
- It called `explain_prediction` once per case, never for a second class.
- 4–5 LLM calls per case, about 22.5k input tokens.

**Result:** the number of correct answers is unchanged at 34 + 1 fixed = 35 against 34, an effect the size of one case. The agent now acts on the cross-class evidence:
- It gives evidenced overrides instead of rule-bound agreement.
- Its confidence on wrong cases is more honest: 9 "high" against 14.
- It never abstains, so the safety net of "insufficient_evidence" is gone from these cases.
- The per-field class shares it relies on are marginal statistics: each field is compared on its own. They can point to probe for flood traffic too (E030, E047).

**Not yet separated:** the effect of the model from the effect of the prompt. Running v3 on the 9B, on the same 50 cases, would separate them. v3 can also change the 50 below-threshold cases, which were not run here. Under v1/v2 these were forced abstentions, and under v3 the agent may fix or break them.
