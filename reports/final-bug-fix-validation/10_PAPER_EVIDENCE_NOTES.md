# Paper evidence notes

Only measurements made on 2026-12-11 on one laptop (Windows 11, Intel Core Ultra 5 125H, 15.4 GB, Python 3.13.7,
spaCy `en_core_web_sm` 3.8.0, `gemini-2.5-flash`). The paper itself was not edited. Where `../remediation/05_PAPER_CORRECTIONS.md`
gives different test counts, those are now out of date.

## Datasets

All were written by the same AI assistant that wrote the fixes. Held-out sets were written and hashed before the detectors
and not used for tuning, but they are **not** independent or third-party. Texts are short and synthetic.

| Set | Size |
|---|---|
| Injection development / held-out | 30 / 36 |
| Names development / held-out | 62 / 60 |

## Usable figures

| Claim | Figure | Real or simulated |
|---|---|---|
| Backend tests | 1,856 collected: 1,820 passed by default, 32 passed on PostgreSQL, 4 real-provider (one fails intermittently) | simulated unless stated |
| Web and mobile tests | 103 and 101 passed | simulated |
| Injection filter, held-out | precision 100%, recall 70% (n=36) | real filter |
| Model following planted instructions | 3 of 36 before, 0 of 36 after | real Gemini |
| Name detection, held-out | precision 84.8%, recall 93.3%, F1 .889 (n=60); before 85.7 / 60.0 / .706 | real local engine |
| Technology questions flagged | 0 of 34 (set used during development) | real local engine |
| Developer privacy corpus | 160 of 207 sensitive detected; 8 of 169 negatives flagged | real local engine |
| Failover scenarios | 68 of 69 (65 simulated and 3 real passed; 1 simulated failed) | mostly simulated |
| End-to-end document checks | 12 of 12 in the final run, after harness and product fixes | real Gemini, Tavily, PostgreSQL |

## Limitations to state

One model, one machine, one day; small synthetic sets; author-built evaluation; no mobile device, no live Auth0, no
deployment; four providers never called.

## Claims that must not be made

- That prompt injection is prevented or solved.
- That all personal data, or all names, are detected.
- That any result is 100% accurate on unseen data.
- That all five providers were tested against their real services.
- That the system is production-ready, deployed, or verified on mobile.
- That this cycle made the system faster or slower.
- That costs match provider billing.
