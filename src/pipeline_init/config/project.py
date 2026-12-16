"""Load project configuration from TOML with source locations for validation errors."""

import re
import tomllib
import warnings
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from pipeline_init.errors import PipelineInitError
from pipeline_init.frozen import FrozenDict, freeze

SCHEMA_VERSION: tuple[int, int] = (1, 0)
CONFIG_FILENAME: str = "pipeline.toml"
DCC_NAMES: tuple[str, ...] = ("houdini", "unreal", "blender")


class ConfigError(PipelineInitError):
    """Invalid project configuration."""


class ConfigWarning(UserWarning):
    pass


@dataclass(frozen=True)
class DccConfig:
    """Hold a DCC's enabled state and recursively immutable settings."""

    name: str
    enabled: bool
    settings: Mapping[str, object]

    def __post_init__(self) -> None:
        object.__setattr__(self, "settings", freeze(dict(self.settings)))


@dataclass(frozen=True)
class ProjectConfig:
    """Hold project metadata and recursively immutable DCC and tool settings."""

    schema_version: str
    name: str
    ruleset: str
    ruleset_version: str
    dcc: Mapping[str, DccConfig]
    tools: Mapping[str, Mapping[str, object]]
    ruleset_file: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "dcc", FrozenDict(self.dcc))
        object.__setattr__(
            self,
            "tools",
            FrozenDict({name: freeze(dict(settings)) for name, settings in self.tools.items()}),
        )


def _require_table(data: object, source: str, location: str) -> dict[str, object]:
    if not isinstance(data, dict):
        raise ConfigError(source, location, "expected table")
    return data


def _read_pipeline(data: object, source: str) -> str:
    version = _require_table(data, source, "pipeline").get("schema_version")
    if not isinstance(version, str) or re.fullmatch(r"[0-9]{1,9}\.[0-9]{1,9}", version) is None:
        raise ConfigError(
            source, "pipeline.schema_version", "expected MAJOR.MINOR (at most 9 digits per number)"
        )
    major, minor = map(int, version.split("."))
    if major != SCHEMA_VERSION[0]:
        reason = f"unsupported major version {version} (supported: {SCHEMA_VERSION[0]}.x)"
        raise ConfigError(source, "pipeline.schema_version", reason)
    if minor > SCHEMA_VERSION[1]:
        message = f"{source}: newer minor version {version}; unknown fields are ignored"
        # Point at the caller of parse_config or load_config, not at this module.
        warnings.warn(message, ConfigWarning, stacklevel=4)
    return version


def _read_project(data: object, source: str) -> tuple[str, str, str, str | None]:
    table = _require_table(data, source, "project")
    fields: list[str] = []
    for key in ("name", "ruleset"):
        value = table.get(key)
        if not isinstance(value, str) or not value:
            raise ConfigError(source, f"project.{key}", "expected non-empty string")
        fields.append(value)
    version = table.get("ruleset_version")
    if (
        not isinstance(version, str)
        or re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,9}){2}", version) is None
    ):
        raise ConfigError(
            source,
            "project.ruleset_version",
            "expected semantic version (at most 9 digits per number)",
        )
    ruleset_file = None
    if "ruleset_file" in table:
        value = table["ruleset_file"]
        if not isinstance(value, str) or not value:
            raise ConfigError(source, "project.ruleset_file", "expected non-empty string")
        ruleset_file = value
    return fields[0], fields[1], version, ruleset_file


def _read_dcc(data: object, source: str) -> dict[str, DccConfig]:
    configs: dict[str, DccConfig] = {}
    for name, value in _require_table(data, source, "dcc").items():
        table = _require_table(value, source, f"dcc.{name}")
        enabled = table.get("enabled")
        if not isinstance(enabled, bool):
            raise ConfigError(source, f"dcc.{name}.enabled", "expected boolean")
        settings = {key: item for key, item in table.items() if key != "enabled"}
        configs[name] = DccConfig(name, enabled, settings)
    return configs


def _read_tool(data: object, source: str) -> dict[str, dict[str, object]]:
    return {
        name: dict(_require_table(value, source, f"tool.{name}"))
        for name, value in _require_table(data, source, "tool").items()
    }


def _parse_config(text: str, source: str) -> ProjectConfig:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(source, "syntax", str(error)) from error
    schema_version = _read_pipeline(data.get("pipeline"), source)
    name, ruleset, ruleset_version, ruleset_file = _read_project(data.get("project"), source)
    return ProjectConfig(
        schema_version,
        name,
        ruleset,
        ruleset_version,
        _read_dcc(data.get("dcc", {}), source),
        _read_tool(data.get("tool", {}), source),
        ruleset_file,
    )


def parse_config(text: str, source: str = "<string>") -> ProjectConfig:
    return _parse_config(text, source)


def _read_config(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    # ValueError covers bad encodings and NUL bytes in the path.
    except (OSError, ValueError) as error:
        raise ConfigError(str(path), "file", str(error)) from error


def load_config(path: Path) -> ProjectConfig:
    return _parse_config(_read_config(path), str(path))


def find_config(start: Path) -> Path:
    """Find the nearest configuration file in the starting directory or its parents."""
    directory = start.resolve()
    if not directory.is_dir():
        directory = directory.parent
    for folder in (directory, *directory.parents):
        path = folder / CONFIG_FILENAME
        if path.is_file():
            return path
    raise ConfigError(str(start), CONFIG_FILENAME, "not found in this directory or any parent")


def load(start: Path) -> ProjectConfig:
    """Find and load the nearest project configuration from the starting path."""
    # Call _parse_config directly so the version warning still points at the caller of load.
    path = find_config(start)
    return _parse_config(_read_config(path), str(path))
