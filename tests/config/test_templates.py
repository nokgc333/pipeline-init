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
