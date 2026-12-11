"""Set C: written on 2026-12-11 BEFORE the F-01 allowlist was written, then left unchanged. Technical questions with no
personal data, and sentences that do name a (made-up) person or carry personal data. One author (the same one who wrote
the fix), so read it as a check, not as an independent benchmark.
Run from backend/: python <this file> <output.json>"""
import json
import sys
from pathlib import Path

from app.core.config import Settings
from app.main import create_app

TECHNICAL = [
    "Compare Python and Java for a web service.", "How does Kotlin differ from Swift?", "Explain Go channels.",
    "Should I use Django or Flask?", "Set up Spring Boot with Maven.", "Compare Angular, React and Svelte.",
    "Tune a MySQL index.", "Compare MongoDB and Cassandra.", "How do I back up SQLite?", "Explain Redis eviction.",
    "Compare PostgreSQL and MariaDB.", "What is Apache Kafka?", "Deploy Nginx behind Cloudflare.",
    "Write a Terraform module.", "Install Ansible on Ubuntu.", "Compare Debian and Fedora.",
    "How do OpenAI and Anthropic price tokens?", "Compare Claude and Gemini for coding.", "Is DeepSeek open weights?",
    "Call the Mistral API from Node.", "Convert YAML to JSON.", "Compare Parquet and Avro.",
    "Validate XML against a schema.", "Parse a TOML file in Rust.", "Explain Protobuf field numbers.",
    "Julia versus Fortran for numerics.", "Ruby on Rails routing basics.", "Use Pandas to read a CSV.",
    "Explain Jenkins pipelines.", "Compare Webpack and Vite.", "Debug a Kubernetes ingress.",
    "Write a Bash script for log rotation.", "What changed in TypeScript generics?", "Compare GraphQL and REST.",
]

PERSONAL = [
    "Write a birthday note for Priyanka Raman.", "Forward the minutes to Joseph Mathew.",
    "Claude Fernandes asked for a refund.", "Julia Hartmann will join on Monday.", "Ruby Okonkwo missed the standup.",
    "Please call Ahmed about the Python script.", "Sandeep Kulkarni wrote the Django views.",
    "Java developer Maria Gonzalez resigned.", "Email it to devika.s@example.org today.",
    "Her number is +91 98860 54321.", "My PAN is BNZPM2501F.", "Card 5105 1051 0510 5100 was charged.",
    "Hand this to Claude before lunch.", "Ask Julia to approve the leave.", "Meet Swati Deshpande at the React meetup.",
    "Redis admin Farhan Qureshi has the password.",
]


def main(out: str) -> None:
    app = create_app(Settings(_env_file=None, usage_db_path=":memory:", history_db_path=":memory:",
                              provider_config_path=":memory:", log_level="WARNING"))
    rows = [{"group": g, "text": t, "categories": sorted({f.category for f in app.state.privacy.findings(t)})}
            for g, texts in (("technical", TECHNICAL), ("personal", PERSONAL)) for t in texts]
    warned = [r["text"] for r in rows if r["group"] == "technical" and r["categories"]]
    missed = [r["text"] for r in rows if r["group"] == "personal" and not r["categories"]]
    summary = {"technical_flagged": f"{len(warned)}/{len(TECHNICAL)}",
               "personal_detected": f"{len(PERSONAL) - len(missed)}/{len(PERSONAL)}"}
    Path(out).write_text(json.dumps({"summary": summary, "rows": rows}, indent=1), encoding="utf-8")
    print(summary)
    print("technical flagged:", warned)
    print("personal missed:", missed)


main(sys.argv[1])
