"""A token is a named part of a file name template.

In {asset}_{task}_v{version}.{ext}, the tokens are asset, task, version, and ext.
"""

import enum
import re
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import import_module
from typing import Any

from pipeline_init.messages import msg

DEFAULT_NAME_PATTERN = r"[a-z][a-z0-9]*"
# Names of tokens, and of the template fields that refer to them.
TOKEN_NAME_PATTERN = r"[a-z][a-z0-9_]*"
# Use the strictest common file system segment limit and Linux PATH_MAX.
MAX_SEGMENT_BYTES = 255
MAX_PATH_BYTES = 4096
WINDOWS_FORBIDDEN_CHARACTERS = frozenset(':<>"|?*' + "".join(map(chr, range(32))))
_WINDOWS_RESERVED_NAMES = frozenset(
    (
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"{prefix}{digit}" for prefix in ("COM", "LPT") for digit in range(1, 10)),
    )
)


_Parser = import_module("re._parser")
_Constants = import_module("re._constants")
_Pattern = Sequence[tuple[Any, Any]]
_REPEATS = {_Constants.MAX_REPEAT, _Constants.MIN_REPEAT}


def _starts_with_repeat(tree: _Pattern) -> bool:
    for operation, argument in tree:
        if operation in _REPEATS:
            minimum, maximum, _ = argument
            if maximum > 1:
                return True
            if minimum == 0 and maximum == 1:
                continue
        if operation == _Constants.SUBPATTERN:
            return _starts_with_repeat(argument[3])
        if operation == _Constants.BRANCH:
            return any(_starts_with_repeat(branch) for branch in argument[1])
        return False
    return False


def _literal_start(tree: _Pattern) -> int | None:
    for operation, argument in tree:
        if operation == _Constants.SUBPATTERN:
            return _literal_start(argument[3])
        if operation == _Constants.LITERAL:
            return int(argument)
        return None
    return None


def _overlapping_alternatives(tree: _Pattern) -> bool:
    for operation, argument in tree:
        if operation == _Constants.SUBPATTERN:
            if _overlapping_alternatives(argument[3]):
                return True
        elif operation == _Constants.BRANCH:
            starts = [_literal_start(branch) for branch in argument[1]]
            if None in starts or len(set(starts)) != len(starts):
                return True
    return False


def _pattern_risk(tree: _Pattern, *, atomic: bool = False) -> str | None:
    for operation, argument in tree:
        children: list[_Pattern] = []
        child_atomic = atomic
        if operation == _Constants.GROUPREF:
            return msg("tokens.pattern_backreference")
        if operation in _REPEATS or operation == _Constants.POSSESSIVE_REPEAT:
            _, maximum, body = argument
            child_atomic = atomic or operation == _Constants.POSSESSIVE_REPEAT
            if not child_atomic and maximum > 1:
                if _starts_with_repeat(body):
                    return msg("tokens.pattern_nested_repeat")
                if _overlapping_alternatives(body):
                    return msg("tokens.pattern_alternatives")
            children = [body]
        elif operation == _Constants.ATOMIC_GROUP:
            children = [argument]
            child_atomic = True
        elif operation == _Constants.SUBPATTERN:
            children = [argument[3]]
        elif operation == _Constants.BRANCH:
            children = argument[1]
        elif operation in {_Constants.ASSERT, _Constants.ASSERT_NOT}:
            children = [argument[1]]
        elif operation == _Constants.GROUPREF_EXISTS:
            children = [argument[1], argument[2] or []]
        for child in children:
            reason = _pattern_risk(child, atomic=child_atomic)
            if reason is not None:
                return reason
    return None


def token_pattern_risk(pattern: str) -> str | None:
    """Return a localized reason for common backtracking hazards in a valid regex."""
    return _pattern_risk(_Parser.parse(pattern))


def windows_segment_reason(segment: str) -> str | None:
    for char in segment:
        if char in WINDOWS_FORBIDDEN_CHARACTERS:
            return msg("tokens.windows_character", char=repr(char))
    if segment.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES:
        return msg("tokens.reserved_windows")
    if segment.endswith((".", " ")):
        return msg("tokens.trailing_dot_space")
    return None


def unsafe_value_reason(value: str) -> str | None:
    """Return why a value is unsafe as part of a file name, if applicable."""
    if len(value.encode("utf-8")) > MAX_SEGMENT_BYTES:
        return msg("tokens.segment_length", max_segment_bytes=MAX_SEGMENT_BYTES)
    if "/" in value or "\\" in value:
        return msg("tokens.separator")
    if value in (".", ".."):
        return msg("tokens.relative_value")
    return windows_segment_reason(value)


def unsafe_path_reason(path: str) -> str | None:
    """Return why an assembled path is unsafe, if applicable."""
    if len(path.encode("utf-8")) > MAX_PATH_BYTES:
        return msg("tokens.path_length", max_path_bytes=MAX_PATH_BYTES)
    segments: list[str] = path.split("/")
    if any(len(segment.encode("utf-8")) > MAX_SEGMENT_BYTES for segment in segments):
        return msg("tokens.segment_length", max_segment_bytes=MAX_SEGMENT_BYTES)
    if "\\" in path:
        return msg("tokens.path_backslash")
    if path.startswith("/"):
        return msg("tokens.absolute_path")
    if "" in segments:
        return msg("tokens.empty_path")
    if any(segment in (".", "..") for segment in segments):
        return msg("tokens.relative_path")
    for segment in segments:
        reason = windows_segment_reason(segment)
        if reason is not None:
            return reason
    return None


class TokenKind(enum.Enum):
    """The rule used to validate a token's value."""

    NAME = "name"
    ENUM = "enum"
    NUMBER = "number"
    VERSION = "version"


@dataclass(frozen=True)
class Token:
    """An immutable named rule for one part of a file name."""

    name: str
    kind: TokenKind
    pattern: str | None = None
    values: tuple[str, ...] = ()
    width: int | None = None
    overflow: str = "grow"

    def __post_init__(self) -> None:
        if re.fullmatch(TOKEN_NAME_PATTERN, self.name) is None:
            raise ValueError(msg("tokens.invalid_token", name=self.name))
        if self.kind is TokenKind.NAME:
            self._validate_name()
        elif self.kind is TokenKind.ENUM:
            self._validate_enum()
        else:
            self._validate_digits()

    def _validate_name(self) -> None:
        if self.values or self.width is not None:
            raise ValueError(msg("tokens.name_options", name=self.name))
        if self.pattern == "":
            raise ValueError(msg("tokens.empty_token_pattern", name=self.name))
        if self.pattern is not None:
            try:
                re.compile(self.pattern)
            except re.error as error:
                raise ValueError(
                    msg("tokens.invalid_token_pattern", name=self.name, detail=error)
                ) from error
            reason = token_pattern_risk(self.pattern)
            if reason is not None:
                raise ValueError(msg("tokens.unsafe_token_pattern", name=self.name, reason=reason))

    def _validate_enum(self) -> None:
        if self.pattern is not None or self.width is not None:
            raise ValueError(msg("tokens.enum_options", name=self.name))
        if not self.values or "" in self.values:
            raise ValueError(msg("tokens.enum_values", name=self.name))
        if len(set(self.values)) != len(self.values):
            raise ValueError(msg("tokens.duplicate_values", name=self.name))
        for value in self.values:
            reason: str | None = unsafe_value_reason(value)
            if reason is not None:
                raise ValueError(
                    msg("tokens.unsafe_values", name=self.name, value=repr(value), reason=reason)
                )

    def _validate_digits(self) -> None:
        # bool is a subclass of int, so True would otherwise pass as width 1.
        if isinstance(self.width, bool) or not isinstance(self.width, int) or self.width < 1:
            raise ValueError(msg("tokens.width", name=self.name))
        if self.pattern is not None or self.values:
            raise ValueError(msg("tokens.digit_options", name=self.name))

    def matches(self, value: str) -> bool:
        """Return whether the entire value follows this token's rule."""
        if unsafe_value_reason(value) is not None:
            return False
        if self.kind is TokenKind.NAME:
            pattern = DEFAULT_NAME_PATTERN if self.pattern is None else self.pattern
            return re.fullmatch(pattern, value) is not None
        if self.kind is TokenKind.ENUM:
            return value in self.values
        if not value.isascii() or not value.isdigit():
            return False
        assert self.width is not None
        if self.kind is TokenKind.NUMBER:
            return len(value) == self.width
        return len(value) >= self.width
