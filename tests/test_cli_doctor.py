"""Specify doctor CLI rendering, exit codes, and malformed-input handling."""

import json
import subprocess
import sys
from importlib import import_module
from pathlib import Path

import pytest

from pipeline_init.cli import main
from pipeline_init.output import CommandResult
from test_doctor import INPUTS, baseline, problems, project, snapshot


@pytest.mark.parametrize("output_format", ["human", "json"])
@pytest.mark.parametrize("state", ["clean", "warning", "error"])
def test_doctor_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    output_format: str,
    state: str,
) -> None:
    """Render every problem, accurate counts, and exit three only for errors."""
    root = project(tmp_path / "project")
    if state == "warning":
        baseline(root, ("missing.blend",))
    elif state == "error":
        (root / "pipeline-exceptions.toml").write_text("[", encoding="utf-8")
        baseline(root, ("missing.blend",))
    monkeypatch.chdir(root)
    before = snapshot(root)
    expected = 3 if state == "error" else 0
    assert main(["--format", output_format, "doctor"]) == expected
    captured = capsys.readouterr()
    assert captured.err == ""
    if output_format == "json":
        payload = json.loads(captured.out)
        assert set(payload) == {"schema_version", "command", "exit_code", "result", "error"}
        assert payload["schema_version"] == "1.0" and payload["command"] == "doctor"
        assert payload["exit_code"] == expected and payload["error"] is None
        items = problems(CommandResult(expected, data=payload["result"]))
        assert len(items) == {"clean": 0, "warning": 1, "error": 2}[state]
    elif state == "clean":
        assert captured.out == "No problems found\n"
    else:
        lines = captured.out.splitlines()
        assert lines[-1] == ("1 errors, 1 warnings" if state == "error" else "0 errors, 1 warnings")
        for line in lines[:-1]:
            severity, check, location, message = line.split(": ", 3)
            assert severity in {"error", "warning"}
            assert check in {"exceptions", "baseline"} and location and message
    assert snapshot(root) == before


@pytest.mark.parametrize("absolute", [False, True])
def test_path_and_ruleset_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    absolute: bool,
) -> None:
    """Discover from the supplied folder and honor the explicit ruleset option."""
    root = project(tmp_path / "project")
    monkeypatch.chdir(tmp_path)
    path = root / "assets" if absolute else Path("project/assets")
    assert main(["--format", "json", "doctor", str(path), "--ruleset", "generic"]) == 0
    assert json.loads(capsys.readouterr().out)["result"] == {
        "problems": [],
        "summary": {"error": 0, "warning": 0},
    }


def test_missing_project_exit_three(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Keep missing-project diagnostics inside the normal diagnosis result."""
    assert main(["--format", "json", "doctor", str(tmp_path)]) == 3
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"] is None
    items = problems(CommandResult(3, data=payload["result"]))
    assert items[0]["check"] == "project"


@pytest.mark.parametrize("arguments", [["one", "two"], ["--unknown"], ["--ruleset"]])
def test_doctor_usage(arguments: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    """Reject unsupported arguments with usage exit two and doctor-specific help."""
    with pytest.raises(SystemExit) as error:
        main(["doctor", *arguments])
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert "invalid choice: 'doctor'" not in captured.err
    assert "Traceback" not in captured.err


@pytest.mark.parametrize("output_format", ["human", "json"])
def test_internal_error_boundary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    output_format: str,
) -> None:
    """Unexpected application failures use exit five and suppress tracebacks."""
    import_module("pipeline_init.doctor")

    def broken(*args: object, **kwargs: object) -> CommandResult:
        raise RuntimeError("unexpected bug")

    monkeypatch.setattr("pipeline_init.cli.doctor", broken)
    assert main(["--format", output_format, "doctor", str(tmp_path)]) == 5
    captured = capsys.readouterr()
    assert "internal error" in captured.err and "Traceback" not in captured.err
    if output_format == "json":
        payload = json.loads(captured.out)
        assert payload["exit_code"] == 5 and payload["result"] is None
        assert payload["error"]["reason"] == "unexpected internal error"


@pytest.mark.parametrize("target", INPUTS)
def test_binary_input_process(tmp_path: Path, target: str) -> None:
    """Malformed files yield configuration diagnostics through the real executable."""
    root = project(tmp_path / "project")
    if target == "custom.toml":
        with (root / "pipeline.toml").open("a", encoding="utf-8") as stream:
            stream.write('ruleset_file = "custom.toml"\n')
    path = root / target
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"\xff\xfe\x00")
    before = snapshot(root)
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pipeline_init", "--format", "json", "doctor", str(root)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 3
    assert "Traceback" not in result.stderr
    payload = json.loads(result.stdout)
    assert payload["error"] is None
    problems(CommandResult(3, data=payload["result"]))
    assert snapshot(root) == before
