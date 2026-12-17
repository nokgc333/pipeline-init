"""Exercise configuration and portable filesystem boundaries for bump."""

from dataclasses import replace
from pathlib import Path

import pytest

from pipeline_init.api import load
from pipeline_init.bump import _check_target, bump
from pipeline_init.cli import main
from pipeline_init.config import tokens
from pipeline_init.config.rulesets import RulesetError
from pipeline_init.errors import ConflictError
from pipeline_init.init import init_project


def test_missing_file_template(tmp_path: Path) -> None:
    """A missing file template is a ruleset error before any output is created."""
    init_project(tmp_path, "sample", "game-ue", [])
    source = tmp_path / "assets/props/tree_model_v001.blend"
    source.touch()
    project = load(tmp_path)
    project = replace(project, ruleset=replace(project.ruleset, templates={}))
    with pytest.raises(RulesetError, match="file template is not defined"):
        bump(project, str(source), apply=True)
    assert list(source.parent.iterdir()) == [source]


def test_target_relative_path_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Validate the assembled relative path even when its filename alone is safe."""
    init_project(tmp_path, "sample", "game-ue", [])
    source = tmp_path / "assets/props/tree_model_v001.blend"
    source.touch()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tokens, "MAX_PATH_BYTES", len(source.relative_to(tmp_path).as_posix()) - 1)
    assert main(["bump", str(source), "--apply"]) == 2
    assert "longer" in capsys.readouterr().err
    assert list(source.parent.iterdir()) == [source]


def test_case_sensitive_filesystem_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simulate case-sensitive existence checks on any host filesystem."""
    target = tmp_path / "tree_model_v002.blend"
    collision = target.with_name(target.name.upper())
    collision.write_bytes(b"keep")
    original_exists = Path.exists
    monkeypatch.setattr(
        Path, "exists", lambda path: False if path == target else original_exists(path)
    )
    with pytest.raises(ConflictError):
        _check_target(target)
    assert collision.read_bytes() == b"keep"


def test_absolute_project_root_alias(tmp_path: Path) -> None:
    """Accept root aliases like macOS /tmp while still checking every project parent."""
    root = tmp_path / "project"
    init_project(root, "sample", "game-ue", [])
    source = root / "assets/props/tree_model_v001.blend"
    source.touch()
    alias = tmp_path / "alias"
    try:
        alias.symlink_to(root, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"symlinks unavailable: {error}")
    result = bump(load(root), str(alias / source.relative_to(root)))
    assert result.data is not None
    assert result.data["source"] == "assets/props/tree_model_v001.blend"
    assert result.data["next"] == "assets/props/tree_model_v002.blend"


def test_a_decomposed_sibling_counts_for_a_composed_argument(tmp_path: Path) -> None:
    """macOS stores names decomposed; the next version must still be above all siblings."""
    import unicodedata

    from pipeline_init.bump import _next_name
    from pipeline_init.config.names import NameRule
    from pipeline_init.config.templates import parse_template
    from pipeline_init.config.tokens import Token, TokenKind

    tokens = (
        Token("asset", TokenKind.NAME, pattern=r"[^_]+"),
        Token("version", TokenKind.VERSION, width=3),
    )
    rule = NameRule.build(parse_template("{asset}_v{version}.blend"), tokens)
    composed = unicodedata.normalize("NFC", "café")
    decomposed = unicodedata.normalize("NFD", "café")
    values = rule.parse(f"{composed}_v001.blend")
    name, version = _next_name(rule, tokens[1], values, [f"{decomposed}_v003.blend"])
    assert version == 4
    assert name.endswith("_v004.blend")


def test_a_permission_error_is_explained_not_internal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unreadable source or read-only folder must not become an internal error."""
    from pipeline_init import bump as module
    from pipeline_init.errors import BumpInputError

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise PermissionError(13, "Permission denied")

    init_project(tmp_path, "sample", "game-ue", [])
    source = tmp_path / "assets/props/tree_model_v001.blend"
    source.touch()
    monkeypatch.setattr(module, "_copy", refuse)
    with pytest.raises(BumpInputError, match="Permission denied"):
        bump(load(tmp_path), str(source), apply=True)
    assert not (tmp_path / "assets/props/tree_model_v002.blend").exists()
