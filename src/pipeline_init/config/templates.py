"""A template is literal text interspersed with named fields enclosed in braces."""

import re
from dataclasses import dataclass

from pipeline_init.config.tokens import TOKEN_NAME_PATTERN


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
    def __init__(self, source: str, column: int, reason: str) -> None:
        self.column = column
        super().__init__(f"{source!r}: column {column}: {reason}")


def parse_template(source: str) -> Template:
    if not source:
        raise TemplateError(source, 1, "empty template")

    parts: list[Part] = []
    names: set[str] = set()
    index = 0
    literal_start = 0
    while index < len(source):
        if source[index] == "}":
            raise TemplateError(source, index + 1, "unmatched closing brace")
        if source[index] != "{":
            index += 1
            continue

        end = source.find("}", index + 1)
        if end == -1:
            raise TemplateError(source, index + 1, "unclosed field")
        name = source[index + 1 : end]
        if re.fullmatch(TOKEN_NAME_PATTERN, name) is None:
            raise TemplateError(source, index + 1, "invalid field name")
        if literal_start < index:
            parts.append(Literal(source[literal_start:index]))
        elif parts and isinstance(parts[-1], Field):
            raise TemplateError(source, index + 1, "adjacent fields")
        if name in names:
            raise TemplateError(source, index + 1, "duplicate field")
        parts.append(Field(name))
        names.add(name)
        index = end + 1
        literal_start = index

    if literal_start < len(source):
        parts.append(Literal(source[literal_start:]))
    return Template(source, tuple(parts))
