"""Specify scoped suppression, review diagnostics, expiration and application cost."""

from datetime import date
from importlib import import_module
from time import perf_counter

import pytest

from pipeline_init.check import Finding

TODAY = date(2027, 3, 31)


def _apply(
    findings: list[Finding],
    *,
    path: str = "assets/**",
    rule: str = "PI-N001",
    reason: str = "Vendor asset",
    approver: str = "TA",
    expires: date | None = None,
    all_files: bool = False,
    copies: int = 1,
) -> list[Finding]:
    config = import_module("pipeline_init.config.exceptions")
    application = import_module("pipeline_init.exceptions")
    exceptions = [
        config.PathException(path, rule, reason, approver, expires, index + 1)
        for index in range(copies)
    ]
    result: list[Finding] = application.apply_exceptions(
        findings, exceptions, today=TODAY, all_files=all_files
    )
    return result


@pytest.mark.parametrize(
    ("pattern", "path", "matches"),
    [
        ("assets/**", "assets/vendor/deep/bad.png", True),
        ("assets/*", "assets/vendor/deep/bad.png", False),
        ("assets/*", "assets/bad.png", True),
        ("assets/vendor", "assets/vendor/bad.png", False),
        ("assets/**/bad?.png", "assets/bad1.png", True),
        ("assets/**/bad?.png", "assets/vendor/bad1.png", True),
        ("*.png", "assets/vendor/bad.png", False),
        ("*.png", "bad.png", True),
        ("assets/**", "other/bad.png", False),
        ("assets/**", "Assets/bad.png", False),
        ("assets/**/bad?.png", "assets/bad12.png", False),
    ],
)
def test_glob_scope(pattern: str, path: str, matches: bool) -> None:
    """Use exclusion wildcard semantics, anchored to the project root with full-path matching."""
    item = Finding("PI-N001", "error", path, "name")
    assert _apply([item], path=pattern) == ([] if matches else [item])


@pytest.mark.parametrize("rule", ["PI-N001", "PI-P001", "PI-C001", "PI-L001", "PI-K001"])
def test_only_selected_rule_is_removed(rule: str) -> None:
    """Keep every other rule, including review diagnostics, at an identical path."""
    rules = ["PI-N001", "PI-P001", "PI-C001", "PI-L001", "PI-K001", "PI-X001"]
    findings = [Finding(value, "error", "assets/bad.png", value) for value in rules]
    expected = sorted(
        (item for item in findings if item.rule_id != rule),
        key=lambda item: (item.path, item.rule_id),
    )
    assert _apply(findings, rule=rule) == expected


@pytest.mark.parametrize(("reason", "approver"), [("", "TA"), ("vendor", ""), (" \t", "\n")])
@pytest.mark.parametrize("expired", [False, True])
def test_incomplete_never_suppresses(reason: str, approver: str, expired: bool) -> None:
    """Keep an unreviewed violation and emit an error even when its exception expired."""
    item = Finding("PI-N001", "error", "assets/bad.png", "name")
    result = _apply(
        [item],
        reason=reason,
        approver=approver,
        all_files=True,
        expires=date(2027, 3, 30) if expired else None,
    )
    assert result == [
        item,
        Finding(
            "PI-X001",
            "error",
            "pipeline-exceptions.toml",
            "Exception 1 for 'assets/**' (PI-N001) needs a non-empty reason and approver",
        ),
    ]


@pytest.mark.parametrize("expires", [None, date(2027, 4, 1), TODAY, date(2027, 3, 30)])
def test_expiry_boundary(expires: date | None) -> None:
    """Include the expiration day and restore original findings without extra diagnostics later."""
    item = Finding("PI-N001", "error", "assets/bad.png", "name", "assets/bad_v001.png")
    expected = [item] if expires is not None and expires < TODAY else []
    assert _apply([item], expires=expires, all_files=True) == expected


@pytest.mark.parametrize("all_files", [False, True])
def test_stale_and_overlapping_exceptions(all_files: bool) -> None:
    """Count every overlapping exception as used and only warn during a complete scan."""
    item = Finding("PI-N001", "error", "assets/bad.png", "name")
    assert _apply([item], copies=2, all_files=all_files) == []
    result = _apply([], copies=2, all_files=all_files)
    assert result == (
        [
            Finding(
                "PI-X002",
                "warning",
                "pipeline-exceptions.toml",
                f"Exception {index} for 'assets/**' (PI-N001) matches no finding",
            )
            for index in (1, 2)
        ]
        if all_files
        else []
    )


def test_sort_and_preserve_inputs() -> None:
    """Remove every matching finding while keeping input data and deterministic result order."""
    findings = [Finding("PI-P001", "error", path, "extension") for path in ("z", "a")]
    findings += [Finding("PI-N001", "error", f"assets/{name}.png", "name") for name in ("b", "a")]
    original = findings.copy()
    assert _apply(findings) == [findings[1], findings[0]]
    assert findings == original


def test_ten_thousand_findings_with_fifty_exceptions() -> None:
    """Apply fifty rule-scoped patterns within two seconds in the fastest of three runs."""
    config = import_module("pipeline_init.config.exceptions")
    application = import_module("pipeline_init.exceptions")
    rules = ("PI-N001", "PI-P001", "PI-C001", "PI-L001", "PI-K001")
    findings = [
        Finding(rules[index % 5], "error", f"assets/group{index % 10}/bad{index}.png", "bad")
        for index in range(10_000)
    ]
    exceptions = [
        config.PathException(f"assets/group{group}/**", rule, "vendor", "TA", None, index + 1)
        for index, (group, rule) in enumerate(
            (group, rule) for group in range(10) for rule in rules
        )
    ]
    durations = []
    for _ in range(3):
        started = perf_counter()
        result = application.apply_exceptions(findings, exceptions, today=TODAY, all_files=False)
        durations.append(perf_counter() - started)
        assert result == []
    assert min(durations) < 2.0


@pytest.mark.parametrize(
    ("pattern", "path", "suppressed"),
    [
        ("Bad.blend", "Bad.blend", True),
        ("Bad.blend", "assets/Bad.blend", False),
        ("*.blend", "assets/sub/Bad.blend", False),
        ("**/*.blend", "assets/sub/Bad.blend", True),
        ("assets/*.blend", "assets/sub/Bad.blend", False),
    ],
)
def test_a_path_is_anchored_to_the_project_root(pattern: str, path: str, suppressed: bool) -> None:
    """A pattern without a slash must not hide the same name in other folders."""
    from datetime import date

    from pipeline_init.check import Finding
    from pipeline_init.config.exceptions import PathException
    from pipeline_init.exceptions import apply_exceptions

    finding = Finding("PI-N001", "error", path, "bad name")
    exception = PathException(pattern, "PI-N001", "Vendor", "TA", None, 1)
    result = apply_exceptions([finding], [exception], today=date(2027, 1, 1), all_files=False)
    assert (result == []) is suppressed
