"""Render structured command results and error details."""

import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pipeline_init.errors import PipelineInitError
from pipeline_init.messages import Language, render

OUTPUT_SCHEMA_VERSION: str = "1.0"
OutputFormat = Literal["human", "json"]
INTERNAL_ERROR_DETAILS: dict[str, str | None] = {
    "source": None,
    "location": None,
    "reason": "unexpected internal error",
}


@dataclass(frozen=True)
class CommandResult:
    """Store a command's exit code, human text, and machine data."""

    exit_code: int
    text: str = ""
    data: dict[str, object] | None = None
    lines: tuple[tuple[str, ...], ...] = ()
    escape: bool = False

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
        result = cls(exit_code, data=data, lines=tuple(map(tuple, lines)), escape=escape)
        return cls(exit_code, result.render_human("en"), data, result.lines, escape)

    def render_human(self, language: Language) -> str:
        """Render retained message lines for a human presentation."""
        if not self.lines:
            return render(self.text, language)
        lines = ["".join(render(part, language) for part in line) for line in self.lines]
        return "\n".join(safe_text(line) if self.escape else line for line in lines)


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


def safe_text(text: str) -> str:
    escaped = "".join(char if char.isprintable() else repr(char)[1:-1] for char in text)
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    return escaped.encode(encoding, "backslashreplace").decode(encoding)
