"""A token is a named part of a file name template.

In {asset}_{task}_v{version}.{ext}, the tokens are asset, task, version, and ext.
"""

import enum
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from functools import cache
from importlib import import_module
from itertools import combinations
from typing import Any

from pipeline_init.messages import msg

DEFAULT_NAME_PATTERN = r"[a-z][a-z0-9]*"
# Names of tokens, and of the template fields that refer to them.
TOKEN_NAME_PATTERN = r"[a-z][a-z0-9_]*"
# Use the strictest common file system segment limit and Linux PATH_MAX.
MAX_SEGMENT_BYTES = 255
MAX_PATH_BYTES = 4096
MAX_ENUM_VALUES = 256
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


_ALL_REPEATS = _REPEATS | {_Constants.POSSESSIVE_REPEAT}
_ZERO_WIDTH = {_Constants.ASSERT, _Constants.ASSERT_NOT, _Constants.AT}
MAX_UNBOUNDED_REPEATS = 4
MAX_TOKEN_PATTERN_LENGTH = 512


def _children(operation: Any, argument: Any) -> list[_Pattern]:
    if operation in _ALL_REPEATS:
        return [argument[2]]
    if operation == _Constants.SUBPATTERN:
        return [argument[3]]
    if operation == _Constants.ATOMIC_GROUP:
        return [argument]
    if operation == _Constants.BRANCH:
        return list(argument[1])
    if operation in {_Constants.ASSERT, _Constants.ASSERT_NOT}:
        return [argument[1]]
    if operation == _Constants.GROUPREF_EXISTS:
        return [argument[1], argument[2] or []]
    return []


def _nullable(tree: _Pattern) -> bool:
    for operation, argument in tree:
        if operation in _ZERO_WIDTH:
            continue
        if operation in _ALL_REPEATS:
            if argument[0] == 0 or _nullable(argument[2]):
                continue
        elif operation in {_Constants.SUBPATTERN, _Constants.ATOMIC_GROUP}:
            if _nullable(_children(operation, argument)[0]):
                continue
        elif operation in {_Constants.BRANCH, _Constants.GROUPREF_EXISTS} and any(
            _nullable(child) for child in _children(operation, argument)
        ):
            continue
        return False
    return True


def _first_positions(tree: _Pattern) -> Iterator[tuple[Any, Any]]:
    for operation, argument in tree:
        if operation in _ZERO_WIDTH or (operation in _ALL_REPEATS and argument[1] == 0):
            continue
        yield operation, argument
        if not _nullable([(operation, argument)]):
            break


def _starts_with_repeat(tree: _Pattern) -> bool:
    for operation, argument in _first_positions(tree):
        if operation in _REPEATS:
            minimum, maximum, body = argument
            if maximum > 1 and minimum != maximum:
                return True
            if _starts_with_repeat(body):
                return True
        elif operation in {
            _Constants.SUBPATTERN,
            _Constants.BRANCH,
        } and any(_starts_with_repeat(child) for child in _children(operation, argument)):
            return True
    return False


def _optional_prefix_count(tree: _Pattern) -> int:
    count = 0
    for operation, argument in _first_positions(tree):
        if operation == _Constants.SUBPATTERN:
            count += _optional_prefix_count(argument[3])
        elif operation in _ALL_REPEATS and argument[0] == argument[1]:
            prefix = _optional_prefix_count(argument[2])
            count += argument[0] if prefix and _nullable(argument[2]) else prefix
        elif _nullable([(operation, argument)]):
            count += 1
        if count >= 2:
            return count
    return count


@cache
def _case_insensitive_overlap(left: int, right: int) -> bool:
    return (
        re.fullmatch("(?i)" + re.escape(chr(left)), chr(right)) is not None
        or re.fullmatch("(?i)" + re.escape(chr(right)), chr(left)) is not None
    )


def _literal_start(tree: _Pattern) -> int | None:
    for operation, argument in _first_positions(tree):
        if operation == _Constants.SUBPATTERN:
            body = argument[3]
        elif operation in _ALL_REPEATS and argument[0] == argument[1]:
            body = argument[2]
        elif operation == _Constants.ATOMIC_GROUP:
            body = argument
        elif operation == _Constants.LITERAL:
            return int(argument)
        else:
            return None
        literal = _literal_start(body)
        if literal is not None or not _nullable(body):
            return literal
    return None


def _overlapping_alternatives(tree: _Pattern, *, ignorecase: bool) -> bool:
    for operation, argument in tree:
        children = _children(operation, argument)
        if operation in {_Constants.BRANCH, _Constants.GROUPREF_EXISTS}:
            starts = [_literal_start(child) for child in children]
            if None in starts:
                return True
            literals = [start for start in starts if start is not None]
            if any(
                _case_insensitive_overlap(left, right) if ignorecase else left == right
                for left, right in combinations(literals, 2)
            ):
                return True
        if operation not in {_Constants.ATOMIC_GROUP, _Constants.POSSESSIVE_REPEAT} and any(
            _overlapping_alternatives(child, ignorecase=ignorecase) for child in children
        ):
            return True
    return False


def _pattern_risk(tree: _Pattern, *, ignorecase: bool) -> str | None:
    for operation, argument in tree:
        if operation == _Constants.GROUPREF:
            return msg("tokens.pattern_backreference")
        if operation in _REPEATS and argument[1] > 1:
            body = argument[2]
            if _starts_with_repeat(body):
                return msg("tokens.pattern_nested_repeat")
            if _optional_prefix_count(body) >= 2:
                return msg("tokens.pattern_consecutive_optional")
            if _overlapping_alternatives(body, ignorecase=ignorecase):
                return msg("tokens.pattern_alternatives")
        for child in _children(operation, argument):
            reason = _pattern_risk(child, ignorecase=ignorecase)
            if reason is not None:
                return reason
    return None


def _walk(tree: _Pattern) -> Iterator[tuple[Any, Any]]:
    for operation, argument in tree:
        yield operation, argument
        for child in _children(operation, argument):
            yield from _walk(child)


def token_pattern_risk(pattern: str) -> str | None:
    """Return a localized reason for common backtracking hazards in a valid regex."""
    try:
        tree = _Parser.parse(pattern)
        nodes = list(_walk(tree))
        unbounded = sum(
            operation in _REPEATS and argument[1] == _Constants.MAXREPEAT
            for operation, argument in nodes
        )
        if unbounded > MAX_UNBOUNDED_REPEATS:
            return msg("tokens.pattern_many_repeats", maximum=MAX_UNBOUNDED_REPEATS)
        ignorecase = bool(tree.state.flags & re.IGNORECASE) or any(
            operation == _Constants.SUBPATTERN and argument[1] & re.IGNORECASE
            for operation, argument in nodes
        )
        return _pattern_risk(tree, ignorecase=ignorecase)
    except RecursionError:
        return msg("tokens.pattern_too_deep")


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
            # Check the length first: compiling a very deeply nested pattern can itself overflow
            # the recursion limit before any structural analysis runs.
            if len(self.pattern) > MAX_TOKEN_PATTERN_LENGTH:
                raise ValueError(
                    msg("tokens.pattern_too_long", name=self.name, maximum=MAX_TOKEN_PATTERN_LENGTH)
                )
            try:
                re.compile(self.pattern)
            except re.error as error:
                raise ValueError(
                    msg("tokens.invalid_token_pattern", name=self.name, detail=error)
                ) from error
            except RecursionError as error:
                raise ValueError(
                    msg(
                        "tokens.unsafe_token_pattern",
                        name=self.name,
                        reason=msg("tokens.pattern_too_deep"),
                    )
                ) from error
            reason = token_pattern_risk(self.pattern)
            if reason is not None:
                raise ValueError(msg("tokens.unsafe_token_pattern", name=self.name, reason=reason))

    def _validate_enum(self) -> None:
        if self.pattern is not None or self.width is not None:
            raise ValueError(msg("tokens.enum_options", name=self.name))
        if not self.values or "" in self.values:
            raise ValueError(msg("tokens.enum_values", name=self.name))
        if len(self.values) > MAX_ENUM_VALUES:
            raise ValueError(msg("ruleset.enum_values_limit", maximum=MAX_ENUM_VALUES))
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
