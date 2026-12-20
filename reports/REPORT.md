# Lightweight Intrusion Detection on 5G O-RAN Network Flows

**Dataset:** NETSLAB 5G O-RAN IDD, network-layer flow table (`Network_Dataset.csv`, Zeek connection records)
**Model:** LightGBM gradient-boosted trees (multiclass)
**Code:** `ids_lightgbm.ipynb` (full analysis), `ids_pipeline.py` (preprocessing), `predict.py` (inference)

---

## Summary

A LightGBM classifier separates benign traffic from five attack categories. It is evaluated on held-out sessions, after duplicates have been removed.

| Metric (test set, 125,277 flows) | Value |
|---|---|
| Accuracy | 0.945 |
| Balanced accuracy | 0.943 |
| Macro F1 | 0.908 |
| Macro ROC-AUC (one-vs-rest) | 0.997 |
| Attack detection rate (any attack → flagged as attack) | 0.988 |
| False-alarm rate (benign → flagged as attack) | 0.082 |

A stricter split keeps whole source→destination host pairs out of training. Under it, attack detection stays at 0.998, but the false-alarm rate rises to 0.281. The model generalises well to attacks, but much less well to benign traffic from hosts it has not seen.

---

## 1. Class selection and distribution

The target is `attack_category`. Benign traffic and **all five attack categories** are used, which exceeds the minimum of three attack classes. The raw table has 1,723,817 flows:

| Class | Raw flows | Share | Sub-types (`attack_type`) |
|---|---:|---:|---|
| benign | 170,865 | 9.9 % | — |
| bruteforce | 28,566 | 1.7 % | ssh, ftp (hydra, medusa) |
| ddos | 420,282 | 24.4 % | syn, tcp_ack, udp, icmp, slowloris |
| dos | 632,507 | 36.7 % | syn, udp, slowloris, tcp_ack, icmp |
| probe | 183,293 | 10.6 % | portscan tcp/udp, OS fingerprinting |
| web | 288,304 | 16.7 % | http_flood, dir_bruteforce, xss, sql_injection |

The data is strongly imbalanced. DoS alone outnumbers bruteforce 22 : 1 in the raw data, and benign is under 10 % of flows. Floods create huge numbers of near-identical flows, so the raw counts overstate how varied each class is. That is why duplicates are removed before anything else (§3).

![Class distribution before and after de-duplication](figures/class_distribution.png)

## 2. Available network features

Each row is one Zeek connection with 26 columns:

| Group | Columns | Used? |
|---|---|---|
| Identifiers | `uid`, `src_ip`, `dst_ip`, `src_port` | **No**, used only to define split groups |
| Categorical | `proto` (4 values), `service` (15), `conn_state` (13), `history` (3,796) | Yes |
| Numeric: volume / timing | `duration`, `src_bytes`, `dst_bytes`, `src_pkts`, `dst_pkts`, `src_ip_bytes`, `dst_ip_bytes`, `missed_bytes` | Yes |
| Numeric: other | `dst_port`, `ip_proto`, `http_trans_depth`, `files_total_bytes`, `is_GET_mthd`, `http_status_error`, `is_file_transfered` | Yes |
| Labels | `attack_category`, `attack_type`, `traffic_type` | Target only |

**Why the identifiers are excluded:** in this testbed, fixed lab machines ran each scenario. For example, host `172.18.139.113` sends only benign traffic. A model given IPs would memorise hosts instead of learning attack behaviour, and that would not transfer to another network. `src_port` is an ephemeral port chosen by the OS, so it is noise. `dst_port` is kept because it describes the targeted service.

**What separates the classes:** benign flows are long and heavy, with median duration 16.5 s and 1.4 MB received. Flood and probe flows are tiny, with a median under 1 ms and 0–2 packets of payload. Bruteforce and web sit in between. Connection state and service separate the classes further. Web traffic is almost entirely `SF`/`http`. Probe and DoS are dominated by `REJ` and `S0` (rejected or unanswered connections), with no service identified.

![Numeric features by class](figures/feature_boxplots.png)

![Categorical features by class](figures/categorical_by_class.png)

Engineered features, which are stateless and computed per flow, add:
- the length of the TCP-flag `history` string and counts of each flag;
- byte and packet ratios;
- bytes per packet;
- packets per second;
- a well-known-port indicator.

## 3. Data cleaning and leakage control

| Step | Rows |
|---|---:|
| Raw flows | 1,723,817 |
| Remove exact duplicates (identical on every feature column and label) | 829,892 |
| Remove ambiguous duplicates (identical features under more than one label) | −26,057 |
| **Final** | **803,835** |

- **Duplicate leakage:** once identifiers are excluded, 52 % of rows are exact copies, mostly flood packets. If copies landed in both train and test, the test would partly measure memorisation. After de-duplication, every feature vector appears once. I checked that the train and test splits share no feature vector.
- **Ambiguous rows:** 26,057 rows have feature vectors that occur under two labels. No classifier can separate these, and keeping them would put contradictory examples across splits, so they are removed.
- **Session leakage:** `uid` identifies a Zeek connection, and 5,403 uids span several rows (up to 9,720 for some long benign sessions). The split keeps every uid inside one partition.
- **Temporal leakage:** the flow table contains no timestamp, so a chronological split is not possible with this data. Section 7 instead uses a stricter host-based split as a robustness check.

## 4. Train / validation / test split

Each `uid` is hashed into 20 buckets: 14 for training, 3 for validation and 3 for test, giving a reproducible 70/15/15 split grouped by session.

| Class | Train | Validation | Test |
|---|---:|---:|---:|
| benign | 49,713 | 9,003 | 15,971 |
| bruteforce | 14,775 | 3,127 | 3,196 |
| ddos | 107,440 | 23,073 | 23,062 |
| dos | 168,900 | 36,383 | 36,091 |
| probe | 108,878 | 23,149 | 23,438 |
| web | 110,505 | 23,612 | 23,519 |
| **Total** | **560,211** | **118,347** | **125,277** |

Benign deviates from 70/15/15 because a few benign sessions contain thousands of flows each and must stay whole. The validation split is used only for early stopping. The test split is used once, for the final numbers.

## 5. Preprocessing (fitted on training data only)

All learned preprocessing lives in `FlowPreprocessor` (`ids_pipeline.py`). Its `fit()` sees only the training split. Validation and test data only pass through `transform()`, and so does new data at inference time.

**Missing values.** The table has no NaN, but Zeek writes `-` for "not observed":
- `service = '-'` (1,162,112 rows) means no application protocol was recognised. This is informative (94 % of DDoS flows, 11 % of benign), so it becomes its own category `none` rather than being imputed.
- `history = '-'` (4,390 rows) means no flags were recorded. It becomes the category `__missing__`.
- Engineered numeric gaps, such as bytes-per-packet with zero packets, are filled with **training medians**.

**Categorical features.** `proto`, `service`, `conn_state` and `history` take their category levels from the training split. `history` keeps its 200 most frequent training values. Rarer values, and any value unseen in training, map to `__other__`. LightGBM splits on categorical features natively, so no one-hot expansion is needed.

**Benign reference statistics.** From **benign training flows only** (49,713 rows), the preprocessor stores a robust median and IQR of 11 log-scaled volume and timing features. Every flow then gets:
- a robust z-score against this benign profile for each of the 11 features (`bz_*`, clipped to ±50);
- the mean and maximum absolute z-score (`benign_dev_mean`, `benign_dev_max`), a single "distance from normal" score.

| Feature (log1p) | Benign median | Benign IQR |
|---|---:|---:|
| duration | 2.86 | 2.68 |
| src_bytes | 8.25 | 6.32 |
| dst_bytes | 8.95 | 8.81 |
| src_bytes_per_pkt | 5.02 | 0.78 |
| pkts_per_sec | 5.04 | 3.12 |

![Distance from the benign profile by class](figures/benign_deviation.png)

The final feature matrix has 62 columns.

## 6. Handling class imbalance

Imbalance is handled with **balanced class weights** computed from training-set counts, weight = n / (k · n_class), rather than resampling. Oversampling would duplicate flood flows and undo the de-duplication, and undersampling would discard most of the data.

| benign | bruteforce | ddos | dos | probe | web |
|---:|---:|---:|---:|---:|---:|
| 1.88 | 6.32 | 0.87 | 0.55 | 0.86 | 0.85 |

The validation loss uses the same weights, so early stopping optimises a balanced objective. Results are reported with macro F1 and balanced accuracy, not accuracy alone.

## 7. Model

**Choice: LightGBM.** The data is tabular, mixes numeric and categorical columns, and has extremely heavy-tailed counts (byte counts span 0 to 10⁸). Gradient-boosted decision trees suit this well:
- they need no feature scaling;
- they handle categorical features natively;
- they are robust to skew;
- their feature importances are easy to interpret.

The detector is lightweight: training takes about 60 s on a 4-core CPU for 560k flows, the saved bundle is 16 MB, and prediction takes microseconds per flow.

**Hyper-parameters:**
- learning rate 0.1, 63 leaves, at least 50 samples per leaf;
- 80 % feature and row subsampling, L2 regularisation of 1.0;
- the number of boosting rounds is chosen by early stopping on validation (patience 50). The best iteration was 380.

![Learning curve](figures/learning_curve.png)

## 8. Results

### 8.1 Session-disjoint test set

| Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| benign | 0.915 | 0.918 | 0.917 | 15,971 |
| bruteforce | 0.536 | 0.938 | 0.682 | 3,196 |
| ddos | 0.945 | 0.895 | 0.919 | 23,062 |
| dos | 0.954 | 0.936 | 0.945 | 36,091 |
| probe | 0.999 | 0.986 | 0.992 | 23,438 |
| web | 0.998 | 0.988 | 0.993 | 23,519 |
| **Macro avg** | 0.891 | 0.943 | **0.908** | 125,277 |

Viewed as a binary detector (benign vs. any attack), it reaches F1 0.988. It flags 98.8 % of attack flows and 8.2 % of benign flows.

![Confusion matrix](figures/confusion_matrix.png)

Confusion matrix in numbers (rows = true class, columns = predicted class; model `lightgbm-ids-7f294e6a805e`, 125,277 test flows, accuracy 0.9453):

| true \ predicted | benign | bruteforce | ddos | dos | probe | web |
|---|---:|---:|---:|---:|---:|---:|
| **benign** | **14,657** | 851 | 111 | 337 | 7 | 8 |
| **bruteforce** | 155 | **2,997** | 19 | 17 | 3 | 5 |
| **ddos** | 416 | 724 | **20,631** | 1,270 | 7 | 14 |
| **dos** | 545 | 692 | 1,041 | **33,797** | 8 | 8 |
| **probe** | 106 | 203 | 22 | 3 | **23,098** | 6 |
| **web** | 132 | 126 | 13 | 2 | 3 | **23,243** |

As row percentages (where each true class ends up):

| true \ predicted | benign | bruteforce | ddos | dos | probe | web |
|---|---:|---:|---:|---:|---:|---:|
| **benign** | **91.8** | 5.3 | 0.7 | 2.1 | 0.0 | 0.1 |
| **bruteforce** | 4.8 | **93.8** | 0.6 | 0.5 | 0.1 | 0.2 |
| **ddos** | 1.8 | 3.1 | **89.5** | 5.5 | 0.0 | 0.1 |
| **dos** | 1.5 | 1.9 | 2.9 | **93.6** | 0.0 | 0.0 |
| **probe** | 0.5 | 0.9 | 0.1 | 0.0 | **98.5** | 0.0 |
| **web** | 0.6 | 0.5 | 0.1 | 0.0 | 0.0 | **98.8** |

**Observations**
- **Probe and web** are almost perfectly separated, thanks to their distinctive connection states (`REJ`/`S0` scans) and HTTP fields.
- **DoS vs. DDoS** are the main source of confusion: 1,270 DDoS flows (5.5 %) are predicted as DoS and 1,041 DoS flows (2.9 %) as DDoS. Both use the same tools (hping3, nping). What really separates them, how many sources attack at the same time, is not visible in one flow. §8.4 explains what the detector uses instead.
- **Bruteforce works as a catch-all class:** 2,596 flows of other classes are predicted as bruteforce, nearly as many as the 2,997 correct ones, so a bruteforce prediction is right only 54 % of the time.
- **Attacks predicted as benign** (the dangerous misses): 1,354 flows (1.2 % of attack flows), spread over all attack classes. **False alarms**: 1,314 benign flows (8.2 %), mostly predicted as bruteforce (851) or dos (337).
- **Bruteforce** has high recall (0.94) but low precision (0.54). The class weight of 6.3 pushes the decision boundary towards this small class, and labels come from which capture file a flow was in. Only 32 % of bruteforce-labelled flows go to the FTP or SSH ports (21/22). The rest are ordinary DNS, HTTPS and STUN background flows (ports 53, 443, 3478) recorded during the attack runs. Those flows are labelled bruteforce even though they look like benign traffic, so some of the confusion with benign is label noise rather than model error.

### 8.2 Feature importance

![Feature importance](figures/feature_importance.png)

The top features are the TCP flag sequence (`history`, 39 % of split gain) and `duration` (13 %), followed by bytes per packet, the HTTP error flag and the benign-reference z-score of duration (6 %). Five of the top 20 features come from the benign reference profile, so the "distance from normal" representation adds useful signal on top of the raw features.

### 8.3 Stricter check: host-pair-disjoint split

Sessions are disjoint in §8.1, but the same attacker→victim host pair can still occur in both train and test. To test whether the model recognises hosts rather than behaviour, the data was regrouped by `(src_ip, dst_ip)` with `StratifiedGroupKFold`, so no host pair is shared between train, validation and test. Preprocessing and the model were re-fitted from scratch on this split.

| Metric | Session-disjoint | Host-pair-disjoint |
|---|---:|---:|
| Accuracy | 0.945 | 0.937 |
| Macro F1 | 0.908 | 0.884 |
| Balanced accuracy | 0.943 | 0.909 |
| Macro ROC-AUC | 0.997 | 0.989 |
| Attack detection rate | 0.988 | 0.998 |
| **False-alarm rate** | **0.082** | **0.281** |

Attack recognition generalises well to unseen host pairs: probe and web stay at F1 above 0.99, and detection rises slightly. Benign recall, however, falls from 0.92 to 0.72. Benign traffic is far more varied than attack traffic (3,152 benign host pairs vs. 520 for web), so benign flows from unseen hosts are more often mistaken for attacks. This is the realistic weakness of the detector: deployed on a new network, it would need benign traffic from that network for calibration or retraining.

![Host-pair-disjoint confusion matrix](figures/confusion_matrix_hostpair.png)

### 8.4 How the detector separates DoS from DDoS

A single DoS flow and a single DDoS flow can in principle be identical, and both classes use the same five attack types (training split):

| attack_type | ddos | dos |
|---|---:|---:|
| udp | 40,198 | 102,632 |
| syn | 31,668 | 14,496 |
| tcp_ack | 18,276 | 15,998 |
| slowloris | 11,321 | 28,131 |
| icmp | 5,977 | 7,643 |

So the detector cannot simply recognise the attack tool. In this testbed, however, the two scenarios leave different side effects in each flow (training split):

| | DoS (one source) | DDoS (many sources) |
|---|---:|---:|
| Median packets sent per flow (`src_pkts`) | 25 | 8 |
| Median bytes on the wire (`src_ip_bytes`) | 1,120 | 392 |
| Median duration | 53 s | 4.7 s |
| Protocol UDP / TCP | 56 % / 44 % | 34 % / 65 % |
| `conn_state` S0 (no reply) | 55 % | 29 % |
| `conn_state` RSTO or RSTRH (connection reset) | 7 % | 42 % |
| `history` `ShR` (handshake, then reset) | 5 % | 26 % |
| `dst_port` 80 | 38 % | 60 % |

Three effects explain the differences:
1. **The load is split.** With many sources, each one sends less, so DDoS flows are shorter and smaller, even though the attack as a whole is larger.
2. **The victim reacts differently.** Under the combined load of a DDoS, the target resets connections far more often (RSTO, RSTRH, `ShR`). Under a single-source DoS, more flows simply get no reply (S0, history `D`).
3. **The two scenarios used different protocols and targets:** more TCP to port 80 in the DDoS runs, more UDP in the DoS runs.

The detector therefore learns *which kind of flow is typical of the DDoS recording*, not *how many attackers there are*. Flows that fall in the overlap, such as a long DDoS flow or a short DoS flow that gets reset, are misclassified. These cues depend on how this testbed ran its attacks: the number of attacker machines, the tool settings and how the victim server behaved. On another network a single-source DoS could produce "DDoS-like" flows, so this part of the model may not generalise (see §9).

### 8.5 Confidence thresholds: what a simple abstention rule achieves

The LLM agent (separate write-up) uses a decision policy that only accepts a detector answer when the top class probability is ≥ 0.80 and the gap to the second class is ≥ 0.30. Applied to the detector alone on the test split, this rule gives:

| | Flows decided | Accuracy on decided flows |
|---|---:|---:|
| Detector alone | 125,277 (100 %) | 94.5 % |
| Detector + threshold rule | 111,895 (89.3 %) | 98.9 % |

Of the 6,854 errors, 5,633 fall below the thresholds; the other 1,221 are confident mistakes. This rule is the baseline any agent must beat: it raises accuracy without any LLM, at the cost of sending 10.7 % of flows to a human.

## 9. Limitations

1. **No timestamps** in the flow table, so a temporal split was not possible. Time-based features (flows per source per second, distinct sources per target), which would separate DoS from DDoS directly, cannot be computed. Classifying traffic windows instead of single flows is not possible either:
   - The row order of `Network_Dataset.csv` is grouped by class (the class changes only 7 times along 1.7 million rows), so neighbouring rows are no proxy for time and would leak the label.
   - The raw packet captures that do have timestamps (about 136 GB) were not downloaded.
   - Each scenario was recorded separately, so even real time windows would almost always hold a single class.
2. **File-level labelling:** background traffic captured during an attack run carries the attack label. This caps achievable precision, especially for bruteforce.
3. **False alarms on unseen benign hosts** (28 % under the host-pair split). Possible remedies: more diverse benign training traffic, a decision threshold tuned for a target false-alarm rate, or recalibrating the benign reference statistics on the deployment network.
4. **Single testbed:** all traffic comes from one lab, and performance on other networks is unverified. The DoS/DDoS separation in particular rests on side effects of how this testbed ran its attacks (§8.4), not on the number of attackers.
5. The radio-layer telemetry (`Lower_Layer_Data.db`) was not used. It shares no join key with the flow table.

## 10. Reproducing

```bash
pip install pandas numpy scikit-learn lightgbm matplotlib joblib
jupyter nbconvert --to notebook --execute --inplace ids_lightgbm.ipynb   # about 2 min
python predict.py new_flows.csv --out predictions.csv                    # inference with saved bundle
```

Outputs:
- `ids_lgbm_bundle.joblib` (fitted preprocessor, model and class names);
- `reports/metrics.json` (all numbers in this report);
- `reports/figures/*.png`.
