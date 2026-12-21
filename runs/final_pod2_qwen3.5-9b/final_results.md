# Final evaluation: qwen3.5:9b

- config: `configs/final_9b.yaml` (run with a copy that changes only runs_dir: `runs/final_pod2_qwen3.5-9b/final_9b.yaml`)
- cases: `cases/final60.csv`; labels: `cases/final60_labels.csv`; repeats: 1
- run folders: `runs/final_pod2_qwen3.5-9b_r1/`
- GPU idle power: 110.039 W; GPU energy method: ['nvml_counter']; local CPU measured via RAPL: False
- investigations without GPU energy: 0 of 60
- OVERALL = all cases, case-weighted. **GROUP AVG = simple mean of the EASY and HARD values** (not case-weighted; no std).
- Undecided (insufficient_evidence) and failed runs count as wrong. Definitions: `src/eval/scoring.py`.

## Repeat 1

Cases per block: 40 | 20 | 60 | – (EASY | HARD | OVERALL | GROUP AVG)

**Quality**

| metric | EASY | HARD | OVERALL | GROUP AVG |
|---|---:|---:|---:|---:|
| accuracy | 0.950 | 0.100 | 0.667 | 0.525 |
| selective_accuracy | 0.974 | 0.111 | 0.702 | 0.543 |
| coverage | 0.975 | 0.900 | 0.950 | 0.938 |
| macro_f1 | 0.961 | 0.074 | 0.689 | 0.517 |
| fpr | 0.143 | 1.000 | 0.333 | 0.571 |
| abstention_rate | 0.025 | 0.100 | 0.050 | 0.062 |
| incomplete_rate | 0.000 | 0.000 | 0.000 | 0.000 |
| tool_completion_rate | 1.000 | 1.000 | 1.000 | 1.000 |
| evidence_resolution | 1.000 | 1.000 | 1.000 | 1.000 |

**Resources per investigation** (warm-up excluded; mean ± std)

| metric | EASY | HARD | OVERALL | GROUP AVG |
|---|---:|---:|---:|---:|
| latency_s | 28.8 ± 3.8 (n=40) | 29.3 ± 5.9 (n=20) | 29.0 ± 4.5 (n=60) | 29.0 |
| tokens_in | 22,970.9 ± 10,028.6 (n=40) | 23,785.3 ± 10,506.3 (n=20) | 23,242.4 ± 10,108.3 (n=60) | 23,378.1 |
| tokens_out | 1,588.7 ± 415.5 (n=40) | 1,568.2 ± 563.4 (n=20) | 1,581.8 ± 465.2 (n=60) | 1,578.4 |
| llm_calls | 4.5 ± 1.7 (n=40) | 4.6 ± 1.7 (n=20) | 4.6 ± 1.7 (n=60) | 4.6 |
| tool_calls | 5.9 ± 2.5 (n=40) | 6.2 ± 2.7 (n=20) | 6.0 ± 2.6 (n=60) | 6.1 |
| peak_vram_MB | 7,641.3 ± 1.0 (n=40) | 7,668.0 ± 82.6 (n=20) | 7,650.2 ± 48.6 (n=60) | 7,654.7 |
| peak_rss_MB | 385.7 ± 5.3 (n=40) | 383.1 ± 3.2 (n=20) | 384.8 ± 4.8 (n=60) | 384.4 |
| gpu_energy_J | 7,416.9 ± 1,288.3 (n=40) | 7,441.3 ± 1,858.8 (n=20) | 7,425.1 ± 1,486.6 (n=60) | 7,429.1 |
| local_energy_J | 3,965.2 ± 701.6 (n=40) | 4,042.9 ± 854.6 (n=20) | 3,991.1 ± 749.7 (n=60) | 4,004.1 |
| total_energy_J | 11,382.2 ± 1,792.2 (n=40) | 11,484.2 ± 2,568.5 (n=20) | 11,416.2 ± 2,061.6 (n=60) | 11,433.2 |
| energy_above_idle_J | 8,210.7 ± 1,408.4 (n=40) | 8,264.4 ± 1,972.3 (n=20) | 8,228.6 ± 1,601.4 (n=60) | 8,237.6 |
