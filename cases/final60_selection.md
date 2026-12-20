# final60: the final evaluation cases

Made by `python -m src.eval.make_final_cases` (seed 42). No new cases: all IDs come from the existing
100-case set, `artifacts/case_sets/balanced50` (random, B ids) and `artifacts/case_sets/hard50` (hard, E ids).

## Rule
- **easy, 40 of 50** from balanced50, stratified by true class: each class gets its proportional share of
  40 (largest remainder), at least 3 per class where available; cases inside a class drawn at
  random (seed 42). Allocation: {'web': 7, 'dos': 7, 'bruteforce': 7, 'ddos': 6, 'benign': 7, 'probe': 6}.
- **hard, 20 of 50** from hard50, split over the recorded hard subtypes in proportion to hard50 (largest
  remainder): {'wrong_unsure': 10, 'wrong_confident': 6, 'correct_unsure': 4}. Inside each subtype the cases are spread over the true classes round-robin
  (class order and case order seeded with 42).
- The 60 rows are shuffled (seed 42), so case order reveals neither group nor class.

## Files
- `final60.csv`: case_id, group, hard_subtype (**no labels**; this is what the batch runner reads)
- `final60_labels.csv`: case_id, true_class (scoring only; the agent never sees it)

## Class × group
```
group       easy  hard  total
label                        
benign         7     2      9
bruteforce     7     2      9
ddos           6     4     10
dos            7     4     11
probe          6     4     10
web            7     4     11
total         40    20     60
```

## Hard subtypes × class
```
label            benign  bruteforce  ddos  dos  probe  web  total
hard_subtype                                                     
correct_unsure        0           0     1    1      1    1      4
wrong_confident       1           1     1    1      1    1      6
wrong_unsure          1           1     2    2      2    2     10
total                 2           2     4    4      4    4     20
```
