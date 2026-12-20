"""Specify CLI option propagation, stdin boundaries and adapter diagnosis failures."""

import io
import json
import sys
from datetime import date
from importlib import import_module
from pathlib import Path
from typing import NoReturn

import pytest

from pipeline_init.cli import main
from pipeline_init.errors import AdapterError
from pipeline_init.output import CommandResult
from pipeline_init.registry import Adapter, AdapterContext, AdapterPlan, OutputFile
from pipeline_init.scan import _is_link
from test_cli_check import project as project
from test_doctor import problems


def _doctor_json(
    capsys: pytest.CaptureFixture[str], *args: str
) -> tuple[int, list[dict[str, str]]]:
    """Run doctor and validate its JSON diagnosis using the shared result helper."""
    code = main(["--format", "json", "doctor", *args])
    payload = json.loads(capsys.readouterr().out)
    return code, problems(CommandResult(code, data=payload["result"]))


def _enable(root: Path, *names: str, enabled: bool = True) -> None:
    """Append adapter settings without creating their outputs."""
    with (root / "pipeline.toml").open("a", encoding="utf-8") as stream:
        for name in names:
            stream.write(f"\n[dcc.{name}]\nenabled = {'true' if enabled else 'false'}\n")


def _directory_link(path: Path, destination: Path) -> None:
    """Create a directory symlink or skip accounts that lack the required privileges."""
    try:
        path.symlink_to(destination, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"symlinks unavailable: {error}")


def test_cli_check_honours_exception_with_expiry(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Apply an exception that is unexpired only on the date check itself obtains.

    The expiry lies between the fake date and any real date from now on, so the exception is
    applied only when the CLI reads its date through the patched name.
    """

    class FixedDate(date):
        @classmethod
        def today(cls) -> "FixedDate":
            return cls(2026, 1, 1)

    monkeypatch.setattr(import_module("pipeline_init.cli"), "date", FixedDate)
    (project / "pipeline-exceptions.toml").write_text(
        '[[exception]]\npath = "assets/Bad.fbx"\nrule = "PI-N001"\nreason = "legacy"\n'
        'approver = "TA"\nexpires = 2026-06-01\n',
        encoding="utf-8",
    )
    assert main(["check", "assets/Bad.fbx"]) == 0


def test_write_baseline_report_has_project_name(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Include the project name in the JSON report when writing a baseline."""
    (project / "assets" / "Bad.fbx").write_bytes(b"x")
    assert main(["--format", "json", "check", "--all", "--write-baseline"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["result"]["project"] == "sample"


def test_stdin_directory_entry_does_not_stop_later_paths(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Skip a directory on stdin and still check the file paths that follow it."""
    (project / "assets" / "sub").mkdir()
    monkeypatch.setattr(sys, "stdin", io.StringIO("assets/sub\nassets/Bad.fbx\n"))
    assert main(["--format", "json", "check", "--stdin"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert [item["path"] for item in payload["result"]["findings"]] == ["assets/Bad.fbx"]


@pytest.mark.parametrize("command", ["schema", "doctor", "bump", "check", "init"])
def test_debug_flag_is_honoured_by_every_command(
    command: str,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Print internal error tracebacks only when debug is enabled for each command."""

    def broken(*args: object, **kwargs: object) -> NoReturn:
        raise RuntimeError("unexpected bug")

    target = {
        "schema": "export_schema",
        "doctor": "doctor",
        "bump": "load",
        "check": "load",
        "init": "init_project",
    }[command]
    monkeypatch.setattr(import_module("pipeline_init.cli"), target, broken)
    argv = {
        "schema": ["schema", "project"],
        "doctor": ["doctor"],
        "bump": ["bump", "assets/a_v001.fbx"],
        "check": ["check", "assets/a_v001.fbx"],
        "init": ["init", "--name", "sample", "--ruleset", "generic", str(project / "out")],
    }[command]
    assert main(["--debug", *argv]) == 5
    assert "Traceback" in capsys.readouterr().err
    assert main(argv) == 5
    assert "Traceback" not in capsys.readouterr().err


def test_doctor_passes_ruleset_option(project: Path) -> None:
    """Report a missing ruleset supplied explicitly to doctor."""
    assert main(["doctor", "--ruleset", "missing-ruleset.toml"]) == 3


def test_doctor_checks_adapters_after_a_disabled_or_unknown_one(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Inspect later adapters after skipping disabled or unknown adapters."""
    _enable(project, "aaa", enabled=False)
    _enable(project, "bbb", "ccc")
    monkeypatch.setattr(import_module("pipeline_init.doctor"), "adapter_names", lambda: ())
    code, items = _doctor_json(capsys)
    assert code == 0
    assert sorted(item["location"] for item in items if item["check"] == "adapters") == [
        "dcc.bbb",
        "dcc.ccc",
    ]


def test_doctor_reports_adapter_failure_reason(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preserve the reason and location of adapter planning and operating system failures."""
    doctor_module = import_module("pipeline_init.doctor")
    _enable(project, "blender")

    def bad_plan(adapter: Adapter, context: AdapterContext) -> NoReturn:
        raise AdapterError("blender", "path", "bad path")

    monkeypatch.setattr(doctor_module, "plan_outputs", bad_plan)
    code, items = _doctor_json(capsys)
    assert code == 3
    assert [
        (item["location"], item["message"]) for item in items if item["check"] == "adapters"
    ] == [("path", "bad path")]

    def os_plan(adapter: Adapter, context: AdapterContext) -> NoReturn:
        raise OSError("disk gone")

    monkeypatch.setattr(doctor_module, "plan_outputs", os_plan)
    code, items = _doctor_json(capsys)
    assert code == 3
    assert [
        (item["location"], item["message"]) for item in items if item["check"] == "adapters"
    ] == [("dcc.blender", "disk gone")]


def test_doctor_reports_adapter_output_escaping_the_project(
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Report escaped adapter outputs even when symlink detection misses them."""
    _enable(project, "houdini")
    outside = tmp_path / "outside"
    (outside / "packages").mkdir(parents=True)
    _directory_link(project / "houdini", outside)
    monkeypatch.setattr(Path, "is_symlink", lambda self: False)
    code, items = _doctor_json(capsys)
    assert code == 3
    assert any(item["check"] == "adapters" and item["severity"] == "error" for item in items)


def test_doctor_flags_symlinked_top_level_adapter_folder(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Report a linked top-level folder even when the adapter output is nested below it."""
    _enable(project, "houdini")
    real = project / "real-houdini"
    (real / "packages").mkdir(parents=True)
    _directory_link(project / "houdini", real)
    code, items = _doctor_json(capsys)
    assert code == 3
    assert any(
        item["check"] == "adapters"
        and item["severity"] == "error"
        and item["location"] == "houdini"
        for item in items
    )


def test_nul_separated_stdin_keeps_trailing_carriage_return(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Preserve a trailing carriage return as part of a NUL-separated stdin path."""
    stream = io.TextIOWrapper(io.BytesIO(b"assets/odd\r\0"), encoding="utf-8", newline="")
    monkeypatch.setattr(sys, "stdin", stream)
    assert main(["--format", "json", "check", "--stdin", "-z"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert {item["path"] for item in payload["result"]["findings"]} == {"assets/odd\r"}


def test_is_link_detects_junction_like_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Detect a redirected directory even when its symlink predicate returns false."""
    real = tmp_path / "real"
    real.mkdir()
    linked = tmp_path / "link"
    _directory_link(linked, real)
    monkeypatch.setattr(Path, "is_symlink", lambda self: False)
    assert _is_link(linked) is True
    assert _is_link(real) is False


def test_doctor_reports_os_error_while_inspecting_output(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep inspection failure reasons and output locations in adapter diagnostics."""
    _enable(project, "houdini")

    def broken(path: Path) -> NoReturn:
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "is_symlink", broken)
    code, items = _doctor_json(capsys)
    assert code == 3
    adapters = [item for item in items if item["check"] == "adapters"]
    assert adapters and all("denied" in item["message"] for item in adapters)
    assert all(item["location"] != "None" for item in adapters)


def test_doctor_inspects_every_ancestor_of_an_adapter_output(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Inspect all output ancestors even when the adapter declares no folders."""
    _enable(project, "blender")

    def plan(adapter: Adapter, context: AdapterContext) -> AdapterPlan:
        return AdapterPlan((), (OutputFile("tools/a/b/x.json", "{}"),))

    monkeypatch.setattr(import_module("pipeline_init.doctor"), "plan_outputs", plan)
    real = project / "real"
    (real / "a" / "b").mkdir(parents=True)
    _directory_link(project / "tools", real)
    code, items = _doctor_json(capsys)
    assert code == 3
    assert any(
        item["check"] == "adapters" and item["severity"] == "error" and item["location"] == "tools"
        for item in items
    )
