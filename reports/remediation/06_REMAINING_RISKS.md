# Remaining risks and next steps

## Risks

- **Prompt injection.** The filter is a list of patterns. Real Gemini followed one polite instruction it did not catch.
  Treat answers about untrusted documents with care. A legitimate sentence that matches a pattern (for example one about a
  "system prompt") is still removed, though now only that sentence.
- **Names.** Some names are missed. A person known only by a name that is also a technology ("Claude"), mentioned beside
  technical words, will not warn. Technology names not on the list can still warn. The list is in code.
- **Crash recovery** assumes one server process per history file. With two, a starting process would close the other's
  running executions. The next start will also close any old "running" entries in your existing history.
- **Budgets** warn only; they do not stop spending.
- **Mobile** was not changed and has not been run on a device.
- **Uncommitted work.** All audit and remediation changes exist only on this machine.

## Not validated

| Blocked (10) | Not tested (13) |
|---|---|
| OpenAI, Anthropic, xAI, DeepSeek live calls; failover between providers; mobile on a device or emulator; Android APK/AAB; Auth0 sign-in; cost against an invoice; non-English OCR | deployment (TLS, proxy, CloudWatch); full production compose; dependency vulnerability audit; penetration and denial-of-service testing; real rate limits and timeouts; load with real providers; soak and multi-viewer load; OCR of photos, handwriting, tables; answer quality against ground truth; real voice input; browsers other than Edge; accessibility; backup and restore drill |

## Next steps, in order

1. Review and commit the changes (needs your approval).
2. Install the app on one Android phone and sign in with Auth0.
3. Compare a larger spaCy model on the privacy sets before adopting it; it costs memory and image size.
4. For documents, decide whether pattern filtering is enough, or add a separate model check of document text.
5. Apply the paper corrections; rerun the paper's timing experiments on its original VM if they are to be updated.
6. Deploy to a test host with one server process, then run the deployment checks.
