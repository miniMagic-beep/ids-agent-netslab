# Final evaluation: qwen3.5:27b

- config: `configs/final_27b.yaml` (run with a copy that changes only runs_dir: `runs/final_qwen3.5-27b/final_27b.yaml`)
- cases: `cases/final60.csv`; labels: `cases/final60_labels.csv`; repeats: 1
- run folders: `runs/final_qwen3.5-27b_r1/`
- GPU idle power: 84.996 W; GPU energy method: ['nvml_counter']; local CPU measured via RAPL: False
- investigations without GPU energy: 0 of 60
- OVERALL = all cases, case-weighted. **GROUP AVG = simple mean of the EASY and HARD values** (not case-weighted; no std).
- Undecided (insufficient_evidence) and failed runs count as wrong. Definitions: `src/eval/scoring.py`.

## Repeat 1

Cases per block: 40 | 20 | 60 | – (EASY | HARD | OVERALL | GROUP AVG)

**Quality**

| metric | EASY | HARD | OVERALL | GROUP AVG |
|---|---:|---:|---:|---:|
| accuracy | 0.925 | 0.100 | 0.650 | 0.513 |
| selective_accuracy | 0.974 | 0.182 | 0.796 | 0.578 |
| coverage | 0.950 | 0.550 | 0.817 | 0.750 |
| macro_f1 | 0.948 | 0.083 | 0.716 | 0.516 |
| fpr | 0.000 | 0.500 | 0.111 | 0.250 |
| abstention_rate | 0.050 | 0.450 | 0.183 | 0.250 |
| incomplete_rate | 0.000 | 0.000 | 0.000 | 0.000 |
| tool_completion_rate | 1.000 | 1.000 | 1.000 | 1.000 |
| evidence_resolution | 1.000 | 1.000 | 1.000 | 1.000 |

**Resources per investigation** (warm-up excluded; mean ± std)

| metric | EASY | HARD | OVERALL | GROUP AVG |
|---|---:|---:|---:|---:|
| latency_s | 88.6 ± 15.4 (n=40) | 105.1 ± 18.4 (n=20) | 94.1 ± 18.1 (n=60) | 96.8 |
| tokens_in | 23,537.8 ± 6,062.4 (n=40) | 24,980.8 ± 4,015.0 (n=20) | 24,018.8 ± 5,473.2 (n=60) | 24,259.3 |
| tokens_out | 2,194.3 ± 404.6 (n=40) | 2,661.9 ± 492.2 (n=20) | 2,350.2 ± 485.4 (n=60) | 2,428.1 |
| llm_calls | 5.0 ± 0.7 (n=40) | 5.2 ± 0.5 (n=20) | 5.1 ± 0.6 (n=60) | 5.1 |
| tool_calls | 4.1 ± 0.6 (n=40) | 4.2 ± 0.5 (n=20) | 4.1 ± 0.6 (n=60) | 4.1 |
| peak_vram_MB | 18,643.0 ± 81.2 (n=40) | 18,643.0 ± 82.2 (n=20) | 18,643.0 ± 80.8 (n=60) | 18,643.0 |
| peak_rss_MB | 384.1 ± 4.7 (n=40) | 382.7 ± 2.8 (n=20) | 383.7 ± 4.2 (n=60) | 383.4 |
| gpu_energy_J | 24,769.0 ± 4,445.4 (n=40) | 29,640.0 ± 5,265.2 (n=20) | 26,392.7 ± 5,230.0 (n=60) | 27,204.5 |
| local_energy_J | 11,385.6 ± 2,443.9 (n=40) | 13,113.7 ± 2,823.4 (n=20) | 11,961.6 ± 2,681.4 (n=60) | 12,249.7 |
| total_energy_J | 36,154.6 ± 6,403.1 (n=40) | 42,753.7 ± 7,565.2 (n=20) | 38,354.3 ± 7,441.3 (n=60) | 39,454.1 |
| energy_above_idle_J | 28,624.8 ± 5,157.1 (n=40) | 33,820.1 ± 6,069.9 (n=20) | 30,356.6 ± 5,962.0 (n=60) | 31,222.4 |
