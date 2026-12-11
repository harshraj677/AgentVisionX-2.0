# 16. Research paper claim validation

Paper checked: `AgentVisionX_IEEE_Paper (2).pdf` (6 pages, file dated 2026-12-11) with its LaTeX source, `bench.py` and raw
results. **The paper was not modified.** Classes: V = implemented and experimentally validated; I = implemented, not
experimentally validated; P = partially implemented or partly accurate; F = future work; U = unsupported.

## Numbers rechecked

| Claim | Class | Evidence |
|---|---|---|
| 60 WebSocket runs: contiguous; replay reproduces node states | V | rerun on this machine, 60/60 |
| Overhead 9.9–24.7 ms median (E2) | **P** | rerun gave 13.1–25.9 ms. But history was **in memory**: see correction 1 |
| Delivery delay 3.9–4.6 ms median (E3) | V, machine-specific | rerun 6.6–7.9 ms |
| Independent branch: agent phase 731 → 536 ms (E1) | V | rerun 764 → 564 ms |
| Within 3% of summed agent time; 12–27 ms above critical path | V on the authors' machine | their raw JSON; 2.0–2.7% and 12.1–27.2 ms |
| Table IV fault injection; 459 completed runs | V (simulated) | rerun **identical** |
| (1−p²)³ predictions | V | recomputed |
| E5: 15 and 22 revisions, 6 and 8 rejected, 40/40 citation override | V (simulated) | rerun identical |
| E6: 20/20 labelled fallback, two router calls | V (simulated) | rerun identical |
| Privacy 160/47/8/161, 95.2% / 77.3% / 0.853 | V on that corpus | reproduced exactly. See correction 4 |
| 3 of 24 obfuscated, 0 of 5 label–value splits, no redaction failure | V | reproduced |
| 47 or 71 events per run, 33 log events in C5 | V | rerun |
| Table VI real trace, 34%, 0.2%, 5 sources 3 cited, 5.38 of 6.19 s | V (one run) | matches the repository screenshots; sums are correct. Not re-run |
| 1,741 tests: 1,703 passed, 37 skipped, 1 failed; web 99, mobile 101 | **outdated** | see report 02 and correction 2 |

## Design statements

| Claim | Class | Note |
|---|---|---|
| Enforced node state machine, per-run sequence numbers | V | |
| Table II: detection, snapshot recovery, slow subscriber dropped with marker | V | recovery also tested over a real socket |
| Persistence: reopen a finished run after restart | V | a run cut off by a **crash** reads "running" for 660 s; say so |
| Four-boolean routing, rules build the graph, labelled fallback | V | |
| Falls back only on transient errors | **P** | correction 3 |
| Authentication, bad request, quota are reported, not worked around | **P before this audit, V after** | held only for the first request (BUG-001) |
| 60 s removal after three consecutive failures | P | auth, model and quota failures remove it at once |
| OpenAI, xAI, DeepSeek, Anthropic tested against simulated servers only | V (accurate) | |
| Page text excluded from everything serialised to clients | **P** | correction 5 |
| Totals unavailable, not partial, when usage is missing | V (simulated) | |
| Costs only from user prices; unknown never zero | V | a budget can still read "ok" with unpriced calls |
| Web labels a price-based figure "actual cost" | V (accurate) | |
| Privacy gate fails closed; query empty until approved | V | |
| Playground, evaluation service, optimiser "API-tested, not evaluated for quality" | V (accurate) | |
| OpenTelemetry export, shared broker, billing comparison, user study | F | correctly labelled |

## Corrections to make (exact wording suggestions)

1. **Overhead (abstract, VI-D, conclusion).** Add: "with run history held in memory". Then either add: "With history written
   to disk, an earlier version added about 300 ms per run on a Windows laptop; after enabling write-ahead logging, a
   single-client run on a local server took a median of 71 ms against 46 ms without history." or remove "a measured platform
   cost of tens of milliseconds per run" from the conclusion.
2. **Tests (VI-B).** Replace the paragraph with the final figures (backend 1,756 tests: 1,720 passed, 36 skipped, 0 failed, with 32 of the
   skipped passing on PostgreSQL; web 99; mobile 101; reports 02–04), and replace "It remains unresolved" with: "The
   cause was that the OCR time limit was only checked between 200 ms polls; it has been fixed."
3. **Model access (IV).** Replace "falls back only on transient errors (timeouts, rate limits, overload)" with "falls back on
   timeouts, rate limits, overload, connection or server errors and unknown-model errors". Replace "never to a pricier model
   unless the operator allows it" with "without an administrator's provider priority list, never to a pricier model by
   default; with a priority list, in that order regardless of price". Add "Authentication, unknown-model and quota failures
   remove a model immediately."
4. **Privacy (abstract, VI-H).** Add: "On a small independent set of 66 texts, precision was 80.6% and recall 80.6%;
   technology names such as Python and Docker were flagged as person names." The 95.2% precision alone overstates what a
   user will see.
5. **Agents and grounding (V-D).** Replace "is excluded from everything serialised to clients" with "is excluded from what is
   sent to clients except a snippet of at most 300 characters per source".
6. **Not evaluated (VI-J).** Routing accuracy, real-provider latency and tokens, OCR, document answering, concurrent load
   and delivery over a socket have now been measured on a small scale (reports 08, 11, 13). Either add them with their stated
   limits or keep the sentence for the paper's own experiments. Network delivery was loopback only.

## Optional new results the paper could report

Only with their limits stated: routing 27/30 on one annotator's labels; 8 real executions (5.5–26.3 s); the OpenTelemetry
comparison in report 14.

## References

Seven entries were checked online on 2026-12-11 and matched: Wang et al. (FCS 2024), Guo et al. (IJCAI 2024, pp.
8048–8057), Cemri et al. (NeurIPS 2025; the "seven frameworks" statement matches arXiv v3), Dong et al. (arXiv 2411.05285),
Zheng et al. AgentSight (arXiv 2508.02736), Chen et al. FrugalGPT (TMLR 2024) and the OpenTelemetry agent-spans page (still
"development"). **The other thirteen were not re-checked.** The authors' own note says they were verified on 10 Dec.

## Figures

Fig. 3 plots E1, which reproduces. Figs. 1 and 2 match the code. Figure files themselves were not regenerated.
