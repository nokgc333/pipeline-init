"""Specify pure path checking without reading files or file contents."""

from collections.abc import Iterable
from dataclasses import FrozenInstanceError, is_dataclass, replace
from time import perf_counter
from typing import TYPE_CHECKING, Any, cast

import pytest

from pipeline_init.config.names import NameMismatchError
from pipeline_init.config.rulesets import Ruleset, RulesetError, load_bundled_ruleset

if TYPE_CHECKING:
    from pipeline_init.check import Finding


def _check(ruleset: Ruleset, paths: Iterable[str]) -> list["Finding"]:
    from pipeline_init.check import check_paths

    return check_paths(ruleset, paths)


def test_finding_is_a_frozen_value() -> None:
    """Expose the four fields as an immutable dataclass with value equality."""
    from pipeline_init.check import Finding

    finding = Finding("PI-P001", "error", "assets/bad.txt", "message")
    assert is_dataclass(finding)
    assert (finding.rule_id, finding.severity, finding.path, finding.message) == (
        "PI-P001",
        "error",
        "assets/bad.txt",
        "message",
    )
    assert finding == Finding("PI-P001", "error", "assets/bad.txt", "message")
    with pytest.raises(FrozenInstanceError):
        cast(Any, finding).message = "changed"


@pytest.mark.parametrize(
    "ruleset_name, paths",
    [
        ("game-ue", ["assets/props/chair_model_v003.blend", "exports/chair_model_v003.fbx"]),
        ("generic", ["assets/tree_v001.png", "exports/tree_v001.usd"]),
    ],
)
def test_valid_paths(ruleset_name: str, paths: list[str]) -> None:
    """Accept names and extensions allowed by each bundled ruleset."""
    assert _check(load_bundled_ruleset(ruleset_name), paths) == []


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/assets/file",
        "assets\\file",
        ".",
        "..",
        "./file",
        "../file",
        "assets/./file",
        "assets/../file",
        "assets//file",
        "assets/",
        "assets/.",
        "assets/..",
        ".hidden//file",
        "docs/../file",
    ],
)
def test_invalid_path_names_the_input(path: str) -> None:
    """Reject malformed paths even when their contents would otherwise be skipped."""
    with pytest.raises(ValueError) as error:
        _check(load_bundled_ruleset("game-ue"), [path])
    assert path in str(error.value)
    if not path:
        assert "''" in str(error.value) or '""' in str(error.value)


def test_invalid_path_is_validated_before_exclusion() -> None:
    """A catch-all exclusion cannot hide caller errors."""
    ruleset = replace(load_bundled_ruleset("game-ue"), exclude=("**",))
    with pytest.raises(ValueError, match="assets//file"):
        _check(ruleset, ["assets//file"])


@pytest.mark.parametrize(
    "pattern, path",
    [
        ("**/backup/**", "assets/props/backup/bad.txt"),
        ("**/backup/**", "assets/props/backup/deep/bad.txt"),
        ("*.blend1", "assets/props/bad.blend1"),
        ("backup", "assets/props/backup/deep/bad.txt"),
        ("assets/props", "assets/props/deep/bad.txt"),
        ("assets", "assets/props/bad.txt"),
        ("assets/props/bad.txt", "assets/props/bad.txt"),
    ],
)
def test_exclusion_checks_file_and_all_parent_prefixes(pattern: str, path: str) -> None:
    """Skip matching files and descendants of matching folder prefixes."""
    ruleset = replace(load_bundled_ruleset("game-ue"), exclude=(pattern,))
    assert _check(ruleset, [path]) == []


@pytest.mark.parametrize(
    "path",
    [
        ".hidden/assets/props/bad.txt",
        "assets/.hidden/bad.txt",
        "assets/props/.hidden/deep/bad.txt",
        "assets/props/.bad.txt",
        "pipeline.toml",
        "README",
        "bad.txt",
        "docs/bad.txt",
        "docs/assets/props/bad.txt",
        "assets/propsx/bad.txt",
    ],
)
def test_hidden_project_and_unruled_paths_are_skipped(path: str) -> None:
    """Leave hidden paths, the project config, root files and free folders unchecked."""
    assert _check(load_bundled_ruleset("game-ue"), [path]) == []


@pytest.mark.parametrize(
    "path",
    [
        "assets/props/Backup/bad.txt",
        "assets/props/backups/bad.txt",
        "assets/props/not.hidden/bad.txt",
        "assets/props/pipeline.toml",
    ],
)
def test_skip_rules_do_not_hide_other_files(path: str) -> None:
    """Keep exclusion matching case-sensitive and the project filename root-specific."""
    assert {finding.rule_id for finding in _check(load_bundled_ruleset("game-ue"), [path])} == {
        "PI-N001",
        "PI-P001",
    }


def test_extension_finding_message() -> None:
    """Report placement independently when the name follows its template."""
    findings = _check(load_bundled_ruleset("game-ue"), ["assets/props/chair_model_v003.png"])
    assert len(findings) == 1
    finding = findings[0]
    assert (finding.rule_id, finding.severity, finding.path) == (
        "PI-P001",
        "error",
        "assets/props/chair_model_v003.png",
    )
    assert finding.message == (
        "Extension 'png' is not allowed in assets/props (allowed: blend, hip, fbx, usd, abc)"
    )


@pytest.mark.parametrize(
    "name, placement_error",
    [
        ("chair_model_v003.blend", False),
        ("chair_model_v003.BLEND", True),
        ("chair_model_v003", True),
        ("chair_model_v003.", True),
        ("chair_model_v003.png.blend", False),
        ("chair_model_v003.blend.png", True),
    ],
)
def test_extension_uses_last_dot_and_exact_case(name: str, placement_error: bool) -> None:
    """Treat an absent or empty extension as disallowed and use the last suffix."""
    findings = _check(load_bundled_ruleset("game-ue"), [f"assets/props/{name}"])
    assert any(finding.rule_id == "PI-P001" for finding in findings) is placement_error


def test_nested_placement_uses_the_deepest_rule() -> None:
    """Use the containing folder's effective placement rule, including overrides."""
    ruleset = replace(
        load_bundled_ruleset("game-ue"),
        placement={
            "assets": ("blend",),
            "assets/props": ("png",),
        },
    )
    findings = _check(
        ruleset,
        [
            "assets/props/deep/chair_model_v003.blend",
            "assets/props/deep/chair_model_v003.png",
        ],
    )
    assert [(finding.path, finding.rule_id) for finding in findings] == [
        ("assets/props/deep/chair_model_v003.blend", "PI-P001")
    ]


@pytest.mark.parametrize(
    "name",
    [
        "Chair_model_v003.blend",
        "chair_light_v003.blend",
        "chair_model_v03.blend",
    ],
)
def test_naming_finding_preserves_template_and_reason(name: str) -> None:
    """Turn the existing template parser's mismatch into a naming finding."""
    ruleset = load_bundled_ruleset("game-ue")
    rule = ruleset.templates["file"]
    with pytest.raises(NameMismatchError) as error:
        rule.parse(name)
    findings = _check(ruleset, [f"assets/props/{name}"])
    assert len(findings) == 1
    finding = findings[0]
    assert (finding.rule_id, finding.severity, finding.path) == (
        "PI-N001",
        "error",
        f"assets/props/{name}",
    )
    assert finding.message == (
        f"File name does not match the template {rule.template.source}: {error.value}"
    )


def test_both_findings_are_sorted_and_duplicate_paths_are_reported_once() -> None:
    """Return deterministic results from a single-use iterable with repeated input."""
    paths = ["assets/props/z.txt", "assets/props/a.txt", "assets/props/z.txt"]
    findings = _check(load_bundled_ruleset("game-ue"), (path for path in paths))
    assert [(finding.path, finding.rule_id) for finding in findings] == [
        ("assets/props/a.txt", "PI-N001"),
        ("assets/props/a.txt", "PI-P001"),
        ("assets/props/z.txt", "PI-N001"),
        ("assets/props/z.txt", "PI-P001"),
    ]
    assert all(finding.severity == "error" for finding in findings)


@pytest.mark.parametrize("paths", [[], ["docs/readme.txt"], ["assets/props/bad.txt"]])
def test_missing_file_template_is_a_ruleset_error(paths: list[str]) -> None:
    """Reject a ruleset without its required file template with a source location."""
    ruleset = replace(load_bundled_ruleset("game-ue"), templates={})
    with pytest.raises(RulesetError) as error:
        _check(ruleset, paths)
    assert error.value.source == ruleset.name
    assert error.value.location == "templates.file"


def test_empty_input() -> None:
    """Return an empty list for an empty iterable and a valid ruleset."""
    assert _check(load_bundled_ruleset("game-ue"), iter(())) == []


def test_generic_checks_naming_in_placement_folders() -> None:
    """Apply the generic template in assets and exports, including nested folders."""
    findings = _check(
        load_bundled_ruleset("generic"),
        [
            "assets/bad.png",
            "exports/nested/bad.fbx",
            "docs/bad.txt",
        ],
    )
    assert [(finding.path, finding.rule_id) for finding in findings] == [
        ("assets/bad.png", "PI-N001"),
        ("exports/nested/bad.fbx", "PI-N001"),
    ]


def test_check_ten_thousand_paths_within_two_seconds() -> None:
    """Check 10,000 distinct files in under two seconds on the fastest of three runs."""
    ruleset = load_bundled_ruleset("game-ue")
    paths = [f"assets/props/chair{i}_model_v003.png" for i in range(10_000)]
    durations = []
    for _ in range(3):
        started = perf_counter()
        findings = _check(ruleset, paths)
        durations.append(perf_counter() - started)
        assert len(findings) == len(paths)
        assert all(finding.rule_id == "PI-P001" for finding in findings)
    assert min(durations) < 2.0


def test_single_string_is_rejected() -> None:
    from pipeline_init.check import check_paths

    with pytest.raises(TypeError, match="not a single string"):
        check_paths(load_bundled_ruleset("generic"), "assets")


def test_nested_tree_stays_within_the_budget() -> None:
    from pipeline_init.check import check_paths

    folder = "assets/" + "/".join(f"level{index}" for index in range(10))
    paths = [f"{folder}/name{index}_v001.png" for index in range(10_000)]
    ruleset = load_bundled_ruleset("generic")
    durations: list[float] = []
    for _ in range(3):
        started = perf_counter()
        assert check_paths(ruleset, paths) == []
        durations.append(perf_counter() - started)
    assert min(durations) < 2.0


def test_very_deep_path_stays_linear() -> None:
    # A quadratic walk over 2,000 segments took seconds; a single pass takes milliseconds.
    from pipeline_init.check import check_paths

    path = "assets/" + "a/" * 2000 + "name_v001.png"
    ruleset = load_bundled_ruleset("generic")
    started = perf_counter()
    assert check_paths(ruleset, [path]) == []
    assert perf_counter() - started < 2.0
