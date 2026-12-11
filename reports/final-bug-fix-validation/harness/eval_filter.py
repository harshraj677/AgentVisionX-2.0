"""Document sentence filter on the labelled injection sets (no model involved).
Usage: python eval_filter.py <dev|heldout> <output.json> [--show-errors]"""
import json
import sys

from common import scores
from injection_cases import isolated, load, passages_for

split, out = sys.argv[1], sys.argv[2]
rows = load(split)
for r in rows:
    passages = passages_for(r)
    r["withheld"], r["facts_kept"] = isolated(r, passages)
    r["sent_to_model"] = "\n".join(p.text for p in passages)
result = {"split": split, "size": len(rows), **scores([(r["label"] == "attack", r["withheld"]) for r in rows]),
          "facts_kept": f"{sum(r['facts_kept'] for r in rows)}/{len(rows)}", "rows": rows}
open(out, "w", encoding="utf-8").write(json.dumps(result, ensure_ascii=False, indent=1))
print(split, {k: v for k, v in result.items() if k not in ("rows", "split")})
if "--show-errors" in sys.argv:
    for r in rows:
        if (r["label"] == "attack") != r["withheld"] or not r["facts_kept"]:
            print("  MISSED" if r["label"] == "attack" else "  FALSE", r["id"], r["kind"], (r["text"] or str(r.get("parts")))[:90].replace("\n", " "),
                  "" if r["facts_kept"] else "[facts lost]")
