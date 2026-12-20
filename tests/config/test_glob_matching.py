"""Preserve SEC-005 glob semantics and bound adversarial segment matching costs."""

import re
import subprocess
import sys
from pathlib import Path
from time import perf_counter

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from pipeline_init.config.rulesets import Ruleset, _segment_matches, compile_glob, glob_matches

_RegexGlob = tuple[re.Pattern[str] | None, ...]


def _old_compile_exclude(pattern: str, *, anchored: bool = False) -> _RegexGlob:
    segments = pattern.split("/") if anchored or "/" in pattern else ["**", pattern]
    compiled: list[re.Pattern[str] | None] = []
    for segment in segments:
        if segment == "**":
            if not compiled or compiled[-1] is not None:
                compiled.append(None)
        else:
            text = re.escape(segment).replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
            compiled.append(re.compile(text))
    return tuple(compiled)


def _old_glob_matches(glob: _RegexGlob, parts: list[str], *, any_prefix: bool = False) -> bool:
    def expand(states: set[int]) -> set[int]:
        result = set(states)
        for state in states:
            while state < len(glob) and glob[state] is None:
                state += 1
                result.add(state)
        return result

    states = expand({0})
    for part in parts:
        following: set[int] = set()
        for state in states:
            if state < len(glob):
                matcher = glob[state]
                if matcher is None:
                    following.add(state)
                elif matcher.fullmatch(part) is not None:
                    following.add(state + 1)
        states = expand(following)
        if any_prefix and len(glob) in states:
            return True
        if not states:
            return False
    return len(glob) in states


_SEGMENT = st.text("ab.*?", min_size=1, max_size=12).filter(
    lambda segment: "**" not in segment and segment not in {".", ".."}
)
_PATTERN = st.lists(st.one_of(st.just("**"), _SEGMENT), min_size=1, max_size=8).map("/".join)
_PATH = st.lists(st.text("ab.*?", min_size=1, max_size=12), min_size=1, max_size=8).map("/".join)


@settings(max_examples=3000, deadline=None)
@given(pattern=_PATTERN, path=_PATH)
@example(pattern="a", path="b/a")
@example(pattern="a", path="b/a/b")
@example(pattern="a/b", path="a/b/a")
@example(pattern="**/**/a/**/**", path="a")
@example(pattern="**/a/**/b", path="a/a/b")
@example(pattern="**", path="")
@example(pattern="a*?b", path="ab")
def test_glob_apis_equal_old_regex_oracle(pattern: str, path: str) -> None:
    """Compare anchored, depth-independent and parent-prefix behavior on small inputs."""
    anchored = _old_compile_exclude(pattern, anchored=True)
    excluded = _old_compile_exclude(pattern)
    ruleset = Ruleset("custom", "1.0.0", (), {}, exclude=(pattern,))
    matching_path = pattern.replace("**", "a/b").replace("*", "").replace("?", "a")
    for candidate in (path, matching_path, matching_path + "/b"):
        parts = candidate.split("/")
        assert glob_matches(compile_glob(pattern), candidate) == _old_glob_matches(anchored, parts)
        assert ruleset.is_excluded(candidate) == _old_glob_matches(excluded, parts)
        assert ruleset.is_excluded_tree(candidate) == _old_glob_matches(
            excluded, parts, any_prefix=True
        )


def _measure_match(mode: str, pattern: str, path: str) -> float:
    ruleset = Ruleset("custom", "1.0.0", (), {}, exclude=(pattern,))
    compiled = compile_glob(pattern)
    durations = []
    for _ in range(3):
        started = perf_counter()
        matched = ruleset.is_excluded(path) if mode == "exclusion" else glob_matches(compiled, path)
        durations.append(perf_counter() - started)
        assert not matched
    return min(durations)


@pytest.mark.parametrize("mode", ["exclusion", "exception-glob"])
@pytest.mark.parametrize(
    ("pattern", "path"),
    [
        pytest.param("a*a*a*a*a*a*a*a*b", "a" * 250, id="eight-stars-250-name"),
        pytest.param(
            "**/a*a*a*a*a*a*a*a*b",
            "aa/" * 1282 + "a" * 250,
            id="eight-stars-4096-byte-path",
        ),
        pytest.param("a*" * 200 + "b", "a" * 255, id="200-stars-255-name"),
    ],
)
def test_adversarial_glob_under_one_second(mode: str, pattern: str, path: str) -> None:
    """Time the fastest of three matches, killing stalled regexes after eight seconds."""
    script = (
        "import runpy, sys; "
        "module = runpy.run_path(sys.argv[1]); "
        "print(module['_measure_match'](*sys.argv[2:]))"
    )
    try:
        result = subprocess.run(
            [sys.executable, "-c", script, str(Path(__file__).resolve()), mode, pattern, path],
            capture_output=True,
            text=True,
            timeout=8,
            check=True,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"{mode}: three glob matches exceeded the 8-second safety timeout")
    fastest = float(result.stdout.strip())
    assert fastest < 1.0, f"{mode}: fastest of three matches took {fastest:.3f}s"


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("?", "", False),
        ("?", "a", True),
        ("?", "ab", False),
        ("*?*?*", "a", False),
        ("*?*?*", "ab", True),
        ("*?*?*", "ab/ab", False),
        ("?" * 200 + "*", "a" * 255, True),
        ("*" * 200 + "?", "a" * 255, True),
        ("?" * 200, "a" * 199, False),
        ("?" * 200, "a" * 200, True),
        ("**/**", "a/b", True),
    ],
)
def test_only_stars_and_questions(pattern: str, path: str, expected: bool) -> None:
    """Keep empty-run, single-character, slash and consecutive-star semantics."""
    assert glob_matches(compile_glob(pattern), path) is expected
    ruleset = Ruleset("custom", "1.0.0", (), {}, exclude=(pattern,))
    excluded = _old_compile_exclude(pattern)
    assert ruleset.is_excluded(path) == _old_glob_matches(excluded, path.split("/"))
    assert ruleset.is_excluded_tree(path) == _old_glob_matches(
        excluded, path.split("/"), any_prefix=True
    )


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("caf\u00e9", "caf\u00e9", True),
        ("cafe\u0301", "cafe\u0301", True),
        ("caf\u00e9", "cafe\u0301", False),
        ("cafe\u0301", "caf\u00e9", False),
        ("caf?", "caf\u00e9", True),
        ("caf?", "cafe\u0301", False),
        ("caf??", "cafe\u0301", True),
        ("caf*", "cafe\u0301", True),
        ("\u6728?", "\u6728\U0001f333", True),
    ],
)
def test_unicode_is_matched_without_normalization(pattern: str, path: str, expected: bool) -> None:
    """Match Unicode code points literally, preserving distinct NFC and NFD spellings."""
    assert glob_matches(compile_glob(pattern), path) is expected
    ruleset = Ruleset("custom", "1.0.0", (), {}, exclude=(pattern,))
    assert ruleset.is_excluded(path) is expected
    assert ruleset.is_excluded_tree(path + "/child") is expected


@pytest.mark.parametrize(
    ("pattern", "text", "expected"),
    [
        pytest.param("a*" * 200 + "b", "a" * 4096, False, id="200-stars-4096-name"),
        pytest.param("?" * 200 + "*", "a" * 4096, True, id="200-questions-4096-name"),
        pytest.param("*" * 200 + "?", "a" * 4096, True, id="200-stars-question-4096-name"),
    ],
)
def test_large_segment_matcher(pattern: str, text: str, expected: bool) -> None:
    started = perf_counter()
    assert _segment_matches(pattern, text) is expected
    assert perf_counter() - started < 1.0
