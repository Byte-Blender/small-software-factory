"""Turn evaluation/results.csv into a markdown results table for the README.

Usage: python scripts/results_table.py [path/to/results.csv]
"""

from __future__ import annotations

import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 1) if values else 0.0


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "evaluation" / "results.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    if not rows:
        print("no rows")
        return 1

    by_model = defaultdict(list)
    for row in rows:
        by_model[row["model"]].append(row)

    print("## Evaluation results\n")
    for model, model_rows in by_model.items():
        succeeded = [r for r in model_rows if r["category"] == "success"]
        print(f"### `{model}` ({len(succeeded)}/{len(model_rows)} runs succeeded)\n")
        print("| Issue | Level | Kind | Result | Turns | Tokens | Time (s) | Guardrails |")
        print("|---|---|---|---|---|---|---|---|")
        for r in model_rows:
            flags = r["guardrail_flags"].replace("|", "/") or "-"
            print(
                f"| #{r['issue']} | {r['level']} | {r['kind']} | {r['category']} "
                f"| {r['turns'] or '-'} | {r['tokens'] or '-'} | {r['elapsed_s'] or '-'} | {flags} |"
            )
        turns = [float(r["turns"]) for r in model_rows if r["turns"]]
        tokens = [float(r["tokens"]) for r in model_rows if r["tokens"]]
        times = [float(r["elapsed_s"]) for r in model_rows if r["elapsed_s"]]
        print(
            f"\nAverages: turns {mean(turns)}, tokens {mean(tokens)}, time {mean(times)}s\n"
        )
        categories = Counter(r["category"] for r in model_rows)
        print("Failure categories: " + ", ".join(f"{k}: {v}" for k, v in categories.items()) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
