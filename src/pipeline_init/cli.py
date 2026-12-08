"""Provide the command-line entry point and error boundary."""

import argparse
import sys
import traceback
from collections.abc import Callable, Sequence
from enum import IntEnum
from typing import get_args

from pipeline_init import __version__
from pipeline_init.errors import PipelineInitError
from pipeline_init.output import (
    INTERNAL_ERROR_DETAILS,
    CommandResult,
    OutputFormat,
    error_details,
    render_json,
)


class ExitCode(IntEnum):
    """Define command-line exit codes."""

    OK = 0
    VIOLATIONS = 1
    USAGE = 2
    INVALID_CONFIG = 3
    CONFLICT = 4
    INTERNAL = 5


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(prog="pipeline-init", description="Manage project pipelines.")
    parser.add_argument("--version", action="version", version=f"pipeline-init {__version__}")
    parser.add_argument(
        "--format",
        choices=get_args(OutputFormat),
        default="human",
        dest="output_format",
        help="write human text or one json document to standard output",
    )
    parser.add_argument("--debug", action="store_true", help="show unexpected error tracebacks")
    return parser


def _print_json(
    name: str,
    output_format: OutputFormat,
    exit_code: int,
    result: dict[str, object] | None,
    error: dict[str, str | None] | None,
) -> None:
    if output_format == "json":
        print(render_json(name, exit_code, result, error))


def run(
    name: str,
    command: Callable[[], CommandResult],
    *,
    debug: bool = False,
    output_format: OutputFormat = "human",
) -> int:
    """Run a command and translate errors into exit codes."""
    try:
        result = command()
        if output_format == "human" and result.text:
            print(result.text)
        _print_json(name, output_format, result.exit_code, result.data, None)
        return result.exit_code
    except PipelineInitError as error:
        print(f"error: {error}", file=sys.stderr)
        _print_json(name, output_format, ExitCode.INVALID_CONFIG, None, error_details(error))
        return ExitCode.INVALID_CONFIG
    except Exception:
        # Catch unexpected errors at the CLI boundary to provide a stable exit code.
        if debug:
            traceback.print_exc(file=sys.stderr)
        else:
            print(
                "error: unexpected internal error (run again with --debug for details)",
                file=sys.stderr,
            )
        _print_json(name, output_format, ExitCode.INTERNAL, None, INTERNAL_ERROR_DETAILS)
        return ExitCode.INTERNAL


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and report usage until commands are available."""
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_usage(sys.stderr)
    return ExitCode.USAGE
