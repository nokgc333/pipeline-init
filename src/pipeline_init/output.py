"""Render structured command results and error details."""

import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Literal, TextIO

from pipeline_init.errors import PipelineInitError
from pipeline_init.messages import Language, render

OUTPUT_SCHEMA_VERSION: str = "1.0"
OutputFormat = Literal["human", "json"]
INTERNAL_ERROR_DETAILS: dict[str, str | None] = {
    "source": None,
    "location": None,
    "reason": "unexpected internal error",
}


@dataclass(frozen=True, init=False)
class CommandResult:
    """Store a command's exit code, human text, and machine data."""

    exit_code: int
    _text: str = ""
    data: dict[str, object] | None = None
    lines: tuple[tuple[str, ...], ...] = ()
    escape: bool = False

    def __init__(
        self,
        exit_code: int,
        text: str = "",
        data: dict[str, object] | None = None,
        lines: tuple[tuple[str, ...], ...] = (),
        escape: bool = False,
    ) -> None:
        object.__setattr__(self, "exit_code", exit_code)
        object.__setattr__(self, "_text", text)
        object.__setattr__(self, "data", data)
        object.__setattr__(self, "lines", lines)
        object.__setattr__(self, "escape", escape)

    @cached_property
    def text(self) -> str:
        """Compute compatible English text only when requested."""
        return self.render_human("en")

    @classmethod
    def from_lines(
        cls,
        exit_code: int,
        lines: Sequence[Sequence[str]],
        data: dict[str, object] | None = None,
        *,
        escape: bool = False,
    ) -> "CommandResult":
        """Keep message fragments alongside the compatible English text."""
        return cls(exit_code, data=data, lines=tuple(map(tuple, lines)), escape=escape)

    def render_human(self, language: Language) -> str:
        """Render retained message lines for a human presentation."""
        if not self.lines:
            return render(self._text, language)
        lines = ["".join(render(part, language) for part in line) for line in self.lines]
        return "\n".join(_escape_controls(line) if self.escape else line for line in lines)


def render_json(
    command: str,
    exit_code: int,
    result: dict[str, object] | None,
    error: dict[str, str | None] | None,
    *,
    encoding: str = "utf-8",
) -> str:
    """Serialize a command outcome using the versioned output schema."""
    payload = {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "command": command,
        "exit_code": int(exit_code),
        "result": result,
        "error": error,
    }
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    # Keep non-ASCII text readable, but escape everything if the stream cannot encode it
    # (lone surrogates from file names, or a narrow Windows code page).
    try:
        text.encode(encoding)
    except UnicodeEncodeError:
        return json.dumps(payload, indent=2)
    return text


def error_details(error: PipelineInitError) -> dict[str, str | None]:
    """Extract the source, location, and reason of a configuration error."""
    return {"source": error.source, "location": error.location, "reason": error.reason}


def _escape_controls(text: str) -> str:
    return "".join(char if char.isprintable() else repr(char)[1:-1] for char in text)


def safe_text(text: str, stream: TextIO | None = None) -> str:
    escaped = _escape_controls(text)
    encoding = getattr(sys.stdout if stream is None else stream, "encoding", None) or "utf-8"
    return escaped.encode(encoding, "backslashreplace").decode(encoding)


def render_for_stream(
    renderer: Callable[[Language], str], language: Language, stream: TextIO
) -> str:
    """Fall back to English for a Japanese output the destination cannot encode."""
    text = renderer(language)
    if language == "ja":
        try:
            text.encode(getattr(stream, "encoding", None) or "utf-8")
        except UnicodeEncodeError:
            return renderer("en")
    return text
