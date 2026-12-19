"""Apply reviewed exceptions without hiding unrelated findings."""

from collections.abc import Sequence
from datetime import date

from pipeline_init.check import Finding
from pipeline_init.config.exceptions import EXCEPTIONS_FILENAME, PathException
from pipeline_init.config.rulesets import compile_glob, glob_matches
from pipeline_init.messages import msg


def apply_exceptions(
    findings: Sequence[Finding],
    exceptions: Sequence[PathException],
    *,
    today: date,
    all_files: bool,
) -> list[Finding]:
    """Suppress active matches and report incomplete or, in full scans, stale entries."""
    active: dict[str, list[PathException]] = {}
    result = []
    for item in exceptions:
        if not item.reason.strip() or not item.approver.strip():
            result.append(
                Finding(
                    "PI-X001",
                    "error",
                    EXCEPTIONS_FILENAME,
                    msg(
                        "exceptions.incomplete",
                        index=item.index,
                        path=repr(item.path),
                        rule=item.rule,
                    ),
                )
            )
        elif item.expires is None or today <= item.expires:
            active.setdefault(item.rule, []).append(item)
    patterns = {
        rule: [(item, compile_glob(item.path)) for item in entries]
        for rule, entries in active.items()
    }
    used: set[PathException] = set()
    for finding in findings:
        matched = False
        for item, pattern in patterns.get(finding.rule_id, []):
            if glob_matches(pattern, finding.path):
                used.add(item)
                matched = True
        if not matched:
            result.append(finding)
    if all_files:
        for entries in active.values():
            for item in entries:
                if item not in used:
                    result.append(
                        Finding(
                            "PI-X002",
                            "warning",
                            EXCEPTIONS_FILENAME,
                            msg(
                                "exceptions.unused",
                                index=item.index,
                                path=repr(item.path),
                                rule=item.rule,
                            ),
                        )
                    )
    return sorted(result, key=lambda finding: (finding.path, finding.rule_id))
