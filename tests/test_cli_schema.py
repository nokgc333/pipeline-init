"""Specify schema CLI data output, envelopes, usage, and filesystem errors."""

import json
import subprocess
import sys
from pathlib import Path
from typing import TextIO

import pytest

from pipeline_init.cli import main
from pipeline_init.rollback import CreatedPaths
from pipeline_init.schemas import load_schema
from test_doctor import link, snapshot


@pytest.mark.parametrize("name", ["project", "ruleset"])
@pytest.mark.parametrize("output_format", ["human", "json"])
def test_stdout_is_raw_schema(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
    output_format: str,
) -> None:
    """Print raw schema data in both formats with a single trailing newline."""
    monkeypatch.chdir(tmp_path)
    before = snapshot(tmp_path)
    assert main(["--format", output_format, "schema", name]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out == json.dumps(load_schema(name), indent=2, ensure_ascii=False) + "\n"
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("name", ["project", "ruleset"])
@pytest.mark.parametrize("output_format", ["human", "json"])
@pytest.mark.parametrize("absolute", [False, True])
def test_output_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
    output_format: str,
    absolute: bool,
) -> None:
    """Resolve relative paths from cwd and use the normal envelope for file exports."""
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "schema.json" if absolute else Path("schema.json")
    assert main(["--format", output_format, "schema", name, "--output", str(path)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    if output_format == "human":
        assert captured.out == f"Wrote {path}\n"
    else:
        assert json.loads(captured.out) == {
            "schema_version": "1.0",
            "command": "schema",
            "exit_code": 0,
            "result": {"name": name, "path": str(path)},
            "error": None,
        }
    assert path.read_bytes() == (
        json.dumps(load_schema(name), indent=2, ensure_ascii=False) + "\n"
    ).encode("utf-8")


@pytest.mark.parametrize("output_format", ["human", "json"])
@pytest.mark.parametrize("state", ["file", "directory", "symlink", "dangling"])
def test_conflict_exit_four(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    state: str,
    output_format: str,
) -> None:
    """Reject existing paths without modifying any bytes or symlinks."""
    path = tmp_path / "schema.json"
    if state == "file":
        path.write_bytes(b"keep")
    elif state == "directory":
        path.mkdir()
    else:
        target = tmp_path / "target"
        if state == "symlink":
            target.write_bytes(b"keep")
        link(path, target)
    before = snapshot(tmp_path)
    assert main(["--format", output_format, "schema", "project", "--output", str(path)]) == 4
    captured = capsys.readouterr()
    assert captured.err and "Traceback" not in captured.err
    if output_format == "json":
        payload = json.loads(captured.out)
        assert payload["exit_code"] == 4 and payload["result"] is None
        assert set(payload["error"]) == {"source", "location", "reason"}
    else:
        assert captured.out == ""
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("output_format", ["human", "json"])
def test_missing_parent_exit_two(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    output_format: str,
) -> None:
    """Explain missing parents as usage errors and never create parent folders."""
    path = tmp_path / "missing/schema.json"
    before = snapshot(tmp_path)
    assert main(["--format", output_format, "schema", "project", "--output", str(path)]) == 2
    captured = capsys.readouterr()
    assert "missing" in captured.err and "Traceback" not in captured.err
    if output_format == "json":
        payload = json.loads(captured.out)
        assert payload["exit_code"] == 2 and payload["result"] is None
        assert payload["error"]["reason"]
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("output_format", ["human", "json"])
def test_internal_write_error_exit_five(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    output_format: str,
) -> None:
    """Roll back partial writes and use the internal error boundary."""
    path = tmp_path / "schema.json"
    original = CreatedPaths.create_file

    def interrupted(self: CreatedPaths, destination: Path) -> TextIO:
        with original(self, destination) as stream:
            stream.write("partial")
        raise OSError("write interrupted")

    monkeypatch.setattr(CreatedPaths, "create_file", interrupted)
    assert main(["--format", output_format, "schema", "project", "--output", str(path)]) == 5
    captured = capsys.readouterr()
    assert "internal error" in captured.err and "Traceback" not in captured.err
    assert not path.exists()
    if output_format == "json":
        payload = json.loads(captured.out)
        assert payload["exit_code"] == 5 and payload["result"] is None
        assert payload["error"]["reason"] == "unexpected internal error"


@pytest.mark.parametrize("arguments", [[], ["unknown"], ["Project"], ["project", "--output"]])
def test_schema_usage(arguments: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    """Require a schema NAME and advertise both argparse choices."""
    with pytest.raises(SystemExit) as error:
        main(["schema", *arguments])
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert "project" in captured.err and "ruleset" in captured.err
    assert "Traceback" not in captured.err


def test_schema_process(tmp_path: Path) -> None:
    """Exercise the actual module entry point without writing bytecode."""
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pipeline_init", "--format", "json", "schema", "ruleset"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0 and result.stderr == ""
    assert result.stdout == json.dumps(load_schema("ruleset"), indent=2, ensure_ascii=False) + "\n"


@pytest.mark.parametrize("output_format", ["human", "json"])
def test_ascii_stdout_preserves_success(tmp_path: Path, output_format: str) -> None:
    import os

    path = tmp_path / "日本 x.json"
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "pipeline_init",
            "--format",
            output_format,
            "schema",
            "project",
            "--output",
            str(path),
        ],
        env={**os.environ, "PYTHONIOENCODING": "ascii"},
        capture_output=True,
        text=True,
        encoding="ascii",
        check=False,
    )
    assert result.returncode == 0 and result.stderr == ""
    assert path.is_file()
    if output_format == "json":
        assert json.loads(result.stdout)["result"]["path"] == str(path)
    else:
        assert "\\u65e5\\u672c x.json" in result.stdout


@pytest.mark.parametrize(
    "failure", [NotADirectoryError, PermissionError, IsADirectoryError, FileNotFoundError]
)
def test_output_user_errors_exit_two(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure: type[OSError],
) -> None:
    def fail(self: CreatedPaths, destination: Path) -> TextIO:
        raise failure("unusable output path")

    monkeypatch.setattr(CreatedPaths, "create_file", fail)
    assert main(["schema", "project", "--output", str(tmp_path / "schema.json")]) == 2
    assert "unusable output path" in capsys.readouterr().err


def test_name_too_long_exit_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import errno

    def fail(self: CreatedPaths, destination: Path) -> TextIO:
        raise OSError(errno.ENAMETOOLONG, "file name too long")

    monkeypatch.setattr(CreatedPaths, "create_file", fail)
    assert main(["schema", "project", "--output", str(tmp_path / "schema.json")]) == 2
    assert "file name too long" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["init", "check", "bump", "doctor", "schema"])
def test_shared_printer_ascii_fallback(command: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import io

    from pipeline_init.cli import run
    from pipeline_init.output import CommandResult

    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding="ascii")
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", stream)
        assert run(command, lambda: CommandResult(0, "日本")) == 0
    assert buffer.getvalue().replace(b"\r\n", b"\n") == b"\\u65e5\\u672c\n"
    stream.close()
