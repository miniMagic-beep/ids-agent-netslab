# Final evaluation: qwen3.5:35b-a3b

- config: `configs/final_35b_moe.yaml` (run with a copy that changes only runs_dir: `runs/final_qwen3.5-35b-a3b/final_35b_moe.yaml`)
- cases: `cases/final60.csv`; labels: `cases/final60_labels.csv`; repeats: 1
- run folders: `runs/final_qwen3.5-35b-a3b_r1/`
- GPU idle power: 110.498 W; GPU energy method: ['nvml_counter']; local CPU measured via RAPL: False
- investigations without GPU energy: 0 of 60
- OVERALL = all cases, case-weighted. **GROUP AVG = simple mean of the EASY and HARD values** (not case-weighted; no std).
- Undecided (insufficient_evidence) and failed runs count as wrong. Definitions: `src/eval/scoring.py`.

## Repeat 1

Cases per block: 40 | 20 | 60 | – (EASY | HARD | OVERALL | GROUP AVG)

**Quality**

| metric | EASY | HARD | OVERALL | GROUP AVG |
|---|---:|---:|---:|---:|
| accuracy | 0.950 | 0.200 | 0.700 | 0.575 |
| selective_accuracy | 1.000 | 0.235 | 0.764 | 0.618 |
| coverage | 0.950 | 0.850 | 0.917 | 0.900 |
| macro_f1 | 0.972 | 0.212 | 0.734 | 0.592 |
| fpr | 0.000 | 0.500 | 0.111 | 0.250 |
| abstention_rate | 0.025 | 0.150 | 0.067 | 0.087 |
| incomplete_rate | 0.025 | 0.000 | 0.017 | 0.013 |
| tool_completion_rate | 0.975 | 1.000 | 0.983 | 0.988 |
| evidence_resolution | 1.000 | 1.000 | 1.000 | 1.000 |

**Resources per investigation** (warm-up excluded; mean ± std)

| metric | EASY | HARD | OVERALL | GROUP AVG |
|---|---:|---:|---:|---:|
| latency_s | 25.1 ± 4.2 (n=40) | 28.2 ± 7.5 (n=20) | 26.2 ± 5.6 (n=60) | 26.7 |
| tokens_in | 19,647.4 ± 1,538.0 (n=39) | 19,713.4 ± 1,331.0 (n=20) | 19,669.8 ± 1,459.8 (n=59) | 19,680.4 |
| tokens_out | 2,117.2 ± 287.5 (n=39) | 2,421.4 ± 883.7 (n=20) | 2,220.3 ± 575.4 (n=59) | 2,269.3 |
| llm_calls | 4.1 ± 0.8 (n=40) | 4.0 ± 0.2 (n=20) | 4.1 ± 0.6 (n=60) | 4.1 |
| tool_calls | 3.9 ± 0.5 (n=40) | 4.0 ± 0.0 (n=20) | 4.0 ± 0.4 (n=60) | 4.0 |
| peak_vram_MB | 22,574.9 ± 44.0 (n=40) | 22,565.8 ± 8.6 (n=20) | 22,571.9 ± 36.4 (n=60) | 22,570.3 |
| peak_rss_MB | 384.5 ± 4.5 (n=40) | 384.8 ± 4.4 (n=20) | 384.6 ± 4.4 (n=60) | 384.6 |
| gpu_energy_J | 5,092.0 ± 891.7 (n=40) | 5,794.7 ± 1,707.8 (n=20) | 5,326.2 ± 1,255.5 (n=60) | 5,443.3 |
| local_energy_J | 3,911.5 ± 780.7 (n=40) | 4,490.2 ± 1,346.6 (n=20) | 4,104.4 ± 1,030.8 (n=60) | 4,200.8 |
| total_energy_J | 9,003.4 ± 1,559.1 (n=40) | 10,284.8 ± 3,004.2 (n=20) | 9,430.6 ± 2,210.0 (n=60) | 9,644.1 |
| energy_above_idle_J | 6,226.2 ± 1,131.9 (n=40) | 7,164.5 ± 2,183.6 (n=20) | 6,539.0 ± 1,606.6 (n=60) | 6,695.4 |
