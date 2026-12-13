from dataclasses import FrozenInstanceError

import pytest

from pipeline_init.config.templates import Field, Literal, Template, TemplateError, parse_template

PARSE_TEMPLATE_CASES = [
    pytest.param(
        "{asset}_{task}_v{version}.{ext}",
        (
            Field(name="asset"),
            Literal(text="_"),
            Field(name="task"),
            Literal(text="_v"),
            Field(name="version"),
            Literal(text="."),
            Field(name="ext"),
        ),
        ("asset", "task", "version", "ext"),
        id="filename-template",
    ),
    pytest.param(
        "assets/{asset_type}/{asset}/{task}",
        (
            Literal(text="assets/"),
            Field(name="asset_type"),
            Literal(text="/"),
            Field(name="asset"),
            Literal(text="/"),
            Field(name="task"),
        ),
        ("asset_type", "asset", "task"),
        id="directory-template",
    ),
    pytest.param("readme.txt", (Literal(text="readme.txt"),), (), id="literal-only"),
    pytest.param("{a}", (Field(name="a"),), ("a",), id="single-field"),
    pytest.param(
        "{a0_}.txt",
        (Field(name="a0_"), Literal(text=".txt")),
        ("a0_",),
        id="digits-underscore-and-trailing-literal",
    ),
]
INVALID_TEMPLATE_CASES = [
    pytest.param("", "empty", 1, id="empty-source"),
    pytest.param("{asset", "unclosed", 1, id="unclosed-at-start"),
    pytest.param("pre/{asset", "unclosed", 5, id="unclosed-after-literal"),
    pytest.param("{}", "invalid field name", 1, id="empty-field-name"),
    pytest.param("pre/{Asset}", "invalid field name", 5, id="uppercase-field-name"),
    pytest.param("{1asset}", "invalid field name", 1, id="digit-first-field-name"),
    pytest.param("{asset-name}", "invalid field name", 1, id="hyphen-in-field-name"),
    pytest.param("{a{b}}", "invalid field name", 1, id="nested-opening-brace"),
    pytest.param("{_asset}", "invalid field name", 1, id="underscore-first-field-name"),
    pytest.param("{asset name}", "invalid field name", 1, id="space-in-field-name"),
    pytest.param("{asset\n}", "invalid field name", 1, id="newline-in-field-name"),
    pytest.param("{é}", "invalid field name", 1, id="non-ascii-field-name"),
    pytest.param("asset}", "unmatched", 6, id="unmatched-after-literal"),
    pytest.param("}", "unmatched", 1, id="unmatched-at-start"),
    pytest.param("{a}}", "unmatched", 4, id="unmatched-after-field"),
    pytest.param("{a}{b}", "adjacent", 4, id="adjacent-fields"),
    pytest.param("pre/{a}{b}", "adjacent", 8, id="adjacent-after-literal"),
    pytest.param("{a}_{a}", "duplicate", 5, id="duplicate-fields"),
    pytest.param("pre/{a}/{b}/{a}", "duplicate", 13, id="duplicate-nonconsecutive-fields"),
]
FROZEN_TEMPLATE_ATTRIBUTE_CASES = [
    pytest.param("source", id="frozen-source"),
    pytest.param("parts", id="frozen-parts"),
]


@pytest.mark.parametrize("source, parts, field_names", PARSE_TEMPLATE_CASES)
def test_parse_template(
    source: str, parts: tuple[Literal | Field, ...], field_names: tuple[str, ...]
) -> None:
    template = parse_template(source=source)
    assert isinstance(template, Template)
    assert template == Template(source=source, parts=parts)
    assert template.field_names == field_names
    assert isinstance(template.parts, tuple)


@pytest.mark.parametrize("source, reason, column", INVALID_TEMPLATE_CASES)
def test_invalid_template(source: str, reason: str, column: int) -> None:
    with pytest.raises(TemplateError, match=reason) as error:
        parse_template(source=source)
    assert error.value.column == column
    assert isinstance(error.value, ValueError)
    assert repr(source) in str(error.value)


@pytest.mark.parametrize("attribute", FROZEN_TEMPLATE_ATTRIBUTE_CASES)
def test_template_is_frozen(attribute: str) -> None:
    template = Template(source="{a}", parts=(Field(name="a"),))
    with pytest.raises(FrozenInstanceError):
        setattr(template, attribute, "changed")


@pytest.mark.parametrize(
    "source, column, reason",
    [
        pytest.param("{asset}\\x", 8, "backslash in template; use /", id="backslash"),
        pytest.param("/{asset}", 1, "absolute path in template", id="absolute"),
        pytest.param("a//{b}", 3, "empty path segment", id="empty-middle"),
        pytest.param("{a}/", 5, "empty path segment", id="empty-end"),
        pytest.param("../{asset}", 1, "relative path component", id="relative-start"),
        pytest.param("{a}/../b", 5, "relative path component", id="relative-middle"),
        pytest.param("/..\\x", 4, "backslash in template; use /", id="backslash-first"),
        pytest.param("/../", 1, "absolute path in template", id="absolute-first"),
        pytest.param("..//{a}", 1, "relative path component", id="leftmost-first"),
        pytest.param("..", 1, "relative path component", id="parent"),
        pytest.param(".", 1, "relative path component", id="dot"),
    ],
)
def test_path_safe_template_rejected(source: str, column: int, reason: str) -> None:
    with pytest.raises(TemplateError, match=reason) as error:
        parse_template(source)
    assert error.value.column == column
    assert str(error.value) == f"{source!r}: column {column}: {reason}"


def test_path_safe_template_allows_version_dot() -> None:
    template: Template = parse_template("{asset}.v{version}")
    assert template.parts == (Field("asset"), Literal(".v"), Field("version"))
    assert template.field_names == ("asset", "version")


def test_path_safe_template_allows_folder() -> None:
    template: Template = parse_template("assets/{asset_type}/{asset}")
    assert template.parts == (Literal("assets/"), Field("asset_type"), Literal("/"), Field("asset"))
    assert template.field_names == ("asset_type", "asset")


@pytest.mark.parametrize("char", ':<>"|?*' + "".join(map(chr, range(32))))
@pytest.mark.parametrize("prefix, suffix", [("pre", "{asset}"), ("{asset}/é", "/end")])
def test_windows_unsafe_template_character(char: str, prefix: str, suffix: str) -> None:
    source = prefix + char + suffix
    reason = f"contains a character not allowed on Windows: {char!r}"
    with pytest.raises(TemplateError) as error:
        parse_template(source)
    assert error.value.column == len(prefix) + 1
    assert str(error.value) == f"{source!r}: column {len(prefix) + 1}: {reason}"


@pytest.mark.parametrize(
    "segment, reason",
    [
        ("con", "is a reserved name on Windows"),
        ("NUL.txt", "is a reserved name on Windows"),
        ("cOm1.hip", "is a reserved name on Windows"),
        ("Lpt9", "is a reserved name on Windows"),
        ("asset.", "ends with a dot or space"),
        ("asset ", "ends with a dot or space"),
    ],
)
@pytest.mark.parametrize("prefix, suffix", [("", ""), ("é/{asset}/", "/end")])
def test_windows_unsafe_literal_segment(
    segment: str, reason: str, prefix: str, suffix: str
) -> None:
    source = prefix + segment + suffix
    with pytest.raises(TemplateError, match=reason) as error:
        parse_template(source)
    assert len(prefix) + 1 <= error.value.column <= len(prefix) + len(segment)


@pytest.mark.parametrize(
    "source", ["console/nul_x/com10.txt", "con{asset}", "{asset}.", "{asset} ", "NUL.{ext}"]
)
def test_windows_template_defers_segments_with_fields(source: str) -> None:
    assert parse_template(source).source == source
