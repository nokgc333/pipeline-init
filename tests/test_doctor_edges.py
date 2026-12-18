from pathlib import Path

import pytest

from pipeline_init.config.rulesets import resolve_ruleset
from test_doctor import baseline, diagnose, link, problems, project


@pytest.mark.parametrize("kind", ["directory", "dangling", "loop"])
def test_invalid_nearest_config_is_skipped(tmp_path: Path, kind: str) -> None:
    outer = project(tmp_path / "outer")
    root = outer / "inner"
    root.mkdir()
    config = root / "pipeline.toml"
    if kind == "directory":
        config.mkdir()
    else:
        link(config, root / "missing" if kind == "dangling" else config)
    (root / "pipeline-exceptions.toml").write_text("[", encoding="utf-8")
    assert problems(diagnose(root)) == []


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


@pytest.mark.parametrize(
    "kind", ["directory", "folder_file", "file_link", "folder_link", "dangling"]
)
def test_adapter_conflicts(tmp_path: Path, kind: str) -> None:
    root = project(tmp_path / "project", ("blender",))
    output = root / "blender/pipeline-init.json"
    output.unlink()
    location = "blender/pipeline-init.json"
    if kind == "directory":
        output.mkdir()
    elif kind == "folder_file":
        (output.parent / "libraries").rmdir()
        (output.parent / "textures").rmdir()
        output.parent.rmdir()
        output.parent.write_bytes(b"occupied")
        location = "blender"
    elif kind == "file_link":
        target = root / "target"
        target.write_bytes(b"keep")
        link(output, target)
    elif kind == "dangling":
        link(output, tmp_path / "missing")
    else:
        (output.parent / "libraries").rmdir()
        (output.parent / "textures").rmdir()
        output.parent.rmdir()
        link(output.parent, tmp_path)
        location = "blender"
    items = problems(diagnose(root))
    assert any(
        item["check"] == "adapters"
        and item["severity"] == "error"
        and item["location"] == location
        and "init --add-missing would refuse" in item["message"]
        for item in items
    )


def test_adapter_permission_failure_continues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project(tmp_path / "project", ("houdini",))
    output = "houdini/packages/pipeline_init.json"
    (root / output).unlink()
    original = Path.exists

    def deny(path: Path) -> bool:
        if path == root / "houdini":
            raise PermissionError("read denied")
        return original(path)

    monkeypatch.setattr(Path, "exists", deny)
    items = problems(diagnose(root))
    assert any(p["location"] == "houdini" and p["severity"] == "error" for p in items)
    assert any(p["location"] == output and p["severity"] == "warning" for p in items)


@pytest.mark.parametrize("selection", ["unknown", "missing_file"])
def test_ruleset_resolution_matches_check(tmp_path: Path, selection: str) -> None:
    from pipeline_init.config.project import load_config
    from pipeline_init.config.rulesets import resolve_project_ruleset
    from pipeline_init.errors import PipelineInitError

    root = project(tmp_path / "project")
    config = root / "pipeline.toml"
    text = config.read_text(encoding="utf-8")
    if selection == "unknown":
        text = text.replace('ruleset = "generic"', 'ruleset = "unknown"')
    else:
        text += 'ruleset_file = "missing.toml"\n'
    config.write_text(text, encoding="utf-8")
    with pytest.raises(PipelineInitError) as error:
        resolve_project_ruleset(None, load_config(config), str(config))
    item = problems(diagnose(root))[0]
    assert item["location"] == error.value.location
    assert item["message"] == error.value.reason


def test_baseline_warning_identifies_rule(tmp_path: Path) -> None:
    root = project(tmp_path / "project")
    baseline(root, ("missing.blend",))
    assert problems(diagnose(root))[0]["message"] == "path no longer exists (rule PI-N001)"


@pytest.mark.parametrize("missing", [False, True])
def test_doctor_escapes_human_only(tmp_path: Path, missing: bool) -> None:
    root = tmp_path / "project"
    raw = "bad\n\x1b\t.blend"
    if missing:
        result = diagnose(root / raw)
    else:
        project(root)
        baseline(root, (raw,))
        result = diagnose(root)
    assert len(result.text.splitlines()) == 2
    assert "\x1b" not in result.text and "\t" not in result.text
    assert raw in str(
        problems(result)[0]["message"] if missing else problems(result)[0]["location"]
    )


@pytest.mark.parametrize("source", ["override", "project_file"])
def test_major_custom_ruleset_continues_layout(tmp_path: Path, source: str) -> None:
    from pipeline_init.config.project import load_config
    from pipeline_init.config.rulesets import resolve_project_ruleset
    from pipeline_init.errors import PipelineInitError
    from pipeline_init.init import render_config

    root = project(tmp_path / "project")
    custom = root / "custom.toml"
    custom.write_text(
        '[ruleset]\nname = "generic"\nversion = "99.0.0"\n'
        '[tokens]\n[templates]\n[layout]\nfolders = ["missing"]\n',
        encoding="utf-8",
    )
    config = root / "pipeline.toml"
    text = render_config("sample", resolve_ruleset("generic"), ())
    if source == "project_file":
        text += 'ruleset_file = "custom.toml"\n'
    config.write_text(text, encoding="utf-8")
    override = str(custom) if source == "override" else None
    with pytest.raises(PipelineInitError) as error:
        resolve_project_ruleset(override, load_config(config), str(config))
    items = problems(diagnose(root, override))
    assert [(p["check"], p["severity"]) for p in items] == [
        ("ruleset", "error"),
        ("layout", "warning"),
    ]
    assert items[0]["message"] == error.value.reason
