import json
import subprocess
import sys
from pathlib import Path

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
