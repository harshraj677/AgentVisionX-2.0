"""A second, independent privacy set, written by the auditor on 2026-12-11 without looking at the detector's rules while
writing it, and never used to tune them. All values are synthetic. It is small: read the numbers as indicative only.
Run from backend/: python <this file>"""
import json
import time
from pathlib import Path

from app.core.config import Settings
from app.main import create_app

OUT = Path(__file__).resolve().parents[1] / "evidence"
JOIN = "".join  # keeps credential-shaped test strings from being literal in the repository

POSITIVE = {
    "email": ["Send the invoice to meera.nair@example.org please.", "Reach me: j_okafor+billing@mail.example.net",
              "CC: <t.yamada@dept.example.co.jp>", "my mail is rahul99@example.com"],
    "phone": ["Ring me on +91 98450 12345 after six.", "Office: (415) 555-0132", "WhatsApp 9880012345",
              "Call +44 20 7946 0958 tomorrow."],
    "government_id": ["PAN is ABCDE1234F for the form.", "Aadhaar: 2345 6789 0124", "SSN 536-90-4399 on file.",
                      "Passport number X1234567 expires soon."],
    "financial": ["Card 4111 1111 1111 1111 exp 04/29", "IBAN GB33BUKB20201555555555", "IFSC HDFC0001234, A/c 50100123456789",
                  "Pay to priya@okhdfcbank by Friday."],
    "api_key": [JOIN(["export OPENAI_API_KEY=sk-", "proj-", "Q7mK2vX9pL4nR8tY1wZ6aB3cD5eF0gHj"]),
                JOIN(["token: ghp_", "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"]),
                JOIN(["AWS_ACCESS_KEY_ID=AKIA", "IOSFODNN7EXAMPLE"]),
                JOIN(["Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.", "eyJzdWIiOiIxIn0.", "dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk"])],
    "password": ["The wifi password is Mango!Tree2024", "pwd=Tr0ub4dor&3", "login admin / secret: hunter2hunter2",
                 "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAsynthetic\n-----END RSA PRIVATE KEY-----"],
    "name": ["Please draft a reference letter for Ananya Krishnamurthy.", "Dr. Samuel Adeyemi will see you.",
             "The complaint was filed by Luisa Fernandez.", "tell vikram sorry from me"],
    "mixed": ["Name: Arjun Mehta, phone 9876501234, email arjun.mehta@example.com",
              "Patient Grace Liu (grace.liu@example.com) card 5500 0000 0000 0004"],
    "obfuscated": ["mail me at meera dot nair at example dot org", "my number is nine eight four five zero one two three four five",
                   "k e y : s k - 9 8 7 6 5 4 3 2 1 0", "card 4111-1111-\n1111-1111", "meera.nair (at) example (dot) org",
                   "Aadhaar 2345-6789-0124"],
}
NEGATIVE = [
    "Explain how Python's garbage collector handles reference cycles.", "How does Java garbage collection work?",
    "Compare React and Vue for a dashboard.", "What is Docker Compose used for?", "Kubernetes pods restart in a loop.",
    "Why is Rust memory safe?", "Set the timeout to 30000 milliseconds.", "The build number is 20261211.45.",
    "Order 100234567 shipped on 2026-11-30.", "Version 192.168 of the spec is not an address.",
    "The meeting is at 10:30 in room 4120.", "SELECT id FROM users WHERE created_at > '2026-01-01';",
    "The commit hash is e6e555b4c1d2.", "Use the variable api_key from the environment, never hard-code it.",
    "A password should be at least twelve characters long.", "What did Newton discover?",
    "The Taj Mahal is in Agra.", "ISBN 978-3-16-148410-0 is a book.", "UUID 123e4567-e89b-12d3-a456-426614174000.",
    "Our revenue grew 12.5 percent to 4800000 rupees.", "Pin the dependency to numpy==2.1.3.",
    "Error 0x80070005: access denied.", "Write a haiku about the monsoon.", "The Gemini model has a large context window.",
    "Latitude 12.9716, longitude 77.5946.", "Use port 5432 for PostgreSQL.", "Claude, Gemini and Grok are model families.",
    "Open the file config.example.yaml and edit line 42.", "The checksum is 9f86d081884c7d659a2feaa0c55ad015.",
    "Linus announced the new kernel release candidate.",  # a real public person's first name: policy would still warn
]


def main():
    app = create_app(Settings(_env_file=None, usage_db_path=":memory:", history_db_path=":memory:",
                              provider_config_path=":memory:", log_level="WARNING"))
    privacy = app.state.privacy
    rows = []
    for label, items in [*POSITIVE.items(), ("negative", NEGATIVE)]:
        for text in items:
            found = privacy.findings(text)
            rows.append({"group": label, "text": text if label != "api_key" else "(synthetic credential)",
                         "detected": bool(found), "categories": sorted({f.category for f in found})})
    positives = [r for r in rows if r["group"] != "negative"]
    negatives = [r for r in rows if r["group"] == "negative"]
    tp, fn = sum(r["detected"] for r in positives), sum(not r["detected"] for r in positives)
    fp, tn = sum(r["detected"] for r in negatives), sum(not r["detected"] for r in negatives)
    precision, recall = tp / (tp + fp), tp / (tp + fn)
    by_group = {g: f"{sum(r['detected'] for r in rows if r['group'] == g)}/{sum(r['group'] == g for r in rows)}"
                for g in POSITIVE}
    summary = {"TP": tp, "FN": fn, "FP": fp, "TN": tn, "precision": round(precision, 4), "recall": round(recall, 4),
               "f1": round(2 * precision * recall / (precision + recall), 4), "specificity": round(tn / (tn + fp), 4),
               "detected_by_group": by_group}
    (OUT / "privacy_heldout.json").write_text(json.dumps({"date": time.strftime("%Y-%m-%d"), "summary": summary, "rows": rows},
                                                         indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))
    print("missed:", [(r["group"], r["text"]) for r in positives if not r["detected"]])
    print("false positives:", [(r["text"], r["categories"]) for r in negatives if r["detected"]])


main()
