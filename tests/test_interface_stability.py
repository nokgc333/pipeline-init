"""This is a frozen 1.x contract; changing it needs a major release
(see docs/design.md, Interface stability).
"""

import ast
import json
import re
from dataclasses import fields
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

import pytest

import pipeline_init
from pipeline_init.check import Finding
from pipeline_init.cli import ExitCode, build_parser
from pipeline_init.config.exceptions import _RULE_IDS
from pipeline_init.config.project import ConfigError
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
        [Finding("PI-N001", "error", "bad.txt", "invalid")],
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
    assert isinstance(findings, list)
    assert set(findings[0]) == {"rule_id", "severity", "path", "message", "suggestion", "baselined"}


def test_rule_ids() -> None:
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
