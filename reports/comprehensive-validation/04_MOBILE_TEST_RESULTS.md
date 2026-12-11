# 04. Mobile test results

Date 2026-12-11. Node 22.19, Expo SDK 58 (`~58.0.21`), React Native 0.88.1. Run from `mobile/`.

| Run | Command | Total | Passed | Failed | Skipped | Duration |
|---|---|---|---|---|---|---|
| Baseline | `npm test` | 101 | 101 | 0 | 0 | 4.8 s |
| Final | `npm test` | 101 | 101 | 0 | 0 | 3.9 s |

| Check | Command | Result |
|---|---|---|
| Type check | `npm run typecheck` | clean |
| Android bundle | `CI=1 npx expo export --platform android --output-dir <temp>` | succeeds: 1,844 modules, 4.7 MB |

The tests cover the API client, response validation, sign-in logic, documents, execution state and usage figures. The
backend suite also holds 69 mobile contract tests.

## What this does **not** show

**No mobile screen was rendered or touched.** There is no Android SDK, emulator or device on this machine, so chat, the
execution graph, the usage dashboard, document upload, sign-in and voice are **BLOCKED** for on-device testing. A successful
bundle means the JavaScript compiles; it is not an app that was installed. `docs/DEVICE_VERIFICATION.md` has the manual
checklist.

Note: `README.md` says Expo SDK 57; `package.json` has SDK 58. The README is out of date (not changed).
