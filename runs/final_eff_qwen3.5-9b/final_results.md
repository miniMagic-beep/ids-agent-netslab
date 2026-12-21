# Final evaluation: qwen3.5:9b

- config: `configs/final_9b_efficient.yaml` (run with a copy that changes only runs_dir: `runs/final_eff_qwen3.5-9b/final_9b_efficient.yaml`)
- cases: `cases/final60.csv`; labels: `cases/final60_labels.csv`; repeats: 1
- run folders: `runs/final_eff_qwen3.5-9b_r1/`
- GPU idle power: 113.038 W; GPU energy method: ['nvml_counter']; local CPU measured via RAPL: False
- investigations without GPU energy: 0 of 60
- OVERALL = all cases, case-weighted. **GROUP AVG = simple mean of the EASY and HARD values** (not case-weighted; no std).
- Undecided (insufficient_evidence) and failed runs count as wrong. Definitions: `src/eval/scoring.py`.

## Repeat 1

Cases per block: 40 | 20 | 60 | – (EASY | HARD | OVERALL | GROUP AVG)

**Quality**

| metric | EASY | HARD | OVERALL | GROUP AVG |
|---|---:|---:|---:|---:|
| accuracy | 1.000 | 0.200 | 0.733 | 0.600 |
| selective_accuracy | 1.000 | 0.200 | 0.733 | 0.600 |
| coverage | 1.000 | 1.000 | 1.000 | 1.000 |
| macro_f1 | 1.000 | 0.207 | 0.740 | 0.604 |
| fpr | 0.000 | 1.000 | 0.222 | 0.500 |
| abstention_rate | 0.000 | 0.000 | 0.000 | 0.000 |
| incomplete_rate | 0.000 | 0.000 | 0.000 | 0.000 |
| tool_completion_rate | 1.000 | 1.000 | 1.000 | 1.000 |
| evidence_resolution | 1.000 | 1.000 | 1.000 | 1.000 |

**Resources per investigation** (warm-up excluded; mean ± std)

| metric | EASY | HARD | OVERALL | GROUP AVG |
|---|---:|---:|---:|---:|
| latency_s | 16.4 ± 1.5 (n=40) | 16.6 ± 0.9 (n=20) | 16.5 ± 1.3 (n=60) | 16.5 |
| tokens_in | 13,238.2 ± 124.8 (n=40) | 13,356.5 ± 138.3 (n=20) | 13,277.6 ± 140.1 (n=60) | 13,297.3 |
| tokens_out | 747.2 ± 117.4 (n=40) | 770.2 ± 73.2 (n=20) | 754.9 ± 104.7 (n=60) | 758.7 |
| llm_calls | 4.0 ± 0.0 (n=40) | 4.0 ± 0.0 (n=20) | 4.0 ± 0.0 (n=60) | 4.0 |
| tool_calls | 4.0 ± 0.0 (n=40) | 4.0 ± 0.0 (n=20) | 4.0 ± 0.0 (n=60) | 4.0 |
| peak_vram_MB | 7,510.9 ± 42.6 (n=40) | 7,504.2 ± 0.0 (n=20) | 7,508.7 ± 34.8 (n=60) | 7,507.6 |
| peak_rss_MB | 384.6 ± 5.1 (n=40) | 385.4 ± 4.7 (n=20) | 384.9 ± 5.0 (n=60) | 385.0 |
| gpu_energy_J | 3,936.5 ± 432.8 (n=40) | 4,017.6 ± 260.1 (n=20) | 3,963.5 ± 383.6 (n=60) | 3,977.1 |
| local_energy_J | 2,536.3 ± 416.6 (n=40) | 2,618.3 ± 336.8 (n=20) | 2,563.6 ± 390.9 (n=60) | 2,577.3 |
| total_energy_J | 6,472.8 ± 781.0 (n=40) | 6,635.9 ± 518.5 (n=20) | 6,527.2 ± 704.1 (n=60) | 6,554.3 |
| energy_above_idle_J | 4,614.0 ± 630.3 (n=40) | 4,754.4 ± 427.7 (n=20) | 4,660.8 ± 571.0 (n=60) | 4,684.2 |
