import io
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from pipeline_init.config.rulesets import (
    BUNDLED_RULESETS,
    RulesetError,
    load_bundled_ruleset,
    load_ruleset,
    parse_ruleset,
)
from pipeline_init.config.tokens import Token, TokenKind
from pipeline_init.messages import msg

BASE = '[ruleset]\nname = "test"\nversion = "1.0.0"\n'


def ruleset_text(location: str, count: int) -> str:
    if location == "tokens":
        return (
            BASE
            + "[tokens]\n[templates]\n"
            + "".join(f'[tokens.t{i}]\nkind = "name"\n' for i in range(count))
        )
    if location == "templates":
        return (
            BASE
            + '[tokens.asset]\nkind = "name"\n[templates]\n'
            + "".join(f't{i} = "{{asset}}"\n' for i in range(count))
        )
    if location == "exclude":
        return f"exclude = {json.dumps([f'p{i}' for i in range(count)])}\n" + ruleset_text(
            "tokens", 0
        )
    if location == "layout.folders":
        return (
            ruleset_text("tokens", 0)
            + "[layout]\nfolders = "
            + json.dumps([f"f{i}" for i in range(count)])
        )
    return (
        ruleset_text("tokens", 0)
        + "[placement]\n"
        + "".join(f'f{i} = ["png"]\n' for i in range(count))
    )


@pytest.mark.parametrize(
    ("location", "maximum", "key"),
    [
        ("tokens", 64, "tokens_limit"),
        ("templates", 64, "templates_limit"),
        ("exclude", 256, "excludes_limit"),
        ("layout.folders", 512, "folders_limit"),
        ("placement", 512, "placement_limit"),
    ],
)
@pytest.mark.parametrize("extra", [0, 1])
def test_count_limits(location: str, maximum: int, key: str, extra: int) -> None:
    text = ruleset_text(location, maximum + extra)
    if extra:
        with pytest.raises(RulesetError) as caught:
            parse_ruleset(text, "limits.toml")
        assert caught.value.source == "limits.toml"
        assert caught.value.location == location
        assert caught.value.reason == msg(f"ruleset.{key}", maximum=maximum)
    else:
        ruleset = parse_ruleset(text)
        field = "folders" if location == "layout.folders" else location
        assert len(getattr(ruleset, field)) == maximum


@pytest.mark.parametrize("extra", [0, 1])
@pytest.mark.parametrize("via_toml", [False, True])
def test_enum_values_limit(extra: int, via_toml: bool) -> None:
    values = tuple(f"v{i}" for i in range(256 + extra))
    text = BASE + f'[tokens.choice]\nkind = "enum"\nvalues = {json.dumps(values)}\n[templates]\n'
    if extra:
        with pytest.raises(RulesetError if via_toml else ValueError) as caught:
            if via_toml:
                parse_ruleset(text, "limits.toml")
            else:
                Token("choice", TokenKind.ENUM, values=values)
        reason = msg("ruleset.enum_values_limit", maximum=256)
        if via_toml:
            assert isinstance(caught.value, RulesetError)
            assert caught.value.source == "limits.toml"
            assert caught.value.location == "tokens.choice"
            assert caught.value.reason == msg("ruleset.token_error", detail=reason)
        else:
            assert caught.value.args == (reason,)
    elif via_toml:
        assert parse_ruleset(text).tokens[0].values == values
    else:
        assert Token("choice", TokenKind.ENUM, values=values).values == values


@pytest.mark.parametrize("extra", [0, 1])
@pytest.mark.parametrize("character", ["a", "あ"])
@pytest.mark.parametrize("from_file", [False, True])
def test_ruleset_byte_limit(tmp_path: Path, extra: int, character: str, from_file: bool) -> None:
    prefix = ruleset_text("tokens", 0) + "#"
    remaining = 65536 + extra - len(prefix.encode("utf-8"))
    size = len(character.encode("utf-8"))
    text = prefix + character * (remaining // size) + " " * (remaining % size)
    path = tmp_path / "limits.toml"
    path.write_bytes(text.encode("utf-8"))
    if extra:
        with pytest.raises(RulesetError) as caught:
            load_ruleset(path) if from_file else parse_ruleset(text, str(path))
        assert caught.value.source == str(path)
        assert caught.value.location == ("file" if from_file else "ruleset")
        assert caught.value.reason == msg("ruleset.bytes_limit", maximum=65536)
    else:
        assert (load_ruleset(path) if from_file else parse_ruleset(text)).name == "test"


def test_oversized_file_read_is_bounded(tmp_path: Path) -> None:
    path = tmp_path / "huge.toml"
    path.write_bytes(b"\xff" * 131072)
    stream = io.BytesIO(path.read_bytes())
    with (
        patch.object(Path, "open", return_value=stream),
        patch.object(stream, "read", wraps=stream.read) as read,
    ):
        with pytest.raises(RulesetError) as caught:
            load_ruleset(path)
        read.assert_called_once_with(65537)
    assert caught.value.location == "file"
    assert caught.value.reason == msg("ruleset.bytes_limit", maximum=65536)


def test_size_limit_precedes_toml_parsing() -> None:
    with pytest.raises(RulesetError) as caught:
        parse_ruleset("[" * 65537)
    assert caught.value.location == "ruleset"


@pytest.mark.parametrize(
    ("location", "text"),
    [
        ("tokens", BASE + "[tokens]\n" + "".join(f"t{i} = 1\n" for i in range(65))),
        ("templates", BASE + "[tokens]\n[templates]\n" + "".join(f"t{i} = 1\n" for i in range(65))),
        ("exclude", "exclude = " + json.dumps(["/bad"] * 257) + "\n" + ruleset_text("tokens", 0)),
        (
            "layout.folders",
            ruleset_text("tokens", 0) + "[layout]\nfolders = " + json.dumps(["../bad"] * 513),
        ),
        (
            "placement",
            ruleset_text("tokens", 0)
            + "[placement]\n"
            + "".join(f'"../f{i}" = []\n' for i in range(513)),
        ),
    ],
)
def test_count_limit_precedes_item_validation(location: str, text: str) -> None:
    with pytest.raises(RulesetError) as caught:
        parse_ruleset(text)
    assert caught.value.location == location
    assert "must not exceed" in caught.value.reason


def test_duplicate_folder_error_is_preserved() -> None:
    text = ruleset_text("tokens", 0) + '[layout]\nfolders = ["assets", "other", "assets"]\n'
    with pytest.raises(RulesetError) as caught:
        parse_ruleset(text)
    assert caught.value.location == "layout.folders"
    assert caught.value.reason == "duplicate folder: 'assets'"


@pytest.mark.parametrize("name", BUNDLED_RULESETS)
def test_bundled_rulesets_fit_limits(name: str) -> None:
    assert load_bundled_ruleset(name).name == name


@pytest.mark.parametrize("newline", ["\r", "\r\n"])
def test_file_newline_handling_is_preserved(tmp_path: Path, newline: str) -> None:
    text = ruleset_text("tokens", 0)
    path = tmp_path / "newlines.toml"
    path.write_bytes(text.replace("\n", newline).encode("utf-8"))
    assert load_ruleset(path) == parse_ruleset(text)


def test_enum_count_precedes_value_validation() -> None:
    with pytest.raises(ValueError) as caught:
        Token("choice", TokenKind.ENUM, values=("../bad",) * 257)
    assert caught.value.args == (msg("ruleset.enum_values_limit", maximum=256),)


def test_invalid_utf8_file_keeps_file_error(tmp_path: Path) -> None:
    path = tmp_path / "invalid.toml"
    path.write_bytes(b"\xff")
    with pytest.raises(RulesetError) as caught:
        load_ruleset(path)
    assert caught.value.source == str(path)
    assert caught.value.location == "file"
    assert isinstance(caught.value.__cause__, UnicodeDecodeError)


def test_lone_surrogate_in_text_is_measured_not_crashed() -> None:
    text = ruleset_text("tokens", 0) + "# \ud800\n"
    assert parse_ruleset(text).name == "test"


def test_lone_surrogate_text_over_limit_is_rejected() -> None:
    text = ruleset_text("tokens", 0) + "# " + "\ud800" * 65536 + "\n"
    with pytest.raises(RulesetError) as caught:
        parse_ruleset(text)
    assert caught.value.location == "ruleset"


@pytest.mark.parametrize("values", [None, 5])
def test_enum_without_a_usable_values_tuple_keeps_value_error(values: object) -> None:
    with pytest.raises((ValueError, TypeError)) as caught:
        Token("choice", TokenKind.ENUM, values=values)  # type: ignore[arg-type]
    assert isinstance(caught.value, ValueError) == (values is None)
