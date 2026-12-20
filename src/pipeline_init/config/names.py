"""A name rule joins a template with its tokens to build and parse names."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from pipeline_init.config.templates import Literal, Template
from pipeline_init.config.tokens import (
    DEFAULT_NAME_PATTERN,
    Token,
    TokenKind,
    unsafe_path_reason,
    unsafe_value_reason,
)
from pipeline_init.messages import msg


class NameRuleError(ValueError):
    """The template and tokens cannot form a rule."""


class NameMismatchError(ValueError):
    """A name or a set of values does not follow the rule."""


class NameShapeError(NameMismatchError):
    """The name has no match for the template shape at all; adds no detail beyond the template."""


def _token_pattern(token: Token) -> str:
    if token.kind is TokenKind.NAME:
        pattern = DEFAULT_NAME_PATTERN if token.pattern is None else token.pattern
        # Wrap the pattern so an alternation inside it stays within this field.
        return f"(?:{pattern})"
    if token.kind is TokenKind.ENUM:
        return "|".join(re.escape(value) for value in sorted(token.values, key=len, reverse=True))
    return f"[0-9]{{{token.width}{',' if token.kind is TokenKind.VERSION else ''}}}"


def _build_pattern(template: Template, tokens: tuple[Token, ...]) -> re.Pattern[str]:
    patterns = {token.name: _token_pattern(token) for token in tokens}
    return re.compile(
        "".join(
            re.escape(part.text)
            if isinstance(part, Literal)
            else f"(?P<{part.name}>{patterns[part.name]})"
            for part in template.parts
        )
    )


@dataclass(frozen=True)
class NameRule:
    template: Template
    tokens: tuple[Token, ...]
    pattern: re.Pattern[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "pattern", _build_pattern(self.template, self.tokens))

    @classmethod
    def build(cls, template: Template, tokens: Iterable[Token]) -> "NameRule":
        by_name: dict[str, Token] = {}
        for token in tokens:
            if token.name in by_name:
                raise NameRuleError(msg("names.duplicate_token", name=token.name))
            by_name[token.name] = token
        ordered: list[Token] = []
        for name in template.field_names:
            if name not in by_name:
                raise NameRuleError(msg("names.undefined_token", name=name))
            ordered.append(by_name[name])
        try:
            return cls(template, tuple(ordered))
        except re.error as error:
            # A token pattern can be valid alone and still clash with the combined pattern.
            raise NameRuleError(msg("names.invalid_pattern", detail=error)) from error

    def format(self, values: Mapping[str, str]) -> str:
        for token in self.tokens:
            if token.name not in values:
                raise NameMismatchError(msg("names.missing_value", name=token.name))
            reason: str | None = unsafe_value_reason(values[token.name])
            if reason is not None:
                raise NameMismatchError(
                    msg(
                        "names.invalid_value_reason",
                        name=token.name,
                        value=repr(values[token.name]),
                        reason=reason,
                    )
                )
            if not token.matches(values[token.name]):
                raise NameMismatchError(
                    msg("names.invalid_value", name=token.name, value=repr(values[token.name]))
                )
        for name in values:
            if name not in self.template.field_names:
                raise NameMismatchError(msg("names.unknown_value", name=name))
        name = "".join(
            part.text if isinstance(part, Literal) else values[part.name]
            for part in self.template.parts
        )
        reason = unsafe_path_reason(name)
        if reason is not None:
            raise NameMismatchError(msg("names.invalid_name", name=repr(name), reason=reason))
        # A value may contain the text between fields, so the name could split differently.
        if self.parse(name) != {token.name: values[token.name] for token in self.tokens}:
            raise NameMismatchError(msg("names.ambiguous_values", name=repr(name)))
        return name

    def parse(self, name: str) -> dict[str, str]:
        reason: str | None = unsafe_path_reason(name)
        if reason is not None:
            raise NameMismatchError(msg("names.invalid_name", name=repr(name), reason=reason))
        match = self.pattern.fullmatch(name)
        if match is None:
            raise NameShapeError(
                msg("names.name_mismatch", name=repr(name), source=repr(self.template.source))
            )
        values: dict[str, str] = {}
        for token in self.tokens:
            value = match.group(token.name)
            reason = unsafe_value_reason(value)
            if reason is not None:
                raise NameMismatchError(
                    msg(
                        "names.invalid_value_reason",
                        name=token.name,
                        value=repr(value),
                        reason=reason,
                    )
                )
            if not token.matches(value):
                raise NameMismatchError(
                    msg("names.invalid_value", name=token.name, value=repr(value))
                )
            values[token.name] = value
        return values
