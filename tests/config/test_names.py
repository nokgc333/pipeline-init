from unittest.mock import Mock

import pytest

import pipeline_init
from pipeline_init.config.names import NameMismatchError, NameRule, NameRuleError, NameShapeError
from pipeline_init.config.templates import parse_template
from pipeline_init.config.tokens import Token, TokenKind

PARSE_CASES = [
    pytest.param("chair_model_v003.blend", "chair", "model", "003", "blend", id="example"),
    pytest.param("chair_model_v1000.blend", "chair", "model", "1000", "blend", id="long-version"),
    pytest.param("table_rig_v042.fbx", "table", "rig", "042", "fbx", id="another-name"),
]
INVALID_PARSE_CASES = [
    pytest.param("chair_model_v03.blend", id="short-version"),
    pytest.param("Chair_model_v003.blend", id="uppercase-asset"),
    pytest.param("chair_light_v003.blend", id="unknown-task"),
    pytest.param("chair_model_v003xblend", id="literal-dot"),
]
INVALID_BUILD_CASES = [
    pytest.param(("asset", "asset"), "duplicate token", "asset", id="duplicate-token"),
    pytest.param((), "undefined token", "asset", id="undefined-token"),
]
INVALID_FORMAT_CASES = [
    pytest.param("asset", None, "missing value", id="missing-value"),
    pytest.param("extra", "x", "unknown value", id="unknown-value"),
    pytest.param("asset", "Chair", "invalid value", id="invalid-value"),
]
ERROR_CLASS_CASES = [
    pytest.param(NameRuleError, id="rule-error"),
    pytest.param(NameMismatchError, id="mismatch-error"),
]


def example_rule() -> NameRule:
    return NameRule.build(
        template=parse_template(source="{asset}_{task}_v{version}.{ext}"),
        tokens=(
            Token(name="asset", kind=TokenKind.NAME),
            Token(name="task", kind=TokenKind.ENUM, values=("model", "rig", "anim")),
            Token(name="version", kind=TokenKind.VERSION, width=3),
            Token(name="ext", kind=TokenKind.ENUM, values=("blend", "fbx")),
        ),
    )


@pytest.mark.parametrize("name, asset, task, version, ext", PARSE_CASES)
def test_parse_and_round_trip(name: str, asset: str, task: str, version: str, ext: str) -> None:
    rule = example_rule()
    values = rule.parse(name)
    assert values == {"asset": asset, "task": task, "version": version, "ext": ext}
    assert list(values) == ["asset", "task", "version", "ext"]
    assert rule.format(values) == name


def test_format_example() -> None:
    values = {"asset": "chair", "task": "model", "version": "003", "ext": "blend"}
    assert example_rule().format(values) == "chair_model_v003.blend"


@pytest.mark.parametrize("name", INVALID_PARSE_CASES)
def test_parse_mismatch(name: str) -> None:
    rule = example_rule()
    with pytest.raises(NameMismatchError, match="does not match") as error:
        rule.parse(name)
    assert repr(name) in str(error.value)
    assert str(error.value) == f"{name!r}: does not match {rule.template.source!r}"


def test_parse_rejects_trailing_newline() -> None:
    # A newline is a control character, so it is refused before the pattern runs.
    with pytest.raises(NameMismatchError, match="not allowed on Windows: '\\\\n'"):
        example_rule().parse("chair_model_v003.blend\n")


def test_shape_mismatch_preserves_public_error_message() -> None:
    rule = NameRule.build(
        template=parse_template(source="{asset}_v{version}.{ext}"),
        tokens=(token for token in example_rule().tokens if token.name != "task"),
    )
    with pytest.raises(NameMismatchError) as error:
        rule.parse("bad.png")
    assert isinstance(error.value, NameShapeError)
    assert str(error.value) == "'bad.png': does not match '{asset}_v{version}.{ext}'"


def test_shape_error_is_internal_mismatch_subclass() -> None:
    assert issubclass(NameShapeError, NameMismatchError)
    assert "NameShapeError" not in pipeline_init.__all__
    assert not hasattr(pipeline_init, "NameShapeError")
    assert not hasattr(pipeline_init.api, "NameShapeError")


@pytest.mark.parametrize("names, keyword, field", INVALID_BUILD_CASES)
def test_invalid_build(names: tuple[str, ...], keyword: str, field: str) -> None:
    tokens = (Token(name=name, kind=TokenKind.NAME) for name in names)
    with pytest.raises(NameRuleError, match=keyword) as error:
        NameRule.build(template=parse_template(source="{asset}"), tokens=tokens)
    assert field in str(error.value)


@pytest.mark.parametrize("field, value, keyword", INVALID_FORMAT_CASES)
def test_invalid_format(field: str, value: str | None, keyword: str) -> None:
    values = {"asset": "chair", "task": "model", "version": "003", "ext": "blend"}
    if value is None:
        del values[field]
    else:
        values[field] = value
    with pytest.raises(NameMismatchError, match=keyword) as error:
        example_rule().format(values)
    assert field in str(error.value)
    if keyword == "invalid value":
        assert repr(value) in str(error.value)


def test_parse_checks_token_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    rule = example_rule()

    def reject_value(self: Token, value: str) -> bool:
        return False

    monkeypatch.setattr(Token, "matches", reject_value)
    with pytest.raises(NameMismatchError, match="asset"):
        rule.parse("chair_model_v003.blend")


def test_unused_tokens_are_ignored() -> None:
    asset = Token(name="asset", kind=TokenKind.NAME)
    unused = Token(name="unused", kind=TokenKind.NAME)
    rule = NameRule.build(template=parse_template(source="{asset}"), tokens=iter((unused, asset)))
    assert rule.tokens == (asset,)
    assert rule.parse("chair") == {"asset": "chair"}
    assert rule.format({"asset": "chair"}) == "chair"


@pytest.mark.parametrize("error_class", ERROR_CLASS_CASES)
def test_error_is_value_error(error_class: type[ValueError]) -> None:
    assert issubclass(error_class, ValueError)


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("../x", id="traversal"),
        pytest.param("/tmp/x", id="absolute"),
        pytest.param("a\\b", id="backslash"),
    ],
)
def test_path_safe_format_rejects_value(value: str) -> None:
    rule: NameRule = NameRule.build(
        template=parse_template("{asset}"),
        tokens=(Token("asset", TokenKind.NAME, pattern=".+"),),
    )
    with pytest.raises(NameMismatchError) as error:
        rule.format({"asset": value})
    assert str(error.value) == (f"invalid value: asset: {value!r} (contains a path separator)")


@pytest.mark.parametrize(
    "value, reason",
    [
        pytest.param("a/b", "contains a path separator", id="slash"),
        pytest.param(".", "is a relative path component", id="dot"),
        pytest.param("..", "is a relative path component", id="parent"),
    ],
)
def test_path_safe_parse_rejects_value(value: str, reason: str) -> None:
    rule: NameRule = NameRule.build(
        template=parse_template("x{asset}y"),
        tokens=(Token("asset", TokenKind.NAME, pattern=".+"),),
    )
    with pytest.raises(NameMismatchError) as error:
        rule.parse(f"x{value}y")
    assert str(error.value) == f"invalid value: asset: {value!r} ({reason})"


@pytest.mark.parametrize(
    "source, name, reason",
    [
        pytest.param(".{a}", ".", "contains a relative path component", id="dot"),
        pytest.param("..{a}", "..", "contains a relative path component", id="parent"),
        pytest.param("{a}/x", "/x", "is an absolute path", id="absolute"),
        pytest.param("x/{a}/y", "x//y", "has an empty path segment", id="empty-middle"),
    ],
)
def test_path_safe_format_rejects_assembled_name(source: str, name: str, reason: str) -> None:
    rule: NameRule = NameRule.build(
        template=parse_template(source),
        tokens=(Token("a", TokenKind.NAME, pattern="a*"),),
    )
    with pytest.raises(NameMismatchError) as error:
        rule.format({"a": ""})
    assert str(error.value) == f"invalid name: {name!r} ({reason})"


@pytest.mark.parametrize(
    "name, reason",
    [
        pytest.param(".", "contains a relative path component", id="dot"),
        pytest.param("..", "contains a relative path component", id="parent"),
        pytest.param("a/../b", "contains a relative path component", id="relative-middle"),
        pytest.param("a\\b", "contains a backslash", id="backslash"),
        pytest.param("/a/b", "is an absolute path", id="absolute"),
        pytest.param("a//b", "has an empty path segment", id="empty-middle"),
    ],
)
def test_path_safe_parse_rejects_relative_name(name: str, reason: str) -> None:
    rule: NameRule = NameRule.build(
        template=parse_template("{a}/{b}/{c}"),
        tokens=tuple(Token(field, TokenKind.NAME) for field in ("a", "b", "c")),
    )
    with pytest.raises(NameMismatchError) as error:
        rule.parse(name)
    assert str(error.value) == f"invalid name: {name!r} ({reason})"


def test_path_safe_folder_round_trip() -> None:
    rule: NameRule = NameRule.build(
        template=parse_template("assets/{asset_type}/{asset}"),
        tokens=(Token("asset_type", TokenKind.NAME), Token("asset", TokenKind.NAME)),
    )
    values: dict[str, str] = {"asset_type": "prop", "asset": "chair"}
    assert rule.format(values) == "assets/prop/chair"
    assert rule.parse("assets/prop/chair") == values


@pytest.mark.parametrize("method", ["format", "parse"])
@pytest.mark.parametrize(
    "value, reason",
    [
        ("C:", "contains a character not allowed on Windows"),
        ("file:stream", "contains a character not allowed on Windows"),
        ("NUL.txt", "is a reserved name on Windows"),
        ("cOm1.hip", "is a reserved name on Windows"),
        ("asset.", "ends with a dot or space"),
        ("asset ", "ends with a dot or space"),
        ("é" * 128, "path segment is longer than 255 bytes"),
    ],
)
def test_windows_unsafe_token_in_name(method: str, value: str, reason: str) -> None:
    rule = NameRule.build(
        parse_template("x{asset}y"), (Token("asset", TokenKind.NAME, pattern=".+"),)
    )
    with pytest.raises(NameMismatchError, match=reason):
        if method == "format":
            rule.format({"asset": value})
        else:
            rule.parse(f"x{value}y")


@pytest.mark.parametrize("method", ["format", "parse"])
@pytest.mark.parametrize(
    "source, value, name, reason",
    [
        ("co{a}", "n", "con", "is a reserved name on Windows"),
        ("N{a}.txt", "UL", "NUL.txt", "is a reserved name on Windows"),
        ("{a}.", "safe", "safe.", "ends with a dot or space"),
        ("{a} ", "safe", "safe ", "ends with a dot or space"),
        ("x{a}", "a" * 255, "x" + "a" * 255, "path segment is longer than 255 bytes"),
    ],
)
def test_windows_unsafe_assembled_segment(
    method: str, source: str, value: str, name: str, reason: str
) -> None:
    rule = NameRule.build(
        parse_template(f"safe/{source}/end"), (Token("a", TokenKind.NAME, pattern=".+"),)
    )
    with pytest.raises(NameMismatchError) as error:
        if method == "format":
            rule.format({"a": value})
        else:
            rule.parse(f"safe/{name}/end")
    assert str(error.value) == f"invalid name: {'safe/' + name + '/end'!r} ({reason})"


@pytest.mark.parametrize(
    "value", ["a" * 256, "é" * 128, "/".join(["a" * 255] * 15 + ["a" * 254, "bb"])]
)
def test_parse_length_checked_before_regex(value: str) -> None:
    rule = NameRule.build(parse_template("{asset}"), (Token("asset", TokenKind.NAME),))
    fullmatch = Mock(side_effect=AssertionError("regex called before length rejection"))
    pattern = Mock(fullmatch=fullmatch)
    object.__setattr__(rule, "pattern", pattern)
    with pytest.raises(NameMismatchError, match="longer than"):
        rule.parse(value)
    fullmatch.assert_not_called()


@pytest.mark.parametrize("extra", [0, 1])
@pytest.mark.parametrize("segment", ["a" * 255, "é" * 127 + "a"])
def test_name_total_byte_limit(extra: int, segment: str) -> None:
    prefix = "/".join([segment] * 15 + [segment[:-1]])
    rule = NameRule.build(parse_template(prefix + "/{asset}"), (Token("asset", TokenKind.NAME),))
    value = "b" * (1 + extra)
    name = prefix + "/" + value
    assert len(name.encode("utf-8")) == 4096 + extra
    if extra:
        with pytest.raises(NameMismatchError, match="is longer than 4096 bytes"):
            rule.format({"asset": value})
        with pytest.raises(NameMismatchError, match="is longer than 4096 bytes"):
            rule.parse(name)
    else:
        assert rule.format({"asset": value}) == name
        assert rule.parse(name) == {"asset": value}


@pytest.mark.parametrize("value", ["a" * 255, "é" * 127 + "a", "console", "nul_x", "com10"])
def test_windows_safe_name_round_trip(value: str) -> None:
    rule = NameRule.build(
        parse_template("safe/{asset}"), (Token("asset", TokenKind.NAME, pattern=".+"),)
    )
    assert rule.format({"asset": value}) == f"safe/{value}"
    assert rule.parse(f"safe/{value}") == {"asset": value}
