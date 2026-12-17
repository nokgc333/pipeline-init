"""Mark known findings and report resolved baseline entries."""

from collections.abc import Sequence
from dataclasses import replace

from pipeline_init.check import Finding
from pipeline_init.config.baseline import BASELINABLE_RULE_IDS, BaselineEntry


def apply_baseline(
    findings: Sequence[Finding], baseline: Sequence[BaselineEntry], *, all_files: bool
) -> list[Finding]:
    """Match literal path/rule pairs after exceptions, warning on full-scan stale entries."""
    pairs = {(item.path, item.rule_id) for item in baseline if item.rule_id in BASELINABLE_RULE_IDS}
    found = {(item.path, item.rule_id) for item in findings}
    result = [
        replace(item, baselined=True) if (item.path, item.rule_id) in pairs else item
        for item in findings
    ]
    if all_files:
        result.extend(
            Finding(
                "PI-B001",
                "warning",
                path,
                f"Baseline entry for {rule} no longer matches; run --write-baseline to remove it",
            )
            for path, rule in sorted(pairs - found)
        )
    return sorted(result, key=lambda item: (item.path, item.rule_id))
