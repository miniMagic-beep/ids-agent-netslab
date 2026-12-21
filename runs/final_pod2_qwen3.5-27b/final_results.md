# Final evaluation: qwen3.5:27b

- config: `configs/final_27b.yaml` (run with a copy that changes only runs_dir: `runs/final_pod2_qwen3.5-27b/final_27b.yaml`)
- cases: `cases/final60.csv`; labels: `cases/final60_labels.csv`; repeats: 1
- run folders: `runs/final_pod2_qwen3.5-27b_r1/`
- GPU idle power: None W; GPU energy method: none recorded; local CPU measured via RAPL: False
- investigations without GPU energy: 60 of 60
- OVERALL = all cases, case-weighted. **GROUP AVG = simple mean of the EASY and HARD values** (not case-weighted; no std).
- Undecided (insufficient_evidence) and failed runs count as wrong. Definitions: `src/eval/scoring.py`.

## Repeat 1

Cases per block: 40 | 20 | 60 | – (EASY | HARD | OVERALL | GROUP AVG)

**Quality**

| metric | EASY | HARD | OVERALL | GROUP AVG |
|---|---:|---:|---:|---:|
| accuracy | 0.925 | 0.100 | 0.650 | 0.513 |
| selective_accuracy | 1.000 | 0.200 | 0.830 | 0.600 |
| coverage | 0.925 | 0.500 | 0.783 | 0.713 |
| macro_f1 | 0.959 | 0.097 | 0.728 | 0.528 |
| fpr | 0.000 | 0.500 | 0.111 | 0.250 |
| abstention_rate | 0.075 | 0.500 | 0.217 | 0.287 |
| incomplete_rate | 0.000 | 0.000 | 0.000 | 0.000 |
| tool_completion_rate | 1.000 | 1.000 | 1.000 | 1.000 |
| evidence_resolution | 1.000 | 1.000 | 1.000 | 1.000 |

**Resources per investigation** (warm-up excluded; mean ± std)

| metric | EASY | HARD | OVERALL | GROUP AVG |
|---|---:|---:|---:|---:|
| latency_s | 91.0 ± 15.3 (n=40) | 100.7 ± 11.6 (n=20) | 94.2 ± 14.8 (n=60) | 95.8 |
| tokens_in | 23,123.8 ± 3,324.2 (n=40) | 24,317.7 ± 2,666.0 (n=20) | 23,521.8 ± 3,148.9 (n=60) | 23,720.8 |
| tokens_out | 2,282.8 ± 430.5 (n=40) | 2,555.0 ± 321.9 (n=20) | 2,373.6 ± 415.5 (n=60) | 2,418.9 |
| llm_calls | 5.0 ± 0.5 (n=40) | 5.0 ± 0.4 (n=20) | 5.0 ± 0.5 (n=60) | 5.0 |
| tool_calls | 4.1 ± 0.3 (n=40) | 4.1 ± 0.3 (n=20) | 4.1 ± 0.3 (n=60) | 4.1 |
| peak_vram_MB | – | – | – | – |
| peak_rss_MB | 383.7 ± 4.0 (n=40) | 383.8 ± 4.3 (n=20) | 383.8 ± 4.1 (n=60) | 383.8 |
| gpu_energy_J | – | – | – | – |
| local_energy_J | 13,292.4 ± 2,440.7 (n=40) | 15,098.5 ± 2,117.5 (n=20) | 13,894.4 ± 2,473.6 (n=60) | 14,195.4 |
| total_energy_J | – | – | – | – |
| energy_above_idle_J | – | – | – | – |
