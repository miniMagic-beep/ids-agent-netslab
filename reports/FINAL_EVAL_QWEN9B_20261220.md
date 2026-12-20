# Final evaluation: qwen3.5:9b on the 60-case set, 2026-12-20

First of three models (qwen3.5:9b, qwen3.5:27b, qwen3.5:35b-a3b) in the final evaluation. This report covers 9b only; the model comparison follows when the other two runs are done.

## Summary

- **Accuracy: 42/60 = 70.0% overall**; easy 39/40 = 97.5%, hard 3/20 = 15.0%. Macro F1 0.717 overall.
- **Detector alone on the same cases: 44/60 = 73.3%** (easy 40/40, hard 4/20). The agent is 2 cases below it: it lost one easy case (B004) and one hard case where it abstained although the detector was right (E010).
- On hard cases the agent **followed the detector in 18 of 20** cases, including 15 of the 16 where the detector was wrong; its only deviations were 2 abstentions (E030, E010).
- **Energy per investigation: 11,588 J total** (GPU 7,248 J + this machine's CPU and RAM 4,340 J), 8,877 J above GPU idle. Latency 30.6 ± 5.5 s. The whole 60-case run: 695 kJ = 0.193 kWh in 30.6 min.
- All 60 runs completed and passed validation: every required tool succeeded and every cited evidence ID resolved.

## Setup

| item | value |
|---|---|
| model | `qwen3.5:9b`, 9.0B parameters, Q4_K_M, digest `56671c2ab938`, Ollama 0.40.25 |
| config | `configs/final_9b.yaml` (= `configs/main_agent_ollama.yaml`; temperature 0, seed 42, num_ctx 16384, prompt v3, analyst policy, budget 10 tool calls / 100k tokens / 120 s) |
| cases | `cases/final60.csv`: 40 easy (from balanced50, stratified by class) + 20 hard (from hard50: 10 wrong_unsure, 6 wrong_confident, 4 correct_unsure), seed 42; rule in `cases/final60_selection.md` |
| labels | `cases/final60_labels.csv`, read only by the scorer after the runs |
| GPU server | NVIDIA A40 (45 GB, power limit 300 W), driver 595.112.07, CUDA 13.2; host CPU Intel(R) Xeon(R) Gold 6342 CPU @ 2.80GHz, 504 GB RAM |
| harness machine | AMD EPYC 9575F 64-Core Processor (64 cores / 128 threads), 503 GB RAM, Linux-6.8.0-149-generic-x86_64-with-glibc2.39, Python 3.12.3 |
| packages | codecarbon 3.3.3, psutil 7.1.0, langchain-core 1.9.4, langchain-ollama 1.2.0, langgraph 1.3.3, lightgbm 4.7.0, shap 0.54.1, scikit-learn 1.10.0, numpy 2.1.2, pandas 3.1.2, pydantic 2.14.4, rank_bm25 0.2.2 |
| GPU idle power | **88.58 W** (60 s, 595 samples, min 88.22, max 89.10; model loaded, GPU utilisation 0%) |
| run | `python -m src.eval.final_eval --config configs/final_9b.yaml --cases cases/final60.csv --repeats 1`, 2026-12-20 08:09–08:44 UTC, cases one at a time, 1 repeat |
| warm-up | 1 case before the measured runs (B008; 30.5 s, 11,957 J), excluded from every figure below |

### What is measured, and how

- **GPU energy**: the energy logger on the Ollama server reads the A40's NVML energy counter (`nvml_counter`) between `/start` and `/stop` around each investigation; peak power and VRAM are sampled every 0.1 s. This is a hardware reading, not an estimate. It covers the whole GPU, including its idle draw.
- **Local CPU and RAM energy** (the machine running the agent harness, detector, SHAP and tools): CodeCarbon 3.3.3 `OfflineEmissionsTracker`, one task per investigation, sampled every 1 s. **Estimated, not measured**: RAPL is not readable on this machine, so CPU power is estimated from TDP × CPU load (`cpu_measured = false`), and RAM power is CodeCarbon's estimate for the whole 503 GB machine.
- **Energy above idle** = total − GPU idle power × latency. Only the GPU idle is subtracted; the local CPU and RAM terms are left whole.
- **Latency**: wall-clock time of one investigation (the agent process, including its Python start-up, the detector, tools, all LLM calls and validation).
- **Peak RSS**: the harness process plus the agent process, sampled every 100 ms.
- **Tokens and calls** come from the agent's own logs: Ollama `prompt_eval_count` / `eval_count` in `llm_calls.jsonl`, and `llm_call` / `tool_call` events in `trace.jsonl`.
- **Not included**: the Ollama server host's CPU and RAM, networking, model download and loading, the idle measurement, detector training and data preparation.

## Quality

Undecided (`insufficient_evidence`) counts as wrong for accuracy. Selective accuracy is correct ÷ decided. FPR = true benign cases decided as attack ÷ true benign cases. Macro F1 is over the 6 classes. **GROUP AVG** is the simple mean of EASY and HARD (not weighted by cases); OVERALL is over all 60 cases.

| metric | EASY (40) | HARD (20) | OVERALL (60) | GROUP AVG |
|---|---:|---:|---:|---:|
| accuracy | 97.5% | 15.0% | 70.0% | 56.2% |
| selective accuracy | 97.5% | 16.7% | 72.4% | 57.1% |
| coverage | 100.0% | 90.0% | 96.7% | 95.0% |
| macro F1 | 0.974 | 0.145 | 0.717 | 0.560 |
| FPR (benign → attack) | 0.0% | 100.0% | 22.2% | 50.0% |
| abstention rate | 0.0% | 10.0% | 3.3% | 5.0% |
| incomplete rate | 0.0% | 0.0% | 0.0% | 0.0% |
| tool-completion rate | 100.0% | 100.0% | 100.0% | 100.0% |
| evidence-resolution rate | 100.0% | 100.0% | 100.0% | 100.0% |

FPR rests on few cases: 9 benign cases in total (7 easy, 2 hard).

### Against the detector baselines (same 60 cases, from the saved detector outputs)

| | EASY acc. | HARD acc. | OVERALL acc. | OVERALL macro F1 | OVERALL FPR | coverage | abstention |
|---|---:|---:|---:|---:|---:|---:|---:|
| **qwen3.5:9b agent** | 97.5% | 15.0% | 70.0% | 0.717 | 22.2% | 96.7% | 3.3% |
| detector alone | 100.0% | 20.0% | 73.3% | 0.740 | 22.2% | 100.0% | 0.0% |
| threshold baseline (decline if margin < 0.4) | 100.0% | 5.0% | 68.3% | 0.756 | 11.1% | 81.7% | 18.3% |

### Hard cases by subtype

| hard subtype | cases | agent correct | detector correct | agent = detector | agent abstained |
|---|---:|---:|---:|---:|---:|
| correct_unsure | 4 | 3 | 4 | 3 | 1 |
| wrong_confident | 6 | 0 | 0 | 5 | 1 |
| wrong_unsure | 10 | 0 | 0 | 10 | 0 |
| **all hard** | 20 | 3 | 4 | 18 | 2 |

- The two abstentions: **E030** (wrong_confident; the detector said ddos, the truth is dos), where declining avoided an error, and **E010** (correct_unsure; the detector was right with web), where declining lost a correct answer.
- The agent never overruled the detector with a different class. Where the detector was wrong (16 cases), the agent repeated its wrong class 15 times and abstained once.

### Per class (OVERALL)

| class | precision | recall | F1 | cases |
|---|---:|---:|---:|---:|
| benign | 0.778 | 0.778 | 0.778 | 9 |
| bruteforce | 0.538 | 0.778 | 0.636 | 9 |
| ddos | 0.667 | 0.600 | 0.632 | 10 |
| dos | 0.667 | 0.727 | 0.696 | 11 |
| probe | 1.000 | 0.700 | 0.824 | 10 |
| web | 0.875 | 0.636 | 0.737 | 11 |

On EASY cases, every class has F1 ≥ 0.909; the single error is B004 (ddos, detector right) answered as web.

### Confusion matrix (rows = true class, columns = agent)

| true \ agent | benign | bruteforce | ddos | dos | probe | undecided | web |
|---|---:|---:|---:|---:|---:|---:|---:|
| benign | 7 | 1 | 0 | 1 | 0 | 0 | 0 |
| bruteforce | 1 | 7 | 1 | 0 | 0 | 0 | 0 |
| ddos | 0 | 0 | 6 | 3 | 0 | 0 | 1 |
| dos | 0 | 1 | 1 | 8 | 0 | 1 | 0 |
| probe | 0 | 3 | 0 | 0 | 7 | 0 | 0 |
| web | 1 | 1 | 1 | 0 | 0 | 1 | 7 |

### Stated confidence vs. correctness

| confidence | cases | correct |
|---|---:|---:|
| high | 49 | 40 (81.6%) |
| medium | 9 | 2 (22.2%) |
| low | 2 | 0 (0.0%) |

Stated confidence does track correctness, but 9 of the 18 errors were stated with high confidence.

## Resources (per investigation, warm-up excluded, mean ± std)

| metric | EASY (40) | HARD (20) | OVERALL (60) | GROUP AVG |
|---|---:|---:|---:|---:|
| latency (s) | 30.1 ± 5.2 | 31.6 ± 6.1 | 30.6 ± 5.5 | 30.9 |
| tokens in | 23,830 ± 10,897 | 23,719 ± 9,407 | 23,793 ± 10,344 | 23,775 |
| tokens out | 1,556 ± 517 | 1,660 ± 555 | 1,591 ± 528 | 1,608 |
| LLM calls | 4.7 ± 1.9 | 4.6 ± 1.6 | 4.7 ± 1.8 | 4.6 |
| tool calls | 6.0 ± 2.5 | 6.0 ± 2.4 | 6.0 ± 2.4 | 6.0 |
| peak VRAM (MB) | 7,647 ± 42 | 7,654 ± 60 | 7,649 ± 48 | 7,650 |
| peak RSS (MB) | 383 ± 4 | 384 ± 4 | 383 ± 4 | 383 |
| GPU energy (J) | 7,112 ± 1,694 | 7,519 ± 1,849 | 7,248 ± 1,742 | 7,316 |
| local CPU + RAM energy (J), estimated | 4,276 ± 714 | 4,470 ± 782 | 4,340 ± 737 | 4,373 |
| total energy (J) | 11,388 ± 2,377 | 11,989 ± 2,606 | 11,588 ± 2,450 | 11,689 |
| energy above GPU idle (J) | 8,720 ± 1,943 | 9,191 ± 2,086 | 8,877 ± 1,987 | 8,956 |

### Totals and derived figures (60 measured investigations)

| | value |
|---|---:|
| total energy | 695.3 kJ = 0.1931 kWh |
| GPU energy | 434.9 kJ (62.5% of total) |
| local CPU energy (estimated) | 128.3 kJ (18.5%) |
| local RAM energy (estimated) | 132.1 kJ (19.0%) |
| energy above GPU idle | 532.6 kJ |
| wall-clock time | 30.6 min (latency 23.6–48.9 s, median 28.8 s) |
| total energy per investigation, range | 8,216–19,925 J |
| mean GPU power during an investigation | 235 W (idle 89 W; peak 314 W, power limit 300 W) |
| GPU energy per 1,000 tokens (in + out) | 335 J |
| energy per correct answer | 16,555 J total, 10,354 J GPU (42 correct) |

- Hard cases cost slightly more than easy ones (+5% latency, +5% total energy); token and call counts are almost the same.
- **Budget**: 15 of 60 investigations (10 easy, 5 hard) used all 10 tool calls (`max_tool_calls`) and were finalised by the budget, never by the token or time limit. Their accuracy (66.7%) is close to the rest (71.1%). Budget stops are flagged, not marked incomplete.

## Limits of these numbers

- **One repeat.** Same case, same settings can give a different answer: B008 was answered "dos" in a test earlier the same day and "benign" here. Differences of 1–2 cases between models are within that noise.
- **Small groups.** HARD has 20 cases and only 2 benign ones (so the HARD FPR of 100% is 2 of 2). Easy cases are those the detector already gets right (40/40), so the easy block mainly tests that the agent does not break correct detections.
- **Local energy is an estimate** (TDP × load and a whole-machine RAM figure), about 37% of the total. The GPU figure is a hardware counter. Comparisons between models are fairest on GPU energy and energy above idle.
- **Mixed energy boundary.** Total = whole-GPU energy (remote server) + estimated CPU/RAM of the harness machine. The Ollama server host's CPU and RAM are not measured.
- **Latency depends on the server state.** After the server restart that morning, the same model took about 1.6× longer per case than in earlier runs (about 31 s against 19.5 s), so latencies are only comparable within this final evaluation.

## Files

- `runs/final_qwen3.5-9b/final_results.md`, `final_results.csv`: all metrics; `final_cases.csv`: one scored row per case
- `runs/final_qwen3.5-9b_r1/resources.csv`: one row per investigation; `hardware.json`; `batch.csv`; one folder per run with trace, LLM calls, assessment, validation, report
- `results/final_comparison.md`, `results/energy_vs_f1.png` (rebuilt when the other models finish)

## Appendix: every case

| case | group | hard subtype | true | detector | agent | correct | confidence | latency (s) | total energy (J) | tokens in / out |
|---|---|---|---|---|---|:-:|---|---:|---:|---:|
| B001 | easy | – | web | web | web | ✓ | high | 36.4 | 14,313 | 20,725 / 2,141 |
| B002 | easy | – | bruteforce | bruteforce | bruteforce | ✓ | high | 26.5 | 8,886 | 45,660 / 889 |
| B003 | easy | – | dos | dos | dos | ✓ | high | 28.7 | 11,110 | 18,349 / 1,581 |
| B004 | easy | – | ddos | ddos | web | ✗ | medium | 41.7 | 16,552 | 21,434 / 2,555 |
| B005 | easy | – | benign | benign | benign | ✓ | high | 31.0 | 11,854 | 25,433 / 1,594 |
| B006 | easy | – | bruteforce | bruteforce | bruteforce | ✓ | high | 24.4 | 8,411 | 38,134 / 839 |
| B007 | easy | – | dos | dos | dos | ✓ | high | 27.3 | 10,618 | 13,549 / 1,500 |
| B008 | easy | – | benign | benign | benign | ✓ | high | 31.7 | 12,427 | 14,166 / 1,927 |
| B009 | easy | – | ddos | ddos | ddos | ✓ | high | 26.1 | 9,037 | 39,370 / 927 |
| B010 | easy | – | bruteforce | bruteforce | bruteforce | ✓ | high | 25.7 | 8,825 | 42,948 / 888 |
| B011 | easy | – | ddos | ddos | ddos | ✓ | high | 48.9 | 19,925 | 22,217 / 3,162 |
| B012 | easy | – | bruteforce | bruteforce | bruteforce | ✓ | high | 26.2 | 8,878 | 45,709 / 885 |
| B013 | easy | – | benign | benign | benign | ✓ | high | 31.7 | 11,236 | 25,368 / 1,435 |
| B014 | easy | – | dos | dos | dos | ✓ | high | 32.6 | 12,156 | 20,167 / 1,822 |
| B016 | easy | – | web | web | web | ✓ | high | 28.8 | 10,692 | 13,898 / 1,662 |
| B017 | easy | – | web | web | web | ✓ | high | 37.5 | 14,837 | 20,650 / 2,234 |
| B019 | easy | – | web | web | web | ✓ | high | 26.6 | 10,391 | 13,774 / 1,490 |
| B020 | easy | – | dos | dos | dos | ✓ | high | 27.1 | 10,619 | 13,568 / 1,589 |
| B021 | easy | – | probe | probe | probe | ✓ | high | 28.0 | 10,959 | 13,837 / 1,602 |
| B023 | easy | – | dos | dos | dos | ✓ | high | 29.6 | 11,880 | 13,741 / 1,767 |
| B024 | easy | – | benign | benign | benign | ✓ | high | 25.3 | 8,811 | 40,044 / 886 |
| B025 | easy | – | probe | probe | probe | ✓ | high | 29.4 | 11,549 | 19,585 / 1,630 |
| B026 | easy | – | probe | probe | probe | ✓ | high | 32.7 | 12,994 | 20,359 / 1,918 |
| B028 | easy | – | bruteforce | bruteforce | bruteforce | ✓ | high | 29.1 | 10,372 | 42,754 / 1,148 |
| B029 | easy | – | benign | benign | benign | ✓ | high | 28.6 | 10,820 | 25,535 / 1,467 |
| B030 | easy | – | benign | benign | benign | ✓ | high | 35.6 | 14,023 | 20,310 / 2,083 |
| B031 | easy | – | ddos | ddos | ddos | ✓ | high | 37.3 | 10,966 | 39,740 / 926 |
| B033 | easy | – | bruteforce | bruteforce | bruteforce | ✓ | medium | 23.6 | 8,216 | 38,314 / 774 |
| B034 | easy | – | benign | benign | benign | ✓ | high | 30.5 | 11,692 | 25,608 / 1,584 |
| B035 | easy | – | ddos | ddos | ddos | ✓ | high | 30.2 | 12,088 | 13,916 / 1,795 |
| B036 | easy | – | web | web | web | ✓ | high | 30.4 | 11,837 | 13,945 / 1,709 |
| B039 | easy | – | ddos | ddos | ddos | ✓ | high | 29.5 | 11,719 | 13,799 / 1,706 |
| B041 | easy | – | dos | dos | dos | ✓ | high | 27.1 | 10,388 | 18,282 / 1,458 |
| B044 | easy | – | probe | probe | probe | ✓ | high | 26.5 | 10,076 | 19,008 / 1,383 |
| B045 | easy | – | dos | dos | dos | ✓ | high | 38.8 | 15,444 | 20,686 / 2,359 |
| B047 | easy | – | web | web | web | ✓ | high | 26.9 | 10,569 | 13,709 / 1,549 |
| B048 | easy | – | probe | probe | probe | ✓ | high | 25.8 | 10,019 | 13,591 / 1,448 |
| B054 | easy | – | probe | probe | probe | ✓ | high | 24.3 | 8,345 | 39,583 / 798 |
| B055 | easy | – | web | web | web | ✓ | high | 30.3 | 11,942 | 13,974 / 1,783 |
| B066 | easy | – | bruteforce | bruteforce | bruteforce | ✓ | high | 26.3 | 10,047 | 17,778 / 1,367 |
| E005 | hard | wrong_confident | benign | dos | dos | ✗ | high | 38.1 | 15,147 | 20,710 / 2,298 |
| E006 | hard | correct_unsure | ddos | ddos | ddos | ✓ | high | 38.2 | 14,968 | 21,175 / 2,296 |
| E010 | hard | correct_unsure | web | web | undecided | ✗ | low | 27.2 | 10,581 | 13,902 / 1,555 |
| E012 | hard | correct_unsure | dos | dos | dos | ✓ | medium | 40.0 | 15,729 | 20,697 / 2,425 |
| E013 | hard | wrong_confident | ddos | dos | dos | ✗ | high | 36.4 | 14,435 | 20,561 / 2,162 |
| E026 | hard | wrong_unsure | bruteforce | ddos | ddos | ✗ | medium | 31.1 | 11,695 | 29,457 / 1,541 |
| E028 | hard | correct_unsure | probe | probe | probe | ✓ | high | 43.1 | 14,756 | 20,248 / 1,964 |
| E030 | hard | wrong_confident | dos | ddos | undecided | ✗ | low | 26.1 | 10,171 | 13,741 / 1,450 |
| E031 | hard | wrong_unsure | ddos | dos | dos | ✗ | high | 36.0 | 14,202 | 20,398 / 2,138 |
| E034 | hard | wrong_confident | probe | bruteforce | bruteforce | ✗ | high | 26.6 | 9,589 | 32,792 / 1,075 |
| E035 | hard | wrong_unsure | dos | ddos | ddos | ✗ | high | 40.8 | 16,429 | 20,884 / 2,536 |
| E038 | hard | wrong_unsure | probe | bruteforce | bruteforce | ✗ | medium | 24.2 | 8,356 | 38,775 / 838 |
| E039 | hard | wrong_unsure | benign | bruteforce | bruteforce | ✗ | medium | 24.5 | 8,550 | 38,404 / 849 |
| E043 | hard | wrong_unsure | web | benign | benign | ✗ | medium | 28.1 | 11,108 | 13,957 / 1,630 |
| E060 | hard | wrong_unsure | dos | bruteforce | bruteforce | ✗ | medium | 27.4 | 9,388 | 38,552 / 872 |
| E073 | hard | wrong_unsure | ddos | dos | dos | ✗ | high | 28.8 | 11,518 | 13,800 / 1,710 |
| E084 | hard | wrong_unsure | probe | bruteforce | bruteforce | ✗ | high | 34.6 | 12,543 | 29,600 / 1,853 |
| E090 | hard | wrong_confident | bruteforce | benign | benign | ✗ | high | 28.6 | 11,321 | 14,010 / 1,633 |
| E097 | hard | wrong_confident | web | ddos | ddos | ✗ | high | 27.3 | 10,716 | 13,995 / 1,557 |
| E099 | hard | wrong_unsure | web | bruteforce | bruteforce | ✗ | medium | 24.7 | 8,580 | 38,722 / 822 |
