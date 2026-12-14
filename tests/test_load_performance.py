"""Check NFR-003 through the public loader with warm caches and repeated timing."""

import time
from importlib.resources import files
from pathlib import Path

import pytest

import pipeline_init
from pipeline_init.init import init_project


@pytest.mark.parametrize("custom", [False, True], ids=["bundled", "ruleset-file"])
def test_load_under_fifty_milliseconds(tmp_path: Path, custom: bool) -> None:
    """The fastest of five warmed loads stays below the DCC startup budget."""
    ruleset = "game-ue"
    if custom:
        path = tmp_path / "custom.toml"
        text = files("pipeline_init").joinpath("rulesets/game-ue.toml").read_text("utf-8")
        path.write_text(text.replace('name = "game-ue"', 'name = "custom"'), encoding="utf-8")
        ruleset = str(path)
    target = tmp_path / "project"
    init_project(target, "acceptance", ruleset, ["houdini", "unreal", "blender"])
    project = pipeline_init.load(target)
    if custom:
        assert project.config.ruleset_file is not None
        assert project.ruleset.name == "custom"
    durations = []
    for _ in range(5):
        start = time.perf_counter()
        pipeline_init.load(target)
        durations.append(time.perf_counter() - start)
    assert min(durations) < 0.050
