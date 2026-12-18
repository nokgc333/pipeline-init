from pathlib import Path

import pytest

from pipeline_init.config.rulesets import resolve_ruleset
from test_doctor import baseline, diagnose, link, problems, project


@pytest.mark.parametrize("kind", ["directory", "loop"])
def test_invalid_nearest_config_keeps_its_project_root(tmp_path: Path, kind: str) -> None:
    outer = project(tmp_path / "outer")
    root = outer / "inner"
    root.mkdir()
    config = root / "pipeline.toml"
    if kind == "directory":
        config.mkdir()
    else:
        link(config, config)
    (root / "pipeline-exceptions.toml").write_text("[", encoding="utf-8")
    items = problems(diagnose(root))
    assert [(item["check"], item["severity"]) for item in items] == [
        ("project", "error"),
        ("exceptions", "error"),
    ]
    assert items[0]["location"] == "file"


@pytest.mark.parametrize("check", ["layout", "baseline", "adapters"])
def test_unreadable_output_path_does_not_stop_diagnosis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, check: str
) -> None:
    root = project(tmp_path / "project", ("blender",))
    relative = {
        "layout": resolve_ruleset("generic").folders[0],
        "baseline": "missing.blend",
        "adapters": "blender/pipeline-init.json",
    }[check]
    baseline(root, ("missing.blend",))
    original = Path.exists

    def deny(path: Path) -> bool:
        if path == root / relative:
            raise PermissionError("read denied")
        return original(path)

    monkeypatch.setattr(Path, "exists", deny)
    items = problems(diagnose(root))
    assert any(item["check"] == check and item["severity"] == "error" for item in items)


def test_registered_adapter_with_failed_ruleset(tmp_path: Path) -> None:
    root = project(tmp_path / "project", ("blender",))
    path = root / "pipeline.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace('ruleset = "generic"', 'ruleset = "unknown"'),
        encoding="utf-8",
    )
    assert [item["check"] for item in problems(diagnose(root))] == ["ruleset"]


def test_valid_override_without_project(tmp_path: Path) -> None:
    assert [item["check"] for item in problems(diagnose(tmp_path, "generic"))] == ["project"]


def test_discovery_from_a_file(tmp_path: Path) -> None:
    root = project(tmp_path / "project")
    assert problems(diagnose(root / "pipeline.toml")) == []
