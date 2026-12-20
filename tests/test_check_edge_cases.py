"""Specify exclusion traversal and safe rename suggestions at path-checking boundaries."""

from collections.abc import Iterator
from importlib import import_module

import pytest

from pipeline_init.config.rulesets import load_bundled_ruleset
from test_check import _check


def test_excluded_paths_do_not_stop_checking_later_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    """Continue checking later paths after encountering an excluded path."""
    ruleset = load_bundled_ruleset("generic")
    excluded = "assets/backup/tree_v001.fbx"
    bad = "assets/Bad.fbx"
    assert ruleset.is_excluded(excluded)
    iterations: list[str] = []

    class ExcludedFirstSet(set[str]):
        def __iter__(self) -> Iterator[str]:
            iterations.append("iterated")
            return iter(sorted(super().__iter__(), key=lambda path: (path != excluded, path)))

    # Both check passes build sets, so fix their iteration order to visit the exclusion first.
    monkeypatch.setattr(
        import_module("pipeline_init.check"), "set", ExcludedFirstSet, raising=False
    )
    findings = _check(ruleset, [excluded, bad])
    # Fail loudly if the code stops building sets by name, because the ordering hook is then dead.
    assert iterations
    assert [item.path for item in findings if item.rule_id == "PI-N001"] == [bad]


def test_suggestion_pads_version_when_first_candidate_equals_path() -> None:
    """Try version padding when normalization leaves the original path unchanged."""
    findings = _check(load_bundled_ruleset("generic"), ["assets/tree_v1.fbx"])
    assert findings[0].suggestion == "assets/tree_v001.fbx"


def test_two_bad_names_never_share_one_suggestion() -> None:
    """Suppress a rename suggestion when two invalid paths would share its destination."""
    ruleset = load_bundled_ruleset("generic")
    assert _check(ruleset, ["assets/tree v001.fbx"])[0].suggestion == "assets/tree_v001.fbx"
    findings = _check(ruleset, ["assets/tree v001.fbx", "assets/tree@v001.fbx"])
    assert [item.suggestion for item in findings] == [None, None]
