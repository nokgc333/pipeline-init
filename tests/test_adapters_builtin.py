"""Specify portable built-in adapter data and three-DCC initialization."""

import importlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from pipeline_init.cli import main
from pipeline_init.errors import AdapterError
from pipeline_init.registry import AdapterContext, adapter_names, load_adapter, plan_outputs
from test_init_adapters import snapshot
from test_registry import AdapterDistribution
from test_registry import installed_adapter as installed_adapter

ROOT = Path(__file__).resolve().parents[1]
NAMES = ("blender", "houdini", "unreal")
FOLDERS = {
    "houdini": ("houdini/packages",),
    "unreal": (
        "Config",
        "Content/Blueprints",
        "Content/Characters",
        "Content/Environments",
        "Content/Materials",
        "Content/Props",
        "Content/Textures",
    ),
    "blender": ("blender/libraries", "blender/textures"),
}
PREFIXES = {
    "static_mesh": "SM_",
    "skeletal_mesh": "SK_",
    "texture": "T_",
    "material": "M_",
    "material_instance": "MI_",
    "blueprint": "BP_",
}
DEFAULTS: dict[str, dict[str, object]] = {
    "houdini": {"project_variable": "JOB"},
    "unreal": {"asset_prefixes": PREFIXES, "content_root": "Content"},
    "blender": {"relative_paths": True},
}
FILES = {
    "houdini": "houdini/packages/pipeline_init.json",
    "unreal": "Config/pipeline-init-unreal.json",
    "blender": "blender/pipeline-init.json",
}
BLENDER_JSON = """{
  "format": "pipeline-init-blender",
  "version": "1.0",
  "project": "sample",
  "relative_paths": true,
  "folders": {
    "libraries": "blender/libraries",
    "textures": "blender/textures"
  }
}
"""


def documents(project: str) -> dict[str, dict[str, object]]:
    """Return independently specified payloads with the required key order."""
    return {
        "houdini": {
            "enable": True,
            "env": [
                {"JOB": "$HOUDINI_PACKAGE_PATH/../.."},
                {"PIPELINE_INIT_PROJECT": "$HOUDINI_PACKAGE_PATH/../.."},
                {"PIPELINE_INIT_NAME": project},
            ],
        },
        "unreal": {
            "format": "pipeline-init-unreal",
            "version": "1.0",
            "project": project,
            "content_root": "Content",
            "content_folders": list(FOLDERS["unreal"][1:]),
            "asset_prefixes": PREFIXES,
        },
        "blender": {
            "format": "pipeline-init-blender",
            "version": "1.0",
            "project": project,
            "relative_paths": True,
            "folders": {"libraries": "blender/libraries", "textures": "blender/textures"},
        },
    }


def init_args(target: Path) -> list[str]:
    """Enable all built-ins through the public CLI."""
    return [
        "init",
        str(target),
        "--name",
        "sample",
        "--ruleset",
        "game-ue",
        "--dcc",
        "houdini",
        "--dcc",
        "unreal",
        "--dcc",
        "blender",
    ]


def expected_paths() -> tuple[set[str], set[str]]:
    """Include ruleset folders and the implicit parents of all generated paths."""
    folders = {
        "assets/characters",
        "assets/props",
        "assets/environments",
        "source",
        "exports",
        "renders",
        "docs",
        *(folder for values in FOLDERS.values() for folder in values),
    }
    for folder in tuple(folders):
        folders.update(parent.as_posix() for parent in Path(folder).parents if parent != Path("."))
    return folders, {"pipeline.toml", *FILES.values()}


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("project", ['quoted "name"', r"back\slash", "日本語 café", "x" * 10_000])
def test_builtin_contract_and_json(name: str, project: str) -> None:
    """Validate deterministic plans and safely escaped JSON for arbitrary project text."""
    adapter = load_adapter(name)
    context = AdapterContext(project, "game-ue", "0.4.0")
    first = plan_outputs(adapter, context)
    assert adapter.name == name
    assert first == plan_outputs(adapter, context)
    assert first.folders == FOLDERS[name]
    assert adapter.rule_defaults() == DEFAULTS[name]
    assert json.loads(json.dumps(adapter.rule_defaults())) == DEFAULTS[name]
    assert len(first.files) == 1
    output = first.files[0]
    assert output.path == FILES[name]
    expected = documents(project)[name]
    assert json.loads(output.content) == expected
    assert output.content == json.dumps(expected, indent=2, ensure_ascii=True) + "\n"
    assert output.content.isascii()


def test_builtin_factories_are_registered_by_string() -> None:
    """Keep discovery independent of installed metadata and static adapter imports."""
    registry = importlib.import_module("pipeline_init.registry")
    expected = {name: f"pipeline_init.adapters.{name}:factory" for name in NAMES}
    assert expected == registry.BUILTIN_ADAPTERS
    assert set(NAMES) <= set(adapter_names())
    for name in NAMES:
        module = importlib.import_module(f"pipeline_init.adapters.{name}")
        assert module.factory().name == name


def test_init_three_adapters_exact_tree(tmp_path: Path) -> None:
    """Write exactly the ruleset tree, adapter files, and project configuration."""
    target = tmp_path / "project"
    assert main(init_args(target)) == 0
    tree = snapshot(target)
    folders, files = expected_paths()
    assert {path for path, (kind, _) in tree.items() if kind == "directory"} == folders
    assert {path for path, (kind, _) in tree.items() if kind == "file"} == files
    for name, document in documents("sample").items():
        content = (target / FILES[name]).read_bytes()
        assert json.loads(content) == document
        assert content == (json.dumps(document, indent=2, ensure_ascii=True) + "\n").encode()
    assert (target / FILES["blender"]).read_bytes() == BLENDER_JSON.encode()
    before = snapshot(target)
    assert main(init_args(target)) == 4
    assert snapshot(target) == before


def test_dry_run_lists_all_outputs_without_writes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Preview every eventual path while leaving the complete temporary tree unchanged."""
    target = tmp_path / "project"
    args = ["--format", "json", *init_args(target)]
    before = snapshot(tmp_path)
    assert main([*args, "--dry-run"]) == 0
    preview = json.loads(capsys.readouterr().out)["result"]
    assert snapshot(tmp_path) == before
    folders, files = expected_paths()
    assert set(preview["created"]) == {str(target), *(str(target / p) for p in folders | files)}
    assert preview["dry_run"] is True
    assert main(args) == 0
    written = json.loads(capsys.readouterr().out)["result"]
    assert written["created"] == preview["created"]


@pytest.mark.parametrize("removed", NAMES)
def test_add_missing_restores_file_and_preserves_edits(tmp_path: Path, removed: str) -> None:
    """Restore each missing built-in file without overwriting another edited output."""
    target = tmp_path / "project"
    assert main(init_args(target)) == 0
    missing = target / FILES[removed]
    assert missing.is_file(), f"missing built-in output: {FILES[removed]}"
    original = missing.read_bytes()
    edited = target / FILES[NAMES[(NAMES.index(removed) + 1) % len(NAMES)]]
    edited.write_bytes(b'{"edited": true}\n')
    missing.unlink()
    before = snapshot(target)
    assert main(["init", str(target), "--add-missing"]) == 0
    assert missing.read_bytes() == original
    assert snapshot(target) == {**before, FILES[removed]: ("file", original)}


@pytest.mark.parametrize("removed", NAMES)
def test_add_missing_restores_only_removed_adapter_paths(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], removed: str
) -> None:
    """Recreate a removed output and empty adapter folder, preserving every other byte."""
    target = tmp_path / "project"
    assert main(init_args(target)) == 0
    before = snapshot(target)
    missing = target / FILES[removed]
    assert missing.is_file(), f"missing built-in output: {FILES[removed]}"
    missing.unlink()
    folder = target / FOLDERS[removed][-1]
    assert folder.is_dir(), f"missing built-in folder: {folder}"
    folder.rmdir()
    capsys.readouterr()
    assert main(["--format", "json", "init", str(target), "--add-missing"]) == 0
    created = json.loads(capsys.readouterr().out)["result"]["created"]
    assert set(created) == {str(missing), str(folder)}
    assert snapshot(target) == before


def test_three_dcc_init_budget(tmp_path: Path) -> None:
    """Require a complete initialization under one second on the fastest local run."""
    durations = []
    for index in range(5 if sys.platform == "win32" else 3):
        target = tmp_path / f"project-{index}"
        started = time.perf_counter()
        assert main(init_args(target)) == 0
        durations.append(time.perf_counter() - started)
        assert all((target / path).is_file() for path in FILES.values())
    assert min(durations) < 1.0, durations


@pytest.mark.parametrize("mode", ["registry", "imports"])
def test_plain_source_discovery_and_imports(tmp_path: Path, mode: str) -> None:
    """Load metadata-free source under isolated Python without importing any DCC SDK."""
    source = tmp_path / "src"
    shutil.copytree(
        ROOT / "src/pipeline_init",
        source / "pipeline_init",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    code = (
        "import importlib, importlib.metadata, json, sys\n"
        f"sys.path.insert(0, {str(source)!r})\n"
        "from pipeline_init.registry import adapter_names, load_adapter\n"
        "assert not importlib.metadata.entry_points(group='pipeline_init.adapters')\n"
        + (
            "assert load_adapter('houdini').name == 'houdini'\n"
            if mode == "registry"
            else f"for name in {NAMES!r}:\n"
            "    importlib.import_module('pipeline_init.adapters.' + name)\n"
        )
        + "assert not {'hou', 'bpy', 'unreal', 'maya'} & set(sys.modules)\n"
        "print(json.dumps(adapter_names()))\n"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-I", "-S", "-c", code],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(source)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout) == list(NAMES)
    assert result.stderr == ""
    assert not list(source.rglob("__pycache__"))


def test_third_party_adapter_coexists(installed_adapter: AdapterDistribution) -> None:
    """Discover and plan a real entry point alongside all built-in factories."""
    assert {*NAMES, "dummy"} <= set(adapter_names())
    context = AdapterContext("sample", "generic", "1.0.0")
    assert plan_outputs(load_adapter("dummy"), context).files[0].path == "settings/dummy.txt"
    for name in NAMES:
        assert plan_outputs(load_adapter(name), context).files[0].path == FILES[name]


def test_third_party_houdini_collision(installed_adapter: AdapterDistribution) -> None:
    """Reject an installed entry point that attempts to shadow a built-in name."""
    installed_adapter.install(entries="houdini = dummy_adapter:factory\n")
    with pytest.raises(AdapterError, match="registered more than once"):
        load_adapter("houdini")


def test_unreal_output_uses_contract_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """Build downstream settings from the contract rather than duplicate constants."""
    adapter = load_adapter("unreal")
    defaults = {"content_root": "Content", "asset_prefixes": {"texture": "TX_"}}
    folders = (*FOLDERS["unreal"], "Content/Audio")
    monkeypatch.setattr(adapter, "rule_defaults", lambda: defaults)
    monkeypatch.setattr(adapter, "default_folders", lambda: folders)
    plan = plan_outputs(adapter, AdapterContext("sample", "game-ue", "0.4.0"))
    document = json.loads(plan.files[0].content)
    assert document["asset_prefixes"] == defaults["asset_prefixes"]
    assert document["content_root"] == defaults["content_root"]
    assert document["content_folders"] == list(folders[1:])


@pytest.mark.parametrize("name", NAMES)
def test_planning_is_environment_independent(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan identical data in a different directory and environment without writing files."""
    adapter = load_adapter(name)
    context = AdapterContext("sample", "game-ue", "0.4.0")
    before = plan_outputs(adapter, context)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JOB", str(tmp_path))
    monkeypatch.setenv("HOUDINI_PACKAGE_PATH", str(tmp_path))
    monkeypatch.setenv("PIPELINE_INIT_NAME", "different")
    assert plan_outputs(adapter, context) == before
    assert list(tmp_path.iterdir()) == []
