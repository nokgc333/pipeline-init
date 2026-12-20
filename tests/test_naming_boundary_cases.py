"""Specify naming boundaries, case collisions and portable project initialization."""

from collections.abc import Iterable
from importlib.resources import files
from pathlib import Path

import pytest

from pipeline_init.api import load
from pipeline_init.bump import _next_name
from pipeline_init.check import _case_findings, _summarize
from pipeline_init.config.names import NameMismatchError
from pipeline_init.config.rulesets import RulesetError, load_bundled_ruleset, parse_ruleset
from pipeline_init.config.templates import TemplateError, parse_template
from pipeline_init.config.tokens import Token, TokenKind
from pipeline_init.errors import AdapterError, ConflictError
from pipeline_init.init import init_project
from pipeline_init.registry import _validate_path, load_adapter
from test_check import _check

FAIL_TWO_DIGITS = """[ruleset]
name = "boundary"
version = "1.0.0"
[tokens.asset]
kind = "name"
[tokens.version]
kind = "version"
width = 2
overflow = "fail"
[tokens.ext]
kind = "name"
[templates]
file = "{asset}_v{version}.{ext}"
"""


def _next(siblings: Iterable[str], current: str) -> tuple[str, int]:
    """Choose the next name under a two-digit version limit."""
    rule = parse_ruleset(FAIL_TWO_DIGITS).templates["file"]
    token = next(token for token in rule.tokens if token.kind is TokenKind.VERSION)
    return _next_name(rule, token, rule.parse(current), siblings)


def test_bump_ignores_unrelated_siblings_before_a_higher_version() -> None:
    """Skip unrelated siblings and still select a version above later matching names."""
    assert _next(["notes.txt", "a_v05.ma"], "a_v01.ma") == ("a_v06.ma", 6)


def test_bump_uses_last_free_number_before_overflow() -> None:
    """Allow the final two-digit version and reject the next increment."""
    assert _next([], "a_v98.ma") == ("a_v99.ma", 99)
    with pytest.raises(NameMismatchError):
        _next([], "a_v99.ma")


def test_width_one_is_valid() -> None:
    """Accept a version width of one while rejecting zero."""
    assert Token("n", TokenKind.VERSION, width=1).width == 1
    with pytest.raises(ValueError):
        Token("n", TokenKind.VERSION, width=0)


def test_case_findings_do_not_confuse_folders_with_root() -> None:
    """Keep nested folder nodes distinct from the root when checking case collisions."""
    assert _case_findings(["a/b/c", "C"]) == []
    # Node ids must not collide with the root whichever way they are numbered.
    assert _case_findings(["a/c", "C"]) == []


def test_summarize_boundaries() -> None:
    """List up to five quoted names and count only names beyond that limit."""
    five = list("abcde")
    assert _summarize(five) == "'a', 'b', 'c', 'd', 'e'"
    assert _summarize(five[:2]) == "'a', 'b'"
    six = _summarize(list("abcdef"))
    assert six == "'a', 'b', 'c', 'd', 'e' and 1 more"
    assert "'f'" not in six


def test_case_message_lists_every_colliding_level() -> None:
    """Include every colliding folder level in the path's case-collision message."""
    ruleset = load_bundled_ruleset("generic")
    paths = ["assets/Dir/Sub/a_v001.fbx", "assets/dir/sub/a_v001.fbx"]
    assert all(not ruleset.is_excluded(path) for path in paths)
    findings = _check(ruleset, paths)
    collisions = [
        finding for finding in findings if finding.rule_id == "PI-K001" and finding.path == paths[0]
    ]
    assert len(collisions) == 1
    assert "'Dir'" in collisions[0].message
    assert "'Sub'" in collisions[0].message


def test_explicit_ruleset_file_error_is_not_blamed_on_project_file(tmp_path: Path) -> None:
    """Attribute a missing explicit ruleset to its file even with a recorded ruleset file."""
    custom = tmp_path / "custom.toml"
    text = files("pipeline_init.rulesets").joinpath("generic.toml").read_text(encoding="utf-8")
    custom.write_text(text, encoding="utf-8")
    root = tmp_path / "project"
    init_project(root, "sample", str(custom), [])
    assert load(root).config.ruleset_file is not None
    missing = tmp_path / "missing.toml"
    assert not missing.exists()
    with pytest.raises(RulesetError) as raised:
        load(root, ruleset=str(missing))
    assert raised.value.location == "file"


def test_init_detects_case_clash_with_adapter_top_folder(tmp_path: Path) -> None:
    """Reject a deep layout folder whose top component clashes with an adapter folder."""
    assert "houdini" in {
        folder.split("/")[0] for folder in load_adapter("houdini").default_folders()
    }
    rules = tmp_path / "rules.toml"
    rules.write_text(
        '[ruleset]\nname = "boundary"\nversion = "1.0.0"\n[layout]\n'
        'folders = ["Houdini/a/b"]\n[tokens.n]\nkind = "name"\n'
        '[templates]\nfile = "{n}.txt"\n',
        encoding="utf-8",
    )
    with pytest.raises(ConflictError):
        init_project(tmp_path / "out", "sample", str(rules), ["houdini"], dry_run=True)


@pytest.mark.parametrize("name", ["プロジェクト", "proj-\U0001f600"])
def test_init_writes_non_ascii_project_names_verbatim(tmp_path: Path, name: str) -> None:
    """Write BMP and non-BMP project names directly into the UTF-8 configuration."""
    root = tmp_path / "project"
    init_project(root, name, "generic", [])
    assert f'name = "{name}"' in (root / "pipeline.toml").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("value", "ok"),
    [
        pytest.param("dir/a b.json", True, id="space"),
        pytest.param("dir/Xray.json", True, id="uppercase-x"),
        pytest.param("dir/a\u00a0b.json", True, id="non-breaking-space"),
        pytest.param("dir/a\x9fb.json", False, id="c1-control-upper-bound"),
        pytest.param("dir/a\x7fb.json", False, id="delete"),
    ],
)
def test_validate_path_character_boundaries(value: str, ok: bool) -> None:
    """Allow spaces and uppercase letters in adapter paths while rejecting controls."""
    if ok:
        _validate_path("boundary", value, set())
    else:
        with pytest.raises(AdapterError):
            _validate_path("boundary", value, set())


def test_template_error_columns() -> None:
    """Report the first backslash and a reserved literal segment at their exact columns."""
    with pytest.raises(TemplateError) as backslash:
        parse_template("a\\b\\c")
    assert "column 2" in str(backslash.value)
    with pytest.raises(TemplateError) as reserved:
        parse_template("{a}/aux.txt")
    assert "column 5" in str(reserved.value)
