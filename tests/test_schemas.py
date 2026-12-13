"""Check bundled schemas against the TOML contracts and their public loader."""

import json
import tomllib
import warnings
from collections.abc import Callable
from importlib import import_module
from importlib.resources import files
from itertools import combinations
from typing import cast

import pytest
from jsonschema import Draft202012Validator, ValidationError

from pipeline_init.config.project import DCC_NAMES, ConfigError, ConfigWarning, parse_config
from pipeline_init.config.rulesets import (
    BUNDLED_RULESETS,
    RulesetError,
    load_bundled_ruleset,
    parse_ruleset,
)
from pipeline_init.init import render_config

SCHEMA_NAMES = ("project", "ruleset")
PROJECT = """[pipeline]
schema_version = "1.0"
[project]
name = "sample"
ruleset = "generic"
ruleset_version = "0.3.0"
"""
RULESET = """[ruleset]
name = "custom"
version = "1.0.0"
[tokens.asset]
kind = "name"
[tokens.task]
kind = "enum"
values = ["model", "rig"]
[tokens.number]
kind = "number"
width = 2
[tokens.version]
kind = "version"
width = 3
[templates]
file = "{asset}_{task}_{number}_v{version}"
"""
DCC_COMBINATIONS = tuple(
    group for size in range(len(DCC_NAMES) + 1) for group in combinations(DCC_NAMES, size)
)


def _load_schema(name: str) -> dict[str, object]:
    loader = cast(
        Callable[[str], dict[str, object]],
        import_module("pipeline_init.schemas").load_schema,
    )
    return loader(name)


def _check_property_descriptions(value: object) -> None:
    if isinstance(value, dict):
        properties = value.get("properties", {})
        assert isinstance(properties, dict)
        for definition in properties.values():
            assert isinstance(definition, dict)
            description = definition.get("description")
            assert isinstance(description, str) and description.strip()
        for child in value.values():
            _check_property_descriptions(child)
    elif isinstance(value, list):
        for child in value:
            _check_property_descriptions(child)


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_schema_metadata_and_draft(name: str) -> None:
    """Each schema declares its stable identity and provides editor help."""
    schema = _load_schema(name)
    Draft202012Validator.check_schema(schema)
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["$id"] == f"urn:pipeline-init:schema:{name}:1.0"
    assert isinstance(schema["title"], str) and schema["title"].strip()
    description = schema["description"]
    assert isinstance(description, str)
    assert "Also checked by pipeline-init:" in description
    _check_property_descriptions(schema)


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_schema_is_bundled_json(name: str) -> None:
    """Load the schema from the JSON resource shipped inside its package."""
    resource = files("pipeline_init.schemas").joinpath(f"{name}.schema.json")
    assert json.loads(resource.read_text(encoding="utf-8")) == _load_schema(name)


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_load_schema_returns_fresh_nested_data(name: str) -> None:
    """Changes to one returned document cannot affect later loads."""
    original = _load_schema(name)
    changed = _load_schema(name)
    assert changed == original
    assert changed is not original
    properties = changed["properties"]
    assert isinstance(properties, dict)
    properties.clear()
    changed["title"] = "changed"
    assert _load_schema(name) == original


@pytest.mark.parametrize("name", ["", "unknown", "Project", "../project", "project.schema.json"])
def test_load_schema_rejects_unknown_name(name: str) -> None:
    """Reject unsupported names and list both supported names."""
    with pytest.raises(ValueError) as error:
        _load_schema(name)
    for valid_name in SCHEMA_NAMES:
        assert valid_name in str(error.value)


@pytest.mark.parametrize("name", BUNDLED_RULESETS)
def test_bundled_ruleset_validates(name: str) -> None:
    """Every bundled TOML ruleset satisfies the ruleset schema."""
    text = files("pipeline_init").joinpath("rulesets", f"{name}.toml").read_text(encoding="utf-8")
    parse_ruleset(text)
    Draft202012Validator(_load_schema("ruleset")).validate(tomllib.loads(text))


@pytest.mark.parametrize("name", BUNDLED_RULESETS)
@pytest.mark.parametrize("dccs", DCC_COMBINATIONS)
@pytest.mark.parametrize("ruleset_file", [None, "../rules/custom.toml"])
def test_rendered_project_validates(
    name: str, dccs: tuple[str, ...], ruleset_file: str | None
) -> None:
    """Rendered configs validate for every DCC combination and optional ruleset file."""
    text = render_config("sample", load_bundled_ruleset(name), dccs, ruleset_file)
    parse_config(text)
    Draft202012Validator(_load_schema("project")).validate(tomllib.loads(text))


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="missing-pipeline"),
        pytest.param(PROJECT.split("[project]")[0], id="missing-project"),
        pytest.param(PROJECT.replace('schema_version = "1.0"', ""), id="missing-version"),
        pytest.param(PROJECT.replace('name = "sample"', ""), id="missing-name"),
        pytest.param(PROJECT.replace('ruleset = "generic"', ""), id="missing-ruleset"),
        pytest.param(
            PROJECT.replace('ruleset_version = "0.3.0"', ""), id="missing-ruleset-version"
        ),
        pytest.param(PROJECT.replace('"1.0"', "1"), id="version-type"),
        *[
            pytest.param(PROJECT.replace('"1.0"', json.dumps(version)), id=f"version-{version}")
            for version in ("2.0", "1", "1.0.0", "1.x", "1.0\n")
        ],
        pytest.param(PROJECT.replace('"sample"', '""'), id="empty-name"),
        pytest.param(PROJECT.replace('"generic"', '""'), id="empty-ruleset"),
        pytest.param(PROJECT.replace('"sample"', "true"), id="name-type"),
        pytest.param(PROJECT.replace('"generic"', "[]"), id="ruleset-type"),
        pytest.param(PROJECT.replace('"0.3.0"', '"0.3"'), id="ruleset-version-pattern"),
        pytest.param(PROJECT.replace('"0.3.0"', "3"), id="ruleset-version-type"),
        *[
            pytest.param(PROJECT + f"ruleset_file = {value}\n", id=f"ruleset-file-{value}")
            for value in ('""', "1", "false", "[]", "{}")
        ],
        pytest.param("dcc = []\n" + PROJECT, id="dcc-type"),
        pytest.param(PROJECT + "[dcc]\nhoudini = 1\n", id="dcc-entry-type"),
        pytest.param(PROJECT + "[dcc.houdini]\n", id="dcc-missing-enabled"),
        pytest.param(PROJECT + "[dcc.houdini]\nenabled = 1\n", id="enabled-type"),
        pytest.param("tool = []\n" + PROJECT, id="tool-type"),
        pytest.param(PROJECT + "[tool]\nchecker = false\n", id="tool-entry-type"),
    ],
)
def test_project_structural_errors_rejected(text: str) -> None:
    """Schema validation rejects structural errors already rejected by the parser."""
    document = tomllib.loads(text)
    with pytest.raises(ConfigError):
        parse_config(text)
    with pytest.raises(ValidationError):
        Draft202012Validator(_load_schema("project")).validate(document)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="missing-ruleset"),
        pytest.param(RULESET.replace('name = "custom"', ""), id="missing-name"),
        pytest.param(RULESET.replace('version = "1.0.0"', ""), id="missing-version"),
        pytest.param(RULESET.replace('"custom"', "1"), id="name-type"),
        *[
            pytest.param(RULESET.replace('"1.0.0"', value), id=f"version-{value}")
            for value in ('"1.0"', '"1.0.0-beta"', "1")
        ],
        pytest.param(RULESET.split("[tokens.asset]")[0], id="missing-tokens"),
        pytest.param("tokens = []\n" + RULESET.split("[tokens.asset]")[0], id="tokens-type"),
        pytest.param(RULESET + "[tokens]\nother = 1\n", id="token-table-type"),
        pytest.param(RULESET.replace("tokens.asset", "tokens.Asset"), id="token-name"),
        pytest.param(RULESET.replace('kind = "name"', ""), id="missing-kind"),
        pytest.param(RULESET.replace('kind = "name"', 'kind = "other"'), id="kind-enum"),
        pytest.param(RULESET.replace('kind = "name"', "kind = 1"), id="kind-type"),
        pytest.param(RULESET.replace("width = 2", "unknown = 2"), id="unknown-token-key"),
        *[
            pytest.param(
                RULESET.replace('kind = "name"', f'kind = "name"\n{extra}'),
                id=f"name-{extra}",
            )
            for extra in ('pattern = ""', "pattern = 1", "width = 1", 'values = ["a"]')
        ],
        *[
            pytest.param(RULESET.replace("width = 2", value), id=f"number-{value}")
            for value in ("", "width = 0", "width = true", 'width = "2"', "width = 1.5")
        ],
        pytest.param(RULESET.replace("width = 3", ""), id="version-missing-width"),
        pytest.param(RULESET.replace("width = 3", "width = 0"), id="version-zero-width"),
        pytest.param(RULESET.replace("width = 2", 'width = 2\npattern = "x"'), id="number-pattern"),
        pytest.param(
            RULESET.replace("width = 3", 'width = 3\nvalues = ["a"]'), id="version-values"
        ),
        *[
            pytest.param(RULESET.replace('["model", "rig"]', value), id=f"enum-{value}")
            for value in ('"model"', "[]", '[""]', '["a", "a"]', "[1]")
        ],
        pytest.param(RULESET.replace('kind = "enum"', 'kind = "enum"\nwidth = 1'), id="enum-width"),
        pytest.param(
            RULESET.replace('kind = "enum"', 'kind = "enum"\npattern = "a"'),
            id="enum-pattern",
        ),
        pytest.param(RULESET.split("[templates]")[0], id="missing-templates"),
        pytest.param("templates = []\n" + RULESET.split("[templates]")[0], id="templates-type"),
        pytest.param(RULESET.split("file =")[0] + "file = 1\n", id="template-value-type"),
        pytest.param(RULESET.split("file =")[0] + 'file = ""\n', id="empty-template"),
        pytest.param("layout = []\n" + RULESET, id="layout-type"),
        pytest.param(RULESET + "[layout]\n", id="missing-folders"),
        pytest.param(RULESET + "[layout]\nfolders = []\nother = []\n", id="unknown-layout-key"),
        *[
            pytest.param(RULESET + f"[layout]\nfolders = {value}\n", id=f"folders-{value}")
            for value in ('"assets"', "[1]", '[""]', '["assets", "assets"]', '["a b"]')
        ],
        pytest.param("placement = []\n" + RULESET, id="placement-type"),
        *[
            pytest.param(RULESET + f"[placement]\nassets = {value}\n", id=f"extensions-{value}")
            for value in ('"blend"', "[]", "[1]", '[""]', '["BLEND"]', '[".blend"]', '["a", "a"]')
        ],
        pytest.param(RULESET + '[placement]\n"a b" = ["blend"]\n', id="placement-folder-pattern"),
        *[
            pytest.param(f"exclude = {value}\n" + RULESET, id=f"exclude-{value}")
            for value in ('"*.bak"', "[1]", '[""]', '["*.bak", "*.bak"]')
        ],
    ],
)
def test_ruleset_structural_errors_rejected(text: str) -> None:
    """Ruleset structure and token-specific constraints agree with the parser."""
    document = tomllib.loads(text)
    with pytest.raises(RulesetError):
        parse_ruleset(text)
    with pytest.raises(ValidationError):
        Draft202012Validator(_load_schema("ruleset")).validate(document)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(PROJECT, id="minimal"),
        pytest.param(PROJECT.replace('"1.0"', '"01.00"'), id="leading-zero-schema-version"),
        pytest.param(PROJECT.replace('"1.0"', '"1.9"'), id="future-minor"),
        pytest.param(PROJECT.replace('"0.3.0"', '"00.03.00"'), id="leading-zero-semver"),
        pytest.param(PROJECT + 'ruleset_file = "/shared/rules.toml"\n', id="absolute-ruleset-file"),
        pytest.param(PROJECT + 'owner = "artist"\n[extra]\nvalue = 1\n', id="unknown-project-root"),
        pytest.param(
            PROJECT.replace("[pipeline]", "[pipeline]\nfuture = true"), id="unknown-pipeline"
        ),
        pytest.param(PROJECT + "[dcc.maya]\nenabled = false\ncustom = [1]\n", id="custom-dcc"),
        pytest.param(PROJECT + "[tool.checker]\n[tool.empty]\n", id="empty-tools"),
        pytest.param(
            PROJECT + '[dcc.blender]\nenabled = true\n[tool.checker.options]\nlevel = "high"\n',
            id="nested-tool-settings",
        ),
    ],
)
def test_valid_project_edges(text: str) -> None:
    """Preserve permissive project parsing, including future fields and custom DCCs."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConfigWarning)
        parse_config(text)
    Draft202012Validator(_load_schema("project")).validate(tomllib.loads(text))


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(RULESET, id="all-token-kinds"),
        pytest.param(
            '[ruleset]\nname = ""\nversion = "01.00.00"\n[tokens]\n[templates]\n', id="empty"
        ),
        pytest.param(RULESET + "[layout]\nfolders = []\n[placement]\n", id="empty-layout"),
        pytest.param("exclude = []\n" + RULESET, id="empty-exclude"),
        pytest.param(
            RULESET.replace('kind = "name"', 'kind = "name"\nvalues = []'), id="empty-values"
        ),
        pytest.param(
            RULESET.replace("width = 2", "width = 2\nvalues = []"), id="number-empty-values"
        ),
        pytest.param(
            RULESET.replace("width = 3", "width = 3\nvalues = []"), id="version-empty-values"
        ),
        pytest.param(
            RULESET.replace('kind = "name"', 'kind = "name"\npattern = "[a-z]+"'), id="pattern"
        ),
        pytest.param(RULESET.replace('["model", "rig"]', '["モデル", "rig"]'), id="unicode-enum"),
        pytest.param(RULESET + 'other = "fixed"\n', id="literal-template"),
        pytest.param(
            RULESET.replace("[ruleset]", "[ruleset]\nfuture = true"), id="unknown-metadata"
        ),
        pytest.param("future = true\n" + RULESET, id="unknown-root"),
        pytest.param(
            RULESET + '[layout]\nfolders = ["assets/A_1-b"]\n[placement]\nother = ["7z"]\n',
            id="placement-independent-of-layout",
        ),
    ],
)
def test_valid_ruleset_edges(text: str) -> None:
    """Avoid imposing restrictions absent from the ruleset parser."""
    parse_ruleset(text)
    Draft202012Validator(_load_schema("ruleset")).validate(tomllib.loads(text))


@pytest.mark.parametrize(
    ("schema", "text", "field", "original", "index"),
    [("project", PROJECT, "schema_version", "1.0", index) for index in range(2)]
    + [("project", PROJECT, "ruleset_version", "0.3.0", index) for index in range(3)]
    + [("ruleset", RULESET, "version", "1.0.0", index) for index in range(3)],
)
@pytest.mark.parametrize("digits", [9, 10])
def test_version_digit_schema_agreement(
    schema: str, text: str, field: str, original: str, index: int, digits: int
) -> None:
    """Both schemas and loaders accept nine digits and reject ten in every component."""
    parts = original.split(".")
    parts[index] = parts[index].zfill(digits)
    version = ".".join(parts)
    text = text.replace(f'{field} = "{original}"', f'{field} = "{version}"')
    validator = Draft202012Validator(_load_schema(schema))
    document = tomllib.loads(text)
    if digits == 9:
        validator.validate(document)
        if schema == "project":
            parse_config(text)
        else:
            parse_ruleset(text)
    else:
        with pytest.raises(ValidationError):
            validator.validate(document)
        if schema == "project":
            with pytest.raises(ConfigError):
                parse_config(text)
        else:
            with pytest.raises(RulesetError):
                parse_ruleset(text)
