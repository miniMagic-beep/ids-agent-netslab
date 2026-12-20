# Final comparison

Models: one row per `runs/final_*/final_results.csv` (mean over repeats if there are several). Baselines: the saved detector outputs on the same cases, quality only (not measured: –). Energy, latency and VRAM are means per investigation, warm-up excluded. Undecided and failed cases count as wrong; definitions in `src/eval/scoring.py`.

## EASY (40 cases)

| model | accuracy | macro F1 | FPR | coverage | abstention | total energy / inv. (J) | energy above idle / inv. (J) | latency / inv. (s) | peak VRAM (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| qwen3.5:9b (final_9b_efficient) [pod b6f113] | 1.000 | 1.000 | 0.000 | 1.000 | 0.000 | 6,473 | 4,614 | 16.4 | 7,511 |
| qwen3.5:27b [pod b6f113] | 0.925 | 0.959 | 0.000 | 0.925 | 0.075 | – | – | 91.0 | – |
| qwen3.5:9b (final_9b) [pod b6f113] | 0.950 | 0.961 | 0.143 | 0.975 | 0.025 | 11,382 | 8,211 | 28.8 | 7,641 |
| qwen3.5:27b [pod 04bfef] | 0.925 | 0.948 | 0.000 | 0.950 | 0.050 | 36,155 | 28,625 | 88.6 | 18,643 |
| qwen3.5:35b-a3b [pod b6f113] | 0.950 | 0.972 | 0.000 | 0.950 | 0.025 | 9,003 | 6,226 | 25.1 | 22,575 |
| qwen3.5:9b (final_9b) [pod 04bfef] | 0.975 | 0.974 | 0.000 | 1.000 | 0.000 | 11,388 | 8,720 | 30.1 | 7,647 |
| detector alone | 1.000 | 1.000 | 0.000 | 1.000 | 0.000 | – | – | – | – |
| threshold baseline (decline if margin < 0.4) | 1.000 | 1.000 | 0.000 | 1.000 | 0.000 | – | – | – | – |

## HARD (20 cases)

| model | accuracy | macro F1 | FPR | coverage | abstention | total energy / inv. (J) | energy above idle / inv. (J) | latency / inv. (s) | peak VRAM (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| qwen3.5:9b (final_9b_efficient) [pod b6f113] | 0.200 | 0.207 | 1.000 | 1.000 | 0.000 | 6,636 | 4,754 | 16.6 | 7,504 |
| qwen3.5:27b [pod b6f113] | 0.100 | 0.097 | 0.500 | 0.500 | 0.500 | – | – | 100.7 | – |
| qwen3.5:9b (final_9b) [pod b6f113] | 0.100 | 0.074 | 1.000 | 0.900 | 0.100 | 11,484 | 8,264 | 29.3 | 7,668 |
| qwen3.5:27b [pod 04bfef] | 0.100 | 0.083 | 0.500 | 0.550 | 0.450 | 42,754 | 33,820 | 105.1 | 18,643 |
| qwen3.5:35b-a3b [pod b6f113] | 0.200 | 0.212 | 0.500 | 0.850 | 0.150 | 10,285 | 7,165 | 28.2 | 22,566 |
| qwen3.5:9b (final_9b) [pod 04bfef] | 0.150 | 0.145 | 1.000 | 0.900 | 0.100 | 11,989 | 9,191 | 31.6 | 7,654 |
| detector alone | 0.200 | 0.207 | 1.000 | 1.000 | 0.000 | – | – | – | – |
| threshold baseline (decline if margin < 0.4) | 0.050 | 0.067 | 0.500 | 0.450 | 0.550 | – | – | – | – |

## OVERALL (60 cases)

| model | accuracy | macro F1 | FPR | coverage | abstention | total energy / inv. (J) | energy above idle / inv. (J) | latency / inv. (s) | peak VRAM (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| qwen3.5:9b (final_9b_efficient) [pod b6f113] | 0.733 | 0.740 | 0.222 | 1.000 | 0.000 | 6,527 | 4,661 | 16.5 | 7,509 |
| qwen3.5:27b [pod b6f113] | 0.650 | 0.728 | 0.111 | 0.783 | 0.217 | – | – | 94.2 | – |
| qwen3.5:9b (final_9b) [pod b6f113] | 0.667 | 0.689 | 0.333 | 0.950 | 0.050 | 11,416 | 8,229 | 29.0 | 7,650 |
| qwen3.5:27b [pod 04bfef] | 0.650 | 0.716 | 0.111 | 0.817 | 0.183 | 38,354 | 30,357 | 94.1 | 18,643 |
| qwen3.5:35b-a3b [pod b6f113] | 0.700 | 0.734 | 0.111 | 0.917 | 0.067 | 9,431 | 6,539 | 26.2 | 22,572 |
| qwen3.5:9b (final_9b) [pod 04bfef] | 0.700 | 0.717 | 0.222 | 0.967 | 0.033 | 11,588 | 8,877 | 30.6 | 7,649 |
| detector alone | 0.733 | 0.740 | 0.222 | 1.000 | 0.000 | – | – | – | – |
| threshold baseline (decline if margin < 0.4) | 0.683 | 0.756 | 0.111 | 0.817 | 0.183 | – | – | – | – |
