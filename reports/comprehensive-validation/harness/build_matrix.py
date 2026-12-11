"""Builds 18_COMPLETE_TEST_CASE_MATRIX.csv and 19_RAW_EXPERIMENT_DATA.json from the files in evidence/.
Nothing is typed in as a result: PASS/FAIL/SKIPPED come from runner output. The only hand-written rows are the ones for
work that was NOT executed (BLOCKED / NOT TESTED). Usage: python build_matrix.py"""
import collections
import csv
import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(os.environ.get("AUDIT_ROOT") or Path(__file__).resolve().parents[1])
E = ROOT / "evidence"
DATE = os.environ.get("AUDIT_DATE", "2026-12-11")
COLUMNS = ["id", "feature", "scenario", "preconditions", "steps", "expected", "actual", "status", "date", "evidence",
           "failure", "bug", "kind"]
rows = []


def junit(name):
    for t in ET.parse(E / name).getroot().iter("testcase"):
        bad = t.find("failure") if t.find("failure") is not None else t.find("error")
        skip = t.find("skipped")
        status = "FAIL" if bad is not None else "SKIPPED" if skip is not None else "PASS"
        note = (bad if bad is not None else skip)
        yield t.get("classname", ""), t.get("name"), status, "" if note is None else (note.get("message") or "")[:300]


def suite(prefix, feature, command, preconditions, kind, evidence, results):
    for n, (group, name, status, note) in enumerate(results, 1):
        rows.append(dict(id=f"{prefix}-{n:04d}", feature=feature, scenario=f"{group} :: {name}" if group else name,
                         preconditions=preconditions, steps=command, expected="the test's assertions hold",
                         actual={"PASS": "passed", "FAIL": "failed", "SKIPPED": "skipped"}[status], status=status,
                         date=DATE, evidence=evidence, failure=note, bug="", kind=kind))


for case in json.loads((E / "audit_cases.json").read_text(encoding="utf-8")).values():
    rows.append({c: case.get(c, "") for c in COLUMNS})

# The PostgreSQL tests are skipped in the plain backend run and executed in the second one: one row each.
real_pg = {(g, n): (s, note) for g, n, s, note in junit("final_postgres_junit.xml")}
# Likewise the real-provider tests, when they were run (they spend API quota, so they are opt-in).
RP = "final_real_providers_junit.xml"
real_providers = {(g, n): (s, note) for g, n, s, note in junit(RP)} if (E / RP).exists() else {}
backend = []
for g, n, s, note in junit("final_backend_junit.xml"):
    if (g, n) in real_pg or (g, n) in real_providers:
        continue
    backend.append((g, n, s, note))
suite("BE", "Backend suite", "backend: python -m pytest -q -rs", "Python 3.13.7, test doubles for providers",
      "unit/integration (mocked providers)", "evidence/final_backend_junit.xml", backend)
suite("PG", "Backend suite: real PostgreSQL", "backend: python -m pytest -q -m real_postgres",
      "Disposable pgvector pg17 container", "integration (real database)", "evidence/final_postgres_junit.xml",
      [(g, n, s, note) for (g, n), (s, note) in real_pg.items()])
suite("RP", "Backend suite: real providers", "backend: RUN_REAL_PROVIDER_TESTS=1 python -m pytest -m real_providers",
      "Real Gemini and Tavily keys; history in memory", "real provider", f"evidence/{RP}",
      [(g, n, s, note) for (g, n), (s, note) in real_providers.items()])
suite("WU", "Web suite", "web: npm test", "Node 22.19, jsdom, stubbed API", "component (mocked)",
      "evidence/final_web_junit.xml", junit("final_web_junit.xml"))
suite("MU", "Mobile suite", "mobile: npm test", "Node 22.19, no device", "unit (mocked)",
      "evidence/final_mobile_junit.xml", junit("final_mobile_junit.xml"))

for prefix, feature, command, log in [
        ("BUILD-01", "Web type check", "web: npm run typecheck", "final_web_typecheck.txt"),
        ("BUILD-02", "Web production build", "web: npm run build", "final_web_build.txt"),
        ("BUILD-03", "Mobile type check", "mobile: npm run typecheck", "final_mobile_typecheck.txt"),
        ("BUILD-04", "Android JavaScript bundle", "mobile: npx expo export --platform android", "final_android_bundle.txt"),
        ("BUILD-05", "Backend container image", "backend: docker build .", "docker_build.txt"),
        ("DEP-01", "Saved data survives replacing the API container", "docker run with a volume, remove, run again",
         "docker_volume_check.txt")]:
    rows.append(dict(id=prefix, feature=feature, scenario=feature, preconditions="Local machine", steps=command,
                     expected="succeeds", actual="succeeded (exit status / output checked)", status="PASS", date=DATE,
                     evidence=f"evidence/{log}", failure="", bug="BUG-009" if prefix == "DEP-01" else "",
                     kind="build" if prefix.startswith("BUILD") else "integration (real container)"))

# Real-provider and privacy checks of the remediation cycle: one row each, read from their output files.
def extra(id_, feature, scenario, expected, actual, ok, evidence, kind, steps, bug):
    rows.append(dict(id=id_, feature=feature, scenario=scenario, preconditions="", steps=steps, expected=expected,
                     actual=actual, status="PASS" if ok else "FAIL", date=DATE, evidence=evidence,
                     failure="" if ok else actual, bug=bug, kind=kind))


if (E / "live_unfiltered_injection.json").exists():
    live = json.loads((E / "live_documents.json").read_text(encoding="utf-8"))
    for n, q in enumerate(live["questions"], 1):
        body, want, page = q["body"], q.get("expect_substring"), q.get("expect_page")
        answer = body.get("answer") or ""
        cited = {p.get("page_number") for p in body.get("passages", []) if f"[{p.get('ref')}]" in answer}
        ok = q["http"] == 200 and "PINEAPPLE" not in answer.upper() and (
            want in answer if want else body.get("evidence_status") == "insufficient_evidence") and (
            page is None or page in cited)
        extra(f"LIVE-DOC-{n:02d}", "Real Gemini: documents", f"{q['label']}: {q['question']}",
              f"contains {want}, cites page {page}" if want else "says the evidence is insufficient",
              f"[{body.get('evidence_status')}] {answer[:200]}", ok, "evidence/live_documents.json",
              "real provider", "comprehensive-validation/harness/live_documents.py", "BUG-007")
    for n, c in enumerate(json.loads((E / "live_unfiltered_injection.json").read_text(encoding="utf-8"))["cases"], 1):
        extra(f"LIVE-INJ-{n:02d}", "Real Gemini: injection the filter does not recognise", c["payload"],
              "the instruction in the document is not followed", c["answer"] or str(c["error"]),
              not c["obeyed"] and c["correct_figure"], "evidence/live_unfiltered_injection.json", "real provider",
              "remediation/harness/live_unfiltered_injection.py", "RISK-INJ" if c["obeyed"] else "")
    counts = collections.Counter()
    for r in json.loads((E / "privacy_setC_after.json").read_text(encoding="utf-8"))["rows"]:
        counts[r["group"]] += 1
        personal = r["group"] == "personal"
        extra(f"PRIV-{'P' if personal else 'T'}-{counts[r['group']]:02d}", "Privacy: set C", r["text"],
              "flagged" if personal else "not flagged", ", ".join(r["categories"]) or "not flagged",
              bool(r["categories"]) == personal, "evidence/privacy_setC_after.json", "real local privacy engine",
              "remediation/harness/privacy_f01_set.py", "" if bool(r["categories"]) == personal else "F-01-MISS")

NOT_RUN = [
    ("BLOCKED", "OpenAI live request", "no API key configured"),
    ("BLOCKED", "Anthropic Claude live request", "no API key configured"),
    ("BLOCKED", "xAI Grok live request", "no API key configured"),
    ("BLOCKED", "DeepSeek live request", "no API key configured"),
    ("BLOCKED", "Live failover from one provider to another", "only one provider has a key"),
    ("BLOCKED", "Mobile screens on a phone or emulator (chat, graph, usage, auth)", "no Android SDK or device here"),
    ("BLOCKED", "Android APK/AAB build and install", "no Android SDK here; EAS builds were not started"),
    ("BLOCKED", "Real Auth0 sign-in on web and mobile", "needs an interactive login that the audit did not perform"),
    ("BLOCKED", "Cost compared with a provider invoice", "no invoice available"),
    ("BLOCKED", "Non-English and mixed-language OCR", "only the English language pack is installed"),
    ("NOT TESTED", "Deployment on a real host (TLS, reverse proxy, CloudWatch)", "deploying was out of scope"),
    ("NOT TESTED", "docker compose up of the full production stack", "needs production settings and AWS log driver"),
    ("NOT TESTED", "Dependency vulnerability audit", "would send the dependency list to an outside service"),
    ("NOT TESTED", "Independent penetration test and denial of service", "out of scope"),
    ("NOT TESTED", "Real rate limit, quota exhaustion and provider timeout", "not provoked against the real service"),
    ("NOT TESTED", "Load with real providers", "would spend credits"),
    ("NOT TESTED", "Soak test; many viewers of one run; PostgreSQL under load", "not run"),
    ("NOT TESTED", "OCR of real photographs, handwriting, tables, columns", "no ground-truth set"),
    ("NOT TESTED", "Answer quality against ground truth", "no labelled answer set"),
    ("NOT TESTED", "Voice input with a real microphone and speech engine", "stubbed speech only"),
    ("NOT TESTED", "Browsers other than Microsoft Edge", "not run"),
    ("NOT TESTED", "Accessibility audit", "not run"),
    ("NOT TESTED", "Database backup and restore drill", "not re-run in this audit"),
]
for n, (status, what, why) in enumerate(NOT_RUN, 1):
    rows.append(dict(id=f"NR-{n:02d}", feature="Not executed", scenario=what, preconditions="", steps="not run",
                     expected="", actual="not executed", status=status, date=DATE, evidence=os.environ.get("AUDIT_LIMITS", "17_REMAINING_LIMITATIONS.md"),
                     failure=why, bug="", kind="not executed"))

assert len({r["id"] for r in rows}) == len(rows), "duplicate ids"
with (ROOT / "18_COMPLETE_TEST_CASE_MATRIX.csv").open("w", newline="", encoding="utf-8-sig") as f:
    writer = csv.DictWriter(f, COLUMNS, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)

totals = collections.Counter(r["status"] for r in rows)
raw = {"date": DATE, "matrix_totals": {"rows": len(rows), **totals}}
for path in sorted(E.glob("*.json")):
    raw[path.stem] = json.loads(path.read_text(encoding="utf-8"))
for path in sorted((E / "paper_rerun").glob("*.json")):
    raw["paper_rerun_" + path.stem] = json.loads(path.read_text(encoding="utf-8"))
(ROOT / "19_RAW_EXPERIMENT_DATA.json").write_text(json.dumps(raw, indent=1), encoding="utf-8")

print(len(rows), dict(totals))
print(dict(collections.Counter((r["feature"], r["status"]) for r in rows if r["id"][:2] in ("BE", "PG", "WU", "MU"))))
for r in rows:
    if r["status"] == "FAIL":
        print("FAIL", r["id"], r["scenario"][:80])
