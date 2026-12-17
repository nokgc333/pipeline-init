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
