from hypothesis import assume, example, given, settings
from hypothesis import strategies as st

from pipeline_init.config.names import NameMismatchError, NameRule
from pipeline_init.config.templates import parse_template
from pipeline_init.config.tokens import (
    DEFAULT_NAME_PATTERN,
    Token,
    TokenKind,
    unsafe_path_reason,
    unsafe_value_reason,
)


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


@settings(deadline=None)
@given(
    asset=st.from_regex(DEFAULT_NAME_PATTERN, fullmatch=True),
    task=st.sampled_from(("model", "rig", "anim")),
    version=st.from_regex(r"[0-9]{3,}", fullmatch=True),
    ext=st.sampled_from(("blend", "fbx")),
)
def test_parse_inverts_format(asset: str, task: str, version: str, ext: str) -> None:
    rule = example_rule()
    values = {"asset": asset, "task": task, "version": version, "ext": ext}
    assert rule.parse(rule.format(values)) == values


@settings(deadline=None)
@given(text=st.from_regex(example_rule().pattern, fullmatch=True))
def test_format_inverts_parse(text: str) -> None:
    # Random text almost never matches the rule, so generate names from the rule's own pattern.
    rule = example_rule()
    assert rule.format(rule.parse(text)) == text


@settings(deadline=None)
@given(
    a=st.from_regex("[a-z_]+", fullmatch=True),
    b=st.from_regex("[a-z_]+", fullmatch=True),
)
@example(a="a", b="b_c")
def test_ambiguous_values_are_rejected(a: str, b: str) -> None:
    assume(unsafe_value_reason(a) is None and unsafe_value_reason(b) is None)
    assume(unsafe_path_reason(f"{a}_{b}") is None)
    rule = NameRule.build(
        template=parse_template(source="{a}_{b}"),
        tokens=(
            Token(name="a", kind=TokenKind.NAME, pattern="[a-z_]+"),
            Token(name="b", kind=TokenKind.NAME, pattern="[a-z_]+"),
        ),
    )
    values = {"a": a, "b": b}
    try:
        name = rule.format(values)
    except NameMismatchError as error:
        assert "ambiguous" in str(error)
        return
    assert rule.parse(name) == values
