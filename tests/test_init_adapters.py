"""Specify transactional adapter files in init and add-missing workflows."""

import json
import os
import sys
import tempfile
import tomllib
from pathlib import Path
from types import ModuleType
from typing import TextIO

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pipeline_init.cli import main
from pipeline_init.config.rulesets import resolve_ruleset
from pipeline_init.init import init_project, render_config
from pipeline_init.rollback import CreatedPaths
from test_registry import (
    DUMMY_SOURCE,
    AdapterDistribution,
    PlannedAdapter,
    adapter_error,
    registry_module,
)
from test_registry import builtin_adapter as builtin_adapter
from test_registry import installed_adapter as installed_adapter


def init_args(target: Path, *dccs: str) -> list[str]:
    """Build a full init invocation using a bundled ruleset."""
    return [
        "init",
        str(target),
        "--name",
        "sample",
        "--ruleset",
        "generic",
        *(argument for dcc in dccs for argument in ("--dcc", dcc)),
    ]


def snapshot(root: Path) -> dict[str, tuple[str, bytes | str]]:
    """Record paths and bytes without following symlinks or reading outside the tree."""
    result: dict[str, tuple[str, bytes | str]] = {}
    if not root.exists():
        return result
    for directory, directories, files in os.walk(root, followlinks=False):
        for name in [*directories, *files]:
            path = Path(directory) / name
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                result[relative] = ("symlink", os.readlink(path))
            elif path.is_dir():
                result[relative] = ("directory", "")
            else:
                result[relative] = ("file", path.read_bytes())
    return result


def symlink(link: Path, destination: Path, *, directory: bool = False) -> None:
    """Create a symlink or skip on systems where that capability is unavailable."""
    try:
        link.symlink_to(destination, target_is_directory=directory)
    except OSError as error:
        pytest.skip(f"symlinks unavailable: {error}")


def existing_project(target: Path, enabled: bool = True) -> bytes:
    """Write a project whose dummy registration can be enabled or disabled."""
    target.mkdir()
    text = render_config("sample", resolve_ruleset("generic"), ["dummy"])
    if not enabled:
        text = text.replace("enabled = true", "enabled = false")
    (target / "pipeline.toml").write_text(text, encoding="utf-8", newline="\n")
    return (target / "pipeline.toml").read_bytes()


@pytest.mark.parametrize("output_format", ["human", "json"])
def test_cli_init_adapter(
    installed_adapter: AdapterDistribution,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    output_format: str,
) -> None:
    """Generate portable UTF-8 bytes and preserve folder/file/config output order."""
    target = tmp_path / "project"
    argv = init_args(target, "dummy", "dummy")
    if output_format == "json":
        argv = ["--format", "json", *argv]
    assert main(argv) == 0
    ruleset = resolve_ruleset("generic")
    expected = [
        str(target),
        *(str(target / folder) for folder in ruleset.folders),
        *(str(target / folder) for folder in ("work", "work/scenes", "settings")),
        str(target / "settings/dummy.txt"),
        str(target / "pipeline.toml"),
    ]
    captured = capsys.readouterr()
    assert captured.err == ""
    if output_format == "json":
        assert json.loads(captured.out) == {
            "schema_version": "1.0",
            "command": "init",
            "exit_code": 0,
            "result": {"dry_run": False, "created": expected},
            "error": None,
        }
    else:
        assert captured.out.splitlines() == [f"created {path}" for path in expected]
    assert (target / "settings/dummy.txt").read_bytes() == (
        f"sample|generic|{ruleset.version}\nportable café\n".encode()
    )
    config = tomllib.loads((target / "pipeline.toml").read_text(encoding="utf-8"))
    assert config["dcc"] == {"dummy": {"enabled": True}}
    assert (target / "work/scenes").is_dir()


def test_builtin_init_without_entry_points(
    builtin_adapter: AdapterDistribution, tmp_path: Path
) -> None:
    """Use built-ins from a source checkout lacking adapter package metadata."""
    target = tmp_path / "project"
    assert main(init_args(target, "dummy")) == 0
    assert (target / "settings/dummy.txt").is_file()


def test_dry_run_matches_write_plan(
    installed_adapter: AdapterDistribution, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """List exactly the eventual writes while leaving even the target absent."""
    target = tmp_path / "project"
    argv = ["--format", "json", *init_args(target, "dummy")]
    before = snapshot(tmp_path)
    assert main([*argv, "--dry-run"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert snapshot(tmp_path) == before
    assert not target.exists()
    assert preview["result"]["dry_run"] is True
    assert main(argv) == 0
    written = json.loads(capsys.readouterr().out)
    assert written["result"]["created"] == preview["result"]["created"]


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("kind", ["file", "directory", "symlink", "dangling"])
def test_existing_output_conflict_is_atomic(
    installed_adapter: AdapterDistribution,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    kind: str,
    dry_run: bool,
) -> None:
    """Refuse every existing output kind before creating any folders or config."""
    target = tmp_path / "project"
    output = target / "settings/dummy.txt"
    output.parent.mkdir(parents=True)
    outside = tmp_path / "original.txt"
    outside.write_bytes(b"keep outside")
    if kind == "file":
        output.write_bytes(b"keep original")
    elif kind == "directory":
        output.mkdir()
    else:
        symlink(output, outside if kind == "symlink" else tmp_path / "absent")
    before = snapshot(tmp_path)
    assert main([*init_args(target, "dummy"), *(["--dry-run"] if dry_run else [])]) == 4
    assert "dummy.txt" in capsys.readouterr().err
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("collision", ["two-adapters", "config", "folder", "parent-folder"])
def test_planned_output_conflicts_are_atomic(
    installed_adapter: AdapterDistribution,
    tmp_path: Path,
    collision: str,
) -> None:
    """Reject overlapping planned writes before writing anything."""
    ruleset = resolve_ruleset("generic")
    path = {
        "two-adapters": "settings/dummy.txt",
        "config": "pipeline.toml",
        "folder": ruleset.folders[0],
        "parent-folder": "settings",
    }[collision]
    source = DUMMY_SOURCE.replace("settings/dummy.txt", path)
    if collision == "parent-folder":
        source = source.replace(
            'return (OutputFile("settings", content),)',
            'return (OutputFile("settings", content), OutputFile("settings/child.txt", "child"))',
        )
    dccs = ["dummy"]
    entries = "dummy = dummy_adapter:factory\n"
    if collision == "two-adapters":
        source += '\nclass OtherAdapter(DummyAdapter):\n    name = "other"\n'
        entries += "other = dummy_adapter:OtherAdapter\n"
        dccs.append("other")
    installed_adapter.install(source, entries)
    target = tmp_path / "project"
    before = snapshot(tmp_path)
    assert main(init_args(target, *dccs)) == 4
    assert snapshot(tmp_path) == before


def test_adapter_order_and_folder_deduplication(
    installed_adapter: AdapterDistribution, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Follow requested DCC order once and reuse folders shared with the ruleset."""
    folder = resolve_ruleset("generic").folders[0]
    source = DUMMY_SOURCE.replace('("work", "work/scenes")', f'("{folder}", "work")')
    source += (
        "\nclass OtherAdapter(DummyAdapter):\n"
        '    name = "other"\n'
        "    def output_files(self, context):\n"
        '        return (OutputFile("settings/other.txt", "other\\n"),)\n'
    )
    installed_adapter.install(
        source, "dummy = dummy_adapter:factory\nother = dummy_adapter:OtherAdapter\n"
    )
    target = tmp_path / "project"
    assert main(["--format", "json", *init_args(target, "other", "dummy", "other")]) == 0
    created = json.loads(capsys.readouterr().out)["result"]["created"]
    assert created.count(str(target / folder)) == 1
    assert created[-3:] == [
        str(target / "settings/other.txt"),
        str(target / "settings/dummy.txt"),
        str(target / "pipeline.toml"),
    ]


@pytest.mark.parametrize("failure", ["factory", "plan", "defaults", "unsafe-path"])
def test_adapter_errors_precede_writes(
    installed_adapter: AdapterDistribution,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    failure: str,
) -> None:
    """Expose adapter failures as exit three with no filesystem changes or traceback."""
    source = DUMMY_SOURCE
    if failure == "factory":
        source += '\ndef factory():\n    raise RuntimeError("cannot construct")\n'
    elif failure == "plan":
        source = source.replace(
            'return ("work", "work/scenes")', 'raise RuntimeError("cannot plan")'
        )
    elif failure == "defaults":
        source = source.replace('return {"prefixes": {"mesh": "SM_"}}', 'return "invalid"')
    else:
        source = source.replace("settings/dummy.txt", "../outside.txt")
    installed_adapter.install(source)
    before = snapshot(tmp_path)
    assert main(["--format", "json", *init_args(tmp_path / "project", "dummy")]) == 3
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["exit_code"] == 3 and result["result"] is None
    assert "dummy" in captured.err and "Traceback" not in captured.err
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("failure", ["second-output", "config", "race"])
def test_file_creation_failure_rolls_back(
    installed_adapter: AdapterDistribution,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    """Undo earlier folders and adapter files on later write failure or creation race."""
    source = DUMMY_SOURCE.replace(
        'return (OutputFile("settings/dummy.txt", content),)',
        'return (OutputFile("settings/dummy.txt", content), OutputFile("second.txt", "two"))',
    )
    installed_adapter.install(source)
    target = tmp_path / "project"
    target.mkdir()
    (target / "original").write_bytes(b"keep")
    before = snapshot(tmp_path)
    original = CreatedPaths.create_file
    failed_path = target / ("pipeline.toml" if failure == "config" else "second.txt")
    called: list[Path] = []

    def fail_create(self: CreatedPaths, path: Path) -> TextIO:
        called.append(path)
        if path == failed_path:
            if failure == "race":
                raise FileExistsError("appeared after planning")
            raise OSError("creation interrupted")
        return original(self, path)

    monkeypatch.setattr(CreatedPaths, "create_file", fail_create)
    assert main(init_args(target, "dummy")) == (4 if failure == "race" else 5)
    expected = [target / "settings/dummy.txt"]
    if failure == "config":
        expected.append(target / "second.txt")
    assert called == [*expected, failed_path]
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("state", ["missing", "edited", "directory", "symlink", "dangling"])
@pytest.mark.parametrize("dry_run", [False, True])
def test_add_missing_preserves_user_files(
    installed_adapter: AdapterDistribution,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    state: str,
    dry_run: bool,
) -> None:
    """Add only missing regular outputs and preserve edited bytes and project config."""
    target = tmp_path / "project"
    config = existing_project(target)
    output = target / "settings/dummy.txt"
    output.parent.mkdir()
    edited = b"user edits\r\n\x00keep exactly"
    if state == "edited":
        output.write_bytes(edited)
    elif state == "directory":
        output.mkdir()
    elif state in {"symlink", "dangling"}:
        destination = tmp_path / "outside.txt"
        if state == "symlink":
            destination.write_bytes(b"outside")
        symlink(output, destination)
    before = snapshot(tmp_path)
    code = main(
        [
            "--format",
            "json",
            "init",
            str(target),
            "--add-missing",
            *(["--dry-run"] if dry_run else []),
        ]
    )
    captured = capsys.readouterr()
    if state in {"directory", "symlink", "dangling"}:
        assert code == 4
        assert snapshot(tmp_path) == before
        return
    assert code == 0
    created = json.loads(captured.out)["result"]["created"]
    if state == "missing":
        assert created[-1] == str(output)
        if not dry_run:
            assert output.read_bytes().endswith("portable café\n".encode())
    else:
        assert str(output) not in created
        assert output.read_bytes() == edited
    if dry_run:
        assert snapshot(tmp_path) == before
    assert (target / "pipeline.toml").read_bytes() == config


def test_add_missing_uses_only_enabled_adapters(
    installed_adapter: AdapterDistribution, tmp_path: Path
) -> None:
    """Never load a disabled adapter even when its factory would raise."""
    target = tmp_path / "project"
    config = existing_project(target, enabled=False)
    installed_adapter.install('def factory():\n    raise RuntimeError("disabled")\n')
    assert main(["init", str(target), "--add-missing"]) == 0
    assert not (target / "settings").exists()
    assert not (target / "work").exists()
    assert (target / "pipeline.toml").read_bytes() == config


def test_add_missing_mixed_enabled_adapters(
    installed_adapter: AdapterDistribution, tmp_path: Path
) -> None:
    """Generate enabled adapters while ignoring disabled registrations in the same project."""
    target = tmp_path / "project"
    existing_project(target)
    config = target / "pipeline.toml"
    with config.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write("\n[dcc.other]\nenabled = false\n")
    before = config.read_bytes()
    installed_adapter.install(
        DUMMY_SOURCE + '\ndef disabled_factory():\n    raise RuntimeError("disabled")\n',
        "dummy = dummy_adapter:factory\nother = dummy_adapter:disabled_factory\n",
    )
    assert main(["init", str(target), "--add-missing"]) == 0
    assert (target / "settings/dummy.txt").is_file()
    assert config.read_bytes() == before


@pytest.mark.parametrize("add_missing", [False, True])
def test_output_parent_symlink_cannot_escape(
    installed_adapter: AdapterDistribution, tmp_path: Path, add_missing: bool
) -> None:
    """Never create output files through a parent symlink pointing outside the project."""
    target = tmp_path / "project"
    if add_missing:
        existing_project(target)
    else:
        target.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    symlink(target / "settings", outside, directory=True)
    before = snapshot(tmp_path)
    argv = ["init", str(target), "--add-missing"] if add_missing else init_args(target, "dummy")
    assert main(argv) == 4
    assert snapshot(tmp_path) == before
    assert list(outside.iterdir()) == []


@given(
    st.one_of(
        st.sampled_from(
            ["../outside.txt", "/outside.txt", "a/../../outside.txt", "C:/outside.txt"]
        ),
        st.lists(st.from_regex(r"p[a-z]{1,8}", fullmatch=True), min_size=1, max_size=3).map(
            "/".join
        ),
    )
)
def test_init_never_writes_outside_target(path: str) -> None:
    """Use fresh temporary roots for every generated path and verify write containment."""
    registry = registry_module()
    context = registry.AdapterContext("sample", "generic", resolve_ruleset("generic").version)
    with tempfile.TemporaryDirectory() as directory, pytest.MonkeyPatch.context() as patch:
        root = Path(directory).resolve()
        target = root / "project"
        if path == "/outside.txt":
            path = (root / "outside.txt").as_posix()
        adapter = PlannedAdapter(files=(registry.OutputFile(path, "text"),))
        module = ModuleType("property_adapter")
        patch.setattr(module, "factory", lambda: adapter, raising=False)
        patch.setitem(sys.modules, "property_adapter", module)
        patch.setattr(registry, "BUILTIN_ADAPTERS", {"dummy": "property_adapter:factory"})
        patch.setattr("importlib.metadata.entry_points", lambda **kwargs: ())
        try:
            plan = registry.plan_outputs(adapter, context)
        except adapter_error():
            with pytest.raises(adapter_error()):
                init_project(target, "sample", "generic", ["dummy"])
            assert not target.exists()
        else:
            for output in plan.files:
                assert (target / output.path).resolve().is_relative_to(target)
            assert init_project(target, "sample", "generic", ["dummy"]).exit_code == 0
            assert (target / path).read_bytes() == b"text"
        assert all(child == target for child in root.iterdir())


@pytest.mark.parametrize("add_missing", [False, True])
@pytest.mark.parametrize("loop", [False, True])
def test_output_symlink_within_project_is_refused(
    installed_adapter: AdapterDistribution, tmp_path: Path, add_missing: bool, loop: bool
) -> None:
    target = tmp_path / "project"
    if add_missing:
        existing_project(target)
    else:
        target.mkdir()
    output = target / "settings/dummy.txt"
    output.parent.mkdir()
    original = target / "original.txt"
    original.write_bytes(b"keep")
    symlink(output, output if loop else original)
    before = snapshot(tmp_path)
    argv = ["init", str(target), "--add-missing"] if add_missing else init_args(target, "dummy")
    assert main(argv) == 4
    assert snapshot(tmp_path) == before


def test_output_parent_cannot_replace_config(
    installed_adapter: AdapterDistribution, tmp_path: Path
) -> None:
    installed_adapter.install(DUMMY_SOURCE.replace("settings/dummy.txt", "pipeline.toml/child.txt"))
    before = snapshot(tmp_path)
    assert main(init_args(tmp_path / "project", "dummy")) == 4
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("add_missing", [False, True])
@pytest.mark.parametrize(
    ("folders", "files"),
    [
        ((), ("A.txt", "a.txt")),
        ((), ("café.txt", "cafe\u0301.txt")),
        ((), ("PIPELINE.TOML",)),
        (("PIPELINE.TOML/child",), ()),
        (("ASSETS",), ()),
        (("Work", "work"), ()),
        (("café", "cafe\u0301"), ()),
        (("Work/one", "work/two"), ()),
        (("Work",), ("work",)),
        ((), ("Work/one.txt", "work/two.txt")),
        ((), ("Work", "work/child.txt")),
        ((), ("ASSETS/file.txt",)),
    ],
)
def test_portable_planned_collisions(
    installed_adapter: AdapterDistribution,
    tmp_path: Path,
    dry_run: bool,
    add_missing: bool,
    folders: tuple[str, ...],
    files: tuple[str, ...],
) -> None:
    source = DUMMY_SOURCE.replace('("work", "work/scenes")', repr(folders)).replace(
        '(OutputFile("settings/dummy.txt", content),)',
        "(" + "".join(f"OutputFile({path!r}, 'text')," for path in files) + ")",
    )
    installed_adapter.install(source)
    target = tmp_path / "project"
    if add_missing:
        existing_project(target)
    before = snapshot(tmp_path)
    argv = ["init", str(target), "--add-missing"] if add_missing else init_args(target, "dummy")
    assert main([*argv, *(["--dry-run"] if dry_run else [])]) == 4
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("kind", ["folder", "file", "content", "import-exit", "factory-exit"])
@pytest.mark.parametrize("value", ["CON", "bad\ud800"])
def test_invalid_adapter_outputs_exit_three(
    installed_adapter: AdapterDistribution,
    tmp_path: Path,
    dry_run: bool,
    kind: str,
    value: str,
) -> None:
    source = DUMMY_SOURCE
    if kind == "folder":
        source = source.replace('("work", "work/scenes")', repr((value,)))
    elif kind == "file":
        source = source.replace('"settings/dummy.txt"', repr(value))
    elif kind == "content":
        source = source.replace(
            'OutputFile("settings/dummy.txt", content)',
            'OutputFile("settings/dummy.txt", "\\ud800")',
        )
    elif kind == "import-exit":
        source = "raise SystemExit(0)\n"
    else:
        source += "\ndef factory():\n    raise SystemExit(0)\n"
    installed_adapter.install(source)
    target = tmp_path / "project"
    existing_project(target)
    before = snapshot(tmp_path)
    assert main(["init", str(target), "--add-missing", *(["--dry-run"] if dry_run else [])]) == 3
    assert snapshot(tmp_path) == before


def test_add_missing_import_system_exit_process(
    installed_adapter: AdapterDistribution, tmp_path: Path
) -> None:
    import subprocess

    installed_adapter.install("raise SystemExit(0)\n")
    target = tmp_path / "project"
    existing_project(target)
    before = snapshot(tmp_path)
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pipeline_init", "init", str(target), "--add-missing"],
        cwd=installed_adapter.root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 3
    assert "SystemExit: 0" in result.stderr
    assert "Traceback" not in result.stderr
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("name", ["bad\ud800", "bad\udcff"])
@pytest.mark.parametrize("dccs", [(), ("houdini", "unreal", "blender")])
def test_init_rejects_non_utf8_name(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    dry_run: bool,
    name: str,
    dccs: tuple[str, ...],
) -> None:
    def unexpected_plan(*args: object, **kwargs: object) -> None:
        pytest.fail("adapters must not be planned for an invalid name")

    monkeypatch.setattr("pipeline_init.init._plan_adapters", unexpected_plan)
    target = tmp_path / "project"
    before = snapshot(tmp_path)
    argv = init_args(target, *dccs)
    argv[argv.index("--name") + 1] = name
    assert main(["--format", "json", *argv, *(["--dry-run"] if dry_run else [])]) == 3
    report = json.loads(capsys.readouterr().out)
    assert report["error"]["source"] == "--name"
    assert report["error"]["location"] == "project.name"
    assert "UTF-8" in report["error"]["reason"]
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("add_missing", [False, True])
@pytest.mark.parametrize(
    ("first", "second", "two_adapters"),
    [("assets", "ASSETS", False), ("Work", "work", True), ("café", "cafe\u0301", True)],
)
def test_planned_folder_collision_names_both_paths(
    installed_adapter: AdapterDistribution,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    dry_run: bool,
    add_missing: bool,
    two_adapters: bool,
    first: str,
    second: str,
) -> None:
    source = DUMMY_SOURCE.replace('("work", "work/scenes")', repr((second,)))
    entries = "dummy = dummy_adapter:factory\n"
    if two_adapters:
        source += (
            "\nclass OtherAdapter(DummyAdapter):\n"
            '    name = "other"\n'
            "    def default_folders(self):\n"
            f"        return {(first,)!r}\n"
            "    def output_files(self, context):\n"
            "        return ()\n"
        )
        entries += "other = dummy_adapter:OtherAdapter\n"
    installed_adapter.install(source, entries)
    original = resolve_ruleset("generic")
    target = tmp_path / "project"
    dccs = [*(["other"] if two_adapters else []), "dummy"]
    if add_missing:
        target.mkdir()
        (target / "pipeline.toml").write_text(
            render_config("sample", original, dccs), encoding="utf-8"
        )
        argv = ["init", str(target), "--add-missing"]
    else:
        argv = init_args(target, *dccs)
    before = snapshot(tmp_path)
    assert main(["--format", "json", *argv, *(["--dry-run"] if dry_run else [])]) == 4
    report = json.loads(capsys.readouterr().out)
    assert report["error"]["location"] == second
    assert report["error"]["reason"] == (
        f"conflicts with '{first}' (differs only by case or Unicode normalization); "
        "nothing was written"
    )
    assert snapshot(tmp_path) == before
