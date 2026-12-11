"""MIXED: the primary is REAL Gemini with a made-up key (rejected, nothing is generated); the backup is a scripted stand-in."""
import json
import time

from live_common import OUT, live_client

from tests.helpers import ScriptedProvider

client = live_client(gemini_api_key="AIzaSyAUDIT-not-a-real-key-000000000000", router_provider_priority="gemini,deepseek")
backup = ScriptedProvider("deepseek", models=("ds",))
client.app.state.registry._providers["deepseek"] = backup
out = []
for _ in range(2):
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "Reply with exactly: ok"}]})
    error = r.json().get("error") or {}
    out.append({"http": r.status_code, "code": error.get("code"), "message": error.get("message"),
                "backup_calls": len(backup.calls)})
(OUT / "live_bad_key_failover.json").write_text(json.dumps({"date": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "requests": out}, indent=1))
print(json.dumps(out))
