import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from pipeline_init.config.project import parse_config


def test_init_json_process(tmp_path: Path) -> None:
    target: Path = tmp_path / "project"
    argv: list[str] = [
        sys.executable,
        "-m",
        "pipeline_init",
        "--format",
        "json",
        "init",
        str(target),
        "--name",
        "木のゲーム",
        "--ruleset",
        "game-ue",
    ]
    result = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", check=False)
    assert result.returncode == 0
    parsed = json.loads(result.stdout)
    assert parsed["command"] == "init"
    assert parsed["exit_code"] == 0
    created: list[str] = parsed["result"]["created"]
    assert [created[0], created[-1]] == [str(target), str(target / "pipeline.toml")]
    assert str(target / "assets" / "characters") in created
    assert result.stderr == ""
    config: Path = target / "pipeline.toml"
    assert config.is_file()
    assert parse_config(config.read_text(encoding="utf-8")).name == "木のゲーム"
    result = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", check=False)
    assert result.returncode == 4
    parsed = json.loads(result.stdout)
    assert parsed["exit_code"] == 4
    assert result.stderr.startswith("error: ")


def test_init_process_finishes_within_one_second(tmp_path: Path) -> None:
    """Time the whole command, including interpreter startup and imports.

    Take the fastest of three runs so one slow run on a busy machine does not fail the test.
    """
    dccs: list[str] = ["--dcc", "houdini", "--dcc", "unreal", "--dcc", "blender"]
    timings: list[float] = []
    for run in range(3):
        target: Path = tmp_path / f"project-{run}"
        argv: list[str] = [sys.executable, "-m", "pipeline_init", "init", str(target)]
        argv.extend(["--name", "x", "--ruleset", "game-ue", *dccs])
        started: float = time.perf_counter()
        result = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", check=False)
        timings.append(time.perf_counter() - started)
        assert result.returncode == 0
    assert min(timings) < 1


@pytest.mark.parametrize("output_format", ["human", "json"])
@pytest.mark.parametrize("code", [0, 1, 3])
def test_check_process_closed_pipe(tmp_path: Path, output_format: str, code: int) -> None:
    from pipeline_init.init import init_project

    init_project(tmp_path, "sample", "generic", [])
    if code == 3:
        (tmp_path / "pipeline.toml").write_bytes(b"\xff")
    path = "assets/tree_v001.png" if code == 0 else "assets/bad.txt"
    reader, writer = os.pipe()
    os.close(reader)
    with os.fdopen(writer, "wb") as stream:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pipeline_init",
                "--debug",
                "--format",
                output_format,
                "check",
                path,
            ],
            cwd=tmp_path,
            stdout=stream,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            check=False,
        )
    assert result.returncode == code
    assert "Traceback" not in result.stderr
    assert "BrokenPipeError" not in result.stderr
