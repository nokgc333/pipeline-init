"""Require localized error reasons without changing English machine interfaces."""

import ast
import json
import os
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from string import Formatter
from typing import cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pipeline_init.cli import main
from pipeline_init.init import init_project
from pipeline_init.messages import CATALOG, Language, Msg, msg, render

SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src" / "pipeline_init"
MESSAGE_DETAIL_PASS_THROUGH: dict[tuple[str, str, str, str], str] = {}
PASS_THROUGH = {
    ("config/project.py", "_parse_config", "str(error)"): "TOML parser detail only",
    ("config/project.py", "_read_config", "str(error)"): "Filesystem or decoding detail only",
    ("config/rulesets.py", "parse_ruleset", "str(error)"): "TOML parser detail only",
    ("config/rulesets.py", "load_ruleset", "str(error)"): "Filesystem or decoding detail only",
    ("config/exceptions.py", "parse_exceptions", "str(error)"): "TOML parser detail only",
    ("config/exceptions.py", "load_exceptions", "str(error)"): "Filesystem detail only",
    ("config/baseline.py", "parse_baseline", "str(error)"): "JSON parser detail only",
    ("config/baseline.py", "_baseline_path", "str(error)"): "Filesystem detail only",
    ("config/baseline.py", "load_baseline", "str(error)"): "Filesystem detail only",
    ("config/baseline.py", "write_baseline", "str(error)"): "Filesystem detail only",
    ("bump.py", "_source_path", "str(error)"): "Filesystem or path-library detail only",
    ("bump.py", "bump", "error.strerror or str(error)"): "Copy permission detail only",
    ("scan.py", "onerror", "str(error)"): "Directory traversal OS detail only",
    ("scan.py", "scan_project", "str(error)"): "Directory inspection OS detail only",
    ("schema_export.py", "export_schema", "str(error)"): "Schema output OS detail only",
}


def _stringifies_exception(value: ast.expr, exception_names: set[str]) -> bool:
    if isinstance(value, ast.Call):
        return (
            isinstance(value.func, ast.Name)
            and value.func.id == "str"
            and any(isinstance(arg, ast.Name) and arg.id in exception_names for arg in value.args)
        )
    if isinstance(value, ast.JoinedStr):
        return any(
            isinstance(part, ast.Name) and part.id in exception_names for part in ast.walk(value)
        )
    return False


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("str(error)", True),
        ("f'{error}'", True),
        ("f'detail: {str(error)}'", True),
        ("error.args[0]", False),
        ("str(path)", False),
        ("f'{path}'", False),
        ("repr(error)", False),
        ("'fixed reason'", False),
    ],
)
def test_exception_stringification_guard(expression: str, expected: bool) -> None:
    value = ast.parse(expression, mode="eval").body
    assert _stringifies_exception(value, {"error"}) is expected


def test_error_reasons_use_message_catalog() -> None:
    """Find all error constructors, including indirect raises and local error subclasses."""
    trees = {
        path.relative_to(SOURCE_ROOT).as_posix(): ast.parse(path.read_text(encoding="utf-8"))
        for path in SOURCE_ROOT.rglob("*.py")
    }
    classes = {
        "PipelineInitError",
        "ConfigError",
        "RulesetError",
        "TemplateError",
        "NameMismatchError",
        "NameRuleError",
        "AdapterError",
        "ConflictError",
        "BumpInputError",
    }
    while True:
        derived = {
            node.name
            for tree in trees.values()
            for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef)
            and any(isinstance(base, ast.Name) and base.id in classes for base in node.bases)
        }
        if derived <= classes:
            break
        classes.update(derived)
    missing: list[str] = []
    allowed: set[tuple[str, str, str]] = set()
    allowed_details: set[tuple[str, str, str, str]] = set()
    for filename, tree in trees.items():
        constants = {
            target.id: node.value
            for node in tree.body
            if isinstance(node, ast.Assign)
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.id if isinstance(node.func, ast.Name) else ""
            if name == "msg":
                exception_names = {
                    parent.name
                    for parent in ast.walk(tree)
                    if isinstance(parent, ast.ExceptHandler) and parent.name
                }
                for keyword in node.keywords:
                    value = keyword.value
                    if not _stringifies_exception(value, exception_names):
                        continue
                    ancestor: ast.AST = node
                    while ancestor in parents and not isinstance(ancestor, ast.FunctionDef):
                        ancestor = parents[ancestor]
                    assert isinstance(ancestor, ast.FunctionDef)
                    detail_site = (filename, ancestor.name, keyword.arg or "", ast.unparse(value))
                    assert detail_site in MESSAGE_DETAIL_PASS_THROUGH, detail_site
                    assert MESSAGE_DETAIL_PASS_THROUGH[detail_site]
                    allowed_details.add(detail_site)
            if name not in classes:
                continue
            reason = next((item.value for item in node.keywords if item.arg == "reason"), None)
            if reason is None:
                index = 0 if name in {"NameRuleError", "NameMismatchError", "NameShapeError"} else 2
                assert len(node.args) > index, (filename, node.lineno, name)
                reason = node.args[index]
            parent: ast.AST = node
            while parent in parents and not isinstance(parent, ast.FunctionDef):
                parent = parents[parent]
            function = parent.name if isinstance(parent, ast.FunctionDef) else "<module>"
            site = (filename, function, ast.unparse(reason))
            if site in PASS_THROUGH:
                assert PASS_THROUGH[site]
                allowed.add(site)
            else:
                if isinstance(reason, ast.Name) and reason.id in constants:
                    reason = constants[reason.id]
                if not (
                    isinstance(reason, ast.Call)
                    and isinstance(reason.func, ast.Name)
                    and reason.func.id == "msg"
                ):
                    missing.append(f"{filename}:{node.lineno} {function}: {ast.unparse(reason)}")
    assert allowed_details == set(MESSAGE_DETAIL_PASS_THROUGH)
    assert allowed == set(PASS_THROUGH), "remove stale pass-through exceptions"
    assert not missing, "Error reasons need msg(...):\n" + "\n".join(missing)


CONFIG = (
    '[pipeline]\nschema_version = "1.0"\n[project]\nname = "sample"\n'
    'ruleset = "generic"\nruleset_version = "1.0.0"\n'
)
RULESET = (
    '[ruleset]\nname = "generic"\nversion = "1.0.0"\n'
    '[tokens.asset]\nkind = "name"\n[tokens.version]\nkind = "version"\nwidth = 3\n'
    '[tokens.ext]\nkind = "enum"\nvalues = ["png"]\n'
    '[templates]\nfile = "{asset}_v{version}.{ext}"\n'
)
BASELINE = {"format": "pipeline-baseline", "version": "1.0", "findings": []}


@dataclass(frozen=True)
class ErrorCase:
    """Freeze a real invalid input and its pre-migration English diagnostic."""

    name: str
    file: str
    text: str
    location: str
    reason: str
    code: int = 3


CASES = [
    ErrorCase("pipeline-table", "pipeline.toml", "pipeline = 1", "pipeline", "expected table"),
    ErrorCase(
        "schema-format",
        "pipeline.toml",
        CONFIG.replace('"1.0"', '"bad"'),
        "pipeline.schema_version",
        "expected MAJOR.MINOR (at most 9 digits per number)",
    ),
    ErrorCase(
        "schema-major",
        "pipeline.toml",
        CONFIG.replace('"1.0"', '"2.0"'),
        "pipeline.schema_version",
        "unsupported major version 2.0 (supported: 1.x)",
    ),
    ErrorCase(
        "project-name",
        "pipeline.toml",
        CONFIG.replace('name = "sample"', 'name = ""'),
        "project.name",
        "expected non-empty string",
    ),
    ErrorCase(
        "project-version",
        "pipeline.toml",
        CONFIG.replace('"1.0.0"', '"bad"'),
        "project.ruleset_version",
        "expected semantic version (at most 9 digits per number)",
    ),
    ErrorCase(
        "ruleset-file",
        "pipeline.toml",
        CONFIG + 'ruleset_file = ""\n',
        "project.ruleset_file",
        "expected non-empty string",
    ),
    ErrorCase(
        "dcc-table",
        "pipeline.toml",
        CONFIG + "dcc = 1\n[dcc.blender]\nenabled = 1\n",
        "dcc.blender.enabled",
        "expected boolean",
    ),
    ErrorCase(
        "tool-table",
        "pipeline.toml",
        CONFIG + "[tool]\nbuild = 1\n",
        "tool.build",
        "expected table",
    ),
    ErrorCase(
        "ruleset-name",
        "rules.toml",
        RULESET.replace('name = "generic"', "name = 1"),
        "ruleset.name",
        "expected string",
    ),
    ErrorCase(
        "ruleset-version",
        "rules.toml",
        RULESET.replace('"1.0.0"', '"bad"'),
        "ruleset.version",
        "expected semantic version (at most 9 digits per number)",
    ),
    ErrorCase(
        "token-kind",
        "rules.toml",
        RULESET.replace('kind = "name"', 'kind = "bad"'),
        "tokens.asset.kind",
        "invalid kind: 'bad'",
    ),
    ErrorCase(
        "token-key",
        "rules.toml",
        RULESET.replace('kind = "name"', "other = 1"),
        "tokens.asset.other",
        "unknown key",
    ),
    ErrorCase(
        "token-pattern-type",
        "rules.toml",
        RULESET.replace('kind = "name"', 'kind = "name"\npattern = 1'),
        "tokens.asset.pattern",
        "expected string",
    ),
    ErrorCase(
        "token-regex",
        "rules.toml",
        RULESET.replace('kind = "name"', 'kind = "name"\npattern = "["'),
        "tokens.asset",
        "asset: invalid pattern: unterminated character set at position 0",
    ),
    ErrorCase(
        "token-values",
        "rules.toml",
        RULESET.replace('["png"]', "1"),
        "tokens.ext.values",
        "expected array of strings",
    ),
    ErrorCase(
        "token-width",
        "rules.toml",
        RULESET.replace("width = 3", "width = true"),
        "tokens.version.width",
        "expected integer",
    ),
    ErrorCase(
        "token-overflow",
        "rules.toml",
        RULESET.replace("width = 3", 'width = 3\noverflow = "bad"'),
        "tokens.version.overflow",
        "expected 'grow' or 'fail'",
    ),
    ErrorCase(
        "unknown-token",
        "rules.toml",
        RULESET.replace("{asset}", "{unknown}"),
        "templates.file",
        "undefined token: unknown",
    ),
    ErrorCase(
        "unclosed-template",
        "rules.toml",
        RULESET.replace("{asset}", "{asset"),
        "templates.file",
        "'{asset_v{version}.{ext}': column 1: invalid field name",
    ),
    ErrorCase(
        "empty-template",
        "rules.toml",
        RULESET.replace("{asset}_v{version}.{ext}", ""),
        "templates.file",
        "'': column 1: empty template",
    ),
    ErrorCase(
        "template-type",
        "rules.toml",
        RULESET.replace('"{asset}_v{version}.{ext}"', "1"),
        "templates.file",
        "expected string",
    ),
    ErrorCase(
        "layout-type",
        "rules.toml",
        RULESET + "[layout]\nfolders = 1\n",
        "layout.folders",
        "expected array of strings",
    ),
    ErrorCase(
        "layout-key", "rules.toml", RULESET + "[layout]\nother = 1\n", "layout.other", "unknown key"
    ),
    ErrorCase(
        "duplicate-folder",
        "rules.toml",
        RULESET + '[layout]\nfolders = ["a", "a"]\n',
        "layout.folders",
        "duplicate folder: 'a'",
    ),
    ErrorCase(
        "unsafe-folder",
        "rules.toml",
        RULESET + '[layout]\nfolders = ["../a"]\n',
        "layout.folders",
        "invalid folder: '../a': contains a relative path component",
    ),
    ErrorCase(
        "placement-empty",
        "rules.toml",
        RULESET + "[placement]\nassets = []\n",
        "placement.assets",
        "expected non-empty array of extensions",
    ),
    ErrorCase(
        "placement-duplicate",
        "rules.toml",
        RULESET + '[placement]\nassets = ["png", "png"]',
        "placement.assets",
        "duplicate extension",
    ),
    ErrorCase("exception-key", "pipeline-exceptions.toml", "other = 1", "other", "unknown key"),
    ErrorCase(
        "exception-table",
        "pipeline-exceptions.toml",
        "exception = 1",
        "exception",
        "expected array of tables",
    ),
    ErrorCase(
        "exception-path-type",
        "pipeline-exceptions.toml",
        "[[exception]]\npath = 1",
        "exception[1].path",
        "expected string",
    ),
    ErrorCase(
        "exception-glob",
        "pipeline-exceptions.toml",
        '[[exception]]\npath = ""\nrule = "X"',
        "exception[1].path",
        "empty pattern",
    ),
    ErrorCase(
        "exception-rule",
        "pipeline-exceptions.toml",
        '[[exception]]\npath = "a"\nrule = "X"',
        "exception[1].rule",
        "unknown rule ID",
    ),
    ErrorCase("baseline-object", ".pipeline/baseline.json", "[]", "document", "expected object"),
    ErrorCase(
        "baseline-format",
        ".pipeline/baseline.json",
        json.dumps({**BASELINE, "format": "x"}),
        "format",
        "expected 'pipeline-baseline'",
    ),
    ErrorCase(
        "baseline-version",
        ".pipeline/baseline.json",
        json.dumps({**BASELINE, "version": "2.0"}),
        "version",
        "expected a supported N.M version (major 1)",
    ),
    ErrorCase(
        "baseline-findings",
        ".pipeline/baseline.json",
        json.dumps({**BASELINE, "findings": 1}),
        "findings",
        "expected list of objects",
    ),
    ErrorCase(
        "baseline-rule",
        ".pipeline/baseline.json",
        json.dumps({**BASELINE, "findings": [{"path": "a", "rule_id": "PI-X001"}]}),
        "findings[1].rule_id",
        "rule cannot be baselined",
    ),
    ErrorCase(
        "baseline-path",
        ".pipeline/baseline.json",
        json.dumps({**BASELINE, "findings": [{"path": "../a", "rule_id": "PI-N001"}]}),
        "findings[1].path",
        "expected project-relative POSIX path",
    ),
]


JAPANESE_REASONS = {
    "pipeline-table": msg("config.expected_table"),
    "schema-format": msg("config.schema_version"),
    "schema-major": msg("config.unsupported_major", version="2.0", value=1),
    "project-name": msg("config.nonempty_string"),
    "project-version": msg("config.semantic_version"),
    "ruleset-file": msg("config.nonempty_string"),
    "dcc-table": msg("config.expected_boolean"),
    "tool-table": msg("config.expected_table"),
    "ruleset-name": msg("ruleset.expected_string"),
    "ruleset-version": msg("ruleset.semantic_version"),
    "token-kind": msg("ruleset.invalid_kind", value="'bad'"),
    "token-key": msg("ruleset.unknown_key"),
    "token-pattern-type": msg("ruleset.expected_string"),
    "token-regex": msg(
        "ruleset.token_error",
        detail=msg(
            "tokens.invalid_token_pattern",
            name="asset",
            detail="unterminated character set at position 0",
        ),
    ),
    "token-values": msg("ruleset.array_strings"),
    "token-width": msg("ruleset.integer"),
    "token-overflow": msg("ruleset.overflow_policy"),
    "unknown-token": msg(
        "ruleset.template_error", detail=msg("names.undefined_token", name="unknown")
    ),
    "unclosed-template": msg(
        "ruleset.template_error",
        detail=msg(
            "template.error",
            source=repr("{asset_v{version}.{ext}"),
            column=1,
            reason=msg("template.invalid_field"),
        ),
    ),
    "empty-template": msg(
        "ruleset.template_error",
        detail=msg("template.error", source="''", column=1, reason=msg("template.empty_template")),
    ),
    "template-type": msg("ruleset.expected_string"),
    "layout-type": msg("ruleset.array_strings"),
    "layout-key": msg("ruleset.unknown_key"),
    "duplicate-folder": msg("ruleset.duplicate_folder", folder="'a'"),
    "unsafe-folder": msg(
        "ruleset.folder_reason", folder="'../a'", reason=msg("tokens.relative_path")
    ),
    "placement-empty": msg("ruleset.nonempty_extensions"),
    "placement-duplicate": msg("ruleset.duplicate_extension"),
    "exception-key": msg("exceptions_config.unknown_key"),
    "exception-table": msg("exceptions_config.array_tables"),
    "exception-path-type": msg("exceptions_config.expected_string"),
    "exception-glob": msg("exceptions_config.invalid_reason", reason=msg("ruleset.empty_pattern")),
    "exception-rule": msg("exceptions_config.unknown_rule"),
    "baseline-object": msg("baseline_config.object"),
    "baseline-format": msg("baseline_config.baseline_format", format="'pipeline-baseline'"),
    "baseline-version": msg("baseline_config.baseline_version"),
    "baseline-findings": msg("baseline_config.list_objects"),
    "baseline-rule": msg("baseline_config.not_baselinable"),
    "baseline-path": msg("baseline_config.relative_posix"),
}


def _prepare(root: Path, case: ErrorCase) -> list[str]:
    init_project(root, "sample", "generic", [])
    (root / "pipeline.toml").write_text(CONFIG, encoding="utf-8")
    (root / "rules.toml").write_text(RULESET, encoding="utf-8")
    path = root / case.file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(case.text, encoding="utf-8")
    return ["check", "assets/tree_v001.png", "--ruleset", str(root / "rules.toml")]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
@pytest.mark.parametrize("output_format", ["human", "json"])
def test_real_error_language(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: ErrorCase,
    output_format: str,
) -> None:
    """Freeze English diagnostics and compare Japanese exits and complete JSON bytes."""
    arguments = _prepare(tmp_path, case)
    monkeypatch.chdir(tmp_path)
    outputs: list[tuple[str, str]] = []
    for language in ("en", "ja"):
        monkeypatch.setenv("PIPELINE_INIT_LANG", language)
        assert main(["--format", output_format, *arguments]) == case.code
        captured = capsys.readouterr()
        outputs.append((captured.out, captured.err))
    source = str(tmp_path / case.file)
    expected = f"error: {source}: {case.location}: {case.reason}\n"
    if output_format == "json":
        assert outputs[0] == outputs[1]
        payload = json.loads(outputs[0][0])
        assert payload["error"] == {
            "source": source,
            "location": case.location,
            "reason": case.reason,
        }
        assert payload["exit_code"] == case.code
        assert outputs[0][1] == expected
    else:
        assert outputs[0] == ("", expected)
        assert outputs[1][0] == ""
        assert outputs[1][1].startswith(f"error: {source}: {case.location}: ")
        expected_reason = JAPANESE_REASONS[case.name]
        assert outputs[1][1] == (
            f"error: {source}: {case.location}: {render(expected_reason, 'ja')}\n"
        )


@pytest.mark.parametrize("key", sorted(CATALOG))
@given(data=st.data())
def test_every_japanese_catalog_key_accepts_arbitrary_params(key: str, data: st.DataObject) -> None:
    """Exercise every catalog key with independently generated text for each parameter."""
    fields = {name for _, name, _, _ in Formatter().parse(CATALOG[key]["en"]) if name}
    params = {name: data.draw(st.text(), label=name) for name in sorted(fields)}
    assert render(msg(key, **params), "ja") == CATALOG[key]["ja"].format(**params)


@pytest.mark.parametrize(
    "file",
    [
        "pipeline.toml",
        "rules.toml",
        "pipeline-exceptions.toml",
        ".pipeline/baseline.json",
    ],
)
@pytest.mark.parametrize("output_format", ["human", "json"])
def test_external_parser_details_remain_unchanged(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    file: str,
    output_format: str,
) -> None:
    """Retain real TOML and JSON parser messages as untranslated pass-through reasons."""
    text = "{" if file.endswith(".json") else "[broken"
    parser = json.loads if file.endswith(".json") else tomllib.loads
    with pytest.raises(ValueError) as raised:
        parser(text)
    case = ErrorCase("syntax", file, text, "syntax", str(raised.value))
    arguments = _prepare(tmp_path, case)
    monkeypatch.chdir(tmp_path)
    outputs: list[tuple[str, str]] = []
    for language in ("en", "ja"):
        monkeypatch.setenv("PIPELINE_INIT_LANG", language)
        assert main(["--format", output_format, *arguments]) == 3
        captured = capsys.readouterr()
        outputs.append((captured.out, captured.err))
    expected = f"error: {tmp_path / file}: syntax: {raised.value}\n"
    assert outputs[0] == outputs[1]
    assert outputs[0][1] == expected
    if output_format == "json":
        assert json.loads(outputs[0][0])["error"]["reason"] == str(raised.value)


@pytest.mark.parametrize("case", ["unknown-adapter", "init-conflict", "bump-overflow", "bump-name"])
@pytest.mark.parametrize("output_format", ["human", "json"])
def test_operation_error_language(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: str,
    output_format: str,
) -> None:
    """Exercise adapter discovery, conflicts, version overflow and name mismatch errors."""
    arguments = _prepare(tmp_path, CASES[0])
    (tmp_path / "pipeline.toml").write_text(CONFIG, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    if case == "unknown-adapter":
        monkeypatch.setattr("pipeline_init.cli.adapter_names", lambda: ("unknown",))
        monkeypatch.setattr("pipeline_init.registry.adapter_names", lambda: ("unknown",))
        monkeypatch.setattr("pipeline_init.init.adapter_names", lambda: ("unknown",))
        arguments = ["init", "new", "--name", "sample", "--ruleset", "generic", "--dcc", "unknown"]
        source, location, reason, code = (
            "unknown",
            "adapter",
            "unknown adapter; available: unknown",
            3,
        )
    elif case == "init-conflict":
        arguments = ["init", "--name", "sample", "--ruleset", "generic"]
        source, location, reason, code = (
            "pipeline.toml",
            "pipeline.toml",
            "already exists; nothing was written",
            4,
        )
    else:
        name = "tree_v999.png" if case == "bump-overflow" else "bad.png"
        (tmp_path / name).write_bytes(b"source")
        (tmp_path / "rules.toml").write_text(
            RULESET.replace("width = 3", 'width = 3\noverflow = "fail"'),
            encoding="utf-8",
        )
        arguments = ["bump", name, "--ruleset", "rules.toml"]
        reason = (
            "version overflow"
            if case == "bump-overflow"
            else "'bad.png': does not match '{asset}_v{version}.{ext}'"
        )
        source, location, code = name, "templates.file", 2
    outputs: list[tuple[str, str]] = []
    for language in ("en", "ja"):
        monkeypatch.setenv("PIPELINE_INIT_LANG", language)
        assert main(["--format", output_format, *arguments]) == code
        captured = capsys.readouterr()
        outputs.append((captured.out, captured.err))
    expected = f"error: {source}: {location}: {reason}\n"
    assert outputs[0][1] == expected
    if output_format == "json":
        assert outputs[0] == outputs[1]
        assert json.loads(outputs[0][0])["error"]["reason"] == reason
    else:
        assert outputs[0][0] == outputs[1][0] == ""
        prefix = f"error: {source}: {location}: "
        assert outputs[1][1].startswith(prefix)
        reasons = {
            "unknown-adapter": msg("registry.unknown_adapter", value="unknown"),
            "init-conflict": msg("init.exists"),
            "bump-overflow": msg("bump.name_error", reason=msg("bump.overflow")),
            "bump-name": msg(
                "bump.name_error",
                reason=msg(
                    "names.name_mismatch", name="'bad.png'", source="'{asset}_v{version}.{ext}'"
                ),
            ),
        }
        assert outputs[1][1] == prefix + render(reasons[case], "ja") + "\n"


@pytest.mark.parametrize("output_format", ["human", "json"])
def test_check_name_shape_mismatch_has_no_nested_reason(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    output_format: str,
) -> None:
    """Translate PI-N001 shape mismatches without a redundant nested reason."""
    from collections.abc import Sequence
    from datetime import UTC, datetime

    from pipeline_init import load
    from pipeline_init.check import Finding, check_paths
    from pipeline_init.report import build_report

    init_project(tmp_path, "sample", "generic", [])
    monkeypatch.chdir(tmp_path)
    path = "assets/Tree_v1.png"
    expected = "File name does not match the template {asset}_v{version}.{ext}"
    findings = check_paths(load(tmp_path).ruleset, [path])
    assert findings[0].message == expected

    def report(project: str, findings: Sequence[Finding]) -> dict[str, object]:
        return build_report(project, findings, clock=lambda: datetime(2026, 1, 1, tzinfo=UTC))

    monkeypatch.setattr("pipeline_init.cli.build_report", report)
    outputs: list[tuple[str, str]] = []
    for language in ("en", "ja"):
        monkeypatch.setenv("PIPELINE_INIT_LANG", language)
        assert main(["--format", output_format, "check", path]) == 1
        captured = capsys.readouterr()
        outputs.append((captured.out, captured.err))
    assert outputs[0][1] == outputs[1][1] == ""
    if output_format == "json":
        assert outputs[0] == outputs[1]
        assert json.loads(outputs[0][0])["result"]["findings"][0]["message"] == expected
    else:
        assert outputs[0][0] == (
            f"{path}: PI-N001 {expected}\n  suggestion: assets/tree_v001.png\n1 errors\n"
        )
        line = outputs[1][0].splitlines()[0]
        assert "PI-N001" in line and "Tree_v1.png" in line
        assert line == f"{path}: PI-N001 {render(findings[0].message, 'ja')}"
        assert render(findings[0].message, "ja") == (
            "ファイル名がテンプレート {asset}_v{version}.{ext} と不一致"
        )
        assert line == (
            f"{path}: PI-N001 ファイル名がテンプレート {{asset}}_v{{version}}.{{ext}} と不一致"
        )
        assert "does not match" not in line


def test_check_name_specific_reason_stays_nested_in_japanese(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A mismatch with a specific reason keeps the nested reason and translates it."""
    init_project(tmp_path, "sample", "generic", [])
    monkeypatch.chdir(tmp_path)
    path = "assets/con_v001.png"
    monkeypatch.setenv("PIPELINE_INIT_LANG", "ja")
    assert main(["check", path]) == 1
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out.splitlines()[0] == (
        f"{path}: PI-N001 ファイル名がテンプレート {{asset}}_v{{version}}.{{ext}} と不一致: "
        "無効な値: asset: 'con' (Windows の予約名)"
    )


@pytest.mark.parametrize("operation", ["load", "write"])
def test_baseline_rewrapped_error_keeps_nested_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    """Preserve English error frames and Japanese reasons through baseline error wrapping."""
    from importlib import import_module

    from pipeline_init.config.baseline import _baseline_path
    from pipeline_init.config.project import ConfigError

    baseline = import_module("pipeline_init.config.baseline")
    path = tmp_path / ".pipeline" / "baseline.json"
    if operation == "load":
        monkeypatch.setattr(Path, "is_symlink", lambda self: self == path.parent)
    else:
        original = _baseline_path
        calls = 0

        def check_path(root: Path) -> Path:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ConfigError(str(path), "file", msg("baseline_config.links_forbidden"))
            return original(root)

        monkeypatch.setattr(baseline, "_baseline_path", check_path)
    with pytest.raises(ConfigError) as caught:
        if operation == "load":
            baseline.load_baseline(tmp_path)
        else:
            baseline.write_baseline(tmp_path, ())
    error = caught.value
    reason = "links and paths outside root are forbidden"
    assert error.reason == f"{path}: file: {reason}"
    assert str(error) == f"{path}: file: {path}: file: {reason}"
    assert "リンクとルート外のパスは使用不可" in render(error.reason, "ja")
    assert reason not in render(error.reason, "ja")


def test_baseline_path_os_detail_stays_untranslated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep realpath failures separate from translated baseline validation failures."""
    from pipeline_init.config.baseline import load_baseline
    from pipeline_init.config.project import ConfigError
    from pipeline_init.messages import Msg

    def unavailable(path: object) -> str:
        raise OSError("realpath unavailable")

    monkeypatch.setattr("pipeline_init.config.baseline.os.path.realpath", unavailable)
    with pytest.raises(ConfigError) as caught:
        load_baseline(tmp_path)
    assert caught.value.reason == "realpath unavailable"
    assert not isinstance(caught.value.reason, Msg)
    assert render(caught.value.reason, "ja") == "realpath unavailable"


@pytest.mark.parametrize(
    ("reason", "expected", "misleading"),
    [
        (
            msg(
                "ruleset.template_error",
                detail=msg(
                    "template.error",
                    source="'CON'",
                    column=1,
                    reason=msg("template.invalid_reason", reason=msg("tokens.reserved_windows")),
                ),
            ),
            "テンプレート: 'CON': 列 1: テンプレートが無効: Windows の予約名",
            "テンプレートが無効",
        ),
        (
            msg("bump.name_error", reason=msg("bump.overflow")),
            "版の繰り上げ不可: 版番号が上限を超過",
            "名前が無効",
        ),
        (
            msg(
                "bump.name_error",
                reason=msg(
                    "bump.invalid_reason", reason=msg("tokens.path_length", max_path_bytes=4096)
                ),
            ),
            "版の繰り上げ不可: 作成先: パスが 4096 バイトを超過",
            "無効なパス",
        ),
    ],
)
def test_japanese_nested_labels(reason: Msg, expected: str, misleading: str) -> None:
    assert render(reason, "ja") == expected
    assert render(reason, "ja").count(misleading) <= (
        1 if misleading == "テンプレートが無効" else 0
    )


@pytest.mark.parametrize("language", ["en", "ja"])
@pytest.mark.parametrize("output_format", ["human", "json"])
def test_schema_minor_warning_language(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    language: str,
    output_format: str,
) -> None:
    from pipeline_init.config.project import ConfigWarning, load_config

    init_project(tmp_path, "sample", "generic", [])
    path = tmp_path / "pipeline.toml"
    path.write_text(path.read_text(encoding="utf-8").replace('"1.0"', '"1.5"'), encoding="utf-8")
    expected = f"{path}: newer minor version 1.5; unknown fields are ignored"
    with pytest.warns(ConfigWarning) as caught:
        load_config(path)
    warning = caught[0].message
    assert isinstance(warning, ConfigWarning)
    assert warning.args[0] == expected
    assert isinstance(warning.args[0], Msg)
    assert str(warning) == expected
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PIPELINE_INIT_LANG", language)
    assert main(["--format", output_format, "doctor"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    if output_format == "json":
        assert json.loads(captured.out)["result"]["problems"][0]["message"] == expected
    else:
        reason = msg("config.newer_minor", source=path, version="1.5")
        assert captured.out == (
            "warning: project: pipeline.schema_version: "
            + render(reason, cast(Language, language))
            + "\n"
            + render(msg("doctor.summary", errors=0, warnings=1), cast(Language, language))
            + "\n"
        )
    with pytest.warns(ConfigWarning) as check_warnings:
        assert main(["check", "assets/tree_v001.png"]) == 0
    assert str(check_warnings[0].message) == expected
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pipeline_init", "check", "assets/tree_v001.png"],
        cwd=tmp_path,
        env={**os.environ, "PYTHONWARNINGS": "always"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert f"ConfigWarning: {expected}\n" in result.stderr
    assert "新しいマイナー版" not in result.stderr
