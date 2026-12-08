import json
import subprocess
import sys
from pathlib import Path

from pipeline_init.config.project import parse_config


def test_init_json_process(tmp_path: Path) -> None:
    ruleset: Path = tmp_path / "ruleset.toml"
    ruleset.write_text(
        '[ruleset]\nname = "game-ue"\nversion = "1.0.0"\n'
        '[tokens.asset]\nkind = "name"\n[templates]\nfile = "{asset}"\n',
        encoding="utf-8",
    )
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
        str(ruleset),
    ]
    result = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", check=False)
    assert result.returncode == 0
    parsed = json.loads(result.stdout)
    assert parsed["command"] == "init"
    assert parsed["exit_code"] == 0
    assert parsed["result"]["created"] == [str(target), str(target / "pipeline.toml")]
    assert result.stderr == ""
    config: Path = target / "pipeline.toml"
    assert config.is_file()
    assert parse_config(config.read_text(encoding="utf-8")).name == "木のゲーム"
    result = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", check=False)
    assert result.returncode == 4
    parsed = json.loads(result.stdout)
    assert parsed["exit_code"] == 4
    assert result.stderr.startswith("error: ")
