"""Personal-name detection on a labelled set with the real local privacy engine.
Usage: python eval_names.py <dev|heldout> <output.json> [--show-errors]"""
import json
import sys

from common import REPORT, scores

from app.core.config import Settings
from app.services.privacy_service import PrivacyService

split, out = sys.argv[1], sys.argv[2]
service = PrivacyService(Settings(_env_file=None))
rows = json.loads((REPORT / "datasets" / f"names_{split}.json").read_text(encoding="utf-8"))
for r in rows:
    r["detected"] = any(f.category == "PERSON" for f in service.findings(r["text"]))
result = {"split": split, "size": len(rows), **scores([(r["person"], r["detected"]) for r in rows]), "rows": rows}
open(out, "w", encoding="utf-8").write(json.dumps(result, ensure_ascii=False, indent=1))
print(split, {k: v for k, v in result.items() if k not in ("rows", "split")})
if "--show-errors" in sys.argv:
    for r in rows:
        if r["person"] != r["detected"]:
            print("  FN" if r["person"] else "  FP", r["id"], r["text"][:100].replace("\n", " "))
