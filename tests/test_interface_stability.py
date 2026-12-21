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
from datetime import UTC, date, datetime
from importlib import import_module
from importlib.resources import files
from pathlib import Path
from typing import get_type_hints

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
from pipeline_init.config.project import ConfigError, ConfigWarning, DccConfig, parse_config
from pipeline_init.config.rulesets import Ruleset, RulesetError, load_bundled_ruleset, parse_ruleset
from pipeline_init.errors import PipelineInitError
from pipeline_init.init import render_config
from pipeline_init.output import error_details, render_json
from pipeline_init.registry import (
    ADAPTER_GROUP,
    Adapter,
    AdapterContext,
    AdapterPlan,
    OutputFile,
    load_adapter,
    plan_outputs,
)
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
    "target, names, defaults, positional_only, variadic",
    [
        (pipeline_init.load, ("start", "ruleset"), (".", None), (), ()),
        (pipeline_init.Project, ("root", "config", "ruleset"), (), (), ()),
        (pipeline_init.Project.parse, ("self", "path", "template"), ("file",), (), ()),
        (
            pipeline_init.Project.format,
            ("self", "template", "tokens"),
            ("file",),
            ("self", "template"),
            ("tokens",),
        ),
        (pipeline_init.Project.dcc, ("self", "name"), (), (), ()),
        (Ruleset.allowed_extensions, ("self", "folder"), (), (), ()),
        (Ruleset.is_excluded, ("self", "path"), (), (), ()),
        (Adapter.default_folders, ("self",), (), (), ()),
        (Adapter.output_files, ("self", "context"), (), (), ()),
        (Adapter.rule_defaults, ("self",), (), (), ()),
    ],
)
def test_signatures(
    target: Callable[..., object],
    names: tuple[str, ...],
    defaults: tuple[object, ...],
    positional_only: tuple[str, ...],
    variadic: tuple[str, ...],
) -> None:
    parameters = inspect.signature(target).parameters
    assert tuple(parameters) == names
    assert (
        tuple(
            parameter.default
            for parameter in parameters.values()
            if parameter.default is not inspect.Parameter.empty
        )
        == defaults
    )
    for name, parameter in parameters.items():
        expected_kind = (
            inspect.Parameter.POSITIONAL_ONLY
            if name in positional_only
            else inspect.Parameter.VAR_KEYWORD
            if name in variadic
            else inspect.Parameter.POSITIONAL_OR_KEYWORD
        )
        assert parameter.kind == expected_kind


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
    "module, name, parent",
    [
        ("pipeline_init.config.project", "ConfigError", PipelineInitError),
        ("pipeline_init.config.project", "ConfigWarning", UserWarning),
        ("pipeline_init.config.rulesets", "RulesetError", PipelineInitError),
        ("pipeline_init.errors", "PipelineInitError", ValueError),
        ("pipeline_init", "NameMismatchError", ValueError),
    ],
)
def test_reader_exception_paths(module: str, name: str, parent: type[Exception]) -> None:
    exception = getattr(import_module(module), name)
    assert exception.__name__ == name
    assert issubclass(exception, parent)


@pytest.mark.parametrize("version", ["1.0", "1.7", "1.999999999", "1.1000000000", "2.0", "0.9"])
def test_project_version_parser(version: str) -> None:
    text = render_config("sample", load_bundled_ruleset("generic"), []).replace(
        '"1.0"', f'"{version}"', 1
    )
    if version in {"1.7", "1.999999999"}:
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


@pytest.mark.parametrize(
    "name, keys, nested, nested_keys",
    [
        (
            "unreal",
            {"format", "version", "project", "content_root", "content_folders", "asset_prefixes"},
            "asset_prefixes",
            {
                "static_mesh",
                "skeletal_mesh",
                "texture",
                "material",
                "material_instance",
                "blueprint",
            },
        ),
        (
            "blender",
            {"format", "version", "project", "relative_paths", "folders"},
            "folders",
            {"libraries", "textures"},
        ),
    ],
)
def test_adapter_output_keys(name: str, keys: set[str], nested: str, nested_keys: set[str]) -> None:
    ruleset = load_bundled_ruleset("game-ue")
    plan = plan_outputs(load_adapter(name), AdapterContext("sample", ruleset.name, ruleset.version))
    assert len(plan.files) == 1
    document = json.loads(plan.files[0].content)
    assert set(document) == keys
    assert set(document[nested]) == nested_keys
    assert document["format"] == f"pipeline-init-{name}"
    assert document["version"] == "1.0"


@pytest.mark.parametrize("enabled", [False, True])
def test_dcc_enabled(enabled: bool) -> None:
    assert get_type_hints(DccConfig)["enabled"] is bool
    config = parse_config(
        render_config("sample", load_bundled_ruleset("generic"), [])
        + f"\n[dcc.blender]\nenabled = {str(enabled).lower()}\n"
    )
    assert config.dcc["blender"].enabled is enabled


@pytest.mark.parametrize("version, valid", [("1.9999", True), ("1.10000", False)])
def test_baseline_version_limits(version: str, valid: bool) -> None:
    text = json.dumps({"format": "pipeline-baseline", "version": version, "findings": []})
    if valid:
        assert parse_baseline(text) == ()
    else:
        with pytest.raises(ConfigError):
            parse_baseline(text)


@pytest.mark.parametrize(
    "extra, valid",
    [
        ("", True),
        ("expires = 2027-01-01", True),
        ('expires = "2027-01-01"', False),
        ("expires = 2027-01-01T00:00:00", False),
        ("expires = 2027-01-01T00:00:00Z", False),
        ("unknown = true", False),
    ],
)
def test_exception_defaults_and_dates(extra: str, valid: bool) -> None:
    text = '[[exception]]\npath = "assets/**"\nrule = "PI-N001"\n' + extra
    if valid:
        (entry,) = parse_exceptions(text)
        assert (entry.reason, entry.approver) == ("", "")
        assert entry.expires == (date(2027, 1, 1) if extra else None)
    else:
        with pytest.raises(ConfigError):
            parse_exceptions(text)


@pytest.mark.parametrize(
    "kind, key",
    [
        ("baseline", "path"),
        ("baseline", "rule_id"),
        ("exception", "path"),
        ("exception", "rule"),
    ],
)
def test_required_entry_keys(kind: str, key: str) -> None:
    if kind == "baseline":
        entry = {"path": "bad.txt", "rule_id": "PI-N001"}
        del entry[key]
        with pytest.raises(ConfigError):
            parse_baseline(
                json.dumps({"format": "pipeline-baseline", "version": "1.0", "findings": [entry]})
            )
    else:
        entry = {"path": "assets/**", "rule": "PI-N001"}
        del entry[key]
        with pytest.raises(ConfigError):
            parse_exceptions(
                "[[exception]]\n"
                + "\n".join(f'{name} = "{value}"' for name, value in entry.items())
            )


@pytest.mark.parametrize("unknown_layout", [False, True])
def test_ruleset_unknown_keys(unknown_layout: bool) -> None:
    text = (
        'unknown = true\n[ruleset]\nname = "sample"\nversion = "1.0.0"\n'
        '[tokens.asset]\nkind = "name"\n[templates]\nfile = "{asset}"\n'
        "[layout]\nfolders = []\n"
    )
    if unknown_layout:
        with pytest.raises(RulesetError):
            parse_ruleset(text + "unknown = true\n")
    else:
        assert parse_ruleset(text).name == "sample"


@pytest.mark.parametrize("recorded", ["2.0.0", "1.1.0", "1.0.1"])
def test_ruleset_version_resolution(tmp_path: Path, recorded: str) -> None:
    (tmp_path / "rules.toml").write_text(
        '[ruleset]\nname = "sample"\nversion = "1.0.0"\n'
        '[tokens.asset]\nkind = "name"\n[templates]\nfile = "{asset}"\n',
        encoding="utf-8",
    )
    (tmp_path / "pipeline.toml").write_text(
        '[pipeline]\nschema_version = "1.0"\n[project]\nname = "sample"\n'
        f'ruleset = "sample"\nruleset_version = "{recorded}"\nruleset_file = "rules.toml"\n',
        encoding="utf-8",
    )
    if recorded.startswith("2."):
        with pytest.raises(RulesetError) as error:
            pipeline_init.load(tmp_path)
        assert error.value.location == "project.ruleset_version"
    else:
        with pytest.warns(ConfigWarning):
            assert pipeline_init.load(tmp_path).ruleset.version == "1.0.0"
