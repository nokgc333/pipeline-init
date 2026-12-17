"""Specify version overflow settings in ruleset parsing and the bundled schema."""

import json
import tomllib
from importlib.resources import files

import pytest
from jsonschema import Draft202012Validator, ValidationError

from pipeline_init.config.rulesets import RulesetError, parse_ruleset

RULESET = """[ruleset]
name = "custom"
version = "1.0.0"
[tokens.asset]
kind = "name"
[tokens.revision]
kind = "version"
width = 3
[templates]
file = "{asset}_v{revision}.blend"
"""


@pytest.mark.parametrize("policy", [None, "grow", "fail"])
def test_version_overflow_default_and_explicit_policy(policy: str | None) -> None:
    """Retain grow by default and preserve either explicitly configured policy."""
    text = RULESET
    if policy is not None:
        text = text.replace("width = 3", f'width = 3\noverflow = "{policy}"')
    ruleset = parse_ruleset(text)
    token = next(token for token in ruleset.tokens if token.name == "revision")
    assert getattr(token, "overflow", None) == (policy or "grow")
    assert ruleset.templates["file"].parse("tree_v1000.blend")["revision"] == "1000"


@pytest.mark.parametrize("value", ['"stop"', '"GROW"', '""', "1", "true", "[]", "{}"])
def test_invalid_overflow_reports_allowed_policies(value: str) -> None:
    """Report the precise overflow field and its accepted values rather than unknown key."""
    text = RULESET.replace("width = 3", f"width = 3\noverflow = {value}")
    with pytest.raises(RulesetError) as raised:
        parse_ruleset(text, "custom.toml")
    assert raised.value.source == "custom.toml"
    assert raised.value.location == "tokens.revision.overflow"
    assert "grow" in raised.value.reason and "fail" in raised.value.reason


@pytest.mark.parametrize(
    "definition",
    ['kind = "name"', 'kind = "number"\nwidth = 3', 'kind = "enum"\nvalues = ["tree"]'],
)
@pytest.mark.parametrize("policy", ["grow", "fail"])
def test_overflow_is_only_valid_on_version_tokens(definition: str, policy: str) -> None:
    """Reject overflow even if its value is valid when the token has another kind."""
    text = RULESET.replace('kind = "name"', f'{definition}\noverflow = "{policy}"')
    with pytest.raises(RulesetError) as raised:
        parse_ruleset(text, "custom.toml")
    assert raised.value.source == "custom.toml"
    assert raised.value.location == "tokens.asset.overflow"
    assert "version" in raised.value.reason.lower()


@pytest.mark.parametrize("policy", [None, "grow", "fail"])
def test_schema_accepts_version_overflow(policy: str | None) -> None:
    """Allow the optional version-only enum in the published ruleset schema."""
    schema = json.loads(
        files("pipeline_init.schemas").joinpath("ruleset.schema.json").read_text("utf-8")
    )
    text = RULESET
    if policy is not None:
        text = text.replace("width = 3", f'width = 3\noverflow = "{policy}"')
    Draft202012Validator(schema).validate(tomllib.loads(text))


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        (kind, value)
        for kind in ("version", "name", "number", "enum")
        for value in ('"grow"', '"fail"', '"other"', "true", "1")
        if kind != "version" or value not in {'"grow"', '"fail"'}
    ],
)
def test_schema_rejects_invalid_overflow_combinations(kind: str, value: str) -> None:
    """Constrain both the value and the token kind in the schema."""
    definition: dict[str, object] = {"kind": kind, "overflow": tomllib.loads(f"x = {value}")["x"]}
    if kind in {"version", "number"}:
        definition["width"] = 3
    elif kind == "enum":
        definition["values"] = ["tree"]
    document = tomllib.loads(RULESET)
    document["tokens"]["revision"] = definition
    schema = json.loads(
        files("pipeline_init.schemas").joinpath("ruleset.schema.json").read_text("utf-8")
    )
    with pytest.raises(ValidationError):
        Draft202012Validator(schema).validate(document)
