# Physical-Phone Verification Checklist

**Nothing in this file has been performed on a physical phone.** Every row starts as NOT TESTED. Change a result only after a person has done the step on a real device and wrote down what they saw. Automated tests (service-level, no UI) do not count as phone results.

**Status of this checklist (updated 2026-10-25, Phase 3.9): no physical-phone result has been reported.** Every row below is still NOT TESTED and row 12 is BLOCKED. Requests that succeeded from the PC itself (`localhost`) or from the PC's own Wi-Fi address do **not** show that a phone can reach the backend, and neither do automated tests with fake providers; only a person's own report from a real device counts. Device model, Android version, Expo Go version and tester are deliberately blank until someone reports them.

Record: device model ______  Android version ______  Expo Go version ______  tester ______  date ______  backend commit/state ______

Labels in this document were taken from the current screens (`mobile/app/settings.tsx`, `mobile/app/documents/index.tsx`, `mobile/app/documents/ask.tsx`, `mobile/services/validate.ts`, `mobile/constants/documents.ts`). If a screen's wording changed since, trust the screen and fix this file.

## Before you start (on the PC)

1. Docker Desktop running and `agentvision-pg` Up (`docker ps`). Backend started with `--host 0.0.0.0 --port 8000` (README, "Starting everything safely").
2. PC and phone on the same Wi-Fi (not guest/client-isolated), phone mobile data off. Windows Firewall allows TCP 8000 on that network profile.
3. Find the PC's Wi-Fi IPv4 with `ipconfig`. Below it is written `<PC IP>`.
4. Start Expo from `mobile\` (`npx expo start -c`) and open the app in Expo Go.
5. Create two **synthetic** files on the phone (or copy them over). Never use real documents.

`clean.txt`:
```
Zephyr Widgets Test Handbook. Annual leave: every employee receives 17 days of paid leave per calendar year.
Remote work: employees may work remotely up to 3 days per week with manager approval.
The office kitchen is cleaned every Friday afternoon.
```

`review.txt` (the fake address should stop at privacy review; if it does not, record that as a finding):
```
Zephyr Widgets Test Contact Sheet. For facilities questions write to synthetic.person@example.com.
The loading dock opens at 07:30 and closes at 18:00 on weekdays.
Visitor parking is in lot B, behind the north gate.
```

## Checklist

Result values: PASS / FAIL / BLOCKED / NOT TESTED. Put a short note (what you saw) for every FAIL and BLOCKED.

| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| 1 | Phone **browser**: open `http://<PC IP>:8000/health` | JSON with `"status":"ok"`; `privacy.ready` true. If it does not load, the problem is the network (firewall, Wi-Fi profile, client isolation, wrong IP), not the app. | NOT TESTED | |
| 2 | Phone browser: open `http://<PC IP>:8000/api/ready` | `{"status":"ok","database":"ok"}` | NOT TESTED | |
| 3 | App → Settings → **Backend URL**: enter `<PC IP>:8000` (the `http://` is added), tap **Save & test** | Status pill turns online; "Backend version …"; provider lines read "API key configured". A typo shows a URL-format message, an unreachable host shows "Cannot reach the backend at …" with a hint. | NOT TESTED | |
| 4 | Settings → **Check connection** | Green "Documents database: connected" | NOT TESTED | |
| 5 | Documents → **Upload PDF or TXT** → pick `clean.txt` | "Uploading, scanning and indexing… this can take a minute." then a card with status badge **Ready** and an **Ask** button. | NOT TESTED | |
| 6 | Upload `review.txt` | Card shows **Needs privacy review** (detected categories listed, "Nothing has been sent to the AI provider yet"). Only **Redact & index** is offered if policy requires redaction. Tap it, confirm the dialog "Redact and index?". Pull down to refresh; wait for **Ready**. | NOT TESTED | |
| 7 | Ask on `clean.txt`: "How many days of paid leave do employees get?" | Privacy review sheet for the question, then an answer containing 17 days with a `[D1]` reference. Tap `[D1]`: the source panel shows file name `clean.txt` and the leave sentence. The source list entry reads "Source D1, clean.txt, part 1, cited". | NOT TESTED | |
| 8 | Ask an unrelated question on `clean.txt`: "What is the boiling point of tungsten?" | The warning "The selected documents do not contain passages relevant enough to answer this question…" (or the in-answer "documents do not contain enough information"). **An answer from general knowledge presented as a document answer is a FAIL.** Record the exact outcome. | NOT TESTED | |
| 9 | Retry after interruption: start an Ask, then switch the phone to airplane mode before the answer arrives (or stop the backend). | An error banner/message appears (no crash). For `network_error` / `timeout` a **Retry** is offered; turn the network back on, tap it; the question is sent again **without** another privacy review. Also test **Stop waiting**: the notice says the server may still finish. | NOT TESTED | |
| 9b | Interrupted upload: drop the connection during an upload, reconnect, pull down on Documents | No duplicate/stuck card that cannot be removed; a *Failed* card offers **Retry indexing** (only when its privacy review had finished) or must be deleted and re-uploaded. | NOT TESTED | |
| 10 | Delete `review.txt` (trash control, labelled "Delete review.txt") and confirm "Delete document?" | Card disappears; after pull-to-refresh it stays gone; the Ask screen no longer offers it. | NOT TESTED | |
| 11a | Small screen: use the smallest phone / largest font size available | No clipped buttons or text, no horizontal scrolling on Settings, Documents, Ask; **Stop waiting**, **Retry indexing**, **Redact & index**, **Ask** are fully readable and tappable. | NOT TESTED | |
| 11b | TalkBack (if available) | Each document card announces its status ("Status: Ready"); buttons announce their file name ("Ask questions about clean.txt", "Delete clean.txt"); `[Dn]` references and source entries are reachable and described; the Backend URL field is announced as "Backend URL"; errors are announced. | NOT TESTED | |
| 12 | 20-document limit | With 21+ **Ready** documents the button reads "Ask the 20 newest ready documents" and a question is accepted. See "Safe setup" below. | BLOCKED | Needs a deliberate test setup; see below. |

## 20-document limit: safe setup (needs your approval before anything is created)

The rule is already enforced by automated tests (contract test for the 20-document limit, `selectAskable` service tests), but not seen on a screen. To see it on a phone you need 21 Ready documents:

- Easiest: upload 21 tiny synthetic TXT files to the normal backend. This writes 21 synthetic rows and uses ~21 embedding calls on your Gemini key. Delete them afterwards from the app (each has a trash control). This writes to the application database, so decide that consciously; the database is currently empty of real documents.
- Cleaner: run a second backend on another port against a scratch database (see `docs/BACKUP_RESTORE.md` for creating a scratch database on the **test** server) and point the phone at that port. Requires creating a scratch database, which has not been done.

## Cleanup after the session

Delete every synthetic document from the app. Do not leave files on the phone that contain anything real. Record the final state: documents left ______.

## Sign-off

| Result summary | Count |
|---|---|
| PASS | |
| FAIL | |
| BLOCKED | |
| NOT TESTED | |

Phone support may only be claimed once rows 1-11 are PASS on at least one real device. Row 12 and TalkBack may remain open if listed as known gaps.
