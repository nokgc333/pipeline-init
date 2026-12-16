import json
import time
import warnings
from dataclasses import FrozenInstanceError
from operator import delitem, methodcaller, setitem
from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pipeline_init import load
from pipeline_init.config.project import ConfigWarning
from pipeline_init.config.rulesets import (
    Ruleset,
    RulesetError,
    load_bundled_ruleset,
    load_ruleset,
    parse_ruleset,
)
from pipeline_init.config.tokens import Token, TokenKind
from pipeline_init.frozen import FrozenDict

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


@pytest.mark.parametrize("suffix", ["", "[placement]\n"])
def test_empty_placement(suffix: str) -> None:
    ruleset = parse_ruleset(VALID + suffix)
    assert ruleset.placement == {}
    assert isinstance(ruleset.placement, FrozenDict)
    assert ruleset.allowed_extensions("") is None
    assert ruleset.allowed_extensions("assets/characters") is None
    direct = Ruleset(ruleset.name, ruleset.version, ruleset.tokens, ruleset.templates)
    assert direct.placement == {}


@pytest.mark.parametrize("folder", ["Assets/hero-01_low", "assets/" + "a" * 255, "console/nul_x"])
def test_parse_placement(folder: str) -> None:
    ruleset = parse_ruleset(VALID + f'[placement]\n"{folder}" = ["hip", "blend", "7z"]\n')
    assert ruleset.placement == {folder: ("hip", "blend", "7z")}
    assert ruleset.folders == ()


@pytest.mark.parametrize("value", ['"assets"', "1", "true", "[]", '["blend"]'])
def test_placement_requires_table(value: str) -> None:
    with pytest.raises(RulesetError) as error:
        parse_ruleset(f"placement = {value}\n" + VALID)
    assert error.value.location == "placement"
    assert "table" in error.value.reason


@pytest.mark.parametrize(
    "folder",
    [
        "",
        "/abs",
        "a//b",
        "a/",
        "..",
        ".",
        "a/../b",
        "a/./b",
        "a\\b",
        "C:x",
        "assets/キャラ",
        "assets/{asset}",
        "a|b",
        "a\nb",
        "asset.",
        "asset ",
        "CON",
        "assets/nUl",
        "assets/COM1",
        "Lpt9",
        "a" * 256,
    ],
)
def test_placement_rejects_invalid_folder(tmp_path: Path, folder: str) -> None:
    path = tmp_path / "ruleset.toml"
    path.write_text(VALID + f'[placement]\n{json.dumps(folder)} = ["blend"]\n', encoding="utf-8")
    with pytest.raises(RulesetError) as error:
        load_ruleset(path)
    assert error.value.source == str(path)
    assert error.value.location == f"placement.{folder}"
    assert error.value.reason


@pytest.mark.parametrize(
    "value",
    [
        '"blend"',
        "1",
        "true",
        "{}",
        "[]",
        "[1]",
        "[true]",
        '["blend", 1]',
        '["blend", "blend"]',
        '[""]',
        '["Blend"]',
        '[".blend"]',
        '["a_b"]',
        '["a-b"]',
        '["blénd"]',
        '["a/b"]',
        '["blend "]',
        '["a\\nb"]',
    ],
)
def test_placement_rejects_invalid_extensions(value: str) -> None:
    with pytest.raises(RulesetError) as error:
        parse_ruleset(VALID + f'[placement]\n"assets/characters" = {value}\n')
    assert error.value.location == "placement.assets/characters"
    assert error.value.reason


@pytest.mark.parametrize("first, second", [("Assets", "assets"), ("assets/Hero", "assets/hero")])
def test_placement_rejects_case_only_collisions(first: str, second: str) -> None:
    with pytest.raises(RulesetError) as error:
        parse_ruleset(VALID + f'[placement]\n"{first}" = ["blend"]\n"{second}" = ["hip"]\n')
    assert error.value.location == f"placement.{second}"
    assert "differ only in case" in error.value.reason
    assert first in error.value.reason and second in error.value.reason


@pytest.mark.parametrize("construction", ["parsed", "direct"])
@pytest.mark.parametrize("operation", ["set", "delete", "clear", "extension", "replace"])
def test_placement_rejects_mutation(construction: str, operation: str) -> None:
    ruleset = parse_ruleset(VALID + '[placement]\nassets = ["blend"]\n')
    if construction == "direct":
        ruleset = Ruleset(
            ruleset.name,
            ruleset.version,
            ruleset.tokens,
            ruleset.templates,
            placement={"assets": ("blend",)},
        )
    placement = ruleset.placement
    assert isinstance(placement, FrozenDict)
    assert placement["assets"] == ("blend",)
    with pytest.raises((TypeError, AttributeError, FrozenInstanceError)):
        if operation == "set":
            setitem(cast(Any, placement), "other", ("hip",))
        elif operation == "delete":
            delitem(cast(Any, placement), "assets")
        elif operation == "clear":
            methodcaller("clear")(placement)
        elif operation == "extension":
            setitem(cast(Any, placement["assets"]), 0, "hip")
        else:
            cast(Any, ruleset).placement = {}
    assert ruleset.placement == {"assets": ("blend",)}


def test_ruleset_copies_and_freezes_placement() -> None:
    parsed = parse_ruleset(VALID)
    extensions = ["blend", "hip"]
    placement = {"assets": extensions}
    ruleset = Ruleset(
        parsed.name,
        parsed.version,
        parsed.tokens,
        parsed.templates,
        placement=cast(Any, placement),
    )
    extensions.clear()
    placement.clear()
    assert ruleset.placement == {"assets": ("blend", "hip")}
    assert isinstance(ruleset.placement, FrozenDict)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "folder, expected",
    [
        ("", None),
        ("docs", None),
        ("docs/assets", None),
        ("assetsx", None),
        ("assets", ("blend",)),
        ("assets/props", ("blend",)),
        ("assets/charactersx", ("blend",)),
        ("assets/characters", ("hip",)),
        ("assets/characters/hero", ("fbx",)),
        ("assets/characters/hero/model", ("fbx",)),
        ("assets/characters/herox", ("hip",)),
        ("assets/characters/other/model", ("hip",)),
    ],
)
def test_allowed_extensions_longest_segment_prefix(
    reverse: bool, folder: str, expected: tuple[str, ...] | None
) -> None:
    entries = [
        '"assets/characters" = ["hip"]',
        '"assets" = ["blend"]',
        '"assets/characters/hero" = ["fbx"]',
    ]
    if reverse:
        entries.reverse()
    ruleset = parse_ruleset(VALID + "[placement]\n" + "\n".join(entries))
    assert ruleset.allowed_extensions(folder) == expected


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


def write_project_ruleset_config(
    root: Path, version: str = "1.0.0", ruleset_file: str | None = None
) -> Path:
    path = root / "pipeline.toml"
    text = (
        '[pipeline]\nschema_version = "1.0"\n[project]\nname = "sample"\n'
        f'ruleset = "game-ue"\nruleset_version = "{version}"\n'
    )
    if ruleset_file is not None:
        text += f"ruleset_file = {json.dumps(ruleset_file)}\n"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("stored", ["rules/local.toml", "../shared/local.toml", "absolute"])
def test_project_ruleset_file_precedes_bundled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stored: str
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    file = tmp_path / "absolute.toml" if stored == "absolute" else root / stored
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(VALID, encoding="utf-8")
    write_project_ruleset_config(root, ruleset_file=str(file) if stored == "absolute" else stored)
    monkeypatch.chdir(tmp_path)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert load(root).ruleset == parse_ruleset(VALID)


def test_explicit_ruleset_precedes_recorded_file(tmp_path: Path) -> None:
    file = tmp_path / "explicit.toml"
    file.write_text(VALID, encoding="utf-8")
    write_project_ruleset_config(tmp_path, ruleset_file="missing.toml")
    assert load(tmp_path, ruleset=str(file)).ruleset == parse_ruleset(VALID)
    with pytest.raises(RulesetError, match="does not match"):
        load(tmp_path, ruleset="generic")


def test_recorded_ruleset_file_name_is_checked(tmp_path: Path) -> None:
    file = tmp_path / "local.toml"
    file.write_text(VALID.replace('"game-ue"', '"other"'), encoding="utf-8")
    write_project_ruleset_config(tmp_path, ruleset_file=file.name)
    with pytest.raises(RulesetError, match="'other' does not match 'game-ue'") as error:
        load(tmp_path)
    assert error.value.location == "ruleset"


def test_missing_recorded_ruleset_file_does_not_fall_back(tmp_path: Path) -> None:
    write_project_ruleset_config(tmp_path, ruleset_file="missing.toml")
    with pytest.raises(RulesetError) as error:
        load(tmp_path)
    assert error.value.location == "project.ruleset_file"
    assert error.value.source == str(tmp_path / "pipeline.toml")
    assert "'missing.toml'" in str(error.value)


def test_custom_ruleset_without_file_error_mentions_recorded_file(tmp_path: Path) -> None:
    path = write_project_ruleset_config(tmp_path)
    path.write_text(path.read_text(encoding="utf-8").replace('"game-ue"', '"custom"'))
    with pytest.raises(RulesetError) as error:
        load(tmp_path)
    assert error.value.source == str(path)
    assert error.value.location == "project.ruleset"
    assert error.value.reason.startswith(
        "'custom' is not a bundled ruleset; pass its file with --ruleset or ruleset="
    )
    assert "ruleset_file" in error.value.reason


@pytest.mark.parametrize("resolution", ["explicit", "recorded", "bundled"])
@pytest.mark.parametrize(
    "recorded, loaded, outcome",
    [
        ("1.0.0", "1.0.0", "silent"),
        ("1.0.0", "1.0.1", "warn"),
        ("1.0.1", "1.0.0", "warn"),
        ("1.0.0", "1.1.0", "warn"),
        ("1.1.0", "1.0.0", "warn"),
        ("1.9.9", "2.0.0", "error"),
        ("2.0.0", "1.9.9", "error"),
        ("0.9.9", "1.0.0", "error"),
        ("1.0.0", "0.9.9", "error"),
        ("1.9.0", "1.10.0", "warn"),
    ],
)
def test_project_ruleset_version_check(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    resolution: str,
    recorded: str,
    loaded: str,
    outcome: str,
) -> None:
    text = VALID.replace("1.0.0", loaded)
    file = tmp_path / "local.toml"
    file.write_text(text, encoding="utf-8")
    config = write_project_ruleset_config(
        tmp_path, recorded, file.name if resolution == "recorded" else None
    )
    if resolution == "bundled":
        monkeypatch.setattr(
            "pipeline_init.config.rulesets.load_bundled_ruleset", lambda name: parse_ruleset(text)
        )
    explicit = str(file) if resolution == "explicit" else None
    if outcome == "error":
        with pytest.raises(RulesetError) as error:
            load(tmp_path, ruleset=explicit)
        assert error.value.source == str(config)
        assert error.value.location == "project.ruleset_version"
        assert recorded in error.value.reason and loaded in error.value.reason
        assert "updat" in error.value.reason.lower()
    elif outcome == "warn":
        with pytest.warns(ConfigWarning) as caught:
            assert load(tmp_path, ruleset=explicit).ruleset.version == loaded
        assert len(caught) == 1
        message = str(caught[0].message)
        assert recorded in message and loaded in message
        assert str(config) in message and "project.ruleset_version" in message
    else:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            assert load(tmp_path, ruleset=explicit).ruleset.version == loaded


@pytest.mark.parametrize("prefix", ["", "exclude = []\n"])
def test_exclude_defaults_to_empty(prefix: str) -> None:
    parsed = parse_ruleset(prefix + VALID)
    direct = Ruleset(parsed.name, parsed.version, parsed.tokens, parsed.templates)
    for ruleset in (parsed, direct):
        assert ruleset.exclude == ()
        assert ruleset.is_excluded("assets/crate.blend") is False


def test_load_exclude(tmp_path: Path) -> None:
    patterns = ["Content/Fab/**", "**/backup/**", "*.blend1"]
    path = tmp_path / "ruleset.toml"
    path.write_text(f"exclude = {json.dumps(patterns)}\n" + VALID, encoding="utf-8")
    ruleset = load_ruleset(path)
    assert ruleset.exclude == tuple(patterns)
    for name in ("Content/Fab/crate.fbx", "assets/backup/crate.blend", "a/b/crate.blend1"):
        assert ruleset.is_excluded(name) is True
    assert ruleset.is_excluded("assets/crate.blend") is False


@pytest.mark.parametrize("value", ['"*.blend1"', "1", "true", "{}", "[1]", '["ok", false]'])
def test_exclude_requires_string_array(value: str) -> None:
    with pytest.raises(RulesetError) as error:
        parse_ruleset(f"exclude = {value}\n" + VALID, source="custom.toml")
    assert error.value.source == "custom.toml"
    assert error.value.location == "exclude"
    assert "array of strings" in error.value.reason


@pytest.mark.parametrize(
    "pattern, reason",
    [
        ("", "empty"),
        ("/assets", "/"),
        ("a\\b", "backslash"),
        ("a//b", "empty segment"),
        ("a/", "empty segment"),
        (".", "."),
        ("a/./b", "."),
        ("..", ".."),
        ("a/../b", ".."),
        ("a**b", "whole segment"),
        ("a/**b", "whole segment"),
        ("a/b**", "whole segment"),
        ("***", "whole segment"),
        ("keep", "duplicate"),
    ],
)
def test_exclude_rejects_invalid_pattern(pattern: str, reason: str) -> None:
    text = f"exclude = {json.dumps(['keep', 'other', pattern])}\n" + VALID
    with pytest.raises(RulesetError) as error:
        parse_ruleset(text, source="custom.toml")
    assert error.value.source == "custom.toml"
    assert error.value.location == "exclude"
    assert "exclude[2]:" in error.value.reason
    assert reason in error.value.reason


@pytest.mark.parametrize(
    "pattern, matches, misses",
    [
        (
            "**/backup/**",
            ("backup", "backup/a", "a/backup", "a/b/backup/c/d"),
            ("backups/a", "a/Backup/b", "a/backupx/b"),
        ),
        ("a/**/b", ("a/b", "a/x/b", "a/x/y/b"), ("x/a/b", "a/b/c", "a/xb", "ab")),
        (
            "Content/Fab/**",
            ("Content/Fab", "Content/Fab/a", "Content/Fab/a/b"),
            ("x/Content/Fab/a", "Content/Fabric/a", "content/Fab/a"),
        ),
        ("**/file", ("file", "a/file", "a/b/file"), ("file/a", "a/files")),
        ("**", ("a", "a/b", "a/b/c"), ()),
        ("a/**/**/b", ("a/b", "a/x/b", "a/x/y/b"), ("a/b/c", "x/a/b")),
        (
            "assets/*.blend",
            ("assets/.blend", "assets/a.blend"),
            ("assets/a/b.blend", "x/assets/a.blend", "assets/a.blend1"),
        ),
        ("a/?.txt", ("a/x.txt", "a/é.txt"), ("a/.txt", "a/xy.txt", "a/x/y.txt")),
        (
            "*.blend1",
            (".blend1", "a.blend1", "a/b/c.blend1"),
            ("a.blend", "a.BLEND1", "a.blend1/child"),
        ),
        (
            "backup",
            ("backup", "a/backup", "a/b/backup"),
            ("backup/file", "a/backup/file", "backups"),
        ),
        ("Content/Fab", ("Content/Fab",), ("Content/Fab/a", "a/Content/Fab")),
        ("a/[x]+.txt", ("a/[x]+.txt",), ("a/x.txt", "a/xx.txt", "a/[x]+Xtxt")),
        ("a/(x){2}^$|.txt", ("a/(x){2}^$|.txt",), ("a/xx.txt", "a/x.txt")),
        ("Assets/Crate", ("Assets/Crate",), ("assets/Crate", "Assets/crate")),
    ],
)
def test_exclude_pattern_semantics(
    pattern: str, matches: tuple[str, ...], misses: tuple[str, ...]
) -> None:
    ruleset = parse_ruleset(f"exclude = {json.dumps([pattern])}\n" + VALID)
    for path in matches:
        assert ruleset.is_excluded(path) is True, (pattern, path)
    for path in misses:
        assert ruleset.is_excluded(path) is False, (pattern, path)


def test_exclude_patterns_are_case_sensitive_and_ruleset_local() -> None:
    first = parse_ruleset('exclude = ["Assets", "assets"]\n' + VALID)
    second = parse_ruleset('exclude = ["docs"]\n' + VALID)
    assert first.exclude == ("Assets", "assets")
    for _ in range(2):
        assert first.is_excluded("assets") is True
        assert first.is_excluded("docs") is False
        assert second.is_excluded("assets") is False
        assert second.is_excluded("docs") is True


@pytest.mark.parametrize("construction", ["parsed", "direct"])
@pytest.mark.parametrize("operation", ["item", "append", "replace"])
def test_exclude_rejects_mutation(construction: str, operation: str) -> None:
    ruleset = parse_ruleset('exclude = ["*.blend1"]\n' + VALID)
    if construction == "direct":
        patterns = ["*.blend1"]
        ruleset = cast(Any, Ruleset)(
            ruleset.name, ruleset.version, ruleset.tokens, ruleset.templates, exclude=patterns
        )
        patterns.clear()
    assert ruleset.exclude == ("*.blend1",)
    with pytest.raises((TypeError, AttributeError, FrozenInstanceError)):
        if operation == "item":
            setitem(cast(Any, ruleset.exclude), 0, "*")
        elif operation == "append":
            methodcaller("append", "*")(ruleset.exclude)
        else:
            cast(Any, ruleset).exclude = ()
    assert ruleset.exclude == ("*.blend1",)
    assert ruleset.is_excluded("crate.blend1") is True
    assert ruleset.is_excluded("crate.blend") is False


@pytest.mark.parametrize("section", ["layout", "placement"])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "first, second, prefix_a, prefix_b",
    [
        ("Assets/props", "assets/characters", "Assets", "assets"),
        ("assets/Props/mesh", "assets/props/material", "assets/Props", "assets/props"),
        ("Assets", "assets/characters", "Assets", "assets"),
    ],
)
def test_folder_prefix_case_collisions(
    section: str, reverse: bool, first: str, second: str, prefix_a: str, prefix_b: str
) -> None:
    if reverse:
        first, second = second, first
        prefix_a, prefix_b = prefix_b, prefix_a
    if section == "layout":
        suffix = f"[layout]\nfolders = {json.dumps([first, second])}\n"
        location = "layout.folders"
    else:
        suffix = f'[placement]\n"{first}" = ["blend"]\n"{second}" = ["hip"]\n'
        location = f"placement.{second}"
    with pytest.raises(RulesetError) as error:
        parse_ruleset(VALID + suffix)
    assert error.value.location == location
    assert error.value.reason == f"folders differ only in case: {prefix_a!r}, {prefix_b!r}"


@settings(deadline=None)
@given(
    parts=st.lists(
        st.text(alphabet="abcXYZ09[]+.$^|(){}", min_size=1, max_size=8), min_size=2, max_size=4
    ).filter(lambda parts: all(p not in {".", ".."} for p in parts))
)
def test_literal_exclude_matches_exact_path(parts: list[str]) -> None:
    path = "/".join(parts)
    ruleset = parse_ruleset(f"exclude = {json.dumps([path])}\n" + VALID)
    assert ruleset.is_excluded(path) is True
    assert ruleset.is_excluded("prefix/" + path) is False
    assert ruleset.is_excluded(path + "/child") is False
    assert ruleset.is_excluded(path + "x") is False


def test_exclude_matching_stays_fast_on_long_paths() -> None:
    # Regression: translating "**" to nested regex groups backtracked for hours on long paths.
    ruleset = parse_ruleset(
        'exclude = ["**/**/**/**/x", "**/*/**/*/**/y"]\n'
        '[ruleset]\nname = "x"\nversion = "1.0.0"\n'
        '[tokens.asset]\nkind = "name"\n[templates]\nfile = "{asset}"\n'
    )
    long_path = "/".join(["a"] * 2000) + "/z"
    started = time.perf_counter()
    assert not ruleset.is_excluded(long_path)
    assert time.perf_counter() - started < 0.5
    assert ruleset.is_excluded("a/b/x")
    assert ruleset.is_excluded("x")
    assert not ruleset.is_excluded("q/y")
    assert ruleset.is_excluded("q/w/y")


@pytest.mark.parametrize("index", range(3))
@pytest.mark.parametrize("digits", [9, 10, 4301])
def test_ruleset_version_component_digit_limit(index: int, digits: int) -> None:
    """Validate every semantic-version component before integer comparisons occur."""
    parts = ["1", "0", "0"]
    parts[index] = parts[index].zfill(digits)
    version = ".".join(parts)
    text = VALID.replace('version = "1.0.0"', f'version = "{version}"')
    if digits == 9:
        assert parse_ruleset(text).version == version
    else:
        with pytest.raises(RulesetError) as error:
            parse_ruleset(text, "rules.toml")
        assert error.value.source == "rules.toml"
        assert error.value.location == "ruleset.version"
        assert error.value.reason == "expected semantic version (at most 9 digits per number)"


@pytest.mark.parametrize(
    ("path", "expected"),
    [("assets/backup/hero.blend", True), ("assets/backup", True), ("assets/hero.blend", False)],
)
def test_is_excluded_tree_covers_files_under_an_excluded_folder(path: str, expected: bool) -> None:
    ruleset = load_bundled_ruleset("generic")
    assert ruleset.is_excluded_tree(path) is expected
