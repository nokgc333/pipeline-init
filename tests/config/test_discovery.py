from pathlib import Path

import pytest

from pipeline_init.config.project import ConfigError, ConfigWarning, find_config, load, parse_config

MINIMAL: str = """[pipeline]
schema_version = "1.0"
[project]
name = "sample-game"
ruleset = "game-ue"
ruleset_version = "1.0.0"
"""


def write_config(directory: Path, text: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path: Path = directory / "pipeline.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_find_config_walks_up(tmp_path: Path) -> None:
    root: Path = tmp_path / "root"
    config: Path = write_config(root, MINIMAL)
    start: Path = root / "a" / "b" / "c"
    start.mkdir(parents=True)
    assert find_config(start) == config.resolve()
    file: Path = root / "a" / "file.txt"
    file.touch()
    assert find_config(file) == config.resolve()
    assert find_config(config) == config.resolve()


def test_nearest_config_wins(tmp_path: Path) -> None:
    root: Path = tmp_path / "root"
    write_config(root, MINIMAL)
    config: Path = write_config(root / "a", MINIMAL)
    start: Path = root / "a" / "b"
    start.mkdir()
    assert find_config(start) == config.resolve()


def test_directory_named_config_is_skipped(tmp_path: Path) -> None:
    root: Path = tmp_path / "root"
    config: Path = write_config(root, MINIMAL)
    start: Path = root / "a"
    (start / "pipeline.toml").mkdir(parents=True)
    assert find_config(start) == config.resolve()


def test_relative_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root: Path = tmp_path / "root"
    config: Path = write_config(root, MINIMAL)
    (root / "a").mkdir()
    monkeypatch.chdir(root / "a")
    assert find_config(Path(".")) == config.resolve()


def test_not_found(tmp_path: Path) -> None:
    start: Path = tmp_path / "empty"
    start.mkdir()
    with pytest.raises(ConfigError) as error:
        find_config(start)
    assert error.value.source == str(start)
    assert error.value.location == "pipeline.toml"
    assert "not found" in str(error.value)


def test_load(tmp_path: Path) -> None:
    write_config(tmp_path, MINIMAL)
    start: Path = tmp_path / "a" / "b"
    start.mkdir(parents=True)
    assert load(start) == parse_config(MINIMAL)


def test_load_warning_points_at_caller(tmp_path: Path) -> None:
    write_config(tmp_path, MINIMAL.replace('"1.0"', '"1.5"'))
    start: Path = tmp_path / "a" / "b"
    start.mkdir(parents=True)
    with pytest.warns(ConfigWarning) as caught:
        load(start)
    assert caught[0].filename == __file__
