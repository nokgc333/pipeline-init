"""Enforce independent line and branch thresholds from a coverage.py JSON report."""

import argparse
import json
from pathlib import Path
from typing import TypedDict, cast


class _Totals(TypedDict):
    covered_lines: int
    num_statements: int
    covered_branches: int
    num_branches: int


class _Report(TypedDict):
    totals: _Totals


def _percentage(covered: int, total: int) -> float:
    return covered / total * 100 if total else 100.0


def main() -> int:
    """Print both coverage percentages and fail if either is below its threshold."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--lines", type=float, default=90)
    parser.add_argument("--branches", type=float, default=80)
    args = parser.parse_args()
    report = cast(_Report, json.loads(args.report.read_text(encoding="utf-8")))
    totals = report["totals"]
    lines = _percentage(totals["covered_lines"], totals["num_statements"])
    branches = _percentage(totals["covered_branches"], totals["num_branches"])
    print(f"Line coverage: {lines:.2f}%; branch coverage: {branches:.2f}%")
    failures = [
        f"{name} coverage below minimum {minimum:g}% ({actual:.4f}%)"
        for name, actual, minimum in (
            ("Line", lines, args.lines),
            ("Branch", branches, args.branches),
        )
        if actual < minimum
    ]
    for failure in failures:
        print(failure)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
