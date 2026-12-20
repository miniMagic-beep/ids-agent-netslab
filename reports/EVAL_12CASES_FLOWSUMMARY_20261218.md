# Agent evaluation: 12-case set with flow summary + retrieve_knowledge, DeepSeek, 2026-12-18

- Same cases, config and command as [EVAL_12CASES_KNOWLEDGE_20261218.md](EVAL_12CASES_KNOWLEDGE_20261218.md) (the "previous run" below).
- New: before the detector result, the harness shows the LLM 12 raw fields of the flow
  (`Flow.summary()`: proto, service, dst_port, duration, conn_state, history, src_pkts, dst_pkts,
  src_bytes, dst_bytes, src_ip_bytes, dst_ip_bytes) as citable evidence `EV-…-flow_summary-1`.
  The prompt says to use only given values, to describe only this one flow, and that
  src_bytes/dst_bytes can be wrong when the capture missed the connection start.
- Per-case table: `runs/main_agent/batch_12cases_20261218_flowsummary.csv`

## Result

**Agent accuracy: 12/12, validation 12/12**, the same as the previous run. All runs called the four tools in order,
once each, and every run cites the flow summary in its key findings.

| | previous run | this run |
|---|---|---|
| queries with a value the LLM never saw | C007 "roughly 300 packets" (true 410); "short" for 37 s (C003) and 4.7 s (C012) flows | none: every number and protocol in the 12 queries matches the flow summary |
| queries claiming repetition / other flows | 3 (C005, C010, C012) | 1 (C005: "repeated login attempts"). C004's "repeated retransmissions" is within the flow, so it is fine. |
| C012 bogus byte counts (src_bytes 77 MB from 2 packets, history `Arr`) | not visible | reported correctly: 80 wire bytes per direction; the large values are "sequence-number estimates from a capture that missed the connection start, not evidence of volume" |
| knowledge_check agrees with the passages returned | 12/12 | 11/12: C012 says `matches`, but the top passage is dos and ddos is 3rd, so the value should be `partial` (its own reason text describes a partial match) |
| detector's class is the top passage | 3/12 | 3/12 (C001, C005, C009) |
| detector's class among returned passages | 9/12 (k = 3 mostly) | 7/12, although the agent now asks for k = 5 in 9 runs |
| time per case | 10.6–13.1 s | 11.2–13.1 s |

## Reading

- The flow summary fixed the hallucinated values. The LLM now copies exact packet counts, durations and protocols
  into its queries and findings, and it used the ip_bytes note correctly on C012.
- Retrieval did not improve and found the detector's class less often. The queries are now long and full of numbers and
  field names ("128 packets", "84584 bytes on the wire", "connection state S0 with history D"). The passages contain
  none of these, so BM25 matches on generic words ("connection", "packets", "port") and the short Nmap and RFC 4987
  passages win. Web and benign passages are still almost never found (0/2 web cases, 0/2 benign cases).
- One instruction slip each: C005 still writes "repeated login attempts", and C012's knowledge_check label contradicts its reason.

## Suggestions

1. Library: add web passages with HTTP wording and benign passages describing normal completed sessions.
   This is the main retrieval gap in both runs.
2. Query: ask for behaviour words, not raw numbers (e.g. "originator sent data, no reply, long duration" rather than
   "128 packets, 84584 bytes"). Exact values belong in key findings, not in a search query.
3. Validator: recompute knowledge_check.matches_detector from the retrieved passages and flag a mismatch (C012).

## Rerun (same code, new run-folder layout), 2026-12-18

Folder: `runs/main_agent/2026-12-18_deepseek-chat_rerun/` (12 runs + `batch.csv`). No agent changes since the run above.

- Accuracy 12/12, validation 12/12, all four tools in order in every run.
- knowledge_check agrees with the returned passages in 12/12 (C012 is correct this time).
- Queries: every value matches the flow summary; no repetition claims. C007's "repeated data transfers" is within one
  flow, and C010 writes under limitations that "there is no evidence in this case of repeated attempts".
  One misreading: C012 explains history `Arr` as "retransmissions"; in Zeek `r` is a responder reset (retransmission is `T`).
- Passage quotes: both (OWASP-AUTH-01 in C005 and C010) are exact.
- Retrieval: the detector's class is the top passage in 4/12 (C001, C006, C008, C009) and among the returned passages
  in 8/12. Still no web or benign passage for the web and benign cases.
- Run-to-run variation at temperature 0: k, the exact query wording, C012's knowledge_check and the retrieval
  counts (3→4 top-1, 7→8 returned) all changed between two runs of the same code. A 12-case batch can only show large effects.
