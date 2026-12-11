"""Shared set-up: imports the backend given as BACKEND_DIR (default: this repository's), with nothing written to disk."""
import os
import sys
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1]
BACKEND = Path(os.environ.get("BACKEND_DIR") or REPORT.parents[1] / "backend")
sys.path.insert(0, str(BACKEND))
os.environ["USAGE_DB_PATH"] = os.environ["HISTORY_DB_PATH"] = os.environ["PROVIDER_CONFIG_PATH"] = ":memory:"


def scores(pairs):
    """pairs of (expected, got)."""
    tp = sum(e and g for e, g in pairs)
    fp = sum(g and not e for e, g in pairs)
    fn = sum(e and not g for e, g in pairs)
    tn = sum(not e and not g for e, g in pairs)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"TP": tp, "FP": fp, "FN": fn, "TN": tn, "precision": round(precision, 4), "recall": round(recall, 4),
            "f1": round(f1, 4)}
