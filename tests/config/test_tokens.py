import re
from dataclasses import FrozenInstanceError
from unittest.mock import Mock

import pytest

from pipeline_init.config import tokens
from pipeline_init.config.tokens import (
    DEFAULT_NAME_PATTERN,
    Token,
    TokenKind,
    unsafe_path_reason,
    unsafe_value_reason,
)

NAME_MATCHES_DEFAULT_PATTERN_CASES = [
    ("asset1", True),
    ("a", True),
    ("", False),
    ("Asset", False),
    ("1asset", False),
    ("asset_tail", False),
    ("asset\n", False),
]
NAME_MATCHES_CUSTOM_PATTERN_CASES = [
    ("AB", True),
    ("ab", False),
    ("ABC", False),
    ("AB\n", False),
]
ENUM_MATCHES_CASES = [
    ("low", True),
    ("high", True),
    ("LOW", False),
    ("lower", False),
    ("", False),
]
NUMBER_MATCHES_CASES = [
    ("010", True),
    ("000", True),
    ("999", True),
    ("1000", False),
    ("0100", False),
    ("01", False),
    ("", False),
    ("\uff13", False),
    ("\uff13\uff13\uff13", False),
    ("-10", False),
    ("1.0", False),
    ("abc", False),
    (" 10", False),
    ("010\n", False),
]
VERSION_MATCHES_CASES = [
    ("010", True),
    ("000", True),
    ("999", True),
    ("1000", True),
    ("0100", True),
    ("01", False),
    ("", False),
    ("\uff13", False),
    ("\uff13\uff13\uff13", False),
    ("-10", False),
    ("1.0", False),
    ("abc", False),
    (" 10", False),
    ("010\n", False),
]
INVALID_NAME_CONFIGURATION_CASES = [
    ("[", (), None, "pattern|regex|regular expression"),
    ("", (), None, "pattern"),
    (None, ("x",), None, "values"),
    (None, (), 1, "width"),
]
INVALID_ENUM_CONFIGURATION_CASES = [
    (None, (), None, "values|empty"),
    (None, ("",), None, "empty"),
    (None, ("x", "x"), None, "duplicate"),
    ("x", ("x",), None, "pattern"),
    (None, ("x",), 1, "width"),
]
INVALID_DIGIT_CONFIGURATION_CASES = [
    (None, (), None, "width"),
    (None, (), 0, "width"),
    (None, (), -1, "width"),
    (None, (), True, "width"),
    ("x", (), 3, "pattern"),
    (None, ("x",), 3, "values"),
]


def test_default_name_pattern() -> None:
    assert DEFAULT_NAME_PATTERN == r"[a-z][a-z0-9]*"
    assert Token("asset_1", TokenKind.NAME).name == "asset_1"


@pytest.mark.parametrize("value, expected", NAME_MATCHES_DEFAULT_PATTERN_CASES)
def test_name_matches_default_pattern(value: str, expected: bool) -> None:
    assert Token("asset", TokenKind.NAME).matches(value) is expected


@pytest.mark.parametrize("value, expected", NAME_MATCHES_CUSTOM_PATTERN_CASES)
def test_name_matches_custom_pattern(value: str, expected: bool) -> None:
    assert Token("asset", TokenKind.NAME, pattern=r"[A-Z]{2}").matches(value) is expected


@pytest.mark.parametrize("value, expected", ENUM_MATCHES_CASES)
def test_enum_matches(value: str, expected: bool) -> None:
    assert Token("asset", TokenKind.ENUM, values=("low", "high")).matches(value) is expected


@pytest.mark.parametrize("value, expected", NUMBER_MATCHES_CASES)
def test_number_matches(value: str, expected: bool) -> None:
    assert Token("version", TokenKind.NUMBER, width=3).matches(value) is expected


@pytest.mark.parametrize("value, expected", VERSION_MATCHES_CASES)
def test_version_matches(value: str, expected: bool) -> None:
    assert Token("version", TokenKind.VERSION, width=3).matches(value) is expected


@pytest.mark.parametrize("name", ["", "Asset", "1asset", "asset-", "asset\n"])
def test_invalid_name(name: str) -> None:
    with pytest.raises(ValueError, match="name") as error:
        Token(name, TokenKind.NAME)
    assert name in str(error.value)


@pytest.mark.parametrize("pattern, values, width, problem", INVALID_NAME_CONFIGURATION_CASES)
def test_invalid_name_configuration(
    pattern: str | None, values: tuple[str, ...], width: int | None, problem: str
) -> None:
    with pytest.raises(ValueError, match=problem) as error:
        Token("asset", TokenKind.NAME, pattern, values, width)
    assert "asset" in str(error.value)


@pytest.mark.parametrize("pattern, values, width, problem", INVALID_ENUM_CONFIGURATION_CASES)
def test_invalid_enum_configuration(
    pattern: str | None, values: tuple[str, ...], width: int | None, problem: str
) -> None:
    with pytest.raises(ValueError, match=problem) as error:
        Token("asset", TokenKind.ENUM, pattern, values, width)
    assert "asset" in str(error.value)


@pytest.mark.parametrize("kind", [TokenKind.NUMBER, TokenKind.VERSION])
@pytest.mark.parametrize("pattern, values, width, problem", INVALID_DIGIT_CONFIGURATION_CASES)
def test_invalid_digit_configuration(
    kind: TokenKind, pattern: str | None, values: tuple[str, ...], width: int | None, problem: str
) -> None:
    with pytest.raises(ValueError, match=problem) as error:
        Token("asset", kind, pattern, values, width)
    assert "asset" in str(error.value)


@pytest.mark.parametrize("attribute", ["name", "kind", "pattern", "values", "width"])
def test_token_is_immutable(attribute: str) -> None:
    with pytest.raises(FrozenInstanceError):
        setattr(Token("asset", TokenKind.NAME), attribute, "changed")


@pytest.mark.parametrize(
    "value, reason",
    [
        pytest.param("a/b", "contains a path separator", id="slash"),
        pytest.param("a\\b", "contains a path separator", id="backslash"),
        pytest.param("/tmp/x", "contains a path separator", id="absolute"),
        pytest.param(".", "is a relative path component", id="dot"),
        pytest.param("..", "is a relative path component", id="parent"),
        pytest.param("a..b", None, id="embedded-dots"),
        pytest.param("v.1", None, id="version-dot"),
        pytest.param("x", None, id="plain"),
    ],
)
def test_path_safe_value_reason(value: str, reason: str | None) -> None:
    assert unsafe_value_reason(value) == reason


@pytest.mark.parametrize(
    "value, reason",
    [
        pytest.param("a/b", "contains a path separator", id="slash"),
        pytest.param("..", "is a relative path component", id="parent"),
    ],
)
def test_path_safe_enum_values(value: str, reason: str) -> None:
    with pytest.raises(ValueError, match=reason) as error:
        Token("asset", TokenKind.ENUM, values=(value,))
    assert "asset" in str(error.value)
    assert repr(value) in str(error.value)


@pytest.mark.parametrize(
    "value, expected",
    [
        pytest.param("../x", False, id="traversal"),
        pytest.param("ok", True, id="safe"),
    ],
)
def test_path_safe_name_matches(value: str, expected: bool) -> None:
    assert Token("asset", TokenKind.NAME, pattern=".+").matches(value) is expected


@pytest.mark.parametrize(
    "path, reason",
    [
        pytest.param("a\\b", "contains a backslash", id="backslash"),
        pytest.param("/a\\b", "contains a backslash", id="backslash-before-absolute"),
        pytest.param("/tmp/x", "is an absolute path", id="absolute"),
        pytest.param("", "has an empty path segment", id="empty"),
        pytest.param("a//b", "has an empty path segment", id="empty-middle"),
        pytest.param("a/", "has an empty path segment", id="empty-end"),
        pytest.param("../", "has an empty path segment", id="empty-before-relative"),
        pytest.param(".", "contains a relative path component", id="dot"),
        pytest.param("..", "contains a relative path component", id="parent"),
        pytest.param("a/../b", "contains a relative path component", id="relative-middle"),
        pytest.param("a/b/c", None, id="folder"),
        pytest.param("a..b/c", None, id="embedded-dots"),
    ],
)
def test_path_safe_path_reason(path: str, reason: str | None) -> None:
    assert unsafe_path_reason(path) == reason


WINDOWS_UNSAFE_VALUES = [
    *[
        (f"a{char}b", f"contains a character not allowed on Windows: {char!r}")
        for char in ':<>"|?*' + "".join(map(chr, range(32)))
    ],
    *[
        (name, "is a reserved name on Windows")
        for stem in (
            "CON",
            "PRN",
            "AUX",
            "NUL",
            *(f"{prefix}{digit}" for prefix in ("COM", "LPT") for digit in range(1, 10)),
        )
        for name in (stem.lower(), f"{stem}.txt", f"{stem.title()}.hip.bak")
    ],
    ("asset.", "ends with a dot or space"),
    ("asset ", "ends with a dot or space"),
    ("a" * 256, "path segment is longer than 255 bytes"),
    ("é" * 128, "path segment is longer than 255 bytes"),
]


def test_name_byte_limit_constants() -> None:
    assert getattr(tokens, "MAX_SEGMENT_BYTES", None) == 255
    assert getattr(tokens, "MAX_PATH_BYTES", None) == 4096


@pytest.mark.parametrize("value, reason", WINDOWS_UNSAFE_VALUES)
def test_windows_unsafe_value(value: str, reason: str) -> None:
    assert unsafe_value_reason(value) == reason


@pytest.mark.parametrize("value, reason", WINDOWS_UNSAFE_VALUES)
@pytest.mark.parametrize("position", ["{}", "{}/safe", "safe/{}", "safe/{}/end"])
def test_windows_unsafe_path_segment(value: str, reason: str, position: str) -> None:
    assert unsafe_path_reason(position.format(value)) == reason


@pytest.mark.parametrize("value, reason", WINDOWS_UNSAFE_VALUES)
def test_windows_unsafe_token_matches(value: str, reason: str) -> None:
    assert not Token("asset", TokenKind.NAME, pattern="[\\s\\S]+").matches(value)


@pytest.mark.parametrize(
    "value", ["console", "nul_x", "com10", "lpt0", "prn_x.txt", "a" * 255, "é" * 127 + "a"]
)
def test_windows_safe_value(value: str) -> None:
    assert unsafe_value_reason(value) is None
    assert unsafe_path_reason(f"safe/{value}/end") is None
    assert Token("asset", TokenKind.NAME, pattern=".+").matches(value)


@pytest.mark.parametrize("extra, reason", [(0, None), (1, "is longer than 4096 bytes")])
@pytest.mark.parametrize("segment", ["a" * 255, "é" * 127 + "a"])
def test_path_total_byte_limit(extra: int, reason: str | None, segment: str) -> None:
    path = "/".join([segment] * 15 + [segment[:-1], "b" * (1 + extra)])
    assert len(path.encode("utf-8")) == 4096 + extra
    assert unsafe_path_reason(path) == reason


@pytest.mark.parametrize("value", ["a" * 256, "é" * 128])
def test_token_length_checked_before_regex(value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    token = Token("asset", TokenKind.NAME, pattern=".+")
    fullmatch = Mock(wraps=re.fullmatch)
    monkeypatch.setattr(re, "fullmatch", fullmatch)
    result = token.matches(value)
    fullmatch.assert_not_called()
    assert result is False
