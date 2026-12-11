"""REAL Gemini error behaviour (free: no tokens are generated) and one plain chat call for token accounting.
The bogus key is a made-up string; the real key is never read or printed here."""
import json
import time

from live_common import OUT, ledger, live_client

results = {}


def chat(label, text="Reply with exactly: ok", **overrides):
    client = live_client(**overrides)
    started = time.perf_counter()
    response = client.post("/api/chat", json={"messages": [{"role": "user", "content": text}]})
    body = response.json()
    results[label] = {
        "http": response.status_code, "ms": round((time.perf_counter() - started) * 1000),
        "error": body.get("error"), "usage": body.get("usage"), "model": body.get("model"),
        "provider": body.get("provider"), "calls": client.app.state.usage.calls(""),
    }
    print(label, json.dumps({k: v for k, v in results[label].items() if k != "calls"}), flush=True)


chat("bogus_key", gemini_api_key="AIzaSyAUDIT-not-a-real-key-000000000000")
chat("unknown_model", gemini_model="gemini-0.0-audit-does-not-exist")
chat("plain_chat_reasoning",
     text="A bat and a ball cost 1.10 together. The bat costs 1.00 more than the ball. What does the ball cost? Explain.")
(OUT / "live_errors.json").write_text(json.dumps({"date": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "cases": results,
                                                   "ledger": ledger()}, indent=1), encoding="utf-8")
print(ledger())
