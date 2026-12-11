"""More real-browser checks (Microsoft Edge, built web app, stand-in model): the log panel, history and provider
settings. Same servers as comprehensive-validation/harness/browser_tests.py; adds to evidence/audit_cases.json."""
import json
import sys
import time
import traceback
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

OUT = Path(__file__).resolve().parents[1] / "evidence"
WEB, API = "http://localhost:3000", "http://localhost:8000"


def run_one(page, text):
    page.goto(WEB + "/chat")
    page.get_by_label("Message").fill(text)
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.get_by_role("button", name="Final Response: completed")).to_be_visible(timeout=30_000)


def log_panel(page):
    run_one(page, "Compare TCP and UDP.")
    panel = page.get_by_role("region", name="Execution intelligence")
    if not panel.is_visible():
        page.get_by_role("button", name="Logs").first.click()
    logs = page.get_by_role("region", name="Live execution logs")
    expect(logs).to_be_visible(timeout=10_000)
    lines = logs.get_by_test_id("log-list").locator("li")
    total = lines.count()
    assert total > 10, total
    page.get_by_role("button", name="Maximize panel").click()
    assert panel.get_attribute("data-mode") == "max"
    page.get_by_role("button", name="Restore panel").click()
    page.get_by_role("button", name="Minimize panel").click()
    assert panel.get_attribute("data-mode") == "min"
    page.get_by_role("button", name="Restore panel").click()
    assert lines.count() == total, "lines changed after minimise and restore"
    # auto-scroll: the newest line is in view
    box = logs.get_by_test_id("log-list")
    assert box.evaluate("e => e.scrollHeight - e.scrollTop - e.clientHeight") < 5
    group = logs.get_by_role("group", name="Log filter")
    names = group.get_by_role("button").all_inner_texts()
    counts = {}
    for name in names:
        group.get_by_role("button", name=name, exact=True).click()
        counts[name] = lines.count()
    assert min(counts.values()) < total, counts
    return f"{total} lines; maximise, minimise and restore kept them; followed the newest line; filters {counts}"


def history(page):
    run_one(page, "Compare HTTP and HTTPS.")
    page.goto(WEB + "/chat")
    page.get_by_role("button", name="History").click()
    entry = page.get_by_role("region", name="Conversations").get_by_text("Compare HTTP and HTTPS.").first
    expect(entry).to_be_visible(timeout=10_000)
    entry.click()
    expect(page.get_by_role("button", name="Final Response: completed")).to_be_visible(timeout=15_000)
    return "the finished conversation was listed and reopened with its run"


def providers(page):
    page.goto(WEB + "/settings")
    expect(page.get_by_text("Gemini").first).to_be_visible(timeout=10_000)
    for name in ("OpenAI", "Anthropic", "DeepSeek"):
        expect(page.get_by_text(name).first).to_be_visible()
    body = page.content()
    api = urllib.request.urlopen(API + "/api/providers", timeout=10).read().decode()
    for marker in ("AIza", "sk-", "tvly-"):
        assert marker not in api, marker
    assert "AIza" not in body and "tvly-" not in body
    page.screenshot(path=str(OUT / "screenshots" / "provider_settings.png"), full_page=True)
    return "providers listed; no key-shaped string in the page or the provider API response"


CASES = [("WEB-21", "Live logs panel", "maximise, minimise, restore, filter, follow new lines", log_panel),
         ("WEB-22", "History", "reopen an earlier conversation", history),
         ("WEB-23", "Provider settings", "open settings; look for credentials", providers)]


def main():
    path = OUT / "audit_cases.json"
    results = json.loads(path.read_text(encoding="utf-8"))
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        for cid, feature, scenario, fn in CASES:
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()
            record = {"id": cid, "feature": "Web: " + feature, "scenario": scenario, "preconditions": f"Built web app, Edge {browser.version}, stand-in model",
                      "steps": f"final harness/browser_extra.py::{fn.__name__}", "expected": scenario + " works", "kind": "browser",
                      "bug": "", "evidence": "evidence/screenshots/", "date": time.strftime("%Y-%m-%d")}
            try:
                record.update(actual=fn(page), status="PASS", failure="")
            except Exception:
                record.update(actual="did not meet the expectation", status="FAIL", failure=traceback.format_exc()[-900:])
                page.screenshot(path=str(OUT / "screenshots" / f"FAIL_{cid}.png"))
            results[cid] = record
            print(cid, record["status"], record["actual"], record["failure"][-700:], flush=True)
            context.close()
        browser.close()
    path.write_text(json.dumps(dict(sorted(results.items())), indent=1), encoding="utf-8")


main()
