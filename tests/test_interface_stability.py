"""Removing or changing a pinned item needs a major release.
An addition allowed by the policy needs a deliberate update of this test plus
the version bump the policy requires (docs/design.md, Interface stability).
"""

import argparse
import ast
import inspect
import json
import re
from collections.abc import Callable
from dataclasses import MISSING, fields
from datetime import UTC, datetime
from importlib import import_module
from importlib.resources import files
from pathlib import Path

import pytest

import pipeline_init
from pipeline_init.check import Finding
from pipeline_init.cli import ExitCode, build_parser, main
from pipeline_init.config.baseline import (
    BASELINABLE_RULE_IDS,
    BaselineEntry,
    parse_baseline,
    write_baseline,
)
from pipeline_init.config.exceptions import _FIELDS, _RULE_IDS, parse_exceptions
from pipeline_init.config.project import ConfigError, ConfigWarning, parse_config
from pipeline_init.config.rulesets import Ruleset, load_bundled_ruleset, parse_ruleset
from pipeline_init.init import render_config
from pipeline_init.output import error_details, render_json
from pipeline_init.registry import ADAPTER_GROUP, Adapter, AdapterContext, AdapterPlan, OutputFile
from pipeline_init.report import build_report


def test_public_exports() -> None:
    assert pipeline_init.__all__ == ["NameMismatchError", "Project", "__version__", "load"]


def test_exit_codes() -> None:
    assert {name: int(code) for name, code in ExitCode.__members__.items()} == {
        "OK": 0,
        "VIOLATIONS": 1,
        "USAGE": 2,
        "INVALID_CONFIG": 3,
        "CONFLICT": 4,
        "INTERNAL": 5,
    }


@pytest.mark.parametrize("failed", [False, True])
def test_json_envelope(failed: bool) -> None:
    error = (
        error_details(ConfigError("pipeline.toml", "project.name", "invalid")) if failed else None
    )
    document = json.loads(
        render_json(
            "check",
            ExitCode.INVALID_CONFIG if failed else ExitCode.OK,
            None if failed else {},
            error,
        )
    )
    assert set(document) == {"schema_version", "command", "exit_code", "result", "error"}
    assert document["schema_version"] == "1.0"
    if failed:
        assert set(document["error"]) == {"source", "location", "reason"}
        assert document["result"] is None
    else:
        assert document["error"] is None


def test_report() -> None:
    report = build_report(
        "sample",
        [
            Finding("PI-N001", "error", "bad.txt", "invalid"),
            Finding("PI-X002", "warning", "old.txt", "expired"),
            Finding("PI-N001", "error", "known.txt", "invalid", baselined=True),
        ],
        clock=lambda: datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert set(report) == {
        "format",
        "version",
        "tool",
        "tool_version",
        "project",
        "created_at",
        "summary",
        "findings",
    }
    assert report["format"] == "pipeline-report"
    assert report["version"] == "1.0"
    findings = report["findings"]
    assert report["summary"] == {"error": 1, "warning": 1, "baselined": 1}
    assert isinstance(findings, list)
    assert {item["severity"] for item in findings} == {"error", "warning"}
    assert set(findings[0]) == {"rule_id", "severity", "path", "message", "suggestion", "baselined"}


def test_rule_ids() -> None:
    assert {"PI-N001", "PI-P001", "PI-C001", "PI-L001", "PI-K001"} == BASELINABLE_RULE_IDS
    exception_rule_ids = _RULE_IDS
    assert exception_rule_ids == {"PI-N001", "PI-P001", "PI-C001", "PI-L001", "PI-K001"}
    package = Path(__file__).resolve().parents[1] / "src/pipeline_init"
    rule_ids = {
        node.value
        for path in package.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and re.fullmatch(r"PI-[A-Z][0-9]{3}", node.value)
    }
    assert rule_ids == {
        "PI-N001",
        "PI-P001",
        "PI-C001",
        "PI-L001",
        "PI-K001",
        "PI-X001",
        "PI-X002",
        "PI-B001",
    }


def test_adapter_contract() -> None:
    assert ADAPTER_GROUP == "pipeline_init.adapters"
    assert {field.name for field in fields(AdapterContext)} == {
        "project_name",
        "ruleset_name",
        "ruleset_version",
    }
    assert {field.name for field in fields(OutputFile)} == {"path", "content"}
    assert {field.name for field in fields(AdapterPlan)} == {"folders", "files"}
    assert {name for name in vars(Adapter) if not name.startswith("_")} | set(
        Adapter.__annotations__
    ) == {"name", "default_folders", "output_files", "rule_defaults"}


def test_project_schema() -> None:
    schema = json.loads(
        files("pipeline_init.schemas").joinpath("project.schema.json").read_text(encoding="utf-8")
    )
    properties = schema["properties"]
    assert set(properties) == {"pipeline", "project", "dcc", "tool"}
    assert set(properties["pipeline"]["properties"]) == {"schema_version"}
    assert set(properties["project"]["properties"]) == {
        "name",
        "ruleset",
        "ruleset_version",
        "ruleset_file",
    }
    version = properties["pipeline"]["properties"]["schema_version"]
    assert "const" not in version
    assert version["pattern"] == r"^0{0,8}1\.[0-9]{1,9}$(?![\s\S])"


@pytest.mark.parametrize("options, nul", [(["--stdin"], False), (["--stdin", "-z"], True)])
def test_stdin_options(options: list[str], nul: bool) -> None:
    args = build_parser().parse_args(["check", *options])
    assert args.command == "check"
    assert args.stdin is True
    assert args.z is nul


@pytest.mark.parametrize(
    "target, expected",
    [
        (
            pipeline_init.load,
            "(start: str | os.PathLike[str] = '.', ruleset: str | None = None)"
            " -> pipeline_init.api.Project",
        ),
        (
            pipeline_init.Project,
            "(root: pathlib.Path, config: pipeline_init.config.project.ProjectConfig,"
            " ruleset: pipeline_init.config.rulesets.Ruleset) -> None",
        ),
        (
            pipeline_init.Project.parse,
            "(self, path: str | os.PathLike[str], template: str = 'file') -> dict[str, str]",
        ),
        (pipeline_init.Project.format, "(self, template: str = 'file', /, **tokens: str) -> str"),
        (pipeline_init.Project.dcc, "(self, name: str) -> pipeline_init.config.project.DccConfig"),
        (Ruleset.allowed_extensions, "(self, folder: str) -> tuple[str, ...] | None"),
        (Ruleset.is_excluded, "(self, path: str) -> bool"),
        (Adapter.default_folders, "(self) -> tuple[str, ...]"),
        (
            Adapter.output_files,
            "(self, context: pipeline_init.registry.AdapterContext)"
            " -> tuple[pipeline_init.registry.OutputFile, ...]",
        ),
        (Adapter.rule_defaults, "(self) -> collections.abc.Mapping[str, object]"),
    ],
)
def test_signatures(target: Callable[..., object], expected: str) -> None:
    assert str(inspect.signature(target)) == expected


@pytest.mark.parametrize(
    "target, expected",
    [
        (pipeline_init.Project, [("root", False), ("config", False), ("ruleset", False)]),
        (OutputFile, [("path", False), ("content", False)]),
        (
            AdapterContext,
            [("project_name", False), ("ruleset_name", False), ("ruleset_version", False)],
        ),
        (AdapterPlan, [("folders", False), ("files", False)]),
    ],
)
def test_dataclass_fields(target: type, expected: list[tuple[str, bool]]) -> None:
    assert [
        (field.name, field.default is not MISSING or field.default_factory is not MISSING)
        for field in fields(target)
    ] == expected


@pytest.mark.parametrize(
    "module, name",
    [
        ("pipeline_init.config.project", "ConfigError"),
        ("pipeline_init.config.project", "ConfigWarning"),
        ("pipeline_init.config.rulesets", "RulesetError"),
        ("pipeline_init.errors", "PipelineInitError"),
        ("pipeline_init", "NameMismatchError"),
    ],
)
def test_reader_exception_paths(module: str, name: str) -> None:
    exception = getattr(import_module(module), name)
    assert exception.__name__ == name
    assert issubclass(exception, Warning if name == "ConfigWarning" else Exception)


@pytest.mark.parametrize("version", ["1.0", "1.7", "2.0", "0.9"])
def test_project_version_parser(version: str) -> None:
    text = render_config("sample", load_bundled_ruleset("generic"), []).replace(
        '"1.0"', f'"{version}"', 1
    )
    if version == "1.7":
        with pytest.warns(ConfigWarning, match="newer"):
            assert parse_config(text).schema_version == version
    elif version == "1.0":
        assert parse_config(text).schema_version == version
    else:
        with pytest.raises(ConfigError):
            parse_config(text)


def test_cli_names() -> None:
    parser = build_parser()
    commands = next(
        action for action in parser._actions if isinstance(action, argparse._SubParsersAction)
    )
    assert set(commands.choices) == {"init", "bump", "check", "doctor", "schema"}
    parsers = {"global": parser, **commands.choices}
    assert {
        name: {option for action in item._actions for option in action.option_strings}
        for name, item in parsers.items()
    } == {
        "global": {"-h", "--help", "--version", "--format", "--debug"},
        "init": {"-h", "--help", "--name", "--ruleset", "--add-missing", "--dcc", "--dry-run"},
        "bump": {"-h", "--help", "--apply", "--ruleset"},
        "check": {
            "-h",
            "--help",
            "--ruleset",
            "--stdin",
            "-z",
            "--all",
            "--no-baseline",
            "--write-baseline",
        },
        "doctor": {"-h", "--help", "--ruleset"},
        "schema": {"-h", "--help", "--output"},
    }
    assert next(
        action.choices for action in parser._actions if "--format" in action.option_strings
    ) == ("human", "json")
    assert next(
        action.choices for action in commands.choices["schema"]._actions if action.dest == "name"
    ) == ("project", "ruleset")


def test_hook_ids() -> None:
    path = Path(__file__).resolve().parents[1] / ".pre-commit-hooks.yaml"
    assert re.findall(r"^- id: (.+)$", path.read_text(encoding="utf-8"), re.MULTILINE) == [
        "pipeline-init-check",
        "pipeline-init-check-all",
    ]


@pytest.mark.parametrize("command", ["init", "doctor", "schema", "bump", "check"])
def test_command_result_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: str,
) -> None:
    assert (
        main(
            ["--format", "json", "init", str(tmp_path), "--name", "sample", "--ruleset", "generic"]
        )
        == 0
    )
    initialized = json.loads(capsys.readouterr().out)["result"]
    monkeypatch.chdir(tmp_path)
    source = "assets/tree_v001.png"
    (tmp_path / source).write_bytes(b"source")
    argv = {
        "doctor": ["doctor"],
        "schema": ["schema", "project", "--output", "schema.json"],
        "bump": ["bump", source],
        "check": ["check", source],
        "init": ["init", "--add-missing"],
    }[command]
    assert main(["--format", "json", *argv]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    result = json.loads(captured.out)["result"]
    expected = {
        "init": {"dry_run", "created"},
        "doctor": {"problems", "summary"},
        "schema": {"name", "path"},
        "bump": {"source", "next", "version", "applied"},
        "check": {
            "format",
            "version",
            "tool",
            "tool_version",
            "project",
            "created_at",
            "summary",
            "findings",
        },
    }
    assert set(result) == expected[command]
    assert set(initialized) == expected["init"]
    if command == "doctor":
        assert result["summary"] == {"error": 0, "warning": 0}
        (tmp_path / "pipeline-exceptions.toml").write_text("[", encoding="utf-8")
        assert main(["--format", "json", "doctor"]) == 3
        problem = json.loads(capsys.readouterr().out)["result"]["problems"][0]
        assert set(problem) == {"check", "severity", "location", "message"}
        assert problem["severity"] == "error"


def test_baseline_file_keys(tmp_path: Path) -> None:
    assert write_baseline(tmp_path, [BaselineEntry("bad.txt", "PI-N001")]) == 1
    document = json.loads((tmp_path / ".pipeline/baseline.json").read_text(encoding="utf-8"))
    assert set(document) == {"format", "version", "findings"}
    assert document["format"] == "pipeline-baseline"
    assert document["version"] == "1.0"
    assert set(document["findings"][0]) == {"path", "rule_id"}
    document["version"] = "1.7"
    assert parse_baseline(json.dumps(document)) == (BaselineEntry("bad.txt", "PI-N001"),)
    for target in (document, document["findings"][0]):
        target["unknown"] = True
        with pytest.raises(ConfigError):
            parse_baseline(json.dumps(document))
        del target["unknown"]


def test_exception_fields() -> None:
    assert {"path", "rule", "reason", "approver", "expires"} == _FIELDS
    text = (
        '[[exception]]\npath = "assets/**"\nrule = "PI-N001"\n'
        'reason = "legacy"\napprover = "team"\nexpires = 2027-01-01\n'
    )
    (entry,) = parse_exceptions(text)
    assert (entry.path, entry.rule, entry.reason, entry.approver, str(entry.expires)) == (
        "assets/**",
        "PI-N001",
        "legacy",
        "team",
        "2027-01-01",
    )
    for invalid in (text + "unknown = true\n", 'version = "1.0"\n' + text):
        with pytest.raises(ConfigError):
            parse_exceptions(invalid)


def test_ruleset_file_properties() -> None:
    schema = json.loads(
        files("pipeline_init.schemas").joinpath("ruleset.schema.json").read_text(encoding="utf-8")
    )
    assert set(schema["properties"]) == {
        "ruleset",
        "tokens",
        "templates",
        "layout",
        "placement",
        "exclude",
    }
    assert schema["additionalProperties"] is True
    text = (
        'unknown = true\n[ruleset]\nname = "sample"\nversion = "1.0.0"\n'
        '[tokens.asset]\nkind = "name"\n[templates]\nfile = "{asset}"\n'
    )
    assert parse_ruleset(text).name == "sample"
