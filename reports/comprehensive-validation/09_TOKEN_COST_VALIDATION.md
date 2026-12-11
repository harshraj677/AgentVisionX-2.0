# 09. Token accounting and cost

Date 2026-12-11. Scenarios: `harness/test_audit_failover_cost.py` (mocked), plus the existing backend suite. Real-provider
token figures are in report 08.

## How the figures are produced

- Tokens are whatever the provider returns. Nothing is estimated from text length.
- Cost = reported tokens × a price you enter (or set in `MODEL_PROFILES`). The app ships **no prices**.
- When the reported total is larger than input + output (Gemini "thinking" tokens), the difference is billed as output.
- Amounts are in USD, kept to 8 decimal places in reports.
- It is an estimate. It is not an invoice, and it was not compared with one.

## Hand-checked results

| ID | Scenario | Expected | Result |
|---|---|---|---|
| COST-01 | 1,000 in, 200 out at 0.30 / 2.50 per million | 0.0008 | pass |
| COST-02 | total 1,500 above 1,000 + 200 | 500 tokens billed as output: 0.00155 | pass |
| COST-03/04 | usage missing | unknown, not 0 | pass |
| COST-05 | dated prices, unpriced model, grouping | price in force that day; unpriced counted separately | pass |
| COST-06/07/08 | budget ok / exceeded / nothing priceable | ok / exceeded / unknown | pass |
| COST-09 | budget with one small priced call and one huge unpriced call | should not read "ok" | **FAIL** |
| COST-10 | one retry and one quality revision in a run | 7 calls recorded per agent; run total 90 = sum; failed call unknown; no "actual cost" because one call has no usage | pass |
| FAIL-24 | primary times out, backup answers | failed call with unknown tokens on the primary; tokens only on the backup | pass |
| FAIL-*-usage | OpenAI, xAI, DeepSeek, Anthropic adapters with and without usage in the response | 11/7/18, or unknown | pass (simulated HTTP) |

## Findings

1. **BUG-002 (fixed).** The Providers page and the Cost report priced the same Gemini call differently (0.006 vs 0.036 in the
   reproduction) because only one counted thinking tokens. Both now use the same function.
2. **COST-09 (open).** A budget can read "ok" while a large call cannot be priced. The number of unpriced calls is returned,
   and the Cost page lists models with no price, but the budget state itself does not say it is incomplete.
3. **Label.** Run pages call the price-based figure "Actual cost". The tooltip says it is not an invoice. "Cost from your
   prices" would not need the tooltip to be understood. Not changed: it is a wording decision for you.
4. A run that **fails** shows no total on its snapshot, although its successful calls are recorded and counted in usage and
   cost reports.

## Not tested

Reconciliation against a provider invoice; real thinking-token responses (none occurred in the live runs); currencies other
than USD (not supported).
