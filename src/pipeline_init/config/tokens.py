"""A token is a named part of a file name template.

In {asset}_{task}_v{version}.{ext}, the tokens are asset, task, version, and ext.
"""

import enum
import re
from dataclasses import dataclass

DEFAULT_NAME_PATTERN = r"[a-z][a-z0-9]*"
# Names of tokens, and of the template fields that refer to them.
TOKEN_NAME_PATTERN = r"[a-z][a-z0-9_]*"


def unsafe_value_reason(value: str) -> str | None:
    """Return why a value is unsafe as part of a file name, if applicable."""
    if "/" in value or "\\" in value:
        return "contains a path separator"
    if value in (".", ".."):
        return "is a relative path component"
    return None


def unsafe_path_reason(path: str) -> str | None:
    """Return why an assembled path is unsafe, if applicable."""
    if "\\" in path:
        return "contains a backslash"
    if path.startswith("/"):
        return "is an absolute path"
    segments: list[str] = path.split("/")
    if "" in segments:
        return "has an empty path segment"
    if any(segment in (".", "..") for segment in segments):
        return "contains a relative path component"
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

    def __post_init__(self) -> None:
        if re.fullmatch(TOKEN_NAME_PATTERN, self.name) is None:
            raise ValueError(f"{self.name}: invalid token name")
        if self.kind is TokenKind.NAME:
            self._validate_name()
        elif self.kind is TokenKind.ENUM:
            self._validate_enum()
        else:
            self._validate_digits()

    def _validate_name(self) -> None:
        if self.values or self.width is not None:
            raise ValueError(f"{self.name}: NAME requires empty values and no width")
        if self.pattern == "":
            raise ValueError(f"{self.name}: pattern must not be empty")
        if self.pattern is not None:
            try:
                re.compile(self.pattern)
            except re.error as error:
                raise ValueError(f"{self.name}: invalid pattern: {error}") from error

    def _validate_enum(self) -> None:
        if self.pattern is not None or self.width is not None:
            raise ValueError(f"{self.name}: ENUM requires no pattern or width")
        if not self.values or "" in self.values:
            raise ValueError(f"{self.name}: values must be non-empty and contain no empty string")
        if len(set(self.values)) != len(self.values):
            raise ValueError(f"{self.name}: values contain duplicates")
        for value in self.values:
            reason: str | None = unsafe_value_reason(value)
            if reason is not None:
                raise ValueError(f"{self.name}: values must not contain {value!r}: {reason}")

    def _validate_digits(self) -> None:
        # bool is a subclass of int, so True would otherwise pass as width 1.
        if isinstance(self.width, bool) or not isinstance(self.width, int) or self.width < 1:
            raise ValueError(f"{self.name}: width must be an int >= 1")
        if self.pattern is not None or self.values:
            raise ValueError(f"{self.name}: digit tokens require no pattern and empty values")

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
