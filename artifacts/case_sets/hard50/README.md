# hard50

50 hard flows from the test split, reusing case IDs from E001-E100 (no new cases). Made by `python -m src.prep.make_hard50`: all 40 cases where the detector is wrong, plus 10 where it is right but unsure (score < 0.80 or margin < 0.30).

```
label            benign  bruteforce  ddos  dos  probe  web  All
group                                                          
correct_unsure        2           3     1    1      2    1   10
wrong_confident       3           2     3    3      2    2   15
wrong_unsure          4           4     4    4      4    5   25
All                   9           9     8    8      8    8   50
```

- cases.parquet  case_id + dataset fields only (no labels): what the agent may see
- labels.csv     case_id,label: for scoring only, never read by the agent
- detector.csv   group, detector prediction, score, margin: for scoring only
- case_ids.txt   for: python -m src.agent.run_batch --cases $(cat artifacts/case_sets/hard50/case_ids.txt)
