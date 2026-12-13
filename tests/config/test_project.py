import warnings
from dataclasses import FrozenInstanceError
from operator import delitem, getitem, methodcaller, setitem
from pathlib import Path
from typing import Any, cast

import pytest

from pipeline_init.config.project import (
    ConfigError,
    ConfigWarning,
    DccConfig,
    ProjectConfig,
    load_config,
    parse_config,
)

VALID: str = """[pipeline]
schema_version = "1.0"
[project]
name = "sample-game"
ruleset = "game-ue"
ruleset_version = "1.0.0"
[dcc.houdini]
enabled = true
[dcc.unreal]
enabled = true
content_root = "unreal/Content"
[dcc.blender]
enabled = false
[tool.scene-checker]
fail_on = "error"
"""

INVALID_CASES: list[object] = [
    pytest.param(VALID.replace("[pipeline]", "[pipeline"), "syntax", "line 1", id="syntax"),
    pytest.param(VALID.replace("pipeline", "other"), "pipeline", "table", id="pipeline"),
    pytest.param(
        VALID.replace('"1.0"', "1"), "pipeline.schema_version", "MAJOR.MINOR", id="schema"
    ),
    pytest.param(VALID.replace("1.0", "2.0", 1), "pipeline.schema_version", "major", id="major"),
    pytest.param(VALID.replace("[project]", "[other]"), "project", "table", id="project"),
    pytest.param(VALID.replace("sample-game", ""), "project.name", "string", id="name"),
    pytest.param(VALID.replace('"game-ue"', "1"), "project.ruleset", "string", id="ruleset"),
    pytest.param(VALID.replace("1.0.0", "1"), "project.ruleset_version", "semantic", id="version"),
    pytest.param("dcc = 1\n" + VALID.split("[dcc.")[0], "dcc", "table", id="dcc"),
    pytest.param(VALID + "[dcc]\nmaya = 1\n", "dcc.maya", "table", id="dcc-entry"),
    pytest.param(VALID.replace("true", "1", 1), "dcc.houdini.enabled", "boolean", id="enabled"),
    pytest.param(
        VALID.replace("enabled = true\n", "", 1), "dcc.houdini.enabled", "boolean", id="no-enabled"
    ),
    pytest.param("tool = 1\n" + VALID.split("[dcc.")[0], "tool", "table", id="tool"),
    pytest.param(VALID + "[tool]\nfarm = 1\n", "tool.farm", "table", id="tool-entry"),
]


def test_parse_config() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        config: ProjectConfig = parse_config(VALID)
    assert config.schema_version == "1.0"
    assert config.name == "sample-game"
    assert config.ruleset == "game-ue"
    assert config.ruleset_version == "1.0.0"
    assert list(config.dcc) == ["houdini", "unreal", "blender"]
    assert config.dcc == {
        "houdini": DccConfig("houdini", True, {}),
        "unreal": DccConfig("unreal", True, {"content_root": "unreal/Content"}),
        "blender": DccConfig("blender", False, {}),
    }
    assert config.tools == {"scene-checker": {"fail_on": "error"}}


def test_optional_tables() -> None:
    minimal: str = VALID.split("[dcc.houdini]")[0]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        config: ProjectConfig = parse_config(minimal)
        unknown: ProjectConfig = parse_config(minimal + 'owner = "someone"\n[extra]\nx = 1\n')
    assert config.dcc == {}
    assert config.tools == {}
    assert unknown == config


def test_newer_minor_version_warns() -> None:
    with pytest.warns(ConfigWarning, match="newer minor version") as caught:
        config: ProjectConfig = parse_config(VALID.replace('"1.0"', '"1.5"'))
    assert config.schema_version == "1.5"
    assert len(caught) == 1
    assert "<string>" in str(caught[0].message)
    assert "unknown fields" in str(caught[0].message)
    assert "ignored" in str(caught[0].message)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert parse_config(VALID).schema_version == "1.0"


def test_load_config(tmp_path: Path) -> None:
    path: Path = tmp_path / "pipeline.toml"
    path.write_text(VALID, encoding="utf-8")
    assert load_config(path) == parse_config(VALID)
    path.write_text("[pipeline\n", encoding="utf-8")
    with pytest.raises(ConfigError) as error:
        load_config(path)
    assert error.value.source == str(path)
    assert str(error.value).startswith(f"{path}: syntax: ")


def test_warning_points_at_caller(tmp_path: Path) -> None:
    path: Path = tmp_path / "pipeline.toml"
    newer: str = VALID.replace('"1.0"', '"1.5"')
    path.write_text(newer, encoding="utf-8")
    with pytest.warns(ConfigWarning) as caught:
        parse_config(newer)
        load_config(path)
    assert [warning.filename for warning in caught] == [__file__, __file__]


@pytest.mark.parametrize("toml_text, location, reason_keyword", INVALID_CASES)
def test_invalid_config(toml_text: str, location: str, reason_keyword: str) -> None:
    with pytest.raises(ConfigError) as error:
        parse_config(toml_text)
    assert isinstance(error.value, ValueError)
    assert error.value.location == location
    assert reason_keyword in str(error.value)
    assert str(error.value).startswith("<string>: ")
    if reason_keyword == "major":
        assert "1.x" in str(error.value)


@pytest.mark.parametrize("construction", ["parsed", "direct"])
@pytest.mark.parametrize("operation", ["set", "delete", "clear"])
@pytest.mark.parametrize("field", ["settings", "dcc", "tools", "tool-table", "nested-table"])
def test_config_mapping_mutations_rejected(construction: str, operation: str, field: str) -> None:
    config = parse_config(
        VALID + '[dcc.houdini.options]\nquality = "high"\n'
        '[tool.scene-checker.options]\nquality = "high"\n'
    )
    if construction == "direct":
        config = ProjectConfig(
            "1.0",
            "sample-game",
            "game-ue",
            "1.0.0",
            {"houdini": DccConfig("houdini", True, {"options": {"quality": "high"}})},
            {"scene-checker": {"fail_on": "error", "options": {"quality": "high"}}},
        )
    targets = {
        "settings": (config.dcc["houdini"].settings, "options"),
        "dcc": (config.dcc, "houdini"),
        "tools": (config.tools, "scene-checker"),
        "tool-table": (config.tools["scene-checker"], "fail_on"),
        "nested-table": (config.tools["scene-checker"]["options"], "quality"),
    }
    target, key = targets[field]
    before = repr(config)
    with pytest.raises((TypeError, AttributeError)):
        if operation == "set":
            setitem(cast(Any, target), key, None)
        elif operation == "delete":
            delitem(cast(Any, target), key)
        else:
            methodcaller("clear")(target)
    assert repr(config) == before


@pytest.mark.parametrize("field", ["settings", "tools"])
@pytest.mark.parametrize("operation", ["set", "append"])
def test_config_nested_lists_reject_mutation(field: str, operation: str) -> None:
    config = parse_config(
        VALID + "[dcc.houdini.options]\nlevels = [[1, 2]]\n"
        "[tool.scene-checker.options]\nlevels = [[1, 2]]\n"
    )
    table = config.dcc["houdini"].settings if field == "settings" else config.tools["scene-checker"]
    nested = getitem(cast(Any, table["options"]), "levels")
    inner = nested[0]
    before = repr(config)
    with pytest.raises((TypeError, AttributeError)):
        if operation == "set":
            setitem(inner, 0, 9)
        else:
            methodcaller("append", 9)(inner)
    assert repr(config) == before
    assert nested == ((1, 2),)


def test_direct_config_copies_input_containers() -> None:
    levels = [1, 2]
    settings: dict[str, object] = {"levels": levels}
    dcc = {"houdini": DccConfig("houdini", True, settings)}
    options: dict[str, object] = {"levels": levels}
    tools = {"checker": options}
    config = ProjectConfig("1.0", "sample-game", "game-ue", "1.0.0", dcc, tools)
    levels.append(3)
    settings.clear()
    options.clear()
    dcc.clear()
    tools.clear()
    assert config.dcc["houdini"].settings == {"levels": (1, 2)}
    assert config.tools == {"checker": {"levels": (1, 2)}}


@pytest.mark.parametrize(
    "path", [None, "rules/studio.toml", "../shared/studio.toml", "/rules/a.toml"]
)
def test_optional_ruleset_file(path: str | None) -> None:
    text = (
        VALID if path is None else VALID.replace("[project]", f'[project]\nruleset_file = "{path}"')
    )
    config = parse_config(text)
    assert config.ruleset_file == path
    assert config.schema_version == "1.0"
    with pytest.raises(FrozenInstanceError):
        cast(Any, config).ruleset_file = "other.toml"


@pytest.mark.parametrize("value", ['""', "1", "true", "[]", "{}"])
def test_invalid_ruleset_file(value: str) -> None:
    with pytest.raises(ConfigError) as error:
        parse_config(
            VALID.replace("[project]", f"[project]\nruleset_file = {value}"), "project.toml"
        )
    assert error.value.source == "project.toml"
    assert error.value.location == "project.ruleset_file"
    assert error.value.reason == "expected non-empty string"


def test_direct_config_defaults_ruleset_file() -> None:
    assert ProjectConfig("1.0", "sample", "generic", "1.0.0", {}, {}).ruleset_file is None


@pytest.mark.parametrize(
    ("field", "original", "index"),
    [
        ("schema_version", "1.0", 0),
        ("schema_version", "1.0", 1),
        ("ruleset_version", "1.0.0", 0),
        ("ruleset_version", "1.0.0", 1),
        ("ruleset_version", "1.0.0", 2),
    ],
)
@pytest.mark.parametrize("digits", [9, 10, 4301])
def test_version_component_digit_limit(field: str, original: str, index: int, digits: int) -> None:
    """Preserve nine-digit leading zeros and reject longer components at load time."""
    parts = original.split(".")
    parts[index] = parts[index].zfill(digits)
    version = ".".join(parts)
    text = VALID.replace(f'{field} = "{original}"', f'{field} = "{version}"')
    if digits == 9:
        config = parse_config(text)
        assert getattr(config, field) == version
    else:
        with pytest.raises(ConfigError) as error:
            parse_config(text, "project.toml")
        assert error.value.source == "project.toml"
        table = "pipeline" if field == "schema_version" else "project"
        assert error.value.location == f"{table}.{field}"
        expected = "MAJOR.MINOR" if field == "schema_version" else "semantic version"
        assert error.value.reason == f"expected {expected} (at most 9 digits per number)"
