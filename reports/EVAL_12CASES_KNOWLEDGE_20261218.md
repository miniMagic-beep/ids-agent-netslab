# Agent evaluation: 12-case set with retrieve_knowledge, DeepSeek, 2026-12-18

- Cases: `artifacts/cases.parquet` (C001–C012), labels: `artifacts/labels.csv`
- Config: `configs/main_agent.yaml` (DeepSeek `deepseek-chat`, temperature 0; tools: run_detector,
  inspect_traffic, explain_prediction, retrieve_knowledge; `knowledge.max_chars` unset = full quotes)
- New since the 2026-12-17 run: the `retrieve_knowledge` tool (BM25 over `knowledge/passages.jsonl`, 19 passages),
  the "Using retrieve_knowledge" section of the system prompt, and the `knowledge_check` field in the assessment.
- Command: `python -m src.agent.main_agent --case <ID>` for each case, 4 at a time
- Per-case table: `runs/main_agent/batch_12cases_20261218_knowledge.csv`

## Result

**Agent accuracy: 12/12 (100%).** Detector alone: 12/12. Validation: 12/12 valid.
Same as the 2026-12-17 run: the knowledge passages did not change any decision, as the prompt requires.

| case | true | agent | top-3 passages returned (class) | knowledge_check | run folder |
|---|---|---|---|---|---|
| C001 | dos | attack/dos | OWASP-AUTH-01 (bruteforce), RFC4987-01 (dos), MITRE-T1498-02 (ddos) | partial | C001-20261218-082756-c356 |
| C002 | web | attack/web | NMAP-01 (probe), MITRE-T1046-01 (probe), MITRE-T1498-01 (ddos) | conflicts | C002-20261218-082756-90f2 |
| C003 | ddos | attack/ddos | RFC4987-01 (dos), NMAP-01 (probe), MITRE-T1498-01 (ddos) +2 (k=5) | partial | C003-20261218-082756-47fe |
| C004 | web | attack/web | NMAP-01 (probe), MITRE-T1498-01 (ddos), MITRE-T1498-02 (ddos) +2 (k=5) | conflicts | C004-20261218-082756-4060 |
| C005 | bruteforce | attack/bruteforce | RFC4987-01 (dos), NMAP-01 (probe), OWASP-AUTH-01 (bruteforce) | partial | C005-20261218-082808-10b9 |
| C006 | probe | attack/probe | NMAP-01 (probe), RFC4987-01 (dos), NIST-SP800-61r2-01 (suspicious) | matches | C006-20261218-082808-d585 |
| C007 | benign | benign | OWASP-TOP10-01 (web), OWASP-AUTH-01 (bruteforce), MITRE-T1190-01 (web) | conflicts | C007-20261218-082809-68d6 |
| C008 | dos | attack/dos | RFC4987-01 (dos), NMAP-01 (probe), MITRE-T1498-01 (ddos) | matches | C008-20261218-082810-1392 |
| C009 | probe | attack/probe | NMAP-01 (probe), RFC4987-01 (dos), NIST-SP800-61r2-01 (suspicious) | matches | C009-20261218-082821-39dd |
| C010 | bruteforce | attack/bruteforce | RFC4987-01 (dos), OWASP-AUTH-01 (bruteforce), NMAP-01 (probe) | partial | C010-20261218-082821-7613 |
| C011 | benign | benign | NMAP-01 (probe), NIST-SP800-94-02 (benign), NIST-SP800-61r2-01 (suspicious) | partial | C011-20261218-082824-decf |
| C012 | ddos | attack/ddos | NMAP-01 (probe), RFC4987-01 (dos), MITRE-T1498-02 (ddos) | partial | C012-20261218-082824-9e24 |

## How the agent used the tool

- **Called correctly in every run:** once per case, always after inspect_traffic and explain_prediction.
  0 queries rejected for naming a class. k = 3 in 10 runs, k = 5 in 2 runs.
- **knowledge_check is filled in correctly:** in 12/12 runs the agent's `matches_detector` equals the value
  recomputed from the returned passages with the prompt's definitions (matches 3, partial 6, conflicts 3).
  Every passage ID the agent cited was actually retrieved.
- **Quotes are exact:** every quoted passage text (C003, C004, C006, C008, C009, C011) appears word for word
  in the passage. No misquotes.
- **Citation format** `[EV-… / passage_id]` is used in 10/12 runs (not in C002, C011), mostly in recommended_response.
- **Conflicts handled as instructed:** C002, C004 and C007 kept the detector's decision. C002 and C004 said that no
  passage gives a class-specific response and recommended escalation.
- Cost: 4 LLM calls per case (C007: 5), about 16k input / 2.5k output tokens, 10.6–13.1 s per case.

## Problems

1. **Retrieval rarely finds the right class first.** The correct class is the top passage in 3/12 cases (C006, C008,
   C009) and among the returned passages in 9/12. Neither web case (C002, C004) got a web passage. The library's web
   passages do not contain the words the agent uses ("HTTP", "GET", "request", "error status"). C007 (benign)
   got web passages because its query described an HTTP session. This is a library and vocabulary problem; the
   agent's queries are reasonable descriptions of the flows.
2. **Queries sometimes invent repetition.** C005 ("repeated attempts"), C010 ("many similar attempts") and C012
   ("many similar flows") describe several flows, but the agent only sees one flow. These words steer BM25 towards
   flood and brute-force passages without evidence.
3. **Passages appear in key_findings.** Every run has at least one key finding citing the retrieve_knowledge
   evidence. Most only report the knowledge check (e.g. C002, C004, C007). A few use a passage to support the
   attack reading, which the prompt forbids:
   - C001: RFC4987-01 "is consistent with the observed S0 / no-reply pattern"
   - C006: "Nmap describes the observed pattern"
   - C011: three passage-only findings
4. **Paraphrase attributed to a source.** Several runs restate a passage without quotation marks as what the source
   "recommends" or "describes". For example, C005 and C010 restate OWASP-AUTH-01, and C001 restates RFC4987-01. The
   meaning is preserved and the passage ID is given, so this is a grey area under the "never reword" rule.
5. **Irrelevant passages used in a response.** C007 (benign) cites web-exploitation guidance (MITRE-T1190-01) as
   "general hygiene" in its recommended_response, although the passage did not fit the flow.

## Suggestions

- Add web passages that use HTTP vocabulary (OWASP A05 example scenario, OWASP A01/A07 descriptions), and benign
  passages describing normal completed sessions. Re-run the five sample queries after adding them.
- Prompt: describe only this one flow in the query, and do not claim repetition or many flows.
- Prompt or validator: a key finding may not cite only retrieve_knowledge evidence. The validator can check this and
  the quote exactness deterministically, as this evaluation did.

## Caveats

- 12 cases, all correctly predicted by a confident detector, so the knowledge step could not change any decision here.
  Its value can only show on cases where the detector is unsure or wrong.
- The quote check matched quoted strings of 30+ characters against the passages. Shorter quotes (field values like
  "S0") were not counted as passage quotes.
