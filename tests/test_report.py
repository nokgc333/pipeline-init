"""Specify the IF-003 report and its injectable UTC creation time."""

from datetime import UTC, datetime, timedelta, timezone
from typing import Any, cast

import pytest

from pipeline_init import __version__
from pipeline_init.check import Finding


@pytest.mark.parametrize("has_findings", [False, True])
def test_build_report(has_findings: bool) -> None:
    """Build the exact report schema with nullable suggestions and unbaselined errors."""
    from pipeline_init.report import build_report

    findings = (
        [Finding("PI-P001", "error", "assets/bad.txt", "wrong extension")] if has_findings else []
    )
    instant = datetime(2026, 12, 16, 12, 34, 56, 789, tzinfo=timezone(timedelta(hours=9)))
    report = build_report("sample", findings, clock=lambda: instant)
    assert report == {
        "format": "pipeline-report",
        "version": "1.0",
        "tool": "pipeline-init",
        "tool_version": __version__,
        "project": "sample",
        "created_at": "2026-12-16T03:34:56Z",
        "summary": {"error": len(findings), "warning": 0, "baselined": 0},
        "findings": [dict(vars(item), suggestion=None, baselined=False) for item in findings],
    }


def test_default_clock_is_current_utc() -> None:
    """Supply a real UTC clock when the caller does not inject one."""
    from pipeline_init.report import build_report

    before = datetime.now(UTC).replace(microsecond=0)
    report = build_report("sample", [])
    created = str(report["created_at"])
    parsed = datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert before <= parsed <= datetime.now(UTC)


def test_report_preserves_finding_suggestion() -> None:
    """Serialize an explicit suggestion alongside legacy findings with null suggestions."""
    from pipeline_init.report import build_report

    candidate = "assets/tree_v001.png"
    finding = cast(Any, Finding)("PI-N001", "error", "assets/Tree_v001.png", "case", candidate)
    legacy = Finding("PI-P001", "error", "assets/bad.txt", "extension")
    report = build_report("sample", [finding, legacy])
    assert report["findings"] == [
        dict(vars(finding), suggestion=candidate, baselined=False),
        dict(vars(legacy), suggestion=None, baselined=False),
    ]


@pytest.mark.parametrize("errors", [0, 2])
def test_report_counts_warning_severity(errors: int) -> None:
    """Count review warnings independently while preserving rule IDs and severities."""
    from pipeline_init.report import build_report

    findings = [Finding("PI-X001", "error", "pipeline-exceptions.toml", "incomplete")] * errors
    findings += [Finding("PI-X002", "warning", "pipeline-exceptions.toml", "stale")]
    report = build_report("sample", findings, clock=lambda: datetime(2027, 3, 31, tzinfo=UTC))
    assert report["summary"] == {"error": errors, "warning": 1, "baselined": 0}
    assert report["findings"] == [dict(vars(item), baselined=False) for item in findings]


def test_report_counts_baselined_errors_separately() -> None:
    """Serialize actual baseline flags and exclude known errors from the error total."""
    from pipeline_init.report import build_report

    known = cast(Any, Finding)("PI-N001", "error", "a", "legacy", "candidate", True)
    new = Finding("PI-P001", "error", "b", "new")
    warning = Finding("PI-B001", "warning", "c", "resolved")
    report = build_report(
        "sample", [known, new, warning], clock=lambda: datetime(2027, 3, 31, tzinfo=UTC)
    )
    assert report["summary"] == {"error": 1, "warning": 1, "baselined": 1}
    assert report["findings"] == [vars(item) for item in (known, new, warning)]
