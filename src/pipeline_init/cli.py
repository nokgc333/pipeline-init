"""Provide the command-line entry point and error boundary."""

import argparse
import errno
import os
import sys
import traceback
from collections.abc import Callable, Sequence
from datetime import date
from enum import IntEnum
from pathlib import Path
from typing import NoReturn, get_args

from pipeline_init import __version__
from pipeline_init.api import load
from pipeline_init.baseline import apply_baseline
from pipeline_init.bump import bump
from pipeline_init.check import Finding, check_paths
from pipeline_init.config.baseline import (
    BASELINABLE_RULE_IDS,
    BaselineEntry,
    load_baseline,
    write_baseline,
)
from pipeline_init.config.exceptions import EXCEPTIONS_FILENAME, load_exceptions
from pipeline_init.config.project import DCC_NAMES
from pipeline_init.doctor import doctor
from pipeline_init.errors import BumpInputError, ConflictError, PipelineInitError
from pipeline_init.exceptions import apply_exceptions
from pipeline_init.init import add_missing_folders, init_project
from pipeline_init.messages import Language, msg, render, resolve_language
from pipeline_init.output import (
    INTERNAL_ERROR_DETAILS,
    CommandResult,
    OutputFormat,
    error_details,
    render_for_stream,
    render_json,
    safe_text,
)
from pipeline_init.registry import adapter_names
from pipeline_init.report import build_report
from pipeline_init.scan import scan_project
from pipeline_init.schema_export import export_schema


class _Parser(argparse.ArgumentParser):
    language: Language | None = None

    def error(self, message: str) -> NoReturn:
        if self.language is None:
            self.language = resolve_language(os.environ)
        text = render_for_stream(
            lambda language: render(message, language), self.language, sys.stderr
        )
        super().error(safe_text(text, sys.stderr))


class ExitCode(IntEnum):
    """Define command-line exit codes."""

    OK = 0
    VIOLATIONS = 1
    USAGE = 2
    INVALID_CONFIG = 3
    CONFLICT = 4
    INTERNAL = 5


def build_parser() -> _Parser:
    """Build the command-line argument parser."""
    parser = _Parser(prog="pipeline-init", description="Manage project pipelines.")
    parser.add_argument("--version", action="version", version=f"pipeline-init {__version__}")
    parser.add_argument(
        "--format",
        choices=get_args(OutputFormat),
        default="human",
        dest="output_format",
        help="write human text or one json document to standard output",
    )
    parser.add_argument("--debug", action="store_true", help="show unexpected error tracebacks")
    commands = parser.add_subparsers(dest="command")
    init = commands.add_parser("init", help="create project configuration")
    init.add_argument("path", nargs="?", default=".", type=Path, help="project directory")
    init.add_argument("--name", help="project name")
    init.add_argument("--ruleset", help="bundled ruleset name (game-ue, generic) or a .toml file")
    init.add_argument(
        "--add-missing",
        action="store_true",
        help="add missing ruleset folders to an existing project",
    )
    init.add_argument("--dcc", action="append", help="enable a DCC")
    init.add_argument("--dry-run", action="store_true", help="show planned paths without writing")
    bump_parser = commands.add_parser(
        "bump",
        help="copy a file to its next version",
        usage="%(prog)s [-h] [--apply] [--ruleset RULESET] PATH",
    )
    bump_parser.add_argument(
        "path", nargs="+", metavar="PATH", help="one file path relative to cwd or absolute"
    )
    bump_parser.set_defaults(command_parser=bump_parser)
    bump_parser.add_argument("--apply", action="store_true", help="create the next version")
    bump_parser.add_argument("--ruleset", help="bundled ruleset name or a .toml file")
    check = commands.add_parser("check", help="check file names and placement without writing")
    check.add_argument("--ruleset", help="bundled ruleset name or a .toml file")
    check.add_argument(
        "paths", nargs="*", metavar="PATH", help="file paths relative to cwd or absolute"
    )
    check.add_argument("--stdin", action="store_true", help="read file paths from standard input")
    check.add_argument("-z", action="store_true", help="use NUL-separated standard input")
    check.add_argument("--all", action="store_true", help="check all project files")
    baseline = check.add_mutually_exclusive_group()
    baseline.add_argument("--no-baseline", action="store_true", help="ignore the baseline file")
    baseline.add_argument(
        "--write-baseline", action="store_true", help="record current violations (requires --all)"
    )
    doctor_help = "diagnose project configuration without writing"
    doctor_parser = commands.add_parser("doctor", help=doctor_help, description=doctor_help)
    doctor_parser.add_argument("path", nargs="?", default=".", type=Path)
    doctor_parser.add_argument("--ruleset")
    schema_help = "export a bundled JSON Schema"
    schema = commands.add_parser("schema", help=schema_help, description=schema_help)
    schema.add_argument("name", choices=("project", "ruleset"))
    schema.add_argument("--output", type=Path)
    return parser


def _check_command(
    paths: Sequence[str],
    ruleset: str | None,
    parser: argparse.ArgumentParser,
    *,
    stdin: bool = False,
    nul: bool = False,
    all_files: bool = False,
    today: date | None = None,
    no_baseline: bool = False,
    record_baseline: bool = False,
) -> CommandResult:
    project = load(".", ruleset=ruleset)
    exceptions = load_exceptions(project.root / EXCEPTIONS_FILENAME)
    if stdin:
        buffer = getattr(sys.stdin, "buffer", None)
        data = (
            buffer.read().decode(sys.getfilesystemencoding(), errors="surrogateescape")
            if buffer is not None
            else sys.stdin.read()
        )
        # A BOM would hide the first path's folder from the placement and naming rules.
        items = data.removeprefix("\ufeff").split("\0" if nul else "\n")
        paths = [item for raw in items if (item := raw if nul else raw.removesuffix("\r"))]
    relative_paths = (
        scan_project(project.root, project.ruleset)
        if all_files
        else _relative_paths(paths, project.root, parser, skip_directories=stdin)
    )
    # A backslash is a legal POSIX name character but not portable; report it as a finding.
    odd = {path for path in relative_paths if "\\" in path}
    findings = check_paths(project.ruleset, [path for path in relative_paths if path not in odd])
    findings.extend(
        Finding("PI-C001", "error", path, msg("check.backslash"))
        for path in odd
        if not any(part.startswith(".") for part in path.split("/"))
        and not project.ruleset.is_excluded_tree(path)
    )
    findings = apply_exceptions(
        findings,
        exceptions,
        today=today if today is not None else date.today(),
        all_files=all_files,
    )
    if record_baseline and not any(item.rule_id == "PI-X001" for item in findings):
        entries = [
            BaselineEntry(item.path, item.rule_id)
            for item in findings
            if item.severity == "error" and item.rule_id in BASELINABLE_RULE_IDS
        ]
        count = write_baseline(project.root, entries)
        return CommandResult(
            0,
            msg("check.written_baseline", count=count),
            build_report(project.config.name, findings),
        )
    if not no_baseline and not record_baseline:
        findings = apply_baseline(findings, load_baseline(project.root), all_files=all_files)
    lines: list[tuple[str, ...]] = []
    for item in findings:
        suffix = msg("check.baselined") if item.baselined else ""
        lines.append((f"{item.path}: {item.rule_id} ", item.message, suffix))
        if item.suggestion is not None and not item.baselined:
            lines.append((msg("check.suggestion", path=item.suggestion),))
    errors = sum(item.severity == "error" and not item.baselined for item in findings)
    warnings = sum(item.severity == "warning" for item in findings)
    baselined = sum(item.baselined for item in findings)
    summary: list[str] = [msg("check.summary", errors=errors)]
    if warnings:
        summary.append(msg("check.warnings", warnings=warnings))
    if baselined:
        summary.append(msg("check.baseline_count", count=baselined))
    lines.append(tuple(summary) if findings else (msg("check.no_problems"),))
    return CommandResult.from_lines(
        int(errors > 0), lines, build_report(project.config.name, findings), escape=True
    )


def _relative_paths(
    paths: Sequence[str],
    root: Path,
    parser: argparse.ArgumentParser,
    *,
    skip_directories: bool = False,
) -> list[str]:
    relative_paths = []
    for argument in paths:
        path = Path(os.path.abspath(argument))
        if "\0" in argument:
            parser.error(msg("cli.path_nul", path=argument))
        # os.path.isdir answers False for unusable names, where Path.is_dir may raise.
        # A link is checked by its name; git lists links and submodules in file lists.
        if os.path.isdir(path) and not os.path.islink(path):
            if skip_directories:
                continue
            parser.error(msg("cli.path_directory", path=argument))
        try:
            relative = path.relative_to(root)
        except ValueError:
            for ancestor in reversed(path.parents):
                try:
                    matches_root = os.path.samefile(ancestor, root)
                except OSError:
                    continue
                if matches_root:
                    relative = path.relative_to(ancestor)
                    break
            else:
                # A link into a subfolder has no ancestor that is the root; follow it.
                resolved = Path(os.path.realpath(path.parent)) / path.name
                try:
                    relative = resolved.relative_to(os.path.realpath(root))
                except ValueError:
                    parser.error(msg("cli.path_outside", path=argument))
        converted = relative.as_posix()
        if "\\" in converted:
            parser.error(msg("cli.path_backslash", path=argument))
        relative_paths.append(converted)
    return relative_paths


def _print_output(text: str) -> None:
    try:
        try:
            print(text)
        except UnicodeEncodeError:
            encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
            print(text.encode(encoding, "backslashreplace").decode(encoding))
        if sys.stdout is not None:
            sys.stdout.flush()
    except OSError as error:
        # A closed pipe is EPIPE (BrokenPipeError), but EINVAL on Windows.
        if not isinstance(error, BrokenPipeError) and error.errno != errno.EINVAL:
            raise
        with open(os.devnull, "w", encoding="utf-8") as stream:
            os.dup2(stream.fileno(), sys.stdout.fileno())


def _print_error(text: str) -> None:
    print(safe_text(text, sys.stderr), file=sys.stderr)


def _print_json(
    name: str,
    output_format: OutputFormat,
    exit_code: int,
    result: dict[str, object] | None,
    error: dict[str, str | None] | None,
) -> None:
    if output_format == "json":
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        _print_output(render_json(name, exit_code, result, error, encoding=encoding))


def run(
    name: str,
    command: Callable[[], CommandResult],
    *,
    debug: bool = False,
    output_format: OutputFormat = "human",
    usage_parser: _Parser | None = None,
) -> int:
    """Run a command and translate errors into exit codes."""
    language = resolve_language(os.environ)
    if output_format == "json":
        language = "en"
    if usage_parser is not None:
        usage_parser.language = language
    try:
        result = command()
        if name == "schema" and result.data is None:
            _print_output(result.text.removesuffix("\n"))
        else:
            if output_format == "human":
                text = render_for_stream(result.render_human, language, sys.stdout)
                if text:
                    _print_output(text)
            _print_json(name, output_format, result.exit_code, result.data, None)
        return result.exit_code
    except PipelineInitError as error:
        code = ExitCode.CONFLICT if isinstance(error, ConflictError) else ExitCode.INVALID_CONFIG
        if isinstance(error, BumpInputError):
            code = ExitCode.USAGE
        prefix = f"error: {error.source}: {error.location}: "
        reason = error.reason
        _print_error(
            render_for_stream(
                lambda selected: prefix + render(reason, selected),
                language,
                sys.stderr,
            )
        )
        _print_json(name, output_format, code, None, error_details(error))
        return code
    except Exception:
        # Catch unexpected errors at the CLI boundary to provide a stable exit code.
        if debug:
            traceback.print_exc(file=sys.stderr)
        else:
            _print_error(
                render_for_stream(
                    lambda selected: "error: " + render(msg("cli.internal"), selected),
                    language,
                    sys.stderr,
                )
            )
        _print_json(name, output_format, ExitCode.INTERNAL, None, INTERNAL_ERROR_DETAILS)
        return ExitCode.INTERNAL


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and dispatch the selected command."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.output_format == "json":
        parser.language = "en"
        if hasattr(args, "command_parser"):
            args.command_parser.language = "en"
    if args.command is None:
        parser.print_usage(sys.stderr)
        return ExitCode.USAGE
    if args.command == "schema":
        return run(
            "schema",
            lambda: export_schema(args.name, output=args.output),
            debug=args.debug,
            output_format=args.output_format,
        )
    if args.command == "doctor":
        return run(
            "doctor",
            lambda: doctor(args.path, ruleset=args.ruleset),
            debug=args.debug,
            output_format=args.output_format,
        )
    if args.command == "bump":
        if len(args.path) != 1:
            args.command_parser.error(msg("cli.one_path"))
        return run(
            "bump",
            lambda: bump(load(".", ruleset=args.ruleset), args.path[0], apply=args.apply),
            debug=args.debug,
            output_format=args.output_format,
        )
    if args.command == "check":
        if sum((bool(args.paths), args.stdin, args.all)) != 1:
            parser.error(msg("cli.one_input"))
        if args.write_baseline and not args.all:
            parser.error(msg("cli.baseline_all"))
        if args.z and not args.stdin:
            parser.error(msg("cli.nul_stdin"))
        return run(
            "check",
            lambda: _check_command(
                args.paths,
                args.ruleset,
                parser,
                stdin=args.stdin,
                nul=args.z,
                all_files=args.all,
                no_baseline=args.no_baseline,
                record_baseline=args.write_baseline,
            ),
            debug=args.debug,
            output_format=args.output_format,
            usage_parser=parser,
        )
    if args.add_missing:
        if args.name is not None or args.dcc is not None:
            parser.error(msg("cli.add_missing"))
    else:
        missing = [f"--{key}" for key in ("name", "ruleset") if getattr(args, key) is None]
        if missing:
            parser.error(msg("cli.required", options=", ".join(missing)))
    if args.dcc:
        accepted = tuple(dict.fromkeys((*DCC_NAMES, *adapter_names())))
        for dcc in args.dcc:
            if dcc not in accepted:
                parser.error(msg("cli.dcc", dcc=repr(dcc), choices=", ".join(accepted)))
    return run(
        args.command,
        lambda: (
            add_missing_folders(args.path, args.ruleset, dry_run=args.dry_run)
            if args.add_missing
            else init_project(
                args.path, args.name, args.ruleset, args.dcc or [], dry_run=args.dry_run
            )
        ),
        debug=args.debug,
        output_format=args.output_format,
    )
