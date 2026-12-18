"""Specify read-only diagnosis and recovery from malformed project inputs."""

import json
import tempfile
import warnings
from collections.abc import Callable, Mapping
from dataclasses import FrozenInstanceError, is_dataclass
from datetime import date, timedelta
from importlib import import_module
from pathlib import Path
from typing import cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pipeline_init.config.project import ConfigError, ConfigWarning, load_config
from pipeline_init.config.rulesets import resolve_ruleset
from pipeline_init.init import init_project, render_config
from pipeline_init.output import CommandResult
from pipeline_init.registry import AdapterContext, OutputFile

CHECKS = ("project", "ruleset", "layout", "exceptions", "baseline", "adapters")
INPUTS = ("pipeline.toml", "custom.toml", "pipeline-exceptions.toml", ".pipeline/baseline.json")


def diagnose(path: Path, ruleset: str | None = None) -> CommandResult:
    """Call the application entry point without preventing RED-phase collection."""
    function = cast(Callable[..., CommandResult], import_module("pipeline_init.doctor").doctor)
    return function(path, ruleset=ruleset)


def project(root: Path, dccs: tuple[str, ...] = ()) -> Path:
    """Create a complete valid project using the existing initialization contract."""
    init_project(root, "sample", "generic", dccs)
    return root


def snapshot(root: Path) -> dict[str, bytes | str]:
    """Record entries and bytes without following symlinks or reading timestamps."""
    result: dict[str, bytes | str] = {}
    for path in sorted(root.rglob("*")):
        key = path.relative_to(root).as_posix()
        if path.is_symlink():
            result[key] = f"link:{path.readlink()}"
        elif path.is_dir():
            result[key] = "directory"
        else:
            result[key] = path.read_bytes()
    return result


def problems(result: CommandResult) -> list[dict[str, str]]:
    """Validate the small result structure and its counts independently."""
    data = result.data
    assert isinstance(data, dict) and set(data) == {"problems", "summary"}
    items = data["problems"]
    assert isinstance(items, list)
    for item in items:
        assert isinstance(item, dict)
        assert set(item) == {"check", "severity", "location", "message"}
        assert all(isinstance(value, str) for value in item.values())
        assert item["check"] in CHECKS
        assert item["severity"] in {"error", "warning"}
        assert item["location"] and item["message"]
    typed = cast(list[dict[str, str]], items)
    summary = data["summary"]
    assert isinstance(summary, dict) and set(summary) == {"error", "warning"}
    for severity in ("error", "warning"):
        assert type(summary[severity]) is int
        assert summary[severity] == sum(item["severity"] == severity for item in typed)
    assert result.exit_code == (3 if summary["error"] else 0)
    return typed


def baseline(root: Path, names: tuple[str, ...]) -> None:
    """Write valid baseline entries, preserving the supplied order."""
    path = root / ".pipeline/baseline.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "format": "pipeline-baseline",
                "version": "1.0",
                "findings": [{"path": name, "rule_id": "PI-N001"} for name in names],
            }
        ),
        encoding="utf-8",
    )


def link(path: Path, destination: Path) -> None:
    """Skip platforms or accounts that cannot create symlinks."""
    try:
        path.symlink_to(destination)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"symlinks unavailable: {error}")


def test_problem_is_frozen() -> None:
    """Keep the public problem record immutable with the specified fields."""
    problem = import_module("pipeline_init.doctor").Problem("project", "error", "file", "bad")
    assert (problem.check, problem.severity, problem.location, problem.message) == (
        "project",
        "error",
        "file",
        "bad",
    )
    with pytest.raises(FrozenInstanceError):
        problem.message = "changed"
    assert is_dataclass(problem)


def test_clean_project_and_ancestor_discovery(tmp_path: Path) -> None:
    """Find the nearest project from a nested directory without writing anything."""
    root = project(tmp_path / "outer")
    inner = project(root / "inner")
    child = inner / "nested/deep"
    child.mkdir(parents=True)
    before = snapshot(tmp_path)
    result = diagnose(child)
    assert problems(result) == []
    assert result.text == "No problems found"
    assert snapshot(tmp_path) == before


def test_missing_project(tmp_path: Path) -> None:
    """Return the specified missing-project diagnostic rather than raising."""
    items = problems(diagnose(tmp_path))
    assert len(items) == 1
    assert items[0]["check"] == "project" and items[0]["severity"] == "error"
    assert items[0]["message"] == f"no pipeline.toml found from {tmp_path} upward"


@pytest.mark.parametrize("text", ["[", "[pipeline]\nschema_version = 42\n"])
def test_config_error_location(tmp_path: Path, text: str) -> None:
    """Preserve the key location and reason reported by the existing parser."""
    path = tmp_path / "pipeline.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError) as error:
        load_config(path)
    items = problems(diagnose(tmp_path))
    assert items[0]["check"] == "project" and items[0]["severity"] == "error"
    assert items[0]["location"] == error.value.location
    assert error.value.reason in items[0]["message"]


@pytest.mark.parametrize("version", ["0.0.0", "99.0.0", "0.5.0", "0.4.1"])
def test_version_differences_follow_compatibility(tmp_path: Path, version: str) -> None:
    """Reject major ruleset differences and capture version warnings."""
    root = project(tmp_path / "project")
    config = root / "pipeline.toml"
    text = config.read_text(encoding="utf-8")
    text = text.replace('schema_version = "1.0"', 'schema_version = "1.99"')
    text = text.replace(resolve_ruleset("generic").version, version)
    config.write_text(text, encoding="utf-8")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConfigWarning)
        result = diagnose(root)
    assert not caught
    items = problems(result)
    assert [(p["check"], p["severity"]) for p in items] == [
        ("project", "warning"),
        (
            "ruleset",
            "warning"
            if version.split(".")[0] == resolve_ruleset("generic").version.split(".")[0]
            else "error",
        ),
    ]
    assert "1.99" in items[0]["message"]
    assert version in items[1]["message"]


@pytest.mark.parametrize("broken_project", [False, True])
def test_ruleset_error_survives_project_failure(tmp_path: Path, broken_project: bool) -> None:
    """Validate explicit rulesets even when project parsing fails."""
    root = project(tmp_path / "project")
    if broken_project:
        (root / "pipeline.toml").write_text("[", encoding="utf-8")
    custom = tmp_path / "custom.toml"
    custom.write_text('[ruleset]\nname = "generic"\nversion = 7\n', encoding="utf-8")
    items = problems(diagnose(root, str(custom)))
    assert [(p["check"], p["severity"]) for p in items] == (
        [("project", "error")] if broken_project else []
    ) + [("ruleset", "error")]
    assert items[-1]["location"] == "ruleset.version"


def test_missing_project_still_validates_override(tmp_path: Path) -> None:
    """An absent config must not disable an explicitly selected ruleset check."""
    items = problems(diagnose(tmp_path, "not-registered"))
    assert [(p["check"], p["severity"]) for p in items] == [
        ("project", "error"),
        ("ruleset", "error"),
    ]


def test_layout_reports_all_folders(tmp_path: Path) -> None:
    """Distinguish missing directories from a path occupied by a regular file."""
    root = project(tmp_path / "project")
    folders = resolve_ruleset("generic").folders
    for folder in sorted(folders, key=lambda value: value.count("/"), reverse=True):
        (root / folder).rmdir()
    occupied = root / folders[0]
    occupied.parent.mkdir(parents=True, exist_ok=True)
    occupied.write_bytes(b"keep")
    before = snapshot(root)
    items = problems(diagnose(root))
    assert len(items) == len(folders)
    assert all(p["check"] == "layout" for p in items)
    assert sum(p["severity"] == "error" for p in items) == 1
    assert all(
        "pipeline-init init --add-missing" in p["message"]
        for p in items
        if p["severity"] == "warning"
    )
    assert snapshot(root) == before


@pytest.mark.parametrize("field", ["reason", "approver"])
@pytest.mark.parametrize("value", [None, "", " \t "])
def test_incomplete_exceptions(tmp_path: Path, field: str, value: str | None) -> None:
    """Apply the same missing and whitespace metadata rule as PI-X001."""
    root = project(tmp_path / "project")
    fields = {"path": "vendor/**", "rule": "PI-N001", "reason": "review", "approver": "TA"}
    if value is None:
        del fields[field]
    else:
        fields[field] = value
    text = "[[exception]]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in fields.items())
    (root / "pipeline-exceptions.toml").write_text(text, encoding="utf-8")
    items = problems(diagnose(root))
    assert len(items) == 1
    assert items[0]["check"] == "exceptions" and items[0]["severity"] == "error"
    assert "reason" in items[0]["message"] and "approver" in items[0]["message"]


def test_exception_expiry_is_inclusive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Warn for expired entries but accept today's expiry and entries without expiry."""
    root = project(tmp_path / "project")

    class FixedDate(date):
        @classmethod
        def today(cls) -> "FixedDate":
            return cls(2026, 12, 18)

    monkeypatch.setattr(import_module("pipeline_init.doctor"), "date", FixedDate)
    today = FixedDate.today()
    text = ""
    for day in (today - timedelta(days=1), today, None):
        text += (
            '[[exception]]\npath = "vendor/**"\nrule = "PI-N001"\n'
            'reason = "reviewed"\napprover = "TA"\n'
        )
        if day is not None:
            text += f"expires = {day.isoformat()}\n"
    (root / "pipeline-exceptions.toml").write_text(text, encoding="utf-8")
    items = problems(diagnose(root))
    assert len(items) == 1
    assert items[0]["check"] == "exceptions" and items[0]["severity"] == "warning"
    assert "expir" in items[0]["message"].lower()


def test_baseline_stale_paths_only(tmp_path: Path) -> None:
    """Warn for each missing baseline path and preserve records for existing files."""
    root = project(tmp_path / "project")
    (root / "existing.blend").write_bytes(b"keep")
    baseline(root, ("z-missing.blend", "existing.blend", "a-missing.blend"))
    items = problems(diagnose(root))
    assert len(items) == 2
    assert all(p["check"] == "baseline" and p["severity"] == "warning" for p in items)
    assert "a-missing.blend" in str(items) and "z-missing.blend" in str(items)
    assert "existing.blend" not in str(items)


@pytest.mark.parametrize("name", ["houdini", "unreal", "blender"])
def test_adapter_missing_outputs(tmp_path: Path, name: str) -> None:
    """Plan built-in outputs without creating them and report files and folders."""
    root = project(tmp_path / "project")
    config = root / "pipeline.toml"
    with config.open("a", encoding="utf-8") as stream:
        stream.write(f"[dcc.{name}]\nenabled = true\n")
    registry = import_module("pipeline_init.registry")
    ruleset = resolve_ruleset("generic")
    plan = registry.plan_outputs(
        registry.load_adapter(name), AdapterContext("sample", ruleset.name, ruleset.version)
    )
    before = snapshot(root)
    items = problems(diagnose(root))
    assert len(items) == len(plan.folders) + len(plan.files)
    for expected in (*plan.folders, *(file.path for file in plan.files)):
        assert any(expected in p["location"].replace("\\", "/") for p in items)
    assert all(p["check"] == "adapters" and p["severity"] == "warning" for p in items)
    assert all("--add-missing" in p["message"] for p in items)
    assert snapshot(root) == before


@pytest.mark.parametrize("enabled", [False, True])
def test_unknown_adapter(tmp_path: Path, enabled: bool) -> None:
    """Only enabled unknown extension names produce warnings."""
    root = project(tmp_path / "project")
    with (root / "pipeline.toml").open("a", encoding="utf-8") as stream:
        stream.write(f"[dcc.unknown_extension]\nenabled = {str(enabled).lower()}\n")
    items = problems(diagnose(root))
    assert len(items) == int(enabled)
    if enabled:
        assert items[0]["check"] == "adapters" and items[0]["severity"] == "warning"
        assert "unknown_extension" in str(items[0])


class InvalidAdapter:
    """Supply unsafe outputs through an otherwise valid registry contract."""

    name = "blender"

    def default_folders(self) -> tuple[str, ...]:
        """Return a path that must be rejected before filesystem access."""
        return ("../outside",)

    def output_files(self, context: AdapterContext) -> tuple[OutputFile, ...]:
        """Supply no output files."""
        return ()

    def rule_defaults(self) -> Mapping[str, object]:
        """Supply valid default metadata."""
        return {}


@pytest.mark.parametrize("failure", ["load", "outputs"])
def test_adapter_errors_do_not_stop_other_adapters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    """Collect registry load errors or invalid plans and continue to later adapters."""
    root = project(tmp_path / "project", ("blender", "houdini"))
    for file in (root / "blender/pipeline-init.json", root / "houdini/packages/pipeline_init.json"):
        file.unlink()
    module = import_module("pipeline_init.doctor")
    registry = import_module("pipeline_init.registry")
    original = registry.load_adapter

    def load_adapter(name: str) -> object:
        if name == "blender":
            if failure == "load":
                return original("missing_adapter")
            return InvalidAdapter()
        return original(name)

    monkeypatch.setattr(module, "load_adapter", load_adapter)
    before = snapshot(root)
    items = problems(diagnose(root))
    assert any(p["check"] == "adapters" and p["severity"] == "error" for p in items)
    assert any(p["severity"] == "warning" and "houdini" in str(p) for p in items)
    assert snapshot(root) == before


def test_collects_all_and_orders_deterministically(tmp_path: Path) -> None:
    """Keep independent problems after earlier errors and sort by check, location, message."""
    root = project(tmp_path / "project")
    ruleset = resolve_ruleset("generic")
    text = render_config("sample", ruleset, ("unknown_z", "unknown_a"))
    text = text.replace('schema_version = "1.0"', 'schema_version = "1.99"')
    text = text.replace(ruleset.version, "99.0.0")
    (root / "pipeline.toml").write_text(text, encoding="utf-8")
    folder = root / ruleset.folders[0]
    folder.rmdir()
    folder.write_bytes(b"occupied")
    (root / "pipeline-exceptions.toml").write_text(
        '[[exception]]\npath = "vendor/**"\nrule = "PI-N001"\n', encoding="utf-8"
    )
    baseline(root, ("z.blend", "a.blend"))
    before = snapshot(root)
    result = diagnose(root)
    items = problems(result)
    assert {p["check"] for p in items} == set(CHECKS)
    assert items == sorted(
        items, key=lambda p: (CHECKS.index(p["check"]), p["location"], p["message"])
    )
    assert diagnose(root) == result
    assert snapshot(root) == before


@pytest.mark.parametrize("target", INPUTS)
@pytest.mark.parametrize("kind", ["binary", "nested", "directory", "permission", "loop"])
def test_malformed_inputs_never_raise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str, kind: str
) -> None:
    """Treat malformed bytes and filesystem failures as diagnosable input errors."""
    root = project(tmp_path / "project")
    path = root / target
    path.parent.mkdir(exist_ok=True)
    if target == "custom.toml":
        config = root / "pipeline.toml"
        with config.open("a", encoding="utf-8") as stream:
            stream.write('ruleset_file = "custom.toml"\n')
    if path.exists():
        path.unlink()
    if kind == "directory":
        path.mkdir()
    elif kind == "loop":
        link(path, path)
    else:
        payload = b"\xff\xfe\x00" if kind == "binary" else b"x=" + b"[" * 3000 + b"]" * 3000
        if target == ".pipeline/baseline.json" and kind == "nested":
            payload = b"[" * 3000 + b"0" + b"]" * 3000
        path.write_bytes(payload)
        if kind == "permission":
            original = Path.read_text

            def deny(self: Path, encoding: str | None = None, errors: str | None = None) -> str:
                if self == path:
                    raise PermissionError("test read denied")
                return original(self, encoding=encoding, errors=errors)

            monkeypatch.setattr(Path, "read_text", deny)
    result = diagnose(root)
    items = problems(result)
    expected = dict(zip(INPUTS, ("project", "ruleset", "exceptions", "baseline"), strict=True))
    assert any(p["check"] == expected[target] and p["severity"] == "error" for p in items)


@pytest.mark.parametrize("failed", ["project", "ruleset"])
def test_independent_checks_after_failure(tmp_path: Path, failed: str) -> None:
    """Still diagnose exception and baseline errors when configuration or resolution fails."""
    root = project(tmp_path / "project")
    if failed == "project":
        (root / "pipeline.toml").write_text("[", encoding="utf-8")
    else:
        config = root / "pipeline.toml"
        config.write_text(
            config.read_text(encoding="utf-8").replace(
                'ruleset = "generic"', 'ruleset = "not-registered"'
            ),
            encoding="utf-8",
        )
    (root / "pipeline-exceptions.toml").write_text("[", encoding="utf-8")
    baseline(root, ())
    (root / ".pipeline/baseline.json").write_text("{}", encoding="utf-8")
    items = problems(diagnose(root))
    assert {p["check"] for p in items} == {failed, "exceptions", "baseline"}
    assert all(p["severity"] == "error" for p in items)


@settings(max_examples=60, deadline=None)
@given(st.dictionaries(st.sampled_from(INPUTS), st.binary(max_size=2048), min_size=1))
def test_randomly_corrupted_projects_never_raise(corruptions: dict[str, bytes]) -> None:
    """Diagnose arbitrary corrupted copies without exceptions or filesystem changes."""
    with tempfile.TemporaryDirectory() as directory:
        root = project(Path(directory) / "project")
        with (root / "pipeline.toml").open("a", encoding="utf-8") as stream:
            stream.write('ruleset_file = "custom.toml"\n')
        bundled = (
            Path(cast(str, import_module("pipeline_init").__file__)).parent
            / "rulesets/generic.toml"
        )
        (root / "custom.toml").write_bytes(bundled.read_bytes())
        for name, content in corruptions.items():
            path = root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(content)
        before = snapshot(root)
        problems(diagnose(root))
        assert snapshot(root) == before


def test_builtin_name_without_registration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not classify the three built-in DCC names as unknown extensions."""
    root = project(tmp_path / "project", ("blender", "houdini", "unreal"))
    module = import_module("pipeline_init.doctor")
    monkeypatch.setattr(module, "adapter_names", lambda: ())
    assert problems(diagnose(root)) == []


def test_disabled_registered_adapter_is_not_loaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Skip disabled adapters even when loading them would fail."""
    root = project(tmp_path / "project")
    with (root / "pipeline.toml").open("a", encoding="utf-8") as stream:
        stream.write("[dcc.blender]\nenabled = false\n")
    module = import_module("pipeline_init.doctor")

    def forbidden(name: str) -> object:
        pytest.fail(f"disabled adapter was loaded: {name}")

    monkeypatch.setattr(module, "load_adapter", forbidden)
    assert problems(diagnose(root)) == []


def test_all_incomplete_exception_entries_are_reported(tmp_path: Path) -> None:
    """Continue validating later exception entries after an incomplete entry."""
    root = project(tmp_path / "project")
    (root / "pipeline-exceptions.toml").write_text(
        '[[exception]]\npath = "a/**"\nrule = "PI-N001"\n'
        '[[exception]]\npath = "z/**"\nrule = "PI-P001"\n',
        encoding="utf-8",
    )
    items = problems(diagnose(root))
    assert len(items) == 2
    assert all(p["check"] == "exceptions" and p["severity"] == "error" for p in items)
    assert "a/**" in str(items) and "z/**" in str(items)


def test_ruleset_failure_does_not_disable_adapter_check(tmp_path: Path) -> None:
    """An unrelated ruleset failure must not hide an unknown enabled adapter."""
    root = project(tmp_path / "project")
    config = root / "pipeline.toml"
    text = config.read_text(encoding="utf-8").replace(
        'ruleset = "generic"', 'ruleset = "not-registered"'
    )
    config.write_text(text + "[dcc.unknown_extension]\nenabled = true\n", encoding="utf-8")
    items = problems(diagnose(root))
    assert [(p["check"], p["severity"]) for p in items] == [
        ("ruleset", "error"),
        ("adapters", "warning"),
    ]
