from pathlib import Path
from typing import Any

import pytest

from pipeline_init import init as init_module
from pipeline_init.config.project import ConfigError, parse_config
from pipeline_init.config.rulesets import Ruleset, RulesetError, load_ruleset
from pipeline_init.errors import ConflictError, PipelineInitError
from pipeline_init.init import init_project, render_config
from pipeline_init.output import CommandResult


@pytest.fixture
def ruleset_path(tmp_path: Path) -> Path:
    path: Path = tmp_path / "ruleset.toml"
    path.write_text(
        '[ruleset]\nname = "game-ue"\nversion = "1.0.0"\n'
        '[tokens.asset]\nkind = "name"\n[templates]\nfile = "{asset}"\n',
        encoding="utf-8",
    )
    return path


def test_render_config(ruleset_path: Path) -> None:
    ruleset: Ruleset = load_ruleset(ruleset_path)
    config = parse_config(render_config("sample-game", ruleset, ["houdini", "unreal", "houdini"]))
    assert config.name == "sample-game"
    assert config.ruleset == ruleset.name
    assert config.ruleset_version == ruleset.version
    assert config.schema_version == "1.0"
    assert list(config.dcc) == ["houdini", "unreal"]
    assert all(dcc.enabled for dcc in config.dcc.values())
    assert render_config("sample-game", ruleset, []) == (
        '[pipeline]\nschema_version = "1.0"\n\n[project]\nname = "sample-game"\n'
        'ruleset = "game-ue"\nruleset_version = "1.0.0"\n'
    )


def test_render_config_escaped_name(ruleset_path: Path) -> None:
    name: str = 'a"b\\c木'
    assert parse_config(render_config(name, load_ruleset(ruleset_path), [])).name == name


def test_init_nested_target(tmp_path: Path, ruleset_path: Path) -> None:
    target: Path = tmp_path / "nested" / "project"
    config: Path = target / "pipeline.toml"
    result: CommandResult = init_project(target, "sample-game", str(ruleset_path), ["unreal"])
    assert target.is_dir()
    assert config.read_text(encoding="utf-8") == render_config(
        "sample-game", load_ruleset(ruleset_path), ["unreal"]
    )
    assert b"\r" not in config.read_bytes()
    assert result.exit_code == 0
    assert result.data == {"dry_run": False, "created": [str(target), str(config)]}
    assert result.text.splitlines() == [f"created {target}", f"created {config}"]


def test_init_existing_empty_target(tmp_path: Path, ruleset_path: Path) -> None:
    target: Path = tmp_path / "project"
    target.mkdir()
    result: CommandResult = init_project(target, "sample-game", str(ruleset_path), [])
    config: Path = target / "pipeline.toml"
    assert config.is_file()
    assert result.exit_code == 0
    assert result.data == {"dry_run": False, "created": [str(config)]}
    assert result.text.splitlines() == [f"created {config}"]


def test_init_dry_run(tmp_path: Path, ruleset_path: Path) -> None:
    target: Path = tmp_path / "nested" / "project"
    result: CommandResult = init_project(target, "sample-game", str(ruleset_path), [], dry_run=True)
    assert not target.parent.exists()
    assert not target.exists()
    assert result.exit_code == 0
    assert result.data == {
        "dry_run": True,
        "created": [str(target), str(target / "pipeline.toml")],
    }
    assert result.text.splitlines() == [
        f"would create {target}",
        f"would create {target / 'pipeline.toml'}",
    ]


def test_init_existing_config(tmp_path: Path, ruleset_path: Path) -> None:
    target: Path = tmp_path / "project"
    target.mkdir()
    config: Path = target / "pipeline.toml"
    config.write_text("original\n", encoding="utf-8")
    with pytest.raises(ConflictError) as error:
        init_project(target, "sample-game", str(ruleset_path), [])
    assert isinstance(error.value, PipelineInitError)
    assert error.value.location == "pipeline.toml"
    assert config.read_text(encoding="utf-8") == "original\n"


def test_init_target_is_file(tmp_path: Path, ruleset_path: Path) -> None:
    target: Path = tmp_path / "project"
    target.write_text("original\n", encoding="utf-8")
    with pytest.raises(ConflictError) as error:
        init_project(target, "sample-game", str(ruleset_path), [])
    assert isinstance(error.value, PipelineInitError)
    assert error.value.location == "target"
    assert target.read_text(encoding="utf-8") == "original\n"


def test_init_missing_ruleset(tmp_path: Path) -> None:
    target: Path = tmp_path / "project"
    with pytest.raises(RulesetError) as error:
        init_project(target, "sample-game", str(tmp_path / "missing.toml"), [])
    assert error.value.location == "file"
    assert not target.exists()


def test_init_empty_name(tmp_path: Path, ruleset_path: Path) -> None:
    target: Path = tmp_path / "project"
    with pytest.raises(ConfigError) as error:
        init_project(target, "", str(ruleset_path), [])
    assert error.value.location == "project.name"
    assert not target.exists()


def test_init_config_created_meanwhile(
    tmp_path: Path, ruleset_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target: Path = tmp_path / "project"
    config: Path = target / "pipeline.toml"
    mkdir = Path.mkdir

    def mkdir_then_create_config(self: Path, *args: Any, **kwargs: Any) -> None:
        mkdir(self, *args, **kwargs)
        config.write_text("other", encoding="utf-8")

    monkeypatch.setattr(Path, "mkdir", mkdir_then_create_config)
    with pytest.raises(ConflictError):
        init_project(target, "sample-game", str(ruleset_path), [])
    assert config.read_text(encoding="utf-8") == "other"


@pytest.fixture
def layout_ruleset_path(ruleset_path: Path) -> Path:
    ruleset_path.write_text(
        ruleset_path.read_text(encoding="utf-8")
        + '[layout]\nfolders = ["assets/characters", "docs"]\n',
        encoding="utf-8",
    )
    return ruleset_path


@pytest.mark.parametrize(
    "state",
    [
        pytest.param("new", id="new"),
        pytest.param("existing", id="existing"),
        pytest.param("dry", id="dry-run"),
    ],
)
def test_init_layout(tmp_path: Path, layout_ruleset_path: Path, state: str) -> None:
    target: Path = tmp_path / "project"
    directories: list[Path] = [
        target,
        target / "assets",
        target / "assets/characters",
        target / "docs",
    ]
    if state == "existing":
        (target / "docs").mkdir(parents=True)
    expected: list[str] = [str(path) for path in directories if not path.exists()]
    expected.append(str(target / "pipeline.toml"))
    result: CommandResult = init_project(
        target, "sample-game", str(layout_ruleset_path), [], dry_run=state == "dry"
    )
    assert result.data == {"dry_run": state == "dry", "created": expected}
    if state == "dry":
        assert all(not path.exists() for path in [*directories, target / "pipeline.toml"])
    else:
        assert all(path.is_dir() for path in directories)
        assert (target / "pipeline.toml").is_file()


def test_init_layout_file_conflict(tmp_path: Path, layout_ruleset_path: Path) -> None:
    target: Path = tmp_path / "project"
    target.mkdir()
    (target / "docs").write_text("original", encoding="utf-8")
    with pytest.raises(ConflictError) as error:
        init_project(target, "sample-game", str(layout_ruleset_path), [])
    assert error.value.location == "docs"
    assert not (target / "assets").exists()
    assert not (target / "pipeline.toml").exists()


def test_init_layout_created_meanwhile(
    tmp_path: Path, layout_ruleset_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target: Path = tmp_path / "project"
    target.mkdir()
    folder: Path = target / "assets"
    mkdir = Path.mkdir

    def mkdir_then_create_file(self: Path, *args: Any, **kwargs: Any) -> None:
        if self == folder:
            self.write_text("other", encoding="utf-8")
        mkdir(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", mkdir_then_create_file)
    with pytest.raises(ConflictError) as error:
        init_project(target, "sample-game", str(layout_ruleset_path), [])
    assert error.value.location == "assets"
    assert folder.read_text(encoding="utf-8") == "other"
    assert not (target / "pipeline.toml").exists()


@pytest.mark.parametrize(
    "state",
    [
        pytest.param("new", id="new"),
        pytest.param("dry", id="dry-run"),
        pytest.param("existing", id="existing-folder"),
    ],
)
def test_add_missing_folders(tmp_path: Path, ruleset_path: Path, state: str) -> None:
    target: Path = tmp_path / "project"
    init_project(target, "sample-game", str(ruleset_path), [])
    config: bytes = (target / "pipeline.toml").read_bytes()
    ruleset_path.write_text(
        ruleset_path.read_text(encoding="utf-8").replace('version = "1.0.0"', 'version = "2.0.0"')
        + '[layout]\nfolders = ["assets/characters", "docs"]\n',
        encoding="utf-8",
    )
    folders: list[Path] = [target / "assets", target / "assets/characters", target / "docs"]
    if state == "existing":
        (target / "docs").mkdir()
    missing: list[Path] = [path for path in folders if not path.exists()]
    result: CommandResult = init_module.add_missing_folders(
        target, str(ruleset_path), dry_run=state == "dry"
    )
    assert result.exit_code == 0
    assert result.data == {"dry_run": state == "dry", "created": list(map(str, missing))}
    action: str = "would create" if state == "dry" else "created"
    assert result.text.splitlines() == [f"{action} {path}" for path in missing]
    assert all(path.is_dir() == (state != "dry") for path in missing)
    assert (target / "pipeline.toml").read_bytes() == config
    if state != "dry":
        result = init_module.add_missing_folders(target, str(ruleset_path))
        assert result.exit_code == 0
        assert result.data == {"dry_run": False, "created": []}
        assert result.text == "nothing to add"
        assert (target / "pipeline.toml").read_bytes() == config


@pytest.mark.parametrize(
    "state, error_type, location",
    [
        pytest.param("conflict", ConflictError, "docs", id="file-conflict"),
        pytest.param("missing", ConfigError, "pipeline.toml", id="missing-config"),
        pytest.param("mismatch", RulesetError, "ruleset", id="name-mismatch"),
    ],
)
def test_add_missing_errors(
    tmp_path: Path,
    ruleset_path: Path,
    state: str,
    error_type: type[PipelineInitError],
    location: str,
) -> None:
    target: Path = tmp_path / "project"
    target.mkdir()
    if state != "missing":
        init_project(target, "sample-game", str(ruleset_path), [])
    ruleset_path.write_text(
        ruleset_path.read_text(encoding="utf-8")
        + '[layout]\nfolders = ["assets/characters", "docs"]\n',
        encoding="utf-8",
    )
    if state == "conflict":
        (target / "docs").write_text("original", encoding="utf-8")
    if state == "mismatch":
        ruleset_path.write_text(
            ruleset_path.read_text(encoding="utf-8").replace('"game-ue"', '"other"'),
            encoding="utf-8",
        )
    before: dict[Path, bytes] = {path: path.read_bytes() for path in target.iterdir()}
    with pytest.raises(error_type) as error:
        init_module.add_missing_folders(target, str(ruleset_path))
    assert error.value.location == location
    assert {path: path.read_bytes() for path in target.iterdir()} == before


def test_add_missing_bundled_ruleset(tmp_path: Path) -> None:
    target: Path = tmp_path / "project"
    init_project(target, "sample-game", "game-ue", [])
    config: bytes = (target / "pipeline.toml").read_bytes()
    result: CommandResult = init_module.add_missing_folders(target, None)
    assert result.exit_code == 0
    assert result.data == {"dry_run": False, "created": []}
    assert result.text == "nothing to add"
    assert (target / "pipeline.toml").read_bytes() == config
