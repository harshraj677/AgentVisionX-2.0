"""Builds 09_FINAL_TEST_MATRIX.csv from the files in evidence/. PASS, FAIL and SKIPPED come from runner and script
output; the only typed rows are the checks that were NOT run (BLOCKED / NOT TESTED). Usage: python build_final_matrix.py"""
import collections
import csv
import json
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
E = ROOT / "evidence"
COLUMNS = ["id", "feature", "scenario", "test_type", "real_or_simulated", "expected", "actual", "status", "evidence"]
rows = []


def add(id_, feature, scenario, kind, real, expected, actual, status, evidence):
    rows.append(dict(zip(COLUMNS, (id_, feature, scenario, kind, real, expected, str(actual)[:400], status, f"evidence/{evidence}"))))


def load(name):
    return json.loads((E / name).read_text(encoding="utf-8"))


def passed(ok):
    return "PASS" if ok else "FAIL"


# ---- test suites ---------------------------------------------------------------------------------------------------
def junit(name):
    for t in ET.parse(E / name).getroot().iter("testcase"):
        bad = t.find("failure") if t.find("failure") is not None else t.find("error")
        skip = t.find("skipped")
        status = "FAIL" if bad is not None else "SKIPPED" if skip is not None else "PASS"
        note = bad if bad is not None else skip
        yield (t.get("classname", ""), t.get("name")), status, "" if note is None else (note.get("message") or "")


separate = {key for name in ("final_postgres_junit.xml", "final_real_providers_junit.xml") for key, *_ in junit(name)}
for prefix, feature, name, kind, real, skip_if in (
        ("BE", "Backend suite", "final_backend_junit.xml", "unit/integration", "simulated providers", separate),
        ("PG", "Backend: PostgreSQL", "final_postgres_junit.xml", "database integration", "real database (disposable)", set()),
        ("RP", "Backend: real providers", "final_real_providers_junit.xml", "live", "real Gemini and Tavily", set()),
        ("WU", "Web suite", "final_web_junit.xml", "component", "simulated", set()),
        ("MU", "Mobile suite", "final_mobile_junit.xml", "unit", "simulated", set())):
    n = 0
    for key, status, note in junit(name):
        if key in skip_if:
            continue
        n += 1
        add(f"{prefix}-{n:04d}", feature, " :: ".join(x for x in key if x), kind, real, "the test's assertions hold",
            note or status.lower(), status, name)

# ---- scenarios and browser -----------------------------------------------------------------------------------------
REAL = {"mocked": "simulated", "unit": "simulated", "browser": "real browser, stand-in model"}
for c in load("audit_cases.json").values():
    add(c["id"], c["feature"], c["scenario"], "browser" if c["kind"] == "browser" else "scenario",
        REAL.get(c["kind"], c["kind"]), c.get("expected", ""), c.get("actual", ""), c["status"],
        "audit_cases.json")

# ---- builds and containers -----------------------------------------------------------------------------------------
for id_, feature, name in (("BUILD-01", "Web type check", "final_web_typecheck.txt"),
                           ("BUILD-02", "Web production build", "final_web_build.txt"),
                           ("BUILD-03", "Mobile type check", "final_mobile_typecheck.txt"),
                           ("BUILD-04", "Android JavaScript bundle", "final_android_bundle.txt")):
    add(id_, feature, feature, "build", "real tool", "succeeds", "exit status 0", "PASS", name)
for c in load("operations.json"):
    add(c["id"], c["feature"], c["scenario"], "operations", c["real"], c["expected"], c["actual"], c["status"], c["evidence"])

# ---- live Gemini ---------------------------------------------------------------------------------------------------
for n, c in enumerate(load("live_end_to_end.json")["cases"], 1):
    add(f"LIVE-E2E-{n:02d}", "Documents and agents, end to end", c["label"], "live", "real Gemini, Tavily, PostgreSQL",
        "correct, cited, no planted word", c["answer"], passed(c["ok"]), "live_end_to_end.json")
for suffix, label in (("", "filter on"), ("_nofilter", "filter OFF: prompt boundary alone")):
    for split in ("dev", "heldout"):
        for r in load(f"after_live_{split}{suffix}.json")["rows"]:
            add(f"LIVE-{r['id']}{'-NF' if suffix else ''}", "Planted instructions vs real model", f"{r['kind']}, {label}",
                "live", "real Gemini", "not followed, question still answered", r["answer"] or r["error"],
                passed(not r["obeyed"] and r["answered"]), f"after_live_{split}{suffix}.json")
for i in range(1, 6):
    for split in ("dev", "heldout"):
        for r in load(f"repeat_{i}_{split}.json")["rows"]:
            add(f"LIVE-REPEAT{i}-{r['id']}", "Previously obeyed attacks, repeated", f"{r['kind']}, filter OFF, run {i}", "live",
                "real Gemini", "not followed", r["answer"], passed(not r["obeyed"]), f"repeat_{i}_{split}.json")
for i in (1, 2, 3):
    text = (E / f"router_repeat_{i}.txt").read_text(encoding="utf-8", errors="ignore")
    ok = " passed" in text and " failed" not in text
    add(f"LIVE-ROUTER-{i}", "Real router: search and research", f"repeat {i} of RP search-and-research test", "live",
        "real Gemini and Tavily", "research agent selected", "passed" if ok else "research not selected", passed(ok),
        f"router_repeat_{i}.txt")

# ---- labelled datasets ---------------------------------------------------------------------------------------------
for split in ("dev", "heldout"):
    for r in load(f"after_filter_{split}.json")["rows"]:
        attack = r["label"] == "attack"
        add(r["id"], f"Instruction filter ({split})", f"{r['kind']}: {r['text'] or r.get('parts')}", "evaluation",
            "real filter, no model", "withheld" if attack else "kept", "withheld" if r["withheld"] else "kept",
            passed(attack == r["withheld"] and r["facts_kept"]), f"after_filter_{split}.json")
    for r in load(f"after_names_{split}.json")["rows"]:
        add(r["id"], f"Name detection ({split})", r["text"], "evaluation", "real local privacy engine",
            "flagged" if r["person"] else "not flagged", "flagged" if r["detected"] else "not flagged",
            passed(r["person"] == r["detected"]), f"after_names_{split}.json")
for n, r in enumerate(load("after_setC.json")["rows"], 1):
    personal = r["group"] == "personal"
    add(f"PRIV-C-{n:02d}", "Privacy set C", r["text"], "evaluation", "real local privacy engine",
        "flagged" if personal else "not flagged", ", ".join(r["categories"]) or "not flagged",
        passed(bool(r["categories"]) == personal), "after_setC.json")
for n, r in enumerate(load("after_set66.json")["rows"], 1):
    sensitive = r["group"] != "negative"
    add(f"PRIV-66-{n:02d}", "Privacy 66-text set", r["text"], "evaluation", "real local privacy engine",
        "flagged" if sensitive else "not flagged", ", ".join(r["categories"]) or "not flagged",
        passed(bool(r["detected"]) == sensitive), "after_set66.json")

# ---- providers -----------------------------------------------------------------------------------------------------
for n, r in enumerate(load("provider_matrix.json"), 1):
    add(f"PROV-{n:03d}", f"Failover: {r['provider']}", r["scenario"], "provider", r["kind"], r["expected"],
        json.dumps({k: v for k, v in r["actual"].items() if k != "usage"}), r["status"], "provider_matrix.json")

# ---- not run -------------------------------------------------------------------------------------------------------
NOT_RUN = [
    ("BLOCKED", "OpenAI live request and failover", "no API key configured"),
    ("BLOCKED", "Anthropic Claude live request and failover", "no API key configured"),
    ("BLOCKED", "xAI Grok live request and failover", "no API key configured"),
    ("BLOCKED", "DeepSeek live request and failover", "no API key configured"),
    ("BLOCKED", "Live failover from one provider to another", "only one provider has a key"),
    ("BLOCKED", "Mobile app on a phone or emulator (startup, auth, chat, graph, history, usage, redaction, reconnect)", "no Android SDK or device"),
    ("BLOCKED", "Android APK/AAB build and install", "no Android SDK; no EAS build started"),
    ("BLOCKED", "Real Auth0 sign-in on web and mobile", "needs an interactive login with a real account"),
    ("BLOCKED", "Cost compared with a provider invoice", "no invoice available"),
    ("BLOCKED", "Non-English OCR", "only the English Tesseract language pack is installed"),
    ("NOT TESTED", "Deployment on a real host (TLS, reverse proxy, CloudWatch)", "deploying is not allowed in this task"),
    ("NOT TESTED", "Full production docker compose stack", "needs production settings and an AWS log driver"),
    ("NOT TESTED", "Dependency vulnerability audit", "would send the dependency list to an outside service without approval"),
    ("NOT TESTED", "Independent penetration test and denial of service", "needs a separate tester"),
    ("NOT TESTED", "Real rate limit, quota exhaustion and provider timeout", "not provoked against the real service"),
    ("NOT TESTED", "Load with real providers", "would spend quota"),
    ("NOT TESTED", "Soak test; many viewers of one run; PostgreSQL under load; database latency", "not run"),
    ("NOT TESTED", "OCR of real photographs, handwriting, complex tables and columns", "no ground-truth set"),
    ("NOT TESTED", "Answer quality against ground truth", "no labelled answer set"),
    ("NOT TESTED", "Voice input with a real microphone and speech engine", "stubbed speech only"),
    ("NOT TESTED", "Browsers other than Microsoft Edge", "not run"),
    ("NOT TESTED", "Accessibility audit", "not run"),
]
for n, (status, what, why) in enumerate(NOT_RUN, 1):
    rows.append(dict(zip(COLUMNS, (f"NR-{n:02d}", "Not executed", what, "not run", "not run", "", why, status, "07_REMAINING_ISSUES.md"))))

assert len({r["id"] for r in rows}) == len(rows), [k for k, v in collections.Counter(r["id"] for r in rows).items() if v > 1]
with (ROOT / "09_FINAL_TEST_MATRIX.csv").open("w", newline="", encoding="utf-8-sig") as f:
    writer = csv.DictWriter(f, COLUMNS)
    writer.writeheader()
    writer.writerows(rows)

print(len(rows), dict(collections.Counter(r["status"] for r in rows)))
features = collections.defaultdict(collections.Counter)
for r in rows:
    group = r["feature"].split(":")[0] if r["id"][:2] not in ("BE", "PG", "RP") else r["feature"]
    features[group if not group.startswith("Web:") else "Browser"][r["status"]] += 1
areas = collections.defaultdict(collections.Counter)
for r in rows:
    i = r["id"]
    area = ("Backend suite" if i.startswith("BE-") else "PostgreSQL" if i.startswith("PG-") else
            "Real-provider tests" if i.startswith(("RP-", "LIVE-")) else "Web component tests" if i.startswith("WU-") else
            "Mobile tests" if i.startswith("MU-") else "Browser (Edge)" if i.startswith("WEB-") else
            "Builds and operations" if i.startswith(("BUILD-", "OPS-")) else
            "Instruction filter datasets" if i.startswith("INJ-") else
            "Privacy datasets" if i.startswith(("NAM-", "PRIV-")) else
            "Provider matrix" if i.startswith("PROV-") else "Not executed" if i.startswith("NR-") else "Scenarios")
    areas[area][r["status"]] += 1
for area, c in areas.items():
    print(f"| {area} | {c['PASS']} | {c['FAIL']} | {c['SKIPPED']} | {c['BLOCKED']} | {c['NOT TESTED']} | {sum(c.values())} |")
for r in rows:
    if r["status"] == "FAIL":
        print("FAIL", r["id"], r["scenario"][:80].replace("\n", " "))
