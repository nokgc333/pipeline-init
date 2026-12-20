"""Preserve tree exclusion semantics while bounding incremental traversal costs."""

from pathlib import Path
from time import perf_counter
from typing import cast

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from pipeline_init.config.rulesets import Ruleset
from pipeline_init.scan import scan_project

_SEGMENT = st.text("ab*?", min_size=1, max_size=6).filter(lambda part: "**" not in part)
_PATTERN = st.lists(st.one_of(st.just("**"), _SEGMENT), min_size=1, max_size=8).map("/".join)
_NAME = st.one_of(
    st.text("ab木é", min_size=1, max_size=6),
    st.sampled_from(["a" * 256, "木" * 86]),
)


@settings(max_examples=3000, deadline=None, derandomize=True)
@given(patterns=st.lists(_PATTERN, max_size=4), parts=st.lists(_NAME, min_size=1, max_size=8))
@example(patterns=["**"], parts=["a"])
@example(patterns=["a/b"], parts=["a", "b", "c"])
@example(patterns=["a/b"], parts=["x", "b"])
def test_incremental_matches_every_prefix(patterns: list[str], parts: list[str]) -> None:
    """Compare each prefix with the public API until an excluded parent prunes traversal."""
    ruleset = Ruleset("test", "1.0.0", (), {}, exclude=tuple(patterns))
    state = ruleset.tree_exclusion()
    prefix: list[str] = []
    for part in parts:
        prefix.append(part)
        excluded, state = state.child(part)
        assert excluded == ruleset.is_excluded_tree("/".join(prefix))
        if excluded:
            break


@pytest.mark.parametrize("name", ["a" * 256, "木" * 86, "\udce9" * 256, "a" * 253 + "\ud800"])
def test_oversized_segment_ends_run(name: str) -> None:
    """Never resume matching after an oversized segment, even for an excluded descendant."""
    state = Ruleset("test", "1.0.0", (), {}, exclude=("backup",)).tree_exclusion()
    excluded, state = state.child("keep")
    assert not excluded
    excluded, dead = state.child(name)
    assert not excluded
    assert dead.child("backup") == (False, dead)
    assert dead.child(name)[1] is dead


@pytest.mark.parametrize("last, expected", [("a", True), ("aa", False)])
@pytest.mark.parametrize("name", ["x" * 255, "木" * 85])
def test_total_byte_limit(last: str, expected: bool, name: str) -> None:
    """Include separators and multibyte names when crossing the 4096-byte boundary."""
    ruleset = Ruleset("test", "1.0.0", (), {}, exclude=("**/a*",))
    state = ruleset.tree_exclusion()
    parts = [name] * 15 + ["x" * 254]
    for part in parts:
        excluded, state = state.child(part)
        assert not excluded
    excluded, state = state.child(last)
    assert excluded is expected
    assert excluded == ruleset.is_excluded_tree("/".join([*parts, last]))
    if not excluded:
        assert state.child("a") == (False, state)


@pytest.mark.parametrize("name", ["木é", "\udce9" * 255, "a" * 252 + "\ud800"])
def test_unicode_and_surrogate_names(name: str) -> None:
    """Count escaped bytes and lone surrogates using the existing encoding fallback."""
    ruleset = Ruleset("test", "1.0.0", (), {}, exclude=(name,))
    excluded, _ = ruleset.tree_exclusion().child(name)
    assert excluded == ruleset.is_excluded_tree(name)
    assert excluded


def test_excluded_parent_and_independent_siblings() -> None:
    """Prune a matching parent and retain the original state for its siblings."""
    ruleset = Ruleset("test", "1.0.0", (), {}, exclude=("a/b", "backup"))
    root = ruleset.tree_exclusion()
    excluded, state = root.child("a")
    assert not excluded
    assert state.child("b")[0]
    assert not root.child("b")[0]
    assert root.child("backup")[0]
    assert ruleset.is_excluded_tree("backup/child")


def test_empty_and_dead_states_stay_cheap() -> None:
    """Avoid byte encoding and matching after every pattern state has become empty."""
    state = Ruleset("test", "1.0.0", (), {}, exclude=("a/b",)).tree_exclusion()
    excluded, dead = state.child("x")
    assert not excluded
    started = perf_counter()
    for _ in range(460):
        excluded, following = dead.child("a" * 100000)
        assert not excluded
        assert following is dead
    assert perf_counter() - started < 0.5
    empty = Ruleset("test", "1.0.0", (), {}).tree_exclusion()
    assert not empty.child("a")[0]


def test_scan_exclusions_preserve_results(tmp_path: Path) -> None:
    """Keep sorted files while pruning hidden folders and all supported exclusion shapes."""
    names = ["a/keep/f.txt", "a/backup/f.txt", "b/drop/f.txt", ".hidden/f.txt", "z.txt"]
    for name in names:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    ruleset = Ruleset("test", "1.0.0", (), {}, exclude=("backup", "b/*"))
    assert scan_project(tmp_path, ruleset) == ["a/keep/f.txt", "z.txt"]


def test_deep_scan_keeps_results(tmp_path: Path) -> None:
    """Scan a deep real chain with a long pattern; timing is guarded by the pure-matching test."""
    current = tmp_path
    try:
        for _ in range(200):
            current /= "a"
            current.mkdir()
        (current / "f.txt").touch()
    except OSError as error:
        pytest.skip(f"deep directory chain unavailable: {error}")
    ruleset = Ruleset("test", "1.0.0", (), {}, exclude=("**/" + "?/" * 120 + "q",))
    assert scan_project(tmp_path, ruleset) == ["a/" * 200 + "f.txt"]


@pytest.mark.parametrize("segments", [120, 510])
def test_incremental_460_steps_under_half_second(segments: int) -> None:
    """Bound pure matching work independently of filesystem speed."""
    ruleset = Ruleset("test", "1.0.0", (), {}, exclude=("**/" + "?/" * segments + "q",))
    state = ruleset.tree_exclusion()
    started = perf_counter()
    for _ in range(460):
        excluded, state = state.child("a")
        assert not excluded
    assert perf_counter() - started < 0.5


@pytest.mark.parametrize(
    "parts",
    [
        ["\udce9" * 90, "\ud800"],
        ["\ud800", "\udce9" * 90],
        ["\udce9", "\ud800", "end"],
        ["\udce9" * 85] * 16 + ["\ud800", "end"],
    ],
)
def test_surrogate_counting_matches_is_excluded_tree(parts: list[str]) -> None:
    """Count each name on its own, exactly as is_excluded_tree does, when surrogate kinds mix."""
    ruleset = Ruleset("test", "1.0.0", (), {}, exclude=(parts[-1],))
    state = ruleset.tree_exclusion()
    for index, part in enumerate(parts):
        excluded, state = state.child(part)
        assert excluded == ruleset.is_excluded_tree("/".join(parts[: index + 1]))
        if excluded:
            break


def test_mixed_surrogates_are_counted_per_name() -> None:
    """Count undecodable-byte names as one byte each even if another name has a lone surrogate."""
    ruleset = Ruleset("test", "1.0.0", (), {}, exclude=("end",))
    # The first name is 200 bytes as undecodable bytes (one each) but would be 600 bytes if the
    # whole path were counted in the mode that the lone surrogate "\ud800" requires.
    path = "\udce9" * 200 + "/\ud800/end"
    assert ruleset.is_excluded(path)
    assert ruleset.is_excluded_tree(path)


def test_scan_accepts_a_string_root(tmp_path: Path) -> None:
    """Accept a str root at runtime although the annotation says Path."""
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "f.txt").touch()
    ruleset = Ruleset("test", "1.0.0", (), {}, exclude=())
    assert scan_project(cast(Path, str(tmp_path)), ruleset) == ["a/f.txt"]
