from dataclasses import FrozenInstanceError
from operator import getitem, setitem
from pathlib import Path
from typing import Any, cast

import pytest

import pipeline_init
from pipeline_init.api import Project
from pipeline_init.config.names import NameMismatchError
from pipeline_init.config.project import ConfigError, ConfigWarning, DccConfig
from pipeline_init.config.rulesets import RulesetError, load_ruleset
from pipeline_init.init import init_project, render_config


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


def test_load_finds_custom_ruleset_without_argument(
    tmp_path: Path,
    ruleset_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "project"
    init_project(target, "custom-project", str(ruleset_path), [])
    nested = target / "nested"
    nested.mkdir()
    monkeypatch.chdir(nested)
    project = pipeline_init.load()
    assert project.root == target.resolve()
    assert project.ruleset.name == "custom"
    assert project.format(asset="crate") == "crate"


@pytest.mark.parametrize("version", ["1.0.1", "1.1.0", "2.0.0"])
def test_load_surfaces_ruleset_version_change(
    tmp_path: Path,
    ruleset_path: Path,
    version: str,
) -> None:
    target = tmp_path / "project"
    init_project(target, "custom-project", str(ruleset_path), [])
    ruleset_path.write_text(
        ruleset_path.read_text(encoding="utf-8").replace("1.0.0", version), encoding="utf-8"
    )
    if version == "2.0.0":
        with pytest.raises(RulesetError) as error:
            pipeline_init.load(target, ruleset=str(ruleset_path))
        assert error.value.location == "project.ruleset_version"
        assert "1.0.0" in error.value.reason and version in error.value.reason
    else:
        with pytest.warns(ConfigWarning) as caught:
            project = pipeline_init.load(target, ruleset=str(ruleset_path))
        assert project.ruleset.version == version
        assert "1.0.0" in str(caught[0].message) and version in str(caught[0].message)


def test_load_custom_ruleset(tmp_path: Path, ruleset_path: Path) -> None:
    target: Path = tmp_path / "project"
    init_project(target, "custom-project", str(ruleset_path), [])
    with pytest.raises(RulesetError, match="unknown bundled ruleset"):
        pipeline_init.load(target, ruleset="nope")
    config = target / "pipeline.toml"
    config.write_text(
        render_config("custom-project", load_ruleset(ruleset_path), []),
        encoding="utf-8",
    )
    with pytest.raises(RulesetError) as error:
        pipeline_init.load(target)
    assert error.value.source == str((target / "pipeline.toml").resolve())
    assert error.value.location == "project.ruleset"
    assert error.value.reason == (
        "'custom' is not a bundled ruleset; pass its file with --ruleset or ruleset="
        " or set project.ruleset_file"
    )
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
    assert pipeline_init.__all__ == ["NameMismatchError", "Project", "__version__", "load"]
    assert pipeline_init.NameMismatchError is NameMismatchError
    assert pipeline_init.Project is Project
    assert pipeline_init.load is pipeline_init.api.load


def test_load_exposes_bundled_placement(project_root: Path) -> None:
    ruleset = pipeline_init.load(project_root).ruleset
    assert ruleset.version == "0.4.0"
    assert ruleset.placement["renders"] == ("png",)
    assert ruleset.allowed_extensions("assets/characters/hero") == (
        "blend",
        "hip",
        "fbx",
        "usd",
        "abc",
    )
    assert ruleset.allowed_extensions("docs") is None


def test_load_exposes_custom_placement(tmp_path: Path, ruleset_path: Path) -> None:
    ruleset_path.write_text(
        ruleset_path.read_text(encoding="utf-8") + '[placement]\n"work/scenes" = ["hip"]\n',
        encoding="utf-8",
    )
    target = tmp_path / "project"
    init_project(target, "custom-project", str(ruleset_path), [])
    ruleset = pipeline_init.load(target).ruleset
    assert ruleset.placement == {"work/scenes": ("hip",)}
    assert ruleset.allowed_extensions("work/scenes/shot") == ("hip",)
    assert ruleset.allowed_extensions("work/scenesx") is None


@pytest.mark.parametrize(
    "field", ["settings", "dcc", "tools", "tool-table", "nested-table", "nested-list", "templates"]
)
def test_loaded_config_rejects_mutation(project_root: Path, field: str) -> None:
    path = project_root / "pipeline.toml"
    path.write_text(
        path.read_text(encoding="utf-8") + "[dcc.houdini.options]\nlevels = [[1, 2]]\n"
        '[tool.checker]\nfail_on = "error"\n'
        "[tool.checker.options]\nlevels = [[1, 2]]\n",
        encoding="utf-8",
    )
    project = pipeline_init.load(project_root)
    options = project.config.tools["checker"]["options"]
    levels = getitem(cast(Any, options), "levels")
    targets: dict[str, tuple[object, object]] = {
        "settings": (project.dcc("houdini").settings, "options"),
        "dcc": (project.config.dcc, "houdini"),
        "tools": (project.config.tools, "checker"),
        "tool-table": (project.config.tools["checker"], "fail_on"),
        "nested-table": (options, "levels"),
        "nested-list": (levels[0], 0),
        "templates": (project.ruleset.templates, "file"),
    }
    target, key = targets[field]
    before = repr(project)
    with pytest.raises((TypeError, AttributeError)):
        setitem(cast(Any, target), key, None)
    assert repr(project) == before


@pytest.mark.parametrize(
    "path",
    [
        pytest.param("assets/props/crate_model_v001.blend", id="str-path"),
        pytest.param(Path("assets/props/crate_model_v001.blend"), id="path-object"),
        pytest.param("crate_model_v001.blend", id="bare-name"),
    ],
)
def test_parse(project_root: Path, path: str | Path) -> None:
    project: Project = pipeline_init.load(project_root)
    assert project.parse(path) == {
        "asset": "crate",
        "task": "model",
        "version": "001",
        "ext": "blend",
    }


@pytest.mark.parametrize(
    "path",
    [
        pytest.param("assets/props/crate_paint_v001.blend", id="invalid-task"),
        pytest.param("Crate.blend", id="invalid-name"),
    ],
)
def test_parse_mismatch(project_root: Path, path: str) -> None:
    project: Project = pipeline_init.load(project_root)
    with pytest.raises(NameMismatchError, match="does not match"):
        project.parse(path)


@pytest.mark.parametrize(
    "template", [pytest.param((), id="default"), pytest.param(("file",), id="positional")]
)
def test_format_round_trip(project_root: Path, template: tuple[str, ...]) -> None:
    project: Project = pipeline_init.load(project_root)
    values: dict[str, str] = {"asset": "crate", "task": "model", "version": "001", "ext": "blend"}
    name: str = project.format(*template, **values)
    assert name == "crate_model_v001.blend"
    assert project.parse(name) == values


@pytest.mark.parametrize(
    "tokens, reason",
    [
        pytest.param({"task": "paint", "ext": "blend"}, "invalid value: task", id="invalid-task"),
        pytest.param({"task": "model"}, "missing value: ext", id="missing-ext"),
        pytest.param(
            {"task": "model", "ext": "blend", "unknown": "value"},
            "unknown value: unknown",
            id="unknown-token",
        ),
    ],
)
def test_format_mismatch(project_root: Path, tokens: dict[str, str], reason: str) -> None:
    project: Project = pipeline_init.load(project_root)
    with pytest.raises(NameMismatchError, match=reason):
        project.format(asset="crate", version="001", **tokens)


@pytest.mark.parametrize(
    "method, args, kwargs",
    [
        pytest.param("parse", ("crate_model_v001.blend",), {"template": "shot"}, id="parse"),
        pytest.param("format", ("shot",), {}, id="format"),
    ],
)
def test_unknown_template(
    project_root: Path, method: str, args: tuple[str, ...], kwargs: dict[str, str]
) -> None:
    project: Project = pipeline_init.load(project_root)
    with pytest.raises(RulesetError) as error:
        getattr(project, method)(*args, **kwargs)
    assert error.value.source == project.ruleset.name
    assert error.value.location == "templates.shot"
    assert error.value.reason == "not defined; available: file"


def test_path_safe_custom_ruleset_format(tmp_path: Path, ruleset_path: Path) -> None:
    ruleset_path.write_text(
        ruleset_path.read_text(encoding="utf-8").replace(
            'kind = "name"', 'kind = "name"\npattern = ".+"'
        ),
        encoding="utf-8",
    )
    target: Path = tmp_path / "project"
    init_project(target, "custom-project", str(ruleset_path), [])
    project: Project = pipeline_init.load(target, ruleset=str(ruleset_path))
    assert project.format(asset="ok") == "ok"
    with pytest.raises(NameMismatchError, match="contains a path separator"):
        project.format(asset="../x")


@pytest.mark.parametrize("method", ["format", "parse"])
@pytest.mark.parametrize(
    "value, reason",
    [
        ("a|b", "contains a character not allowed on Windows"),
        ("NUL.txt", "is a reserved name on Windows"),
        ("asset.", "ends with a dot or space"),
        ("asset ", "ends with a dot or space"),
        ("a" * 256, "path segment is longer than 255 bytes"),
        ("é" * 128, "path segment is longer than 255 bytes"),
    ],
)
def test_windows_safe_public_api(
    tmp_path: Path, ruleset_path: Path, method: str, value: str, reason: str
) -> None:
    ruleset_path.write_text(
        ruleset_path.read_text(encoding="utf-8").replace(
            'kind = "name"', 'kind = "name"\npattern = ".+"'
        ),
        encoding="utf-8",
    )
    target = tmp_path / "project"
    init_project(target, "custom-project", str(ruleset_path), [])
    project = pipeline_init.load(target, ruleset=str(ruleset_path))
    with pytest.raises(NameMismatchError, match=reason):
        if method == "format":
            project.format(asset=value)
        else:
            project.parse(value)


def test_format_rejects_windows_drive(tmp_path: Path, ruleset_path: Path) -> None:
    # parse() is not checked here: on Windows, PurePath reads "C:" as a drive.
    ruleset_path.write_text(
        ruleset_path.read_text(encoding="utf-8").replace(
            'kind = "name"', 'kind = "name"\npattern = ".+"'
        ),
        encoding="utf-8",
    )
    target = tmp_path / "project"
    init_project(target, "custom-project", str(ruleset_path), [])
    project = pipeline_init.load(target, ruleset=str(ruleset_path))
    with pytest.raises(NameMismatchError, match="not allowed on Windows: ':'"):
        project.format(asset="C:")


@pytest.mark.parametrize("name", ["game-ue", "generic"])
def test_load_exposes_bundled_exclusions(tmp_path: Path, name: str) -> None:
    target = tmp_path / "project"
    init_project(target, "sample", name, [])
    ruleset = pipeline_init.load(target).ruleset
    assert ruleset.exclude == ("**/backup/**", "*.blend1")
    assert ruleset.is_excluded("assets/backup/crate.blend") is True
    assert ruleset.is_excluded("assets/crate.blend1") is True
    assert ruleset.is_excluded("assets/crate.blend") is False


def test_load_exposes_custom_exclusions(tmp_path: Path, ruleset_path: Path) -> None:
    ruleset_path.write_text(
        'exclude = ["Content/Fab/**"]\n' + ruleset_path.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    target = tmp_path / "project"
    init_project(target, "custom-project", str(ruleset_path), [])
    ruleset = pipeline_init.load(target).ruleset
    assert ruleset.exclude == ("Content/Fab/**",)
    assert ruleset.is_excluded("Content/Fab/crate.fbx") is True
    assert ruleset.is_excluded("other/Content/Fab/crate.fbx") is False
    assert ruleset.is_excluded("crate.blend1") is False
