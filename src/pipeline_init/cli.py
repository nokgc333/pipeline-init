"""Provide the command-line entry point and error boundary."""

import argparse
import sys
import traceback
from collections.abc import Callable, Sequence
from enum import IntEnum

from pipeline_init import __version__
from pipeline_init.errors import PipelineInitError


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
        "--debug", action="store_true", help="show the traceback of unexpected errors"
    )
    return parser


def run(command: Callable[[], int], *, debug: bool = False) -> int:
    """Run a command and translate errors into exit codes."""
    try:
        return command()
    except PipelineInitError as error:
        print(f"error: {error}", file=sys.stderr)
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
        return ExitCode.INTERNAL


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and report usage until commands are available."""
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_usage(sys.stderr)
    return ExitCode.USAGE
