"""Build versioned reports from naming and placement findings."""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from pipeline_init import __version__
from pipeline_init.check import Finding


def build_report(
    project: str,
    findings: Sequence[Finding],
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, object]:
    """Build an IF-003 report with a UTC timestamp from the supplied clock."""
    return {
        "format": "pipeline-report",
        "version": "1.0",
        "tool": "pipeline-init",
        "tool_version": __version__,
        "project": project,
        "created_at": clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": {
            "error": sum(item.severity == "error" for item in findings),
            "warning": sum(item.severity == "warning" for item in findings),
            "baselined": 0,
        },
        "findings": [
            dict(vars(item), suggestion=item.suggestion, baselined=False) for item in findings
        ],
    }
