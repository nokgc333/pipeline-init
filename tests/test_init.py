import os.path
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from pipeline_init.config.project import ConfigError, ConfigWarning, parse_config
from pipeline_init.config.rulesets import Ruleset, RulesetError, load_ruleset
from pipeline_init.errors import ConflictError, PipelineInitError
from pipeline_init.init import add_missing_folders, init_project, render_config
from pipeline_init.output import CommandResult


@pytest.mark.parametrize("operation", ["init-new", "init-existing", "add-missing"])
@pytest.mark.parametrize("error_type", [OSError, KeyboardInterrupt])
@pytest.mark.parametrize("foreign_content", [False, True])
def test_folder_failure_rolls_back(
    tmp_path: Path,
    layout_ruleset_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    error_type: type[BaseException],
    foreign_content: bool,
) -> None:
    target = tmp_path / "parent" / "project"
    config = target / "pipeline.toml"
    if operation != "init-new":
        (target / "existing").mkdir(parents=True)
        (target / "existing" / "original.txt").write_bytes(b"original")
        (target / "assets").mkdir()
    original_config = render_config("sample-game", load_ruleset(layout_ruleset_path), [])
    if operation == "add-missing":
        config.write_text(original_config, encoding="utf-8")
    failure = error_type("folder creation interrupted")
    mkdir = Path.mkdir
    foreign = target / "assets" / "characters" / "foreign.txt"

    def fail_docs(self: Path, *args: Any, **kwargs: Any) -> None:
        if self == target / "docs":
            if foreign_content:
                foreign.write_bytes(b"foreign")
            raise failure
        mkdir(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", fail_docs)
    with pytest.raises(error_type) as error:
        if operation == "add-missing":
            add_missing_folders(target, str(layout_ruleset_path))
        else:
            init_project(target, "sample-game", str(layout_ruleset_path), [])
    assert error.value is failure
    assert str(error.value) == "folder creation interrupted"
    if foreign_content:
        assert foreign.read_bytes() == b"foreign"
        notes = getattr(error.value, "__notes__", [])
        assert len(notes) == 1
        assert "\n" not in notes[0]
        retained = [foreign.parent]
        if operation == "init-new":
            retained.extend([target / "assets", target, target.parent])
        assert all(str(path) in notes[0] for path in retained)
    else:
        assert not (target / "assets" / "characters").exists()
        assert not getattr(error.value, "__notes__", [])
        if operation == "init-new":
            assert not target.parent.exists()
    assert not (target / "docs").exists()
    if operation != "init-new":
        assert (target / "assets").is_dir()
        assert (target / "existing" / "original.txt").read_bytes() == b"original"
    if operation == "add-missing":
        assert config.read_text(encoding="utf-8") == original_config
    else:
        assert not config.exists()


@pytest.mark.parametrize("existing_target", [False, True])
@pytest.mark.parametrize("error_type", [OSError, KeyboardInterrupt])
def test_partial_config_write_rolls_back(
    tmp_path: Path,
    layout_ruleset_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    existing_target: bool,
    error_type: type[BaseException],
) -> None:
    target = tmp_path / "parent" / "project"
    config = target / "pipeline.toml"
    if existing_target:
        (target / "assets").mkdir(parents=True)
        (target / "assets" / "original.txt").write_bytes(b"original")
    failure = error_type("config write interrupted")
    open_path = Path.open

    @contextmanager
    def partial_write() -> Iterator[Any]:
        with open_path(config, "x", encoding="utf-8") as stream:

            def fail_write(text: str) -> int:
                stream.write(text[:10])
                stream.flush()
                assert config.read_bytes() == text[:10].encode("utf-8")
                raise failure

            yield SimpleNamespace(write=fail_write)

    def fail_config_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self == config and (args[0] if args else kwargs.get("mode")) == "x":
            return partial_write()
        return open_path(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail_config_open)
    with pytest.raises(error_type, match=r"^config write interrupted$") as error:
        init_project(target, "sample-game", str(layout_ruleset_path), [])
    assert error.value is failure
    assert not config.exists()
    assert not (target / "assets" / "characters").exists()
    assert not (target / "docs").exists()
    if existing_target:
        assert (target / "assets" / "original.txt").read_bytes() == b"original"
    else:
        assert not target.parent.exists()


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


@pytest.mark.parametrize("shared", [False, True])
@pytest.mark.parametrize("relative_argument", [False, True])
def test_init_records_ruleset_file_relative_to_config(
    tmp_path: Path,
    ruleset_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    shared: bool,
    relative_argument: bool,
) -> None:
    target = tmp_path / "projects" / "sample"
    file = (tmp_path / "shared" if shared else target / "rules") / "studio.toml"
    file.parent.mkdir(parents=True)
    file.write_bytes(ruleset_path.read_bytes())
    monkeypatch.chdir(tmp_path)
    argument = str(file.relative_to(tmp_path)) if relative_argument else str(file)
    init_project(target, "sample", argument, [])
    data = tomllib.loads((target / "pipeline.toml").read_text(encoding="utf-8"))
    expected = "../../shared/studio.toml" if shared else "rules/studio.toml"
    assert data["project"]["ruleset_file"] == expected
    assert "\\" not in data["project"]["ruleset_file"]


def test_init_records_absolute_file_when_relpath_fails(
    tmp_path: Path,
    ruleset_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def different_drive(*args: object, **kwargs: object) -> str:
        raise ValueError("path is on another drive")

    target = tmp_path / "project"
    with monkeypatch.context() as patch:
        patch.setattr(os.path, "relpath", different_drive)
        init_project(target, "sample", str(ruleset_path), [])
    data = tomllib.loads((target / "pipeline.toml").read_text(encoding="utf-8"))
    assert data["project"]["ruleset_file"] == ruleset_path.resolve().as_posix()


@pytest.mark.parametrize("name", ["generic", "game-ue"])
def test_init_bundled_config_bytes_unchanged(tmp_path: Path, name: str) -> None:
    target = tmp_path / "project"
    init_project(target, "sample", name, ["houdini"])
    version = "0.4.0"
    assert (target / "pipeline.toml").read_bytes() == (
        '[pipeline]\nschema_version = "1.0"\n\n[project]\nname = "sample"\n'
        f'ruleset = "{name}"\nruleset_version = "{version}"\n'
        "\n[dcc.houdini]\nenabled = true\n"
    ).encode()


def test_add_missing_finds_recorded_ruleset_file(tmp_path: Path, ruleset_path: Path) -> None:
    target = tmp_path / "project"
    init_project(target, "sample", str(ruleset_path), [])
    before = (target / "pipeline.toml").read_bytes()
    ruleset_path.write_text(
        ruleset_path.read_text(encoding="utf-8") + '[layout]\nfolders = ["shared-assets"]\n',
        encoding="utf-8",
    )
    add_missing_folders(target, None)
    assert (target / "shared-assets").is_dir()
    assert (target / "pipeline.toml").read_bytes() == before


def test_render_config_escaped_name(ruleset_path: Path) -> None:
    name: str = 'a"b\\c木'
    assert parse_config(render_config(name, load_ruleset(ruleset_path), [])).name == name


def test_init_nested_target(tmp_path: Path, ruleset_path: Path) -> None:
    target: Path = tmp_path / "nested" / "project"
    config: Path = target / "pipeline.toml"
    result: CommandResult = init_project(target, "sample-game", str(ruleset_path), ["unreal"])
    assert target.is_dir()
    assert config.read_text(encoding="utf-8") == render_config(
        "sample-game", load_ruleset(ruleset_path), ["unreal"], "../../ruleset.toml"
    )
    assert b"\r" not in config.read_bytes()
    assert result.exit_code == 0
    created = [
        str(target),
        *(
            str(target / path)
            for path in (
                "Config",
                "Content",
                "Content/Blueprints",
                "Content/Characters",
                "Content/Environments",
                "Content/Materials",
                "Content/Props",
                "Content/Textures",
                "Config/pipeline-init-unreal.json",
            )
        ),
        str(config),
    ]
    assert result.data == {"dry_run": False, "created": created}
    assert result.text.splitlines() == [f"created {path}" for path in created]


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
        ruleset_path.read_text(encoding="utf-8").replace('version = "1.0.0"', 'version = "1.0.1"')
        + '[layout]\nfolders = ["assets/characters", "docs"]\n',
        encoding="utf-8",
    )
    folders: list[Path] = [target / "assets", target / "assets/characters", target / "docs"]
    if state == "existing":
        (target / "docs").mkdir()
    missing: list[Path] = [path for path in folders if not path.exists()]
    with pytest.warns(ConfigWarning, match=r"1\.0\.0.*1\.0\.1"):
        result: CommandResult = add_missing_folders(
            target, str(ruleset_path), dry_run=state == "dry"
        )
    assert result.exit_code == 0
    assert result.data == {"dry_run": state == "dry", "created": list(map(str, missing))}
    action: str = "would create" if state == "dry" else "created"
    assert result.text.splitlines() == [f"{action} {path}" for path in missing]
    assert all(path.is_dir() == (state != "dry") for path in missing)
    assert (target / "pipeline.toml").read_bytes() == config
    if state != "dry":
        with pytest.warns(ConfigWarning, match=r"1\.0\.0.*1\.0\.1"):
            result = add_missing_folders(target, str(ruleset_path))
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
        pytest.param("version", RulesetError, "project.ruleset_version", id="major-mismatch"),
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
    if state == "version":
        ruleset_path.write_text(
            ruleset_path.read_text(encoding="utf-8").replace('"1.0.0"', '"2.0.0"'),
            encoding="utf-8",
        )
    before: dict[Path, bytes] = {path: path.read_bytes() for path in target.iterdir()}
    with pytest.raises(error_type) as error:
        add_missing_folders(target, str(ruleset_path))
    assert error.value.location == location
    assert {path: path.read_bytes() for path in target.iterdir()} == before


def test_add_missing_custom_ruleset_without_file(tmp_path: Path, ruleset_path: Path) -> None:
    target: Path = tmp_path / "project"
    ruleset_path.write_text(
        ruleset_path.read_text(encoding="utf-8").replace('"game-ue"', '"custom"'),
        encoding="utf-8",
    )
    init_project(target, "custom-project", str(ruleset_path), [])
    config = target / "pipeline.toml"
    config.write_text(
        render_config("custom-project", load_ruleset(ruleset_path), []),
        encoding="utf-8",
    )
    with pytest.raises(RulesetError) as error:
        add_missing_folders(target, None)
    assert error.value.source == str(target / "pipeline.toml")
    assert error.value.location == "project.ruleset"
    assert error.value.reason == (
        "'custom' is not a bundled ruleset; pass its file with --ruleset or ruleset="
        " or set project.ruleset_file"
    )


def test_add_missing_bundled_ruleset(tmp_path: Path) -> None:
    target: Path = tmp_path / "project"
    init_project(target, "sample-game", "game-ue", [])
    config: bytes = (target / "pipeline.toml").read_bytes()
    result: CommandResult = add_missing_folders(target, None)
    assert result.exit_code == 0
    assert result.data == {"dry_run": False, "created": []}
    assert result.text == "nothing to add"
    assert (target / "pipeline.toml").read_bytes() == config


def symlink_directory(link: Path, destination: Path) -> None:
    try:
        link.symlink_to(destination, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"directory symlinks unavailable: {error}")


@pytest.mark.parametrize(
    "add_missing", [pytest.param(False, id="init"), pytest.param(True, id="add-missing")]
)
@pytest.mark.parametrize(
    "dry_run", [pytest.param(False, id="write"), pytest.param(True, id="dry-run")]
)
@pytest.mark.parametrize(
    "dangling", [pytest.param(False, id="escaping-child"), pytest.param(True, id="dangling")]
)
def test_refuse_escaping_folders(
    tmp_path: Path, layout_ruleset_path: Path, add_missing: bool, dry_run: bool, dangling: bool
) -> None:
    target: Path = tmp_path / "project"
    outside: Path = tmp_path / "outside"
    target.mkdir()
    outside.mkdir()
    location: str = "exports" if dangling else "assets/characters"
    if dangling:
        layout_ruleset_path.write_text(
            layout_ruleset_path.read_text(encoding="utf-8").replace("assets/characters", location),
            encoding="utf-8",
        )
    symlink_directory(
        target / ("exports" if dangling else "assets"), outside / "missing" if dangling else outside
    )
    config: Path = target / "pipeline.toml"
    original: str = render_config("sample-game", load_ruleset(layout_ruleset_path), [])
    if add_missing:
        config.write_text(original, encoding="utf-8")
    with pytest.raises(ConflictError, match="resolves outside the project") as error:
        if add_missing:
            add_missing_folders(target, str(layout_ruleset_path), dry_run=dry_run)
        else:
            init_project(target, "sample-game", str(layout_ruleset_path), [], dry_run=dry_run)
    assert error.value.location == location
    assert list(outside.iterdir()) == []
    assert not (target / "docs").exists()
    if add_missing:
        assert config.read_text(encoding="utf-8") == original
    else:
        assert not config.exists()


@pytest.mark.parametrize(
    "state",
    [
        pytest.param("outside-docs", id="existing-outside-folder"),
        pytest.param("inside", id="inside-folder"),
        pytest.param("target", id="symlink-target"),
    ],
)
def test_init_allowed_symlinks(tmp_path: Path, layout_ruleset_path: Path, state: str) -> None:
    target: Path = tmp_path / "project"
    outside: Path = tmp_path / "outside"
    outside.mkdir()
    if state == "target":
        symlink_directory(target, outside)
    else:
        target.mkdir()
        if state == "outside-docs":
            symlink_directory(target / "docs", outside)
        else:
            (target / "real_exports").mkdir()
            symlink_directory(target / "exports", target / "real_exports")
            layout_ruleset_path.write_text(
                layout_ruleset_path.read_text(encoding="utf-8").replace(
                    "assets/characters", "exports"
                ),
                encoding="utf-8",
            )
    result: CommandResult = init_project(target, "sample-game", str(layout_ruleset_path), [])
    assert result.exit_code == 0
    assert (target / "pipeline.toml").is_file()
    if state == "target":
        assert (outside / "assets/characters").is_dir()
        assert (outside / "docs").is_dir()
        assert (outside / "pipeline.toml").is_file()
    else:
        folders: list[str] = (
            ["assets", "assets/characters"] if state == "outside-docs" else ["docs"]
        )
        assert result.data == {
            "dry_run": False,
            "created": [str(target / folder) for folder in [*folders, "pipeline.toml"]],
        }
        assert list(outside.iterdir()) == []
