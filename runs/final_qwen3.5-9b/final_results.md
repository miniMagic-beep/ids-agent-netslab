# Final evaluation: qwen3.5:9b

- config: `configs/final_9b.yaml` (run with a copy that changes only runs_dir: `runs/final_qwen3.5-9b/final_9b.yaml`)
- cases: `cases/final60.csv`; labels: `cases/final60_labels.csv`; repeats: 1
- run folders: `runs/final_qwen3.5-9b_r1/`
- GPU idle power: 88.577 W; GPU energy method: ['nvml_counter']; local CPU measured via RAPL: False
- investigations without GPU energy: 0 of 60
- OVERALL = all cases, case-weighted. **GROUP AVG = simple mean of the EASY and HARD values** (not case-weighted; no std).
- Undecided (insufficient_evidence) and failed runs count as wrong. Definitions: `src/eval/scoring.py`.

## Repeat 1

Cases per block: 40 | 20 | 60 | – (EASY | HARD | OVERALL | GROUP AVG)

**Quality**

| metric | EASY | HARD | OVERALL | GROUP AVG |
|---|---:|---:|---:|---:|
| accuracy | 0.975 | 0.150 | 0.700 | 0.562 |
| selective_accuracy | 0.975 | 0.167 | 0.724 | 0.571 |
| coverage | 1.000 | 0.900 | 0.967 | 0.950 |
| macro_f1 | 0.974 | 0.145 | 0.717 | 0.560 |
| fpr | 0.000 | 1.000 | 0.222 | 0.500 |
| abstention_rate | 0.000 | 0.100 | 0.033 | 0.050 |
| incomplete_rate | 0.000 | 0.000 | 0.000 | 0.000 |
| tool_completion_rate | 1.000 | 1.000 | 1.000 | 1.000 |
| evidence_resolution | 1.000 | 1.000 | 1.000 | 1.000 |

**Resources per investigation** (warm-up excluded; mean ± std)

| metric | EASY | HARD | OVERALL | GROUP AVG |
|---|---:|---:|---:|---:|
| latency_s | 30.1 ± 5.2 (n=40) | 31.6 ± 6.1 (n=20) | 30.6 ± 5.5 (n=60) | 30.9 |
| tokens_in | 23,830.4 ± 10,897.3 (n=40) | 23,719.0 ± 9,407.3 (n=20) | 23,793.3 ± 10,344.0 (n=60) | 23,774.7 |
| tokens_out | 1,556.5 ± 517.1 (n=40) | 1,660.2 ± 555.2 (n=20) | 1,591.1 ± 527.7 (n=60) | 1,608.3 |
| llm_calls | 4.7 ± 1.9 (n=40) | 4.6 ± 1.6 (n=20) | 4.7 ± 1.8 (n=60) | 4.6 |
| tool_calls | 6.0 ± 2.5 (n=40) | 6.0 ± 2.4 (n=20) | 6.0 ± 2.4 (n=60) | 6.0 |
| peak_vram_MB | 7,646.9 ± 42.3 (n=40) | 7,653.6 ± 59.8 (n=20) | 7,649.1 ± 48.4 (n=60) | 7,650.2 |
| peak_rss_MB | 383.2 ± 3.6 (n=40) | 383.5 ± 3.8 (n=20) | 383.3 ± 3.6 (n=60) | 383.3 |
| gpu_energy_J | 7,112.5 ± 1,694.0 (n=40) | 7,518.8 ± 1,848.6 (n=20) | 7,247.9 ± 1,742.1 (n=60) | 7,315.7 |
| local_energy_J | 4,275.6 ± 714.0 (n=40) | 4,470.3 ± 782.0 (n=20) | 4,340.5 ± 736.5 (n=60) | 4,372.9 |
| total_energy_J | 11,388.0 ± 2,377.0 (n=40) | 11,989.1 ± 2,605.6 (n=20) | 11,588.4 ± 2,450.1 (n=60) | 11,688.6 |
| energy_above_idle_J | 8,720.2 ± 1,942.8 (n=40) | 9,191.0 ± 2,086.0 (n=20) | 8,877.2 ± 1,986.6 (n=60) | 8,955.6 |
