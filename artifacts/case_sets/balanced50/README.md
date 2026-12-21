# balanced50

50 flows from the test split (`load_split()` in src/prep/make_cases.py), a balanced half of B001-B100
(src/prep/make_balanced100.py, seed 0): {'web': 9, 'dos': 9, 'bruteforce': 8, 'ddos': 8, 'benign': 8, 'probe': 8}.

- cases.parquet  case_id + dataset fields only (no labels): what the agent may see
- labels.csv     case_id,label: for scoring only, never read by the agent
- detector.csv   detector prediction, score, margin per case: for scoring only
- case_ids.txt   the IDs, for: python -m src.agent.run_batch --cases $(cat artifacts/case_sets/balanced50/case_ids.txt)

The agent itself still loads flows from artifacts/cases.parquet (same rows).
First run: runs/main_agent/2026-12-19_1627_qwen3.5-35b_balanced50_v4-lowconf_budget/
