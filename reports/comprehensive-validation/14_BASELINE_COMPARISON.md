# 14. Baseline comparison

Date 2026-12-11. `harness/baseline_tracing.py`, raw `evidence/baseline_tracing.json`. Baseline: **OpenTelemetry Python SDK
1.45.1** (installed in a temporary folder, not added to the project).

## Same workload, same process, 200 runs per variant

One synthetic run = 5 stages, each with two log lines and a token record.

| Variant | Median ms per run | Mean | p95 |
|---|---|---|---|
| No tracing | 0.006 | 0.006 | 0.007 |
| OpenTelemetry, simple processor, in memory | 0.11 | 0.14 | 0.18 |
| OpenTelemetry, batch processor, in memory | 0.10 | 0.13 | 0.23 |
| AgentVision recorder, in memory | 0.49 | 0.66 | 1.26 |
| AgentVision recorder + history file (after fix) | 5.3 | 11.6 | 50.5 |
| AgentVision recorder + history file (before fix) | 156 | 204 | 234 |

The recorder costs about 5 times as much as OpenTelemetry in memory. It also does more work: 39 sequenced events with full
node state, against 6 spans. All of it is negligible beside model calls of a second or more, except the old history path.

OpenTelemetry was **not** measured with a durable exporter or a collector, so the history rows have no OpenTelemetry
counterpart.

## Capabilities

| Property | AgentVision recorder | OpenTelemetry SDK alone |
|---|---|---|
| Per-run sequence numbers | yes, contiguous in every test | no; spans are ordered by time and parent |
| Visible while a step is running | yes, a start event is sent | no: 0 spans visible while the span was open |
| Loss under burst | none seen. A slow viewer is disconnected and told to resynchronise | default batch processor with a slow exporter kept 10,354 of 12,000 spans ("Queue full, dropping Span") |
| Late or reconnecting viewer | snapshot plus later events | not provided by the SDK; a tracing backend would be needed |
| Agent-level view | built in | span names and attributes, which you design |
| Token attribution | per call, agent, model, provider | attributes (`gen_ai.usage.*`), aggregation elsewhere |
| Distributed tracing across services, ecosystem, backends | **no** | **yes** |
| Sampling, export formats, vendor tools | **no** | **yes** |

The comparison favours the recorder on points it was built for. It does not show it is a better tracing system in general.
The 1,646 dropped spans depend on the default queue size and a deliberately slow exporter; a larger queue would drop fewer.

## Not compared

LangSmith, Langfuse and AgentOps were not run (they need accounts or services). Any comparison with them in the paper must
be from their documentation and labelled as such.
