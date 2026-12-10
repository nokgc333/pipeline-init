from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest
from pipeline_init.api import Project

import pipeline_init
from pipeline_init.config.project import ConfigError, DccConfig
from pipeline_init.config.rulesets import RulesetError
from pipeline_init.init import init_project


@pytest.fixture
def project_root(tmp_path: Path) -> Path:
    target: Path = tmp_path / "project"
    init_project(target, "sample-game", "game-ue", ["houdini"])
    return target


@pytest.fixture
def ruleset_path(tmp_path: Path) -> Path:
    path: Path = tmp_path / "ruleset.toml"
    path.write_text(
        '[ruleset]\nname = "custom"\nversion = "1.0.0"\n'
        '[tokens.asset]\nkind = "name"\n[templates]\nfile = "{asset}"\n',
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(
    "start_kind",
    [
        pytest.param("path", id="path"),
        pytest.param("str", id="str"),
        pytest.param("default", id="default"),
    ],
)
def test_load_project(project_root: Path, monkeypatch: pytest.MonkeyPatch, start_kind: str) -> None:
    subdir: Path = project_root / "nested" / "child"
    subdir.mkdir(parents=True)
    monkeypatch.chdir(subdir)
    project: Project = (
        pipeline_init.load()
        if start_kind == "default"
        else pipeline_init.load(str(subdir) if start_kind == "str" else subdir)
    )
    assert isinstance(project, Project)
    assert project.root == project_root.resolve()
    assert project.config.name == "sample-game"
    assert project.ruleset.name == "game-ue"


def test_load_missing_config(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as error:
        pipeline_init.load(tmp_path)
    assert error.value.location == "pipeline.toml"


def test_load_custom_ruleset(tmp_path: Path, ruleset_path: Path) -> None:
    target: Path = tmp_path / "project"
    init_project(target, "custom-project", str(ruleset_path), [])
    with pytest.raises(RulesetError, match="unknown bundled ruleset"):
        pipeline_init.load(target)
    project: Project = pipeline_init.load(target, ruleset=str(ruleset_path))
    assert project.root == target.resolve()
    assert project.config.name == "custom-project"
    assert project.config.ruleset == project.ruleset.name == "custom"
    with pytest.raises(RulesetError) as error:
        pipeline_init.load(target, ruleset="generic")
    assert error.value.source == "generic"
    assert error.value.location == "ruleset"
    assert error.value.reason == "'generic' does not match 'custom' in pipeline.toml"


def test_dcc(project_root: Path) -> None:
    project: Project = pipeline_init.load(project_root)
    assert project.dcc("houdini").enabled is True
    assert project.dcc("houdini") == project.config.dcc["houdini"]
    assert project.dcc("blender") == DccConfig("blender", False, {})
    with pytest.raises(ConfigError) as error:
        project.dcc("maya")
    assert error.value.source == str(project.root / "pipeline.toml")
    assert error.value.location == "dcc.maya"
    assert error.value.reason == "unknown DCC; known: houdini, unreal, blender"


@pytest.mark.parametrize(
    "enabled", [pytest.param(True, id="enabled"), pytest.param(False, id="disabled")]
)
def test_dcc_custom(project_root: Path, enabled: bool) -> None:
    config: Path = project_root / "pipeline.toml"
    config.write_text(
        config.read_text(encoding="utf-8")
        + f'[dcc.maya]\nenabled = {str(enabled).lower()}\nworkspace = "scenes"\n',
        encoding="utf-8",
    )
    project: Project = pipeline_init.load(project_root)
    assert project.dcc("maya") == DccConfig("maya", enabled, {"workspace": "scenes"})
    with pytest.raises(ConfigError) as error:
        project.dcc("unknown")
    assert error.value.reason == "unknown DCC; known: houdini, unreal, blender, maya"


def test_project_frozen(project_root: Path, tmp_path: Path) -> None:
    project: Project = pipeline_init.load(project_root)
    with pytest.raises(FrozenInstanceError):
        project.root = tmp_path  # type: ignore[misc]


def test_public_api() -> None:
    assert pipeline_init.__all__ == ["Project", "load", "__version__"]
    assert pipeline_init.Project is Project
    assert pipeline_init.load is pipeline_init.api.load
