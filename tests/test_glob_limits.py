"""Bound glob configuration and matching costs without suppressing length findings."""

import io
import json
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from time import perf_counter

import pytest

from config.test_exceptions import VALID as VALID_EXCEPTION
from config.test_rulesets import VALID as VALID_RULESET
from pipeline_init.check import check_paths
from pipeline_init.cli import main
from pipeline_init.config.exceptions import load_exceptions
from pipeline_init.config.project import ConfigError
from pipeline_init.config.rulesets import (
    Ruleset,
    RulesetError,
    compile_glob,
    glob_matches,
    glob_validation_reason,
    load_bundled_ruleset,
    load_ruleset,
)
from pipeline_init.init import render_config
from test_cli_check import project as project


@pytest.mark.parametrize("character", ["a", "あ"])
@pytest.mark.parametrize("length", [1024, 1025])
def test_exclude_glob_length(tmp_path: Path, character: str, length: int) -> None:
    """Validate exclude character counts through the existing TOML loading path."""
    pattern = character * length
    path = tmp_path / "ruleset.toml"
    path.write_text(f"exclude = {json.dumps([pattern])}\n" + VALID_RULESET, encoding="utf-8")
    if length == 1024:
        assert load_ruleset(path).exclude == (pattern,)
    else:
        with pytest.raises(RulesetError) as error:
            load_ruleset(path)
        assert error.value.source == str(path)
        assert error.value.location == "exclude"
        assert error.value.reason == "exclude[0]: glob pattern must not exceed 1024 characters"


@pytest.mark.parametrize("character", ["a", "あ"])
@pytest.mark.parametrize("length", [1024, 1025])
def test_exception_glob_length(tmp_path: Path, character: str, length: int) -> None:
    """Validate exception character counts with the existing configuration error shape."""
    pattern = character * length
    path = tmp_path / "pipeline-exceptions.toml"
    path.write_text(
        VALID_EXCEPTION.replace('"assets/vendor/**"', json.dumps(pattern)), encoding="utf-8"
    )
    if length == 1024:
        assert load_exceptions(path)[0].path == pattern
    else:
        with pytest.raises(ConfigError) as error:
            load_exceptions(path)
        assert error.value.source == str(path)
        assert error.value.location == "exception[1].path"
        assert "glob pattern must not exceed 1024 characters" in error.value.reason


def test_glob_length_checked_before_syntax() -> None:
    """Reject an oversized pattern before checking its leading slash or empty segments."""
    assert glob_validation_reason("/" * 1025) == "glob pattern must not exceed 1024 characters"


@pytest.fixture(params=["glob", "exclude", "tree"])
def entry(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture
def matches(entry: str) -> Callable[[str], bool]:
    """Exercise every public matching entry point with an all-paths glob."""
    ruleset = Ruleset("test", "1.0.0", (), {}, exclude=("**",))

    def match_glob(path: str) -> bool:
        return glob_matches(compile_glob("**"), path)

    matchers = {
        "glob": match_glob,
        "exclude": ruleset.is_excluded,
        "tree": ruleset.is_excluded_tree,
    }
    return matchers[entry]


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        pytest.param("a" * 255, True, id="segment-255"),
        pytest.param("a" * 256, False, id="segment-256"),
        pytest.param("あ" * 85, True, id="segment-255-utf8"),
        pytest.param("あ" * 86, False, id="segment-258-utf8"),
        pytest.param("/".join(["a" * 255] * 15 + ["a" * 254, "a"]), True, id="path-4096"),
        pytest.param("/".join(["a" * 255] * 15 + ["a" * 254, "aa"]), False, id="path-4097"),
        pytest.param(
            "/".join(["あ" * 85] * 15 + ["あ" * 84 + "aa", "a"]),
            True,
            id="path-4096-utf8",
        ),
        pytest.param(
            "/".join(["あ" * 85] * 15 + ["あ" * 84 + "aa", "aa"]),
            False,
            id="path-4097-utf8",
        ),
    ],
)
def test_glob_path_limits(
    matches: Callable[[str], bool], path: str, expected: bool, entry: str
) -> None:
    """Count total path and individual segment lengths in UTF-8 bytes at all entries."""
    if entry == "tree" and "/" in path:
        expected = True
    assert matches(path) is expected


@pytest.mark.parametrize("surrogate", ["\ud800", "\udcff"])
def test_glob_surrogate_paths(matches: Callable[[str], bool], surrogate: str) -> None:
    """Preserve matching of surrogate input so existing check diagnostics remain available."""
    assert matches(f"bad{surrogate}.txt")


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("backup", "backup/" + "a" * 256, True),
        ("backup", "backup/x/" + "a" * 256 + "/f.txt", True),
        ("backup", "backup/" + "x/" * 3000, True),
        ("backup/x", "backup/x/" + "a" * 256, True),
        ("backup/y", "backup/x/" + "a" * 256, False),
        ("**", "a" * 256 + "/backup", False),
        ("backup", "a" * 256 + "/backup", False),
        ("a*", "x/" + "a" * 256, False),
        ("backup", "x/" + "a" * 256 + "/backup", False),
        ("backup", "/".join(["a" * 255] * 16 + ["backup"]), False),
        ("backup", "/".join(["backup"] + ["a" * 255] * 16), True),
        ("**/aa", "/".join(["a" * 255] * 15 + ["a" * 254, "aa"]), False),
        ("**/a", "/".join(["x" * 255] * 15 + ["x" * 254, "a"]), True),
        ("あ", "あ/" + "あ" * 86 + "/backup", True),
    ],
)
def test_excluded_tree_uses_bounded_leading_segments(
    pattern: str, path: str, expected: bool
) -> None:
    ruleset = Ruleset("test", "1.0.0", (), {}, exclude=(pattern,))
    assert ruleset.is_excluded_tree(path) is expected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("\udce9" * 90, True),
        ("\udce9" * 255, True),
        ("\udce9" * 256, False),
        ("a" * 252 + "\ud800", True),
        ("a" * 253 + "\ud800", False),
    ],
)
def test_glob_surrogate_byte_limits(
    matches: Callable[[str], bool], path: str, expected: bool
) -> None:
    assert matches(path) is expected


@pytest.mark.parametrize(
    "path",
    ["backup/" + "a" * 256, "backup/x/" + "a" * 256 + "/f.txt"],
)
def test_check_keeps_excluded_parent_for_oversized_descendants(path: str) -> None:
    ruleset = replace(load_bundled_ruleset("generic"), exclude=("backup",))
    assert check_paths(ruleset, [path]) == []


@pytest.mark.parametrize("entry", ["glob", "exclude"])
def test_oversized_path_matching_stays_fast(entry: str) -> None:
    """Reject before matching a crafted pair that otherwise takes seconds."""
    pattern = "*" + "a" * 1000 + "?b*zz"
    compiled = compile_glob(pattern)
    ruleset = Ruleset("test", "1.0.0", (), {}, exclude=(pattern,))
    path = "a" * 16000
    started = perf_counter()
    result = glob_matches(compiled, path) if entry == "glob" else ruleset.is_excluded(path)
    elapsed = perf_counter() - started
    assert not result
    assert elapsed < 1.0


def test_stdin_oversized_path_is_reported(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Keep a 20000-character stdin path visible to PI-L001 despite exclusions and exceptions."""
    ruleset_path = project / "ruleset.toml"
    ruleset_path.write_text('exclude = ["**"]\n' + VALID_RULESET, encoding="utf-8")
    (project / "pipeline.toml").write_text(
        render_config("sample", load_ruleset(ruleset_path), [], "ruleset.toml"), encoding="utf-8"
    )
    (project / "pipeline-exceptions.toml").write_text(
        VALID_EXCEPTION.replace("assets/vendor/**", "**").replace("PI-N001", "PI-L001"),
        encoding="utf-8",
    )
    path = "a" * 20000
    monkeypatch.setattr(sys, "stdin", io.StringIO(path + "\n"))
    started = perf_counter()
    code = main(["--format", "json", "check", "--stdin"])
    elapsed = perf_counter() - started
    report = json.loads(capsys.readouterr().out)
    assert code == 1
    assert [(item["path"], item["rule_id"]) for item in report["result"]["findings"]] == [
        (path, "PI-L001")
    ]
    assert elapsed < 1.0
