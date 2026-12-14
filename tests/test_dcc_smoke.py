"""Exercise DCC acceptance reporting in independent Python processes."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "dcc_smoke.py"
CHECKS = {
    "init_project",
    "load",
    "format",
    "parse",
    "dcc",
    "allowed_extensions",
    "is_excluded",
    "load_schema",
    "load_time",
}


@pytest.mark.parametrize("console", [False, True], ids=["script", "console"])
def test_dcc_smoke(console: bool) -> None:
    """A checkout produces exactly one successful JSON line with all checks passing."""
    command = [sys.executable, str(SCRIPT)]
    if console:
        code = (
            "try:\n"
            f"    exec(open({str(SCRIPT)!r}, encoding='utf-8').read(), "
            "{'__name__': 'dcc_smoke'})\n"
            "except SystemExit as error:\n"
            "    raise RuntimeError('Smoke script attempted to exit the DCC') from error\n"
        )
        command = [sys.executable, "-c", code]
    result = subprocess.run(
        command,
        env={**os.environ, "PIPELINE_INIT_SRC": str(ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stderr == ""
    assert len(result.stdout.splitlines()) == 1
    report = json.loads(result.stdout)
    assert report["ok"] is True
    assert report["error"] is None
    assert set(report["checks"]) == CHECKS
    assert all(value is True for value in report["checks"].values())
    assert 0 <= report["load_ms"] < 50
    assert report["python"]
    assert report["executable"] == sys.executable
    assert report["platform"]
    assert report["pipeline_init"]


def test_dcc_smoke_import_failure(tmp_path: Path) -> None:
    """An unavailable package is reported as JSON rather than an uncaught traceback."""
    code = (
        "import runpy, sys; sys.modules['pipeline_init'] = None; "
        f"runpy.run_path({str(SCRIPT)!r}, run_name='__main__')"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "PIPELINE_INIT_SRC": str(tmp_path / "missing")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert result.stderr == ""
    assert len(result.stdout.splitlines()) == 1
    report = json.loads(result.stdout)
    assert report["ok"] is False
    assert "ModuleNotFoundError" in report["error"]
    assert "pipeline_init" in report["error"]
    assert set(report["checks"]) == CHECKS
    assert all(value is False for value in report["checks"].values())
