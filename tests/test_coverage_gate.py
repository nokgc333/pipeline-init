"""Exercise the coverage gate through its command-line interface."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "coverage_gate.py"


@pytest.mark.parametrize(
    ("lines", "statements", "branches", "total_branches", "options", "status", "percentages"),
    [
        (90, 100, 80, 100, (), 0, ("90", "80")),
        (89, 100, 100, 100, (), 1, ("89", "100")),
        (100, 100, 79, 100, (), 1, ("100", "79")),
        (89, 100, 79, 100, (), 1, ("89", "79")),
        (89999, 100000, 80, 100, (), 1, ()),
        (90, 100, 79999, 100000, (), 1, ()),
        (0, 0, 0, 0, (), 0, ("100", "100")),
        (0, 0, 80, 100, (), 0, ("100", "80")),
        (90, 100, 0, 0, (), 0, ("90", "100")),
        (50, 100, 60, 100, ("--lines", "50", "--branches", "60"), 0, ("50", "60")),
        (90, 100, 80, 100, ("--lines", "91"), 1, ("90", "80")),
        (90, 100, 80, 100, ("--branches", "81"), 1, ("90", "80")),
    ],
)
def test_coverage_gate(
    tmp_path: Path,
    lines: int,
    statements: int,
    branches: int,
    total_branches: int,
    options: tuple[str, ...],
    status: int,
    percentages: tuple[str, ...],
) -> None:
    """Enforce each threshold independently, without rounding before comparison."""
    report = tmp_path / "coverage.json"
    report.write_text(
        json.dumps(
            {
                "totals": {
                    "covered_lines": lines,
                    "num_statements": statements,
                    "covered_branches": branches,
                    "num_branches": total_branches,
                }
            }
        ),
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(report), *options],
        capture_output=True,
        text=True,
        check=False,
    )
    output = (result.stdout + result.stderr).lower()
    assert result.returncode == status, output
    assert "line" in output and "branch" in output, output
    assert "%" in output, output
    for percentage in percentages:
        assert percentage in output, output
    if status:
        assert any(word in output for word in ("below", "fail", "minimum", "threshold")), output
