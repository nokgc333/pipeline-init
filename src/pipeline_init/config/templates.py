"""A template is literal text interspersed with named fields enclosed in braces."""

import re
from dataclasses import dataclass

from pipeline_init.config.tokens import (
    TOKEN_NAME_PATTERN,
    WINDOWS_FORBIDDEN_CHARACTERS,
    windows_segment_reason,
)
from pipeline_init.messages import msg


@dataclass(frozen=True)
class Literal:
    text: str


@dataclass(frozen=True)
class Field:
    name: str


Part = Literal | Field


@dataclass(frozen=True)
class Template:
    source: str
    parts: tuple[Part, ...]

    @property
    def field_names(self) -> tuple[str, ...]:
        return tuple(part.name for part in self.parts if isinstance(part, Field))


class TemplateError(ValueError):
    """Describe an invalid template with its source and one-based column."""

    def __init__(self, source: str, column: int, reason: str) -> None:
        self.column = column
        super().__init__(msg("template.error", source=repr(source), column=column, reason=reason))


def parse_template(source: str) -> Template:
    if not source:
        raise TemplateError(source, 1, msg("template.empty_template"))
    backslash: int = source.find("\\")
    if backslash != -1:
        raise TemplateError(source, backslash + 1, msg("template.backslash_template"))
    if source.startswith("/"):
        raise TemplateError(source, 1, msg("template.absolute_template"))
    column: int = 1
    for segment in source.split("/"):
        if not segment:
            raise TemplateError(source, column, msg("template.empty_path_segment"))
        if segment in (".", ".."):
            raise TemplateError(source, column, msg("template.relative_component"))
        column += len(segment) + 1

    parts: list[Part] = []
    names: set[str] = set()
    index = 0
    literal_start = 0
    while index < len(source):
        if source[index] == "}":
            raise TemplateError(source, index + 1, msg("template.closing_brace"))
        if source[index] != "{":
            if source[index] in WINDOWS_FORBIDDEN_CHARACTERS:
                raise TemplateError(
                    source,
                    index + 1,
                    msg("template.windows_character", value=repr(source[index])),
                )
            index += 1
            continue

        end = source.find("}", index + 1)
        if end == -1:
            raise TemplateError(source, index + 1, msg("template.unclosed_field"))
        name = source[index + 1 : end]
        if re.fullmatch(TOKEN_NAME_PATTERN, name) is None:
            raise TemplateError(source, index + 1, msg("template.invalid_field"))
        if literal_start < index:
            parts.append(Literal(source[literal_start:index]))
        elif parts and isinstance(parts[-1], Field):
            raise TemplateError(source, index + 1, msg("template.adjacent_fields"))
        if name in names:
            raise TemplateError(source, index + 1, msg("template.duplicate_field"))
        parts.append(Field(name))
        names.add(name)
        index = end + 1
        literal_start = index

    if literal_start < len(source):
        parts.append(Literal(source[literal_start:]))
    column = 1
    for segment in source.split("/"):
        if "{" not in segment:
            reason = windows_segment_reason(segment)
            if reason is not None:
                raise TemplateError(source, column, msg("template.invalid_reason", reason=reason))
        column += len(segment) + 1
    return Template(source, tuple(parts))
