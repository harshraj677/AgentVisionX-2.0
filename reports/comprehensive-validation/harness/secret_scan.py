"""Looks for credential-shaped strings in tracked files and git history, and checks that the real values in backend/.env
appear nowhere in the repository, its history or the audit evidence. Prints and saves only locations and counts."""
import json
import os
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(os.environ.get("AUDIT_EVIDENCE") or Path(__file__).resolve().parents[1] / "evidence")
PATTERNS = {"google_api_key": r"AIza[0-9A-Za-z_\-]{35}", "openai_style_key": r"sk-[A-Za-z0-9_\-]{20,}",
            "tavily_key": r"tvly-[A-Za-z0-9_\-]{16,}", "aws_access_key": r"AKIA[0-9A-Z]{16}",
            "private_key_block": r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "github_token": r"gh[pousr]_[A-Za-z0-9]{30,}"}


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=True).stdout


def real_secrets() -> list[tuple[str, str]]:
    found = []
    env = ROOT / "backend" / ".env"
    for line in env.read_text(encoding="utf-8", errors="ignore").splitlines() if env.exists() else []:
        name, _, value = line.partition("=")
        value = value.strip().strip("\"'")
        if re.search(r"KEY|SECRET|PASSWORD|TOKEN", name) and len(value) >= 12:
            found.append((name.strip(), value))
        elif name.strip() == "DATABASE_URL" and (m := re.search(r"://[^:/]+:([^@]{6,})@", value)):
            found.append(("DATABASE_URL password", m.group(1)))
    return found


tracked = git("ls-files").splitlines()
history = git("log", "--all", "-p", "--no-color")
evidence = [p for p in OUT.parent.rglob("*") if p.is_file()]
files = {name: (ROOT / name).read_text(encoding="utf-8", errors="ignore") for name in tracked if (ROOT / name).is_file()}
pattern_hits = {label: {"tracked_files": sorted(n for n, t in files.items() if re.search(rx, t)),
                        "history_matches": len(re.findall(rx, history))} for label, rx in PATTERNS.items()}
real = []
for name, value in real_secrets():
    real.append({"variable": name, "in_tracked_files": sum(value in t for t in files.values()),
                 "in_history": value in history,
                 "in_audit_output": sum(value in p.read_text(encoding="utf-8", errors="ignore") for p in evidence)})
env_tracked = [n for n in tracked if re.search(r"(^|/)\.env($|\.)", n) and not n.endswith(".example")]
report = {"date": time.strftime("%Y-%m-%d"), "tracked_files": len(files), "commits": len(git("rev-list", "--all").split()),
          "env_files_tracked": env_tracked, "pattern_hits": pattern_hits, "real_values": real}
(OUT / "secret_scan.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
print(json.dumps(report, indent=1))
