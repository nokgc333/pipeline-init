from operator import delitem, methodcaller, setitem
from pathlib import Path
from typing import Any, cast

import pytest

from pipeline_init.config.rulesets import Ruleset, RulesetError, load_ruleset, parse_ruleset
from pipeline_init.config.tokens import Token, TokenKind

VALID: str = """[ruleset]
name = "game-ue"
version = "1.0.0"

[tokens.asset]
kind = "name"

[tokens.task]
kind = "enum"
values = ["model", "rig", "anim"]

[tokens.version]
kind = "version"
width = 3

[tokens.ext]
kind = "enum"
values = ["blend", "fbx"]

[templates]
file = "{asset}_{task}_v{version}.{ext}"
"""

INVALID_CASES: list[object] = [
    pytest.param(
        VALID.replace("[ruleset]", "layout = 1\n[ruleset]"),
        "layout",
        "table",
        id="layout-table",
    ),
    pytest.param(VALID + "[layout]\nother = []\n", "layout.other", "unknown key", id="layout-key"),
    pytest.param(VALID + "[layout]\n", "layout.folders", "array of strings", id="folders-missing"),
    pytest.param(
        VALID + '[layout]\nfolders = "assets"\n',
        "layout.folders",
        "array of strings",
        id="folders-type",
    ),
    pytest.param(
        VALID + '[layout]\nfolders = ["assets", 1]\n',
        "layout.folders",
        "array of strings",
        id="folders-number",
    ),
    *[
        pytest.param(
            VALID + f"[layout]\nfolders = ['{entry}']\n",
            "layout.folders",
            "invalid folder",
            id=case,
        )
        for entry, case in [
            ("", "folder-empty"),
            ("/abs", "folder-absolute"),
            ("a//b", "folder-empty-part"),
            ("..", "folder-parent"),
            (".", "folder-dot"),
            ("a/../b", "folder-traversal"),
            ("a\\b", "folder-backslash"),
            ("C:x", "folder-drive"),
            ("assets/キャラ", "folder-unicode"),
        ]
    ],
    pytest.param(
        VALID + '[layout]\nfolders = ["assets", "assets"]\n',
        "layout.folders",
        "duplicate folder",
        id="folders-duplicate",
    ),
    pytest.param(
        VALID + '[layout]\nfolders = ["Assets", "assets"]\n',
        "layout.folders",
        "differ only in case",
        id="folders-case",
    ),
    pytest.param("[ruleset\n", "syntax", "line 1, column", id="syntax"),
    pytest.param("", "ruleset", "table", id="ruleset"),
    pytest.param(VALID.replace("name =", "other ="), "ruleset.name", "string", id="name"),
    pytest.param(VALID.replace("1.0.0", "1"), "ruleset.version", "semantic version", id="version"),
    pytest.param(VALID.split("[tokens.asset]")[0], "tokens", "table", id="tokens"),
    pytest.param(VALID + "[tokens]\nbad = 1\n", "tokens.bad", "table", id="token-table"),
    pytest.param(VALID.replace("width", "bad"), "tokens.version.bad", "unknown key", id="key"),
    pytest.param(VALID.replace('kind = "name"', ""), "tokens.asset.kind", "None", id="no-kind"),
    pytest.param(VALID.replace('"name"', "1"), "tokens.asset.kind", "1", id="kind-type"),
    pytest.param(
        VALID.replace('"name"', '"numbr"'), "tokens.asset.kind", "'numbr'", id="unknown-kind"
    ),
    pytest.param(
        VALID.replace("[tokens.asset]", "[tokens.asset]\npattern = 1"),
        "tokens.asset.pattern",
        "string",
        id="pattern",
    ),
    pytest.param(
        VALID.replace('"model"', "1"), "tokens.task.values", "array of strings", id="values"
    ),
    pytest.param(VALID.replace("3", '"3"'), "tokens.version.width", "integer", id="width"),
    pytest.param(VALID.replace("3", "true"), "tokens.version.width", "integer", id="bool"),
    pytest.param(
        VALID.replace('"name"', '"number"'),
        "tokens.asset",
        "width must be an int >= 1",
        id="token-error",
    ),
    pytest.param(VALID.split("[templates]")[0], "templates", "table", id="templates"),
    pytest.param(
        VALID.split("file =")[0] + "file = 1", "templates.file", "string", id="template-type"
    ),
    pytest.param(
        VALID.replace("{asset}", "}"),
        "templates.file",
        "unmatched closing brace",
        id="template-error",
    ),
    pytest.param(
        VALID.replace('kind = "name"', 'kind = "name"\npattern = "(?P<asset>x)"'),
        "templates.file",
        "invalid pattern",
        id="pattern-clash",
    ),
    pytest.param(
        VALID.replace("{asset}", "{bad}"),
        "templates.file",
        "undefined token: bad",
        id="undefined-token",
    ),
]


def test_parse_ruleset() -> None:
    ruleset: Ruleset = parse_ruleset(VALID)
    assert ruleset.name == "game-ue"
    assert ruleset.version == "1.0.0"
    assert ruleset.tokens == (
        Token("asset", TokenKind.NAME),
        Token("task", TokenKind.ENUM, values=("model", "rig", "anim")),
        Token("version", TokenKind.VERSION, width=3),
        Token("ext", TokenKind.ENUM, values=("blend", "fbx")),
    )
    assert list(ruleset.templates) == ["file"]
    assert ruleset.templates["file"].parse("chair_model_v003.blend") == {
        "asset": "chair",
        "task": "model",
        "version": "003",
        "ext": "blend",
    }


def test_load_ruleset(tmp_path: Path) -> None:
    path = tmp_path / "ruleset.toml"
    path.write_text(VALID, encoding="utf-8")
    assert load_ruleset(path) == parse_ruleset(VALID)
    path.write_text("[ruleset\n", encoding="utf-8")
    with pytest.raises(RulesetError) as error:
        load_ruleset(path)
    assert error.value.source == str(path)
    assert str(error.value).startswith(f"{path}: syntax: ")


@pytest.mark.parametrize("toml_text, location, reason_keyword", INVALID_CASES)
def test_invalid_ruleset(toml_text: str, location: str, reason_keyword: str) -> None:
    with pytest.raises(RulesetError) as error:
        parse_ruleset(toml_text)
    assert isinstance(error.value, ValueError)
    assert error.value.location == location
    assert reason_keyword in str(error.value)
    assert str(error.value).startswith("<string>: ")
    if location.endswith(".kind"):
        assert "kind" in str(error.value)


def test_ruleset_folders() -> None:
    ruleset: Ruleset = parse_ruleset(
        VALID + '[layout]\nfolders = ["docs", "assets/characters", "assets/props"]\n'
    )
    assert ruleset.folders == ("docs", "assets/characters", "assets/props")
    assert parse_ruleset(VALID).folders == ()


@pytest.mark.parametrize(
    "toml_text, location, reason",
    [
        pytest.param(
            VALID.replace('"model"', '"../x"'),
            "tokens.task",
            "contains a path separator",
            id="enum-traversal",
        ),
        pytest.param(
            VALID.replace("{asset}_", "../{asset}_"),
            "templates.file",
            "relative path component",
            id="template-relative",
        ),
    ],
)
def test_path_safe_ruleset_load(tmp_path: Path, toml_text: str, location: str, reason: str) -> None:
    path: Path = tmp_path / "unsafe.toml"
    path.write_text(toml_text, encoding="utf-8")
    with pytest.raises(RulesetError, match=reason) as error:
        load_ruleset(path)
    assert error.value.source == str(path)
    assert error.value.location == location
    assert location in str(error.value)


@pytest.mark.parametrize("construction", ["parsed", "direct"])
@pytest.mark.parametrize("operation", ["set", "delete", "clear"])
def test_templates_reject_mutation(construction: str, operation: str) -> None:
    ruleset = parse_ruleset(VALID)
    if construction == "direct":
        ruleset = Ruleset(ruleset.name, ruleset.version, ruleset.tokens, dict(ruleset.templates))
    before = dict(ruleset.templates)
    with pytest.raises((TypeError, AttributeError)):
        if operation == "set":
            setitem(cast(Any, ruleset.templates), "other", ruleset.templates["file"])
        elif operation == "delete":
            delitem(cast(Any, ruleset.templates), "file")
        else:
            methodcaller("clear")(ruleset.templates)
    assert ruleset.templates == before


def test_ruleset_copies_templates() -> None:
    parsed = parse_ruleset(VALID)
    templates = dict(parsed.templates)
    ruleset = Ruleset(parsed.name, parsed.version, parsed.tokens, templates)
    templates.clear()
    assert ruleset.templates == parsed.templates


def test_ruleset_freezes_token_and_folder_sequences() -> None:
    token = Token(name="asset", kind=TokenKind.NAME)
    ruleset = Ruleset("custom", "1.0.0", [token], {}, ["assets"])  # type: ignore[arg-type]
    assert ruleset.tokens == (token,)
    assert ruleset.folders == ("assets",)
