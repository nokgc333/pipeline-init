"""Protect located application errors and explicit UTF-8 configuration reads."""

import errno
import importlib.metadata
import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import AbstractContextManager
from dataclasses import replace
from pathlib import Path
from types import ModuleType
from typing import NoReturn, cast

import pytest

from pipeline_init import bump as bump_module
from pipeline_init import registry
from pipeline_init.api import load
from pipeline_init.bump import bump
from pipeline_init.config.names import NameRule
from pipeline_init.config.rulesets import RulesetError
from pipeline_init.config.templates import parse_template
from pipeline_init.errors import AdapterError, BumpInputError, ConflictError, PipelineInitError
from pipeline_init.init import init_project
from pipeline_init.registry import Adapter, AdapterContext, OutputFile, plan_outputs
from pipeline_init.scan import scan_project
from test_registry import PlannedAdapter


def _assert_details(error: PipelineInitError, source: str, location: str) -> None:
    """Keep structured error attributes and their rendered prefix consistent."""
    assert error.source == source
    assert error.location == location
    assert error.reason
    assert str(error) == f"{source}: {location}: {error.reason}"


def test_plan_outputs_error_details(monkeypatch: pytest.MonkeyPatch) -> None:
    """Locate malformed adapter outputs and preserve wrapped exception details."""
    context = AdapterContext("sample", "generic", "1.0.0")
    for adapter, location in (
        (PlannedAdapter(defaults=3), "rule_defaults"),
        (PlannedAdapter(files=(OutputFile("a.json", cast(str, 3)),)), "a.json"),
        (PlannedAdapter(files=("x",)), "output_files"),
    ):
        with pytest.raises(AdapterError) as raised:
            plan_outputs(cast(Adapter, adapter), context)
        _assert_details(raised.value, "dummy", location)

    non_tuple = PlannedAdapter()
    monkeypatch.setattr(non_tuple, "output_files", lambda context: [])
    with pytest.raises(AdapterError) as raised:
        plan_outputs(cast(Adapter, non_tuple), context)
    _assert_details(raised.value, "dummy", "outputs")

    def fail() -> NoReturn:
        raise RuntimeError("adapter failed")

    failing = PlannedAdapter()
    monkeypatch.setattr(failing, "default_folders", fail)
    with pytest.raises(AdapterError) as raised:
        plan_outputs(cast(Adapter, failing), context)
    _assert_details(raised.value, "dummy", "outputs")
    assert "RuntimeError" in raised.value.reason
    assert "adapter failed" in raised.value.reason
    assert isinstance(raised.value.__cause__, RuntimeError)


def _run_under_ascii_locale(code: str, *paths: Path) -> subprocess.CompletedProcess[bytes]:
    """Require a genuine ASCII default encoding before exercising UTF-8 file readers."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("LC_", "LANG", "PYTHONUTF8"))
    }
    env.update(LC_ALL="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0")
    precondition = (
        "import codecs, locale, sys;"
        "assert sys.flags.utf8_mode == 0, 'UTF-8 mode must be disabled';"
        "assert codecs.lookup(locale.getencoding()).name == 'ascii', locale.getencoding();"
    )
    result = subprocess.run(
        [sys.executable, "-c", precondition + code, *map(str, paths)],
        env=env,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="backslashreplace")
    return result


@pytest.mark.skipif(
    sys.platform == "win32", reason="LC_ALL=C selects an ASCII locale only on POSIX"
)
def test_load_non_ascii_config_under_ascii_locale(tmp_path: Path) -> None:
    """Read a UTF-8 project name even when the process defaults to ASCII."""
    root = tmp_path / "project"
    name = "プロジェクト"
    init_project(root, name, "generic", [])
    assert name in (root / "pipeline.toml").read_text(encoding="utf-8")
    result = _run_under_ascii_locale(
        "from pipeline_init.api import load;"
        "project = load(sys.argv[1]);"
        "sys.stdout.buffer.write(project.config.name.encode('utf-8'))",
        root,
    )
    assert result.stdout.decode("utf-8") == name


@pytest.mark.skipif(
    sys.platform == "win32", reason="LC_ALL=C selects an ASCII locale only on POSIX"
)
def test_load_other_files_under_ascii_locale(tmp_path: Path) -> None:
    """Read UTF-8 ruleset and exception files independently of the default locale."""
    rules = tmp_path / "rules.toml"
    rules.write_text(
        '# ルール\n[ruleset]\nname = "r"\nversion = "1.0.0"\n'
        '[tokens.n]\nkind = "name"\n[templates]\nfile = "{n}.txt"\n',
        encoding="utf-8",
    )
    exceptions = tmp_path / "exceptions.toml"
    exceptions.write_text(
        '[[exception]]\npath = "a"\nrule = "PI-N001"\nreason = "理由"\napprover = "承認者"\n',
        encoding="utf-8",
    )
    _run_under_ascii_locale(
        "from pathlib import Path;"
        "from pipeline_init.config.rulesets import load_ruleset;"
        "from pipeline_init.config.exceptions import load_exceptions;"
        "assert load_ruleset(Path(sys.argv[1])).name == 'r';"
        "entries = load_exceptions(Path(sys.argv[2]));"
        "assert len(entries) == 1;"
        f"assert entries[0].reason == {'理由'!a};"
        f"assert entries[0].approver == {'承認者'!a}",
        rules,
        exceptions,
    )


@pytest.mark.parametrize(
    ("case", "error_type", "location"),
    [
        pytest.param("unknown", AdapterError, "adapter", id="adapter-unknown"),
        pytest.param("duplicate", AdapterError, "adapter", id="adapter-duplicate"),
        pytest.param("contract", AdapterError, "adapter", id="adapter-contract"),
        pytest.param("factory", AdapterError, "adapter", id="adapter-factory-exception"),
        pytest.param("listing", PipelineInitError, "directory", id="scan-unreadable-directory"),
        pytest.param(
            "inspection", PipelineInitError, "directory", id="scan-unsearchable-directory"
        ),
        pytest.param("outside", BumpInputError, "path", id="bump-outside-project"),
        pytest.param("no-template", RulesetError, "templates.file", id="bump-missing-template"),
        pytest.param("no-version", RulesetError, "templates.file", id="bump-missing-version"),
        pytest.param("name", BumpInputError, "templates.file", id="bump-invalid-name"),
        pytest.param("target", ConflictError, "target", id="bump-existing-target"),
        pytest.param("copy", BumpInputError, "copy", id="bump-copy-permission"),
        pytest.param("init-target", ConflictError, "target", id="init-target-is-file"),
        pytest.param("init-config", ConflictError, "pipeline.toml", id="init-existing-config"),
        pytest.param("init-folder", ConflictError, "assets", id="init-folder-is-file"),
    ],
)
def test_error_contract(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    error_type: type[PipelineInitError],
    location: str,
) -> None:
    """Preserve source and location at distinct adapter, scan, bump and init raise sites."""
    root = (tmp_path / "project").resolve()
    source = str(root)
    if location == "adapter":
        source = "dummy"
        monkeypatch.setattr(importlib.metadata, "entry_points", lambda **kwargs: ())
        monkeypatch.setattr(registry, "BUILTIN_ADAPTERS", {})
        if case == "duplicate":
            entry = importlib.metadata.EntryPoint(
                name="dummy", value="unused:factory", group=registry.ADAPTER_GROUP
            )
            monkeypatch.setattr(importlib.metadata, "entry_points", lambda **kwargs: (entry, entry))
        elif case in {"contract", "factory"}:
            module = ModuleType("contract_adapter")

            def factory() -> object:
                if case == "factory":
                    raise RuntimeError("factory failed")
                return object()

            monkeypatch.setattr(module, "factory", factory, raising=False)
            monkeypatch.setitem(sys.modules, module.__name__, module)
            monkeypatch.setattr(
                registry, "BUILTIN_ADAPTERS", {"dummy": f"{module.__name__}:factory"}
            )
        with pytest.raises(error_type) as raised:
            registry.load_adapter("dummy")
    elif location == "directory":
        init_project(root, "sample", "game-ue", [])
        project = load(root)
        if case == "listing":
            original = os.scandir

            def scandir(path: str) -> AbstractContextManager[Iterator[os.DirEntry[str]]]:
                if Path(path) == root:
                    raise PermissionError(errno.EACCES, "permission denied", str(root))
                return original(path)

            monkeypatch.setattr(os, "scandir", scandir)
        else:

            def denied(path: Path) -> NoReturn:
                raise PermissionError(errno.EACCES, "permission denied", str(path))

            assert (root / "assets").is_dir()
            monkeypatch.setattr(Path, "is_symlink", denied)
        with pytest.raises(error_type) as raised:
            scan_project(root, project.ruleset)
    elif case.startswith("init-"):
        if case == "init-target":
            root.write_text("occupied", encoding="utf-8")
            assert root.is_file()
        else:
            root.mkdir()
            conflict = root / ("pipeline.toml" if case == "init-config" else "assets")
            conflict.write_text("occupied", encoding="utf-8")
            assert conflict.is_file()
            source = str(conflict)
        with pytest.raises(error_type) as raised:
            init_project(root, "sample", "game-ue", [], dry_run=True)
    else:
        init_project(root, "sample", "game-ue", [])
        project = load(root)
        path = root / "assets/props/tree_model_v001.blend"
        if case == "outside":
            path = tmp_path / "outside.blend"
            assert not path.is_relative_to(root)
        elif case == "name":
            path = path.with_name("invalid.blend")
        path.write_text("source", encoding="utf-8")
        source = str(path)
        if case == "no-template":
            project = replace(project, ruleset=replace(project.ruleset, templates={}))
            source = project.ruleset.name
        elif case == "no-version":
            rule = NameRule.build(parse_template("{asset}.blend"), project.ruleset.tokens)
            project = replace(project, ruleset=replace(project.ruleset, templates={"file": rule}))
            source = project.ruleset.name
        elif case == "target":
            target = path.with_name("tree_model_v002.blend")
            target.mkdir()
            assert target.is_dir()
            source = str(target)
        elif case == "copy":

            def refuse(source: Path, target: Path) -> NoReturn:
                raise PermissionError(errno.EACCES, "permission denied")

            monkeypatch.setattr(bump_module, "_copy", refuse)
        with pytest.raises(error_type) as raised:
            bump(project, str(path), apply=case == "copy")
    assert type(raised.value) is error_type
    _assert_details(raised.value, source, location)
