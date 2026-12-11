# Remaining issues

| Severity | Issue | Impact | Why unresolved | Next action |
|---|---|---|---|---|
| High | Unrecognised planted instructions reach the model | an answer about an untrusted file could be steered | no rule list or prompt is complete | warn users; consider a separate model check of document text, which costs money and time |
| High | Work exists only on this machine, uncommitted | could be lost | commit needs your approval | review and commit |
| High | Mobile app and Auth0 never run for real | sign-in or app could fail for users | no device; needs your account | install on an Android phone and sign in |
| Medium | Names missed or companies flagged | some personal data passes; some needless warnings | limit of the small language model and rules | try a larger spaCy model on these sets |
| Medium | Disguised sensitive values pass (47 of 207 in the developer corpus) | deliberate evasion succeeds | needs a different method | decide whether this is in scope |
| Medium | Gemini quota exhaustion moves to a backup | spending moves to another provider, against the reject policy | no real quota response to identify it | capture one real response, then add the rule |
| Medium | Router sometimes omits research | shallower answer | model behaviour | add a routing rule for explicit research requests and measure it |
| Medium | Four providers never called for real | adapters may differ from the live service | no keys | add keys and rerun, with your approval to spend |
| Low | One load run did not complete | unknown | not reproduced | the new script `harness/load_errors.py` records the reason if it recurs |
| Low | Crash recovery assumes one server process per history file | a second process would close the first one's runs | design choice | keep one process |
| Low | Budgets only warn | spending can exceed a budget | existing design | decide whether to block |
| Low | `backup.sh` prints a harmless openssl write error; if openssl itself fails, an empty `.failed` marker can remain | confusing output | cosmetic, found during the drill | tidy the script |
| Low | SQLite history and usage have no backup script | loss on disk failure | outside the existing scripts | add one before deployment |

## Behaviour to know about

- Your `history.db` is now in write-ahead mode, set when your dev server ran the new code. Copy `history.db`, `-wal` and
  `-shm` together, or stop the server first.
- On each start the server closes runs left "running" as failed.
- The next deployment creates a new data volume; data inside an old container is not moved into it.

## Blocked (10)

OpenAI, Anthropic, xAI and DeepSeek live calls; failover between two real providers; mobile on a device or emulator;
Android APK/AAB; Auth0 sign-in; cost against an invoice; non-English OCR.

## Not tested (13)

Deployment (TLS, proxy, CloudWatch); full production compose; dependency vulnerability audit; penetration and denial of
service; real rate limits and timeouts; load with real providers; soak and multi-viewer load; OCR of photos, handwriting and
tables; answer quality against ground truth; real voice input; browsers other than Edge; accessibility; SQLite backup and
restore.
